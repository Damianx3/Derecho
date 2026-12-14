"""Measure passage retrieval against a small, explicitly labeled development set."""

import argparse
from collections import Counter
import json
import time
from pathlib import Path

from derecho.retrieval.bm25 import CHUNKS_PATH, build_bm25, load_chunks, search_bm25
from derecho.retrieval.hybrid import distinct_passages, search_hybrid

DEFAULT_CASES = CHUNKS_PATH.parents[2] / "backend/evaluation/legal_questions.json"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--method", choices=["bm25", "semantic", "hybrid"], default="bm25")
    parser.add_argument("--model", type=Path)
    parser.add_argument("--index", type=Path)
    parser.add_argument("--deduplicate", action="store_true",
                        help="Collapse repeated candidate text while retaining alternate citations")
    parser.add_argument("--show-text", action="store_true",
                        help="Print retrieved passage text for evidence review")
    parser.add_argument("--english-query-experiment", action="store_true",
                        help="Also search the prewritten English question for Spanish cases")
    args = parser.parse_args()
    if args.english_query_experiment and args.method != "hybrid":
        parser.error("--english-query-experiment requires --method hybrid")
    if args.method != "bm25" and (args.model is None or args.index is None):
        parser.error("--model and --index are required for semantic or hybrid search")
    if args.top_k < 1:
        parser.error("--top-k must be positive")

    chunks = load_chunks(CHUNKS_PATH)
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    if args.english_query_experiment:
        for case in cases:
            if case["language"] == "es" and not case.get("english_query", "").strip():
                parser.error(f"Missing prewritten English query for {case['id']}")
        print("EXPERIMENT: supplied English queries; automatic translation is not being tested.")
    chunk_ids = {chunk["chunk_id"] for chunk in chunks}
    expected_ids = {item for case in cases for item in case["relevant_chunk_ids"]}
    missing = expected_ids - chunk_ids
    if missing:
        parser.error(f"Evidence IDs missing from corpus: {sorted(missing)}")
    text_counts = Counter(" ".join(chunk["text"].split()).casefold() for chunk in chunks)
    repeats = sum(count - 1 for count in text_counts.values())
    print(f"Corpus: {len(chunks)} passages; {repeats} repeated normalized texts")
    sources = json.loads((CHUNKS_PATH.parent / "sources.json").read_text(encoding="utf-8"))
    source_by_id = {source["id"]: source for source in sources}
    index = build_bm25(chunks)
    semantic = None
    if args.method != "bm25":
        from derecho.retrieval.semantic import SemanticSearch
        semantic = SemanticSearch(chunks, args.model)
        semantic.load(args.index)
    metrics = {"en": [], "es": []}
    for case in cases:
        started = time.monotonic()
        result_limit = max(20, args.top_k) if args.deduplicate else args.top_k
        if args.method == "bm25":
            results = search_bm25(index, chunks, case["question"], result_limit)
        elif args.method == "semantic":
            results = semantic.search(case["question"], result_limit)
        else:
            translated_query = None
            if args.english_query_experiment and case["language"] == "es":
                translated_query = case["english_query"]
            results = search_hybrid(
                index, chunks, semantic, case["question"], result_limit, translated_query,
            )
        if args.deduplicate:
            results = distinct_passages(results, args.top_k)
        elapsed_ms = (time.monotonic() - started) * 1000
        print(f"Method={args.method} retrieval_ms={elapsed_ms:.0f}")
        expected = set(case["relevant_chunk_ids"])
        print(f"\n{case['id']} ({case['language']}): {case['question']}")
        if expected:
            ranks = [
                rank for rank, result in enumerate(results, 1)
                if expected.intersection(
                    chunk["chunk_id"] for chunk in
                    [result["chunk"], *result.get("duplicate_chunks", [])]
                )
            ]
            reciprocal_rank = 1 / min(ranks) if ranks else 0
            metrics[case["language"]].append((bool(ranks), reciprocal_rank))
            print(f"Labeled evidence found: {bool(ranks)}")
        else:
            print("Unsupported control: inspect results; BM25 scores do not establish answerability.")
        for result in results:
            chunk = result["chunk"]
            source = source_by_id[chunk["source_id"]]
            print(f"  {result['score']:.4f}  {chunk['chunk_id']}")
            if args.show_text:
                print(f"  {source['title']} | page {chunk['page']} | "
                      f"published {source.get('publication_date') or 'unknown'}")
                print(f"  {source['source_url']}")
                print(f"  {chunk['text']}")
                for duplicate in result.get("duplicate_chunks", []):
                    print(f"  Alternate citation: {duplicate['chunk_id']}")
    for language, values in metrics.items():
        if values:
            hit_rate = sum(hit for hit, _ in values) / len(values)
            mrr = sum(rank for _, rank in values) / len(values)
            print(f"\n{language}: {len(values)} labeled questions, hit@{args.top_k}={hit_rate:.2f}, MRR@{args.top_k}={mrr:.2f}")
    print("\nDevelopment labels are incomplete. These scores measure labeled passage retrieval, not legal accuracy.")


if __name__ == "__main__":
    main()
