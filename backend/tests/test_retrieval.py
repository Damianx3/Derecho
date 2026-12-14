import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

import numpy as np

from derecho.retrieval.hybrid import reciprocal_rank_fusion
from derecho.retrieval.semantic import SemanticSearch, corpus_digest


def result(chunk_id, score=1):
    return {"score": score, "chunk": {"chunk_id": chunk_id, "text": chunk_id}}


class FusionTests(unittest.TestCase):
    def test_agreement_wins_despite_different_score_scales(self):
        fused = reciprocal_rank_fusion([
            [result("a", 200), result("b", 100)],
            [result("c", 0.9), result("b", 0.8)],
        ])
        self.assertEqual(fused[0]["chunk"]["chunk_id"], "b")

    def test_duplicate_id_in_one_ranking_is_counted_once(self):
        fused = reciprocal_rank_fusion([[result("a"), result("a")]])
        self.assertAlmostEqual(fused[0]["score"], 1 / 61)

    def test_empty_rankings_and_invalid_limit(self):
        self.assertEqual(reciprocal_rank_fusion([[], []]), [])
        with self.assertRaises(ValueError):
            reciprocal_rank_fusion([], top_k=0)


class SemanticIndexTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "index.npz"
        self.search = SemanticSearch.__new__(SemanticSearch)
        self.search.chunks = [result("a")["chunk"], result("b")["chunk"]]
        self.search.model_hash = "test-model"
        self.search.model = Mock()
        self.search.model.get_sentence_embedding_dimension.return_value = 2
        self.search.model.encode.return_value = np.eye(2, dtype=np.float32)
        self.search.vectors = None

    def test_build_load_search_preserves_alignment_and_prefixes(self):
        self.search.build(self.path)
        self.assertEqual(self.search.model.encode.call_args.args[0], ["passage: a", "passage: b"])
        self.search.load(self.path)
        self.search.model.encode.return_value = np.array([[0, 1]], dtype=np.float32)
        found = self.search.search("¿Una pregunta?", 1)
        self.assertEqual(found[0]["chunk"]["chunk_id"], "b")
        self.assertEqual(self.search.model.encode.call_args.args[0], ["query: ¿Una pregunta?"])

    def test_bilingual_queries_share_one_encoding_call_and_keep_order(self):
        self.search.vectors = np.eye(2, dtype=np.float32)
        self.search.model.encode.return_value = np.eye(2, dtype=np.float32)
        found = self.search.search_many(['Spanish question', '', 'English question'], 1)
        self.assertEqual([items[0]['chunk']['chunk_id'] if items else None for items in found],
                         ['a', None, 'b'])
        self.search.model.encode.assert_called_once_with(
            ['query: Spanish question', 'query: English question'], normalize_embeddings=True)

    def test_changed_passage_or_model_requires_rebuild(self):
        self.search.build(self.path)
        self.search.chunks[0]["text"] = "changed"
        with self.assertRaisesRegex(ValueError, "rebuild"):
            self.search.load(self.path)
        self.search.chunks[0]["text"] = "a"
        self.search.model_hash = "different-model"
        with self.assertRaisesRegex(ValueError, "rebuild"):
            self.search.load(self.path)

    def test_corrupt_vectors_are_rejected(self):
        metadata = json.dumps({
            "corpus_sha256": corpus_digest(self.search.chunks),
            "model_sha256": self.search.model_hash,
            "format": "e5-normalized-v1",
        })
        np.savez(self.path, vectors=np.array([[np.nan, 0], [0, 1]]), metadata=metadata)
        with self.assertRaises(ValueError):
            self.search.load(self.path)

    def test_failed_encoding_keeps_previous_index(self):
        self.search.build(self.path)
        previous = self.path.read_bytes()
        self.search.model.encode.side_effect = RuntimeError("encoding failed")
        with self.assertRaises(RuntimeError):
            self.search.build(self.path)
        self.assertEqual(self.path.read_bytes(), previous)


