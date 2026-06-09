from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1)
    session_id: str | None = None
    product_id: str | None = None
    order_id: str | None = None


class AnalyzeRequest(BaseModel):
    text: str = Field(..., min_length=1)
    rating: int | None = Field(default=None, ge=1, le=5)


class RecommendRequest(BaseModel):
    query: str = Field(..., min_length=1)


class PublicSearchRequest(BaseModel):
    query: str = Field(..., min_length=1)
    source_id: str = "open_food_facts"
    limit: int = Field(default=8, ge=1, le=20)


class PublicImportRequest(BaseModel):
    query: str = Field(..., min_length=1)
    source_id: str = "open_food_facts"
    limit: int = Field(default=6, ge=1, le=20)


class KnowledgeImportRequest(BaseModel):
    title: str = Field(..., min_length=1)
    content: str = Field(..., min_length=1)
    source: str = "外部知识"
    content_type: str = "text"
    product_id: str | None = None


class ChatResponse(BaseModel):
    session_id: str
    answer: str
    intent: dict[str, Any]
    agent: dict[str, Any]
    sources: list[dict[str, Any]]
    metrics: dict[str, Any]
    history: list[dict[str, Any]]
    llm: dict[str, Any]
    supervisor: dict[str, Any] | None = None


class IngestResponse(BaseModel):
    status: str
    document_count: int
    vector_store: dict[str, Any]


class HealthResponse(BaseModel):
    status: str
    llm: dict[str, Any]
    vector_store: dict[str, Any]
    reranker: dict[str, Any]
    enterprise: dict[str, Any]
    runtime_data: dict[str, Any] | None = None
    data: dict[str, Any]
