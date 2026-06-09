from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any

from .nlp import tokenize


@dataclass(frozen=True)
class Document:
    id: str
    title: str
    text: str
    source: str
    product_id: str
    metadata: dict[str, Any]


class HybridSearchEngine:
    def __init__(self, documents: list[Document]):
        self.documents = documents
        self.doc_tokens = [tokenize(document.title + " " + document.text) for document in documents]
        self.term_freqs = [Counter(tokens) for tokens in self.doc_tokens]
        self.doc_lengths = [len(tokens) or 1 for tokens in self.doc_tokens]
        self.avg_doc_length = sum(self.doc_lengths) / len(self.doc_lengths) if self.doc_lengths else 1
        self.doc_freqs: dict[str, int] = defaultdict(int)
        for tokens in self.doc_tokens:
            for token in set(tokens):
                self.doc_freqs[token] += 1

    def search(self, query: str, top_k: int = 5, product_id: str | None = None) -> list[dict[str, Any]]:
        query_tokens = tokenize(query)
        query_terms = Counter(query_tokens)
        results: list[dict[str, Any]] = []
        for index, document in enumerate(self.documents):
            if product_id and document.product_id != product_id:
                continue
            score = self._bm25_score(query_terms, index)
            score += self._phrase_bonus(query, document)
            if score <= 0:
                continue
            results.append(
                {
                    "id": document.id,
                    "title": document.title,
                    "text": document.text,
                    "source": document.source,
                    "product_id": document.product_id,
                    "metadata": document.metadata,
                    "score": round(score, 4),
                }
            )
        results.sort(key=lambda item: item["score"], reverse=True)
        return results[:top_k]

    def _bm25_score(self, query_terms: Counter[str], index: int) -> float:
        total_docs = len(self.documents)
        doc_length = self.doc_lengths[index]
        term_freq = self.term_freqs[index]
        k1 = 1.5
        b = 0.75
        score = 0.0
        for term, query_count in query_terms.items():
            if term not in term_freq:
                continue
            doc_freq = self.doc_freqs.get(term, 0)
            idf = math.log(1 + (total_docs - doc_freq + 0.5) / (doc_freq + 0.5))
            numerator = term_freq[term] * (k1 + 1)
            denominator = term_freq[term] + k1 * (1 - b + b * doc_length / self.avg_doc_length)
            score += idf * numerator / denominator * min(query_count, 3)
        return score

    @staticmethod
    def _phrase_bonus(query: str, document: Document) -> float:
        compact_query = query.replace(" ", "")
        compact_text = (document.title + document.text).replace(" ", "")
        bonus = 0.0
        for length in (2, 3, 4):
            for start in range(max(0, len(compact_query) - length + 1)):
                phrase = compact_query[start : start + length]
                if phrase and phrase in compact_text:
                    bonus += 0.08 * length
        return min(bonus, 1.2)


def build_documents(products: list[dict[str, Any]], reviews: list[dict[str, Any]]) -> list[Document]:
    documents: list[Document] = []
    for product in products:
        specs = "，".join(f"{key}: {value}" for key, value in product["specs"].items())
        documents.append(
            Document(
                id=f"{product['id']}:profile",
                title=product["name"],
                text=(
                    f"品牌 {product['brand']}，品类 {product['category']}，价格 {product['price']} 元。"
                    f"适用人群：{'、'.join(product['audience'])}。"
                    f"核心卖点：{'、'.join(product['features'])}。规格：{specs}。"
                ),
                source="商品资料",
                product_id=product["id"],
                metadata={"kind": "product"},
            )
        )
        for faq_index, faq in enumerate(product["faq"], start=1):
            documents.append(
                Document(
                    id=f"{product['id']}:faq:{faq_index}",
                    title=f"{product['name']} FAQ",
                    text=f"问题：{faq['question']} 回答：{faq['answer']}",
                    source="商品 FAQ",
                    product_id=product["id"],
                    metadata={"kind": "faq", "question": faq["question"]},
                )
            )
    for review_index, review in enumerate(reviews, start=1):
        documents.append(
            Document(
                id=f"{review['product_id']}:review:{review_index}",
                title="用户评论",
                text=review["text"],
                source="用户评论",
                product_id=review["product_id"],
                metadata={"kind": "review", "rating": review["rating"]},
            )
        )
    return documents
