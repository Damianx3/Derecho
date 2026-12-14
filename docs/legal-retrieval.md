# Know Your Rights retrieval

The default Pi workflow accepts English or Spanish questions and returns a
focused excerpt from locally stored documents, with its title and page number.
Gemma helps classify the topic when the question does not match the familiar
encounter rules. It does not write the default displayed excerpt.

## Default workflow

1. Whisper transcribes spoken questions for review.
2. The backend checks whether the question belongs to the supported domain.
3. BM25 ranks passages in the question's language using word matches, word
   frequency, and word rarity.
4. Evidence selection chooses a focused excerpt from the candidate passages.
5. React displays the excerpt and citation. Piper provides optional read-aloud.

Insufficient evidence and requests needing clarification receive the corresponding
status rather than an unrelated excerpt. `fast_answer.py` implements this path;
`DERECHO_LEGAL_EXTRACTIVE=1` selects it in the launcher.

The current repository contains 130 source records and 5,615 chunks. The earlier
Pi presentation snapshot contained 115 source records and 5,160 chunks. Both
`sources.json` and `chunks.json` are local JSON files, not a SQL database.
Ingestion normally creates chunks of up to 150 words with a 30-word overlap,
within individual PDF pages. Each passage retains its source ID and page.

## Audit and evaluation

```sh
PYTHONPATH=backend python -m derecho.retrieval.audit
PYTHONPATH=backend python -m derecho.retrieval.evaluate --method bm25 --deduplicate
```

The audit checks corpus structure and source references. The development set in
`backend/evaluation/legal_questions.json` includes 34 English/Spanish questions,
including out-of-scope controls. Hit@5 counts questions with labeled evidence in
the first five results. MRR@5 also accounts for the rank of the first match.
These measures evaluate retrieval against those labels; excerpt suitability and
citation accuracy also require inspecting the results.

## Optional semantic and generated-answer paths

The repository also contains semantic search, hybrid rank fusion, and a
structured generated-answer workflow for experiments. They are separate from
the default extractive Pi workflow. Semantic search uses local multilingual E5
embeddings; hybrid search combines keyword and vector rankings. These paths
require the optional dependencies, downloaded model files, and a built index.

```sh
python -m pip install -r backend/requirements-retrieval.txt
PYTHONPATH=backend python -m derecho.retrieval.semantic \
  --model models/multilingual-e5-small --index models/legal-e5.npz
PYTHONPATH=backend python -m derecho.retrieval.evaluate --method hybrid \
  --model models/multilingual-e5-small --index models/legal-e5.npz --deduplicate
```

Download the embedding model into the specified directory before building the
index. Rebuild it when its corpus or model changes. Model files and generated
indexes are excluded from Git. `/api/legal/search` exposes the experimental
search results; the normal interface uses `/api/legal/answer`.
