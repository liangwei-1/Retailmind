from __future__ import annotations

from statistics import mean
from typing import Any

from .nlp import tokenize


def _token_set(text: str) -> set[str]:
    return {token for token in tokenize(text) if token.strip()}


def _overlap_ratio(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left)


def evaluate_rag(query: str, answer: str, sources: list[dict[str, Any]]) -> dict[str, Any]:
    query_tokens = _token_set(query)
    answer_tokens = _token_set(answer)
    source_tokens = _token_set(" ".join(source["text"] for source in sources))
    source_scores = [float(source.get("score", 0.0)) for source in sources]
    unique_sources = {source.get("source", "") for source in sources}
    unique_products = {source.get("product_id", "") for source in sources}

    return {
        "source_count": len(sources),
        "top_score": round(max(source_scores), 4) if source_scores else 0.0,
        "avg_score": round(mean(source_scores), 4) if source_scores else 0.0,
        "query_coverage": round(_overlap_ratio(query_tokens, source_tokens), 4),
        "answer_groundedness": round(_overlap_ratio(answer_tokens, source_tokens), 4),
        "source_diversity": round(len(unique_sources) / len(sources), 4) if sources else 0.0,
        "product_focus": round(1 / len(unique_products), 4) if unique_products else 0.0,
        "has_evidence": bool(sources),
    }


def evaluate_case(
    query: str,
    answer: str,
    sources: list[dict[str, Any]],
    expected_product_id: str | None = None,
    required_keywords: list[str] | None = None,
) -> dict[str, Any]:
    metrics = evaluate_rag(query, answer, sources)
    retrieved_product_ids = {source.get("product_id") for source in sources}
    required_keywords = required_keywords or []
    joined_sources = " ".join(source["text"] for source in sources)
    joined_answer = answer + " " + joined_sources
    metrics.update(
        {
            "expected_product_hit": (
                expected_product_id in retrieved_product_ids if expected_product_id else None
            ),
            "required_keyword_hits": {
                keyword: keyword in joined_answer for keyword in required_keywords
            },
        }
    )
    return metrics
