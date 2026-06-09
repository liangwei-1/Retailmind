from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from typing import Protocol

from .config import get_settings
from .nlp import tokenize


class EmbeddingModel(Protocol):
    name: str
    dimension: int

    def embed(self, text: str) -> list[float]:
        ...


@dataclass
class HashEmbedding:
    dimension: int = 256
    name: str = "hash-embedding-256"

    def embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dimension
        for token in tokenize(text):
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            bucket = int.from_bytes(digest[:4], "big") % self.dimension
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vector[bucket] += sign
        return normalize(vector)


class BGEEmbedding:
    def __init__(self, model_name: str) -> None:
        from FlagEmbedding import BGEM3FlagModel  # type: ignore

        self.name = model_name
        self.model = BGEM3FlagModel(model_name, use_fp16=False)
        probe = self.embed("retailmind")
        self.dimension = len(probe)

    def embed(self, text: str) -> list[float]:
        result = self.model.encode([text], return_dense=True, return_sparse=False, return_colbert_vecs=False)
        vector = result["dense_vecs"][0]
        return normalize([float(value) for value in vector])


def create_embedding_model() -> tuple[EmbeddingModel, str | None]:
    settings = get_settings()
    backend = settings.embedding_backend.lower()
    if backend in {"bge", "bge-m3"}:
        try:
            return BGEEmbedding(settings.embedding_model), None
        except Exception as exc:  # noqa: BLE001
            return HashEmbedding(), f"{exc.__class__.__name__}: {exc}"
    return HashEmbedding(), None


def normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


def cosine_similarity(left: list[float], right: list[float]) -> float:
    return sum(left[index] * right[index] for index in range(min(len(left), len(right))))
