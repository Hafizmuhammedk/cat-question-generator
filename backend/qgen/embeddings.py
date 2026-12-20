"""Local sentence embeddings (bge-small-en-v1.5 through fastembed/ONNX).

Free, offline after the first 67 MB model download, and it doesn't touch the
LLM's rate limit. Exposed through LangChain's Embeddings interface so Chroma can
use it directly.
"""

from collections.abc import Sequence
from pathlib import Path

from langchain_core.embeddings import Embeddings

DEFAULT_EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"


class LocalEmbeddings(Embeddings):
    def __init__(self, model_name: str = DEFAULT_EMBEDDING_MODEL, cache_dir: Path | None = None):
        from fastembed import TextEmbedding

        self._model = TextEmbedding(
            model_name=model_name, cache_dir=str(cache_dir) if cache_dir else None
        )

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [vector.tolist() for vector in self._model.embed(list(texts))]

    def embed_query(self, text: str) -> list[float]:
        # bge adds a "search for passages" instruction to queries; use this for
        # topic lookups, and embed_documents for text-to-text similarity.
        return next(iter(self._model.query_embed(text))).tolist()
