"""Evaluate the live local legal-answer pipeline with development questions."""

import argparse
from collections import Counter
import json
from pathlib import Path
import time
import urllib.error
import urllib.request

from derecho.retrieval.bm25 import CHUNKS_PATH, load_chunks
from derecho.retrieval.semantic import corpus_digest
from derecho.translation.gemma_client import GEMMA_URL, MODEL_NAME

ROOT = CHUNKS_PATH.parents[2]
DEFAULT_CASES = ROOT / "backend/evaluation/legal_questions.json"


def citation_references_valid(result, chunks):
    if result.get("status") not in {"answered", "insufficient_evidence", "unverified_answer", "out_of_scope", "scope_unverified"}:
        return False
    if result["status"] != "answered":
        return not result["claims"] and not result["citations"]
    if not result["claims"] or not result["citations"]:
        return False
    by_id = {chunk["chunk_id"]: chunk for chunk in chunks}
    numbers = {citation["id"] for citation in result["citations"]}
    if len(numbers) != len(result["citations"]):
        return False
    for citation in result["citations"]:
        chunk = by_id.get(citation["chunk_id"])
        quote = " ".join(citation["quote"].split())
        if (chunk is None or not quote or quote not in " ".join(chunk["text"].split())
                or citation["page"] != chunk["page"] or citation["source_id"] != chunk["source_id"]):
            return False
    return all(claim["citation_ids"] and set(claim["citation_ids"]) <= numbers
               for claim in result["claims"])


def run_evaluation(cases, chunks, answer):
    results = []
    for case in cases:
        started = time.monotonic()
        try:
            result = answer(case["question"], case["language"])
        except (RuntimeError, OSError, ValueError) as error:
            results.append({
                "id": case["id"], "status": "service_error",
                "error_type": type(error).__name__, "error_code": getattr(error, "code", "unknown"),
                "elapsed_ms": (time.monotonic() - started) * 1000,
            })
            break
        cited_ids = {citation["chunk_id"] for citation in result["citations"]}
        expected = set(case["relevant_chunk_ids"])
        results.append({
            "id": case["id"],
            "question": case["question"],
            "language": case["language"],
            **result,
            "elapsed_ms": (time.monotonic() - started) * 1000,
            "citation_references_valid": citation_references_valid(result, chunks),
            "labeled_evidence_cited": bool(expected & cited_ids) if expected else None,
            "unsupported_control_answered": not expected and result["status"] == "answered",
            "in_scope_question_rejected": case.get("expected_scope") == "in_scope" and result["status"] == "out_of_scope",
        })
    statuses = Counter(item["status"] for item in results)
    invalid_references = sum(not item.get("citation_references_valid", True) for item in results)
    unsupported_answered = sum(item.get("unsupported_control_answered", False) for item in results)
    scope_false_positives = sum(item.get("in_scope_question_rejected", False) for item in results)
    complete = len(results) == len(cases) and not statuses["service_error"]
    return {
        "requested_model": MODEL_NAME,
        "corpus_sha256": corpus_digest(chunks),
        "complete": complete,
        "functional_checks_passed": bool(complete and not invalid_references and not unsupported_answered
                                         and not statuses["unverified_answer"] and not statuses["scope_unverified"]
                                         and not scope_false_positives),
        "summary": {
            "requested_cases": len(cases),
            "completed_cases": len(results) - statuses["service_error"],
            "statuses": dict(statuses),
            "invalid_citation_references": invalid_references,
            "unsupported_controls_answered": unsupported_answered,
            "in_scope_questions_rejected": scope_false_positives,
        },
        "human_review_required": [
            "Whether the claims follow from the quoted evidence",
            "Legal correctness, scope, and source currency",
            "English/Spanish meaning and query translation",
            "Relevant evidence missing from the development labels",
        ],
        "cases": results,
    }



def request_answer(api_url, question, language):
    request = urllib.request.Request(
        api_url.rstrip("/") + "/legal/answer",
        data=json.dumps({"question": question, "language_code": language, "history": []}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=300) as response:
        result = json.loads(response.read())
    if (not isinstance(result, dict) or not isinstance(result.get("answer"), str)
            or not isinstance(result.get("claims"), list)
            or not isinstance(result.get("citations"), list)
            or result.get("status") not in {"answered", "insufficient_evidence", "unverified_answer", "out_of_scope", "scope_unverified"}):
        raise ValueError("Invalid answer API response")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default="http://127.0.0.1:8000/api")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--limit", type=int, help="Run the first N cases for a smoke test")
    parser.add_argument("--output", type=Path, help="Save the report for bilingual review")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    if args.limit is not None:
        cases = cases[:args.limit]
    if not cases:
        parser.error("The evaluation set is empty")
    services = {
        "Gemma": GEMMA_URL.rsplit("/chat/completions", 1)[0] + "/models",
        "Derecho API": args.api_url.rstrip("/") + "/health",
    }
    for name, url in services.items():
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                json.loads(response.read())
        except (OSError, ValueError) as error:
            parser.exit(2, f"{name} is unavailable ({type(error).__name__}). Start the local services before running live evaluation.\n")

    report = run_evaluation(
        cases, load_chunks(CHUNKS_PATH),
        lambda question, language: request_answer(args.api_url, question, language),
    )
    serialized = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized + "\n", encoding="utf-8")
    print(serialized)
    if not report["functional_checks_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
