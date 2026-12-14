"""Retrieve cited passages for English and Spanish legal questions."""

import argparse
import json
import logging
from pathlib import Path
import time

from derecho.retrieval.bm25 import CHUNKS_PATH, build_bm25, load_chunks
from derecho.retrieval.hybrid import distinct_passages, search_hybrid
from derecho.retrieval.semantic import SemanticSearch
from derecho.translation.gemma_client import translate_text

logger = logging.getLogger("uvicorn.error")


class LegalSearch:
    def __init__(self, model_path, index_path):
        self.chunks = load_chunks(CHUNKS_PATH)
        sources = json.loads((CHUNKS_PATH.parent / "sources.json").read_text(encoding="utf-8"))
        self.sources = {source["id"]: source for source in sources}
        if any(chunk["source_id"] not in self.sources for chunk in self.chunks):
            raise ValueError("Legal corpus has an unknown source reference")
        self.bm25 = build_bm25(self.chunks)
        self.semantic = SemanticSearch(self.chunks, model_path)
        self.semantic.load(index_path)

    def citation(self, chunk):
        source = self.sources[chunk["source_id"]]
        return {
            "chunk_id": chunk["chunk_id"],
            "source_id": chunk["source_id"],
            "title": source["title"],
            "source_language": source.get("language"),
            "page": chunk["page"],
            "source_url": source["source_url"],
            "publication_date": source.get("publication_date"),
        }

    def search(self, question, language_code, top_k=5):
        if language_code not in {"en", "es"}:
            raise ValueError("Legal Rights supports English and Spanish")
        if not question.strip():
            raise ValueError("Enter a question")
        if not 1 <= top_k <= 10:
            raise ValueError("Choose between 1 and 10 passages")
        translated_query = None
        warning = None
        started = time.monotonic()
        if language_code == "es":
            try:
                translated_query = translate_text(question, "Spanish", "English")
                if not isinstance(translated_query, str) or not translated_query.strip():
                    raise ValueError("Empty query translation")
            except (RuntimeError, OSError, ValueError) as error:
                logger.warning("legal_search_warning stage=query_translation error_type=%s code=%s",
                               type(error).__name__, getattr(error, "code", "unknown"))
                translated_query = None
                warning = "query_translation_failed"
        translation_ms = (time.monotonic() - started) * 1000
        started = time.monotonic()
        results = search_hybrid(
            self.bm25, self.chunks, self.semantic, question,
            top_k=max(20, top_k), translated_query=translated_query,
        )
        results = distinct_passages(results, top_k)
        passages = []
        for result in results:
            passages.append({
                **self.citation(result["chunk"]),
                "text": result["chunk"]["text"],
                "score": result["score"],
                "alternate_citations": [self.citation(chunk) for chunk in result["duplicate_chunks"]],
            })
        return {
            "status": "evidence_only",
            "question": question,
            "language_code": language_code,
            "english_query": translated_query,
            "warning": warning,
            "passages": passages,
            "timings": {
                "query_translation_ms": translation_ms,
                "retrieval_ms": (time.monotonic() - started) * 1000,
            },
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--question", required=True)
    parser.add_argument("--language", choices=["en", "es"], required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--index", type=Path, required=True)
    args = parser.parse_args()
    search = LegalSearch(args.model, args.index)
    print(json.dumps(search.search(args.question, args.language), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
