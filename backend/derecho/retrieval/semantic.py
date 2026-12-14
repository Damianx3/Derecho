"""Local E5 passage embeddings for retrieval experiments."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

import numpy as np

from derecho.retrieval.bm25 import CHUNKS_PATH, load_chunks


def corpus_digest(chunks):
    serialized = json.dumps(chunks, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(serialized).hexdigest()


def model_digest(model_path):
    files = sorted(path for path in model_path.rglob("*")
                   if path.is_file() and ".cache" not in path.parts)
    if not files:
        raise ValueError("The local embedding model folder is empty")
    digest = hashlib.sha256()
    for path in files:
        digest.update(str(path.relative_to(model_path)).encode("utf-8"))
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
    return digest.hexdigest()


class SemanticSearch:
    def __init__(self, chunks, model_path):
        # Import only when this optional experiment is used.
        from sentence_transformers import SentenceTransformer

        self.chunks = chunks
        model_path = Path(model_path).resolve()
        if not model_path.is_dir():
            raise ValueError("Download multilingual-e5-small to a local folder first")
        self.model_hash = model_digest(model_path)
        self.model = SentenceTransformer(str(model_path), device="cpu", local_files_only=True)
        self.vectors = None

    def build(self, index_path):
        if not self.chunks:
            raise ValueError("Cannot index an empty corpus")
        vectors = self.model.encode(
            ["passage: " + chunk["text"] for chunk in self.chunks],
            batch_size=16, normalize_embeddings=True, show_progress_bar=True,
        )
        metadata = json.dumps({
            "corpus_sha256": corpus_digest(self.chunks),
            "model_sha256": self.model_hash,
            "format": "e5-normalized-v1",
        })
        index_path = Path(index_path)
        index_path.parent.mkdir(parents=True, exist_ok=True)
        # Publish the vectors and metadata together so interrupted builds leave
        # the previous index usable.
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=index_path.parent, suffix=".npz", delete=False) as stream:
                temporary = Path(stream.name)
                np.savez_compressed(stream, vectors=vectors, metadata=metadata)
            os.replace(temporary, index_path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def load(self, index_path):
        with np.load(index_path, allow_pickle=False) as archive:
            metadata = json.loads(str(archive["metadata"]))
            vectors = archive["vectors"]
        expected = {
            "corpus_sha256": corpus_digest(self.chunks),
            "model_sha256": self.model_hash,
            "format": "e5-normalized-v1",
        }
        if metadata != expected:
            raise ValueError("Corpus or embedding model changed; rebuild the semantic index")
        dimension = self.model.get_sentence_embedding_dimension()
        if vectors.shape != (len(self.chunks), dimension) or not np.isfinite(vectors).all():
            raise ValueError("Invalid semantic index dimensions or values")
        norms = np.linalg.norm(vectors, axis=1)
        if not np.allclose(norms, 1, atol=1e-4):
            raise ValueError("Semantic index vectors must have unit length")
        self.vectors = vectors

    def search(self, query, top_k=5):
        return self.search_many([query], top_k)[0]

    def search_many(self, queries, top_k=5):
        """Encode related search queries together, retaining separate rankings."""
        if top_k < 1:
            raise ValueError("top_k must be positive")
        results = [[] for _ in queries]
        positions = [index for index, query in enumerate(queries) if query.strip()]
        if not positions:
            return results
        if self.vectors is None:
            raise RuntimeError("Load a semantic index before searching")
        vectors = self.model.encode(["query: " + queries[index] for index in positions],
                                    normalize_embeddings=True)
        if vectors.shape != (len(positions), self.vectors.shape[1]) or not np.isfinite(vectors).all():
            raise ValueError("Invalid question embedding")
        for position, vector in zip(positions, vectors):
            scores = np.einsum("ij,j->i", self.vectors, vector)
            order = np.argsort(-scores, kind="stable")[:top_k]
            results[position] = [{"score": float(scores[index]), "chunk": self.chunks[index]}
                                 for index in order]
        return results


def main():
    parser = argparse.ArgumentParser(description="Build a local E5 passage index")
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--index", type=Path, required=True)
    args = parser.parse_args()
    search = SemanticSearch(load_chunks(CHUNKS_PATH), args.model)
    search.build(args.index)
    print(f"Saved semantic index to {args.index}")


if __name__ == "__main__":
    main()
