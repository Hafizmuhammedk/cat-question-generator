"""Read side of the vector store: exemplars, concept notes and nearest neighbours.

Two Chroma collections, both with cosine distance:
  reference  AQuA-RAT questions + concept notes (rebuilt by `qgen ingest`)
  bank       questions this system has generated (grows as it runs)

Duplicate checks compare against both, so a question is flagged whether it
copies a public problem or repeats one we generated earlier.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from langchain_core.embeddings import Embeddings

from qgen.corpus.ingest import BANK_COLLECTION, COSINE, REFERENCE_COLLECTION, ReferenceItem
from qgen.schemas import QuestionSpec


class EmptyIndexError(RuntimeError):
    pass


@dataclass(frozen=True)
class Match:
    id: str
    source: str  # "aqua_rat" or "bank"
    text: str
    similarity: float  # cosine similarity, 1.0 = identical direction


class ReferenceIndex:
    def __init__(self, reference, bank, embeddings: Embeddings):
        self._reference = reference
        self._bank = bank
        self._embeddings = embeddings

    @classmethod
    def open(cls, chroma_dir: Path, embeddings: Embeddings) -> "ReferenceIndex":
        from langchain_chroma import Chroma

        def collection(name: str):
            return Chroma(
                collection_name=name,
                embedding_function=embeddings,
                persist_directory=str(chroma_dir),
                collection_metadata=COSINE,
            )

        reference = collection(REFERENCE_COLLECTION)
        # An empty reference would make every duplicate lookup come back clean,
        # so refuse to run on it (e.g. after an interrupted ingest).
        if not reference.get(limit=1)["ids"]:
            raise EmptyIndexError(
                f"The reference index in {chroma_dir} is empty. Run `qgen ingest`."
            )
        return cls(reference, collection(BANK_COLLECTION), embeddings)

    def exemplars(self, spec: QuestionSpec, k: int = 3) -> list[ReferenceItem]:
        documents = self._reference.similarity_search(
            _topic_query(spec), k=k, filter={"source": "aqua_rat"}
        )
        return [
            ReferenceItem(
                id=doc.metadata["item_id"],
                question=doc.page_content,
                options=tuple(json.loads(doc.metadata["options_json"])),
                correct=doc.metadata["correct"],
                rationale=doc.metadata["rationale"],
            )
            for doc in documents
        ]

    def concept_notes(self, spec: QuestionSpec, k: int = 2) -> list[str]:
        documents = self._reference.similarity_search(
            _topic_query(spec), k=k, filter={"source": "concept_note"}
        )
        return [doc.page_content for doc in documents]

    def nearest(self, text: str, k: int = 3) -> list[Match]:
        # Text-to-text similarity, so embed it as a document, not a search query.
        vector = self._embeddings.embed_documents([text])[0]
        hits = [
            *self._search(self._reference, vector, k, {"source": "aqua_rat"}),
            *self._search(self._bank, vector, k, None),
        ]
        return sorted(hits, key=lambda match: match.similarity, reverse=True)[:k]

    def reference_problems(self) -> list[tuple[str, str]]:
        """Every AQuA problem in the index as (id, text), for building duplicate probes."""
        found = self._reference.get(where={"source": "aqua_rat"}, include=["documents"])
        return list(zip(found["ids"], found["documents"], strict=True))

    def add_to_bank(self, question_id: str, stem: str) -> None:
        self._bank.add_texts(texts=[stem], metadatas=[{"source": "bank"}], ids=[question_id])

    @staticmethod
    def _search(store, vector: list[float], k: int, where: dict | None) -> list[Match]:
        # Despite its name, this returns Chroma's raw cosine *distance* (lower =
        # closer), so convert it. Treating it as a similarity ranked a seating
        # question above its own paraphrase.
        results = store.similarity_search_by_vector_with_relevance_scores(vector, k=k, filter=where)
        return [
            Match(
                id=doc.id or doc.metadata.get("item_id", ""),
                source=doc.metadata.get("source", "unknown"),
                text=doc.page_content,
                similarity=1.0 - distance,
            )
            for doc, distance in results
        ]


def _topic_query(spec: QuestionSpec) -> str:
    return f"{spec.subtopic} problem ({spec.topic})"
