from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .config import get_settings
from .embeddings import EmbeddingModel, cosine_similarity, create_embedding_model
from .search import Document


class InMemoryVectorIndex:
    def __init__(self, documents: list[Document], embedding: EmbeddingModel) -> None:
        self.documents = documents
        self.embedding = embedding
        self.vectors = [embedding.embed(document.title + " " + document.text) for document in documents]

    def search(self, query: str, top_k: int, product_id: str | None = None) -> list[dict[str, Any]]:
        query_vector = self.embedding.embed(query)
        results: list[dict[str, Any]] = []
        for document, vector in zip(self.documents, self.vectors):
            if product_id and document.product_id != product_id:
                continue
            score = cosine_similarity(query_vector, vector)
            if score <= 0:
                continue
            results.append(document_to_hit(document, score, "memory-vector"))
        results.sort(key=lambda item: item["score"], reverse=True)
        return results[:top_k]

    def rebuild(self, documents: list[Document]) -> dict[str, Any]:
        self.documents = documents
        self.vectors = [self.embedding.embed(document.title + " " + document.text) for document in documents]
        return {"backend": "memory", "document_count": len(documents), "rebuilt": True}


class ChromaVectorIndex:
    def __init__(self, documents: list[Document], embedding: EmbeddingModel, persist_dir: Path) -> None:
        import chromadb  # type: ignore

        self.documents = documents
        self.embedding = embedding
        self.client = chromadb.PersistentClient(path=str(persist_dir))
        self.collection = self.client.get_or_create_collection("retailmind_documents")
        self._ensure_documents()

    def _ensure_documents(self) -> None:
        existing = set(self.collection.get(include=[])["ids"])
        missing = [document for document in self.documents if document.id not in existing]
        if not missing:
            return
        self.collection.add(
            ids=[document.id for document in missing],
            documents=[document.title + "\n" + document.text for document in missing],
            embeddings=[self.embedding.embed(document.title + " " + document.text) for document in missing],
            metadatas=[document_metadata(document) for document in missing],
        )

    def search(self, query: str, top_k: int, product_id: str | None = None) -> list[dict[str, Any]]:
        where = {"product_id": product_id} if product_id else None
        response = self.collection.query(
            query_embeddings=[self.embedding.embed(query)],
            n_results=top_k,
            where=where,
        )
        ids = response.get("ids", [[]])[0]
        distances = response.get("distances", [[]])[0]
        document_map = {document.id: document for document in self.documents}
        results = []
        for document_id, distance in zip(ids, distances):
            document = document_map.get(document_id)
            if not document:
                continue
            score = 1 / (1 + float(distance))
            results.append(document_to_hit(document, score, "chroma"))
        return results

    def rebuild(self, documents: list[Document]) -> dict[str, Any]:
        self.documents = documents
        existing = self.collection.get(include=[])["ids"]
        if existing:
            self.collection.delete(ids=existing)
        self._ensure_documents()
        return {"backend": "chroma", "document_count": len(documents), "rebuilt": True}


