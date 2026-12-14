"""Combine keyword and semantic rankings without mixing their score scales."""


def reciprocal_rank_fusion(rankings, top_k=5, rank_constant=60):
    if top_k < 1 or rank_constant < 1:
        raise ValueError("top_k and rank_constant must be positive")
    scores = {}
    chunks = {}
    for results in rankings:
        seen = set()
        for rank, result in enumerate(results, start=1):
            chunk = result["chunk"]
            chunk_id = chunk["chunk_id"]
            if chunk_id in seen:
                continue
            seen.add(chunk_id)
            chunks[chunk_id] = chunk
            scores[chunk_id] = scores.get(chunk_id, 0) + 1 / (rank_constant + rank)
    ordered = sorted(scores, key=lambda chunk_id: (-scores[chunk_id], chunk_id))
    return [{"score": scores[chunk_id], "chunk": chunks[chunk_id]}
            for chunk_id in ordered[:top_k]]


def distinct_passages(results, top_k=5):
    """Keep the first ranked copy of repeated text and retain its other citations."""
    if top_k < 1:
        raise ValueError("top_k must be positive")
    groups = {}
    for result in results:
        chunk = result["chunk"]
        text_key = " ".join(chunk["text"].split()).casefold()
        if text_key not in groups:
            groups[text_key] = {**result, "duplicate_chunks": []}
        elif chunk["chunk_id"] != groups[text_key]["chunk"]["chunk_id"]:
            duplicates = groups[text_key]["duplicate_chunks"]
            if all(item["chunk_id"] != chunk["chunk_id"] for item in duplicates):
                duplicates.append(chunk)
    return list(groups.values())[:top_k]


def search_hybrid(bm25, chunks, semantic, query, top_k=5, translated_query=None):
    """Fuse lexical and semantic results for the question and an optional translation."""
    from derecho.retrieval.bm25 import search_bm25

    if top_k < 1:
        raise ValueError("top_k must be positive")
    if not query.strip():
        return []
    queries = [query]
    if translated_query and translated_query.strip() and translated_query.strip().casefold() != query.strip().casefold():
        queries.append(translated_query)
    rankings = []
    candidate_count = max(20, top_k)
    batch = getattr(semantic, "search_many", None)
    semantic_rankings = (batch(queries, candidate_count) if callable(batch) else
                         [semantic.search(question, candidate_count) for question in queries])
    for question, semantic_results in zip(queries, semantic_rankings):
        rankings.append(search_bm25(bm25, chunks, question, candidate_count))
        rankings.append(semantic_results)
    return reciprocal_rank_fusion(rankings, top_k)