class DistinctPassageTests(unittest.TestCase):
    def test_keeps_ranked_copy_and_alternate_source(self):
        from derecho.retrieval.hybrid import distinct_passages

        first = {"score": 3, "chunk": {"chunk_id": "a", "text": "Same  passage", "source_id": "first"}}
        repeated = {"score": 2, "chunk": {"chunk_id": "b", "text": "same passage", "source_id": "second"}}
        unique = {"score": 1, "chunk": {"chunk_id": "c", "text": "Different passage", "source_id": "third"}}
        results = distinct_passages([first, repeated, repeated, unique], 2)
        self.assertEqual([item["chunk"]["chunk_id"] for item in results], ["a", "c"])
        self.assertEqual(results[0]["duplicate_chunks"], [repeated["chunk"]])
        self.assertNotIn("duplicate_chunks", first)

    def test_does_not_merge_similar_text_with_different_condition(self):
        from derecho.retrieval.hybrid import distinct_passages

        results = distinct_passages([
            {"score": 2, "chunk": {"chunk_id": "a", "text": "You may enter with permission."}},
            {"score": 1, "chunk": {"chunk_id": "b", "text": "You may not enter without permission."}},
        ])
        self.assertEqual(len(results), 2)


class CorpusAuditTests(unittest.TestCase):
    def test_detects_broken_references_missing_files_and_invalid_pages(self):
        from derecho.retrieval.audit import audit_corpus

        sources = [{"id": "known", "local_file": "missing.pdf", "publication_date": None}]
        chunks = [{"chunk_id": "a", "source_id": "unknown", "page": 0, "text": ""}]
        with tempfile.TemporaryDirectory() as directory:
            report = audit_corpus(sources, chunks, Path(directory))
        self.assertEqual(report["missing_pdf_source_ids"], ["known"])
        self.assertEqual(report["unknown_chunk_source_ids"], ["unknown"])
        self.assertEqual(report["empty_chunk_ids"], ["a"])
        self.assertEqual(report["invalid_page_chunk_ids"], ["a"])

    def test_reports_identical_files_and_text_without_changing_sources(self):
        from derecho.retrieval.audit import audit_corpus

        sources = [{"id": name, "local_file": name + ".pdf", "publication_date": "2025"}
                   for name in ["first", "second"]]
        chunks = [{"chunk_id": name, "source_id": name, "page": 1, "text": "Same passage"}
                  for name in ["first", "second"]]
        with tempfile.TemporaryDirectory() as directory:
            for source in sources:
                (Path(directory) / source["local_file"]).write_bytes(b"identical pdf fixture")
            report = audit_corpus(sources, chunks, Path(directory))
        self.assertEqual(report["identical_pdf_groups"], [["first", "second"]])
        self.assertEqual(report["repeated_text_groups"], [["first", "second"]])


class QueryExpansionTests(unittest.TestCase):
    def test_translation_adds_evidence_without_dropping_original_query(self):
        from unittest.mock import patch
        from derecho.retrieval.hybrid import search_hybrid

        semantic = Mock(spec=["search"])
        semantic.search.side_effect = [[result("spanish")], [result("english")]]
        with patch("derecho.retrieval.bm25.search_bm25",
                   side_effect=[[result("spanish")], [result("english")]]) as lexical:
            found = search_hybrid(None, [], semantic, "¿Una pregunta?", translated_query="A question?")
        self.assertEqual({item["chunk"]["chunk_id"] for item in found}, {"spanish", "english"})
        self.assertEqual([call.args[2] for call in lexical.call_args_list],
                         ["¿Una pregunta?", "A question?"])

    def test_identical_translation_does_not_double_the_vote(self):
        from unittest.mock import patch
        from derecho.retrieval.hybrid import search_hybrid

        semantic = Mock(spec=["search"])
        semantic.search.return_value = [result("a")]
        with patch("derecho.retrieval.bm25.search_bm25", return_value=[result("a")]) as lexical:
            found = search_hybrid(None, [], semantic, "A question?", translated_query=" a QUESTION? ")
        lexical.assert_called_once()
        semantic.search.assert_called_once()
        self.assertAlmostEqual(found[0]["score"], 2 / 61)

    def test_blank_question_does_not_search(self):
        from derecho.retrieval.hybrid import search_hybrid

        semantic = Mock(spec=["search"])
        self.assertEqual(search_hybrid(None, [], semantic, "  "), [])
        semantic.search.assert_not_called()
