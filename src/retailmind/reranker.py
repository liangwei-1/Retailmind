from __future__ import annotations

from typing import Any

from .config import get_settings
from .nlp import tokenize


class Reranker:
    def __init__(self) -> None:
        settings = get_settings()
        self.requested_backend = settings.reranker_backend.lower()
        self.model_name = settings.reranker_model
        self.active_backend = "lexical-reranker"
        self.last_error: str | None = None
        self.model: Any | None = None
        if self.requested_backend in {"bge", "bge-reranker"}:
            try:
                from FlagEmbedding import FlagReranker  # type: ignore

                self.model = FlagReranker(self.model_name, use_fp16=False)
                self.active_backend = "bge-reranker"
            except Exception as exc:  # noqa: BLE001
                self.last_error = f"{exc.__class__.__name__}: {exc}"

    def rerank(self, query: str, hits: list[dict[str, Any]], top_k: int) -> list[dict[str, Any]]:
        if not hits:
            return []
        if self.model is not None:
            try:
                pairs = [[query, hit["text"]] for hit in hits]
                scores = self.model.compute_score(pairs, normalize=True)
                if not isinstance(scores, list):
                    scores = [float(scores)]
                for hit, score in zip(hits, scores):
                    hit["rerank_score"] = round(float(score), 4)
                    hit["score"] = round((float(hit["score"]) * 0.35) + (float(score) * 0.65), 4)
                    hit["reranker"] = self.active_backend
                hits.sort(key=lambda item: item["score"], reverse=True)
                return hits[:top_k]
            except Exception as exc:  # noqa: BLE001
                self.last_error = f"{exc.__class__.__name__}: {exc}"
                self.active_backend = "lexical-reranker"
                self.model = None
        self._lexical_rerank(query, hits)
        hits.sort(key=lambda item: item["score"], reverse=True)
        return hits[:top_k]

    def _lexical_rerank(self, query: str, hits: list[dict[str, Any]]) -> None:
        query_tokens = set(tokenize(query))
        for hit in hits:
            doc_tokens = set(tokenize(hit["title"] + " " + hit["text"]))
            lexical_score = len(query_tokens & doc_tokens) / max(len(query_tokens), 1)
            hit["rerank_score"] = round(lexical_score, 4)
            hit["score"] = round((float(hit["score"]) * 0.7) + (lexical_score * 0.3), 4)
            hit["reranker"] = self.active_backend

    def status(self) -> dict[str, Any]:
        return {
            "requested_backend": self.requested_backend,
            "active_backend": self.active_backend,
            "model": self.model_name if self.active_backend == "bge-reranker" else "lexical-overlap",
            "last_error": self.last_error,
        }
