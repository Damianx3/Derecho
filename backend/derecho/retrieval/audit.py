"""Inspect corpus integrity without modifying PDFs or extracted text."""

from collections import Counter, defaultdict
import hashlib
import json

from derecho.retrieval.bm25 import CHUNKS_PATH, load_chunks


def audit_corpus(sources, chunks, source_dir):
    source_ids = [source["id"] for source in sources]
    chunk_ids = [chunk["chunk_id"] for chunk in chunks]
    known_sources = set(source_ids)
    by_text = defaultdict(list)
    for chunk in chunks:
        by_text[" ".join(chunk["text"].split()).casefold()].append(chunk["chunk_id"])
    by_file_hash = defaultdict(list)
    missing_files = []
    for source in sources:
        path = source_dir / source["local_file"]
        if not path.is_file():
            missing_files.append(source["id"])
            continue
        by_file_hash[hashlib.sha256(path.read_bytes()).hexdigest()].append(source["id"])
    return {
        "source_count": len(sources),
        "chunk_count": len(chunks),
        "duplicate_source_ids": [key for key, count in Counter(source_ids).items() if count > 1],
        "duplicate_chunk_ids": [key for key, count in Counter(chunk_ids).items() if count > 1],
        "missing_pdf_source_ids": missing_files,
        "unknown_chunk_source_ids": sorted({chunk["source_id"] for chunk in chunks} - known_sources),
        "sources_without_chunks": sorted(known_sources - {chunk["source_id"] for chunk in chunks}),
        "sources_without_publication_date": [source["id"] for source in sources if not source.get("publication_date")],
        "empty_chunk_ids": [chunk["chunk_id"] for chunk in chunks if not chunk["text"].strip()],
        "invalid_page_chunk_ids": [chunk["chunk_id"] for chunk in chunks
                                   if type(chunk["page"]) is not int or chunk["page"] < 1],
        "repeated_text_groups": [ids for ids in by_text.values() if len(ids) > 1],
        "identical_pdf_groups": [ids for ids in by_file_hash.values() if len(ids) > 1],
    }


def main():
    directory = CHUNKS_PATH.parent
    sources = json.loads((directory / "sources.json").read_text(encoding="utf-8"))
    report = audit_corpus(sources, load_chunks(CHUNKS_PATH), directory)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    errors = ["duplicate_source_ids", "duplicate_chunk_ids", "missing_pdf_source_ids",
              "unknown_chunk_source_ids", "empty_chunk_ids", "invalid_page_chunk_ids"]
    if any(report[key] for key in errors):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