class QdrantVectorIndex:
    def __init__(self, documents: list[Document], embedding: EmbeddingModel) -> None:
        from qdrant_client import QdrantClient  # type: ignore
        from qdrant_client.models import Distance, VectorParams  # type: ignore

        settings = get_settings()
        self.documents = documents
        self.embedding = embedding
        self.collection_name = os.environ.get("RETAILMIND_QDRANT_COLLECTION", "retailmind_documents")
        qdrant_url = os.environ.get("RETAILMIND_QDRANT_URL", "")
        qdrant_api_key = os.environ.get("RETAILMIND_QDRANT_API_KEY", "")
        if qdrant_url:
            self.client = QdrantClient(url=qdrant_url, api_key=qdrant_api_key or None)
            self.mode = "qdrant-server"
        else:
            local_path = os.environ.get("RETAILMIND_QDRANT_PATH", str(settings.root_dir / ".retailmind" / "qdrant"))
            self.client = QdrantClient(path=local_path)
            self.mode = "qdrant-local"
        if not self.client.collection_exists(self.collection_name):
            self.client.create_collection(
                collection_name=self.collection_name,
                vectors_config=VectorParams(size=embedding.dimension, distance=Distance.COSINE),
            )
        self._ensure_documents()

    def _ensure_documents(self) -> None:
        from qdrant_client.models import PointStruct  # type: ignore

        existing, _ = self.client.scroll(
            collection_name=self.collection_name,
            limit=1,
            with_payload=False,
            with_vectors=False,
        )
        if existing:
            return
        points = [
            PointStruct(
                id=stable_point_id(document.id),
                vector=self.embedding.embed(document.title + " " + document.text),
                payload={
                    **document_metadata(document),
                    "id": document.id,
                    "text": document.text,
                },
            )
            for document in self.documents
        ]
        if points:
            self.client.upsert(collection_name=self.collection_name, points=points)

    def search(self, query: str, top_k: int, product_id: str | None = None) -> list[dict[str, Any]]:
        from qdrant_client.models import FieldCondition, Filter, MatchValue  # type: ignore

        query_filter = None
        if product_id:
            query_filter = Filter(
                must=[FieldCondition(key="product_id", match=MatchValue(value=product_id))]
            )
        results = self.client.query_points(
            collection_name=self.collection_name,
            query=self.embedding.embed(query),
            query_filter=query_filter,
            limit=top_k,
            with_payload=True,
        ).points
        document_map = {document.id: document for document in self.documents}
        hits = []
        for item in results:
            payload = item.payload or {}
            document = document_map.get(str(payload.get("id", "")))
            if not document:
                continue
            hits.append(document_to_hit(document, float(item.score), self.mode))
        return hits

    def rebuild(self, documents: list[Document]) -> dict[str, Any]:
        self.documents = documents
        if self.client.collection_exists(self.collection_name):
            self.client.delete_collection(self.collection_name)
        from qdrant_client.models import Distance, VectorParams  # type: ignore

        self.client.create_collection(
            collection_name=self.collection_name,
            vectors_config=VectorParams(size=self.embedding.dimension, distance=Distance.COSINE),
        )
        self._ensure_documents()
        return {"backend": self.mode, "document_count": len(documents), "rebuilt": True}


class VectorSearchEngine:
    def __init__(self, documents: list[Document]) -> None:
        settings = get_settings()
        self.documents = documents
        self.embedding, self.embedding_error = create_embedding_model()
        self.requested_backend = os.environ.get("RETAILMIND_VECTOR_BACKEND", settings.vector_backend).lower()
        self.backend_name = self.requested_backend
        self.last_error: str | None = self.embedding_error
        self.index = self._build_index(documents)

    def _build_index(self, documents: list[Document]) -> Any:
        settings = get_settings()
        try:
            if self.requested_backend == "qdrant":
                return QdrantVectorIndex(documents, self.embedding)
            if self.requested_backend == "chroma":
                persist_dir = Path(os.environ.get("RETAILMIND_CHROMA_DIR", str(settings.chroma_dir)))
                return ChromaVectorIndex(documents, self.embedding, persist_dir)
        except Exception as exc:  # noqa: BLE001
            self.backend_name = f"memory-fallback ({exc.__class__.__name__})"
            self.last_error = f"{exc.__class__.__name__}: {exc}"
            return InMemoryVectorIndex(documents, self.embedding)
        self.backend_name = "memory"
        return InMemoryVectorIndex(documents, self.embedding)

    def search(self, query: str, top_k: int = 5, product_id: str | None = None) -> list[dict[str, Any]]:
        return self.index.search(query, top_k=top_k, product_id=product_id)

    def rebuild(self, documents: list[Document]) -> dict[str, Any]:
        self.documents = documents
        self.index = self._build_index(documents)
        result = self.index.rebuild(documents)
        result["requested_backend"] = self.requested_backend
        result["active_backend"] = self.backend_name
        result["embedding"] = self.embedding.name
        return result

    def status(self) -> dict[str, Any]:
        return {
            "requested_backend": self.requested_backend,
            "active_backend": self.backend_name,
            "document_count": len(self.documents),
            "embedding": self.embedding.name,
            "embedding_dimension": self.embedding.dimension,
            "last_error": self.last_error,
        }


def document_metadata(document: Document) -> dict[str, Any]:
    return {
        "title": document.title,
        "source": document.source,
        "product_id": document.product_id,
        **document.metadata,
    }


def document_to_hit(document: Document, score: float, retriever: str) -> dict[str, Any]:
    return {
        "id": document.id,
        "title": document.title,
        "text": document.text,
        "source": document.source,
        "product_id": document.product_id,
        "metadata": document.metadata,
        "score": round(float(score), 4),
        "retriever": retriever,
    }


def stable_point_id(value: str) -> int:
    import hashlib

    digest = hashlib.blake2b(value.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big", signed=False)
