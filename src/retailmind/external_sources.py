from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, asdict
from typing import Any


@dataclass(frozen=True)
class PublicDataSource:
    id: str
    name: str
    description: str
    base_url: str
    auth: str
    license: str
    status: str


class OpenFoodFactsClient:
    def __init__(self) -> None:
        self.base_url = os.environ.get("RETAILMIND_OFF_BASE_URL", "https://world.openfoodfacts.org").rstrip("/")
        self.user_agent = os.environ.get(
            "RETAILMIND_USER_AGENT",
            "RetailMind/0.3 (AI application demo; contact: local-dev@example.com)",
        )
        self.timeout = float(os.environ.get("RETAILMIND_PUBLIC_API_TIMEOUT", "15"))

    def source(self) -> PublicDataSource:
        return PublicDataSource(
            id="open_food_facts",
            name="Open Food Facts",
            description="开放食品商品数据库，提供商品名称、品牌、品类、成分、营养和图片等字段。",
            base_url=self.base_url,
            auth="public-read",
            license="ODbL / DbCL / CC BY-SA images",
            status="available",
        )

    def search(self, query: str, limit: int = 8) -> dict[str, Any]:
        limit = max(1, min(limit, 20))
        params = {
            "search_terms": query,
            "search_simple": "1",
            "action": "process",
            "json": "1",
            "page_size": str(limit),
            "fields": ",".join(
                [
                    "code",
                    "product_name",
                    "generic_name",
                    "brands",
                    "categories",
                    "main_category",
                    "quantity",
                    "labels",
                    "countries",
                    "ingredients_text",
                    "allergens",
                    "nutrition_grades",
                    "nova_group",
                    "ecoscore_grade",
                    "image_url",
                    "url",
                    "nutriments",
                ]
            ),
        }
        data = self._get_json("/cgi/search.pl", params)
        products = data.get("products", []) if isinstance(data, dict) else []
        normalized = [self.normalize_product(product) for product in products if product.get("code")]
        return {
            "source": asdict(self.source()),
            "query": query,
            "count": len(normalized),
            "products": normalized,
        }

    def product(self, code: str) -> dict[str, Any] | None:
        data = self._get_json(f"/api/v2/product/{urllib.parse.quote(code)}.json", {})
        if not isinstance(data, dict) or data.get("status") == 0:
            return None
        product = data.get("product") or {}
        return self.normalize_product(product) if product else None

    def normalize_product(self, raw: dict[str, Any]) -> dict[str, Any]:
        code = str(raw.get("code") or "").strip()
        name = raw.get("product_name") or raw.get("generic_name") or f"Open Food Facts 商品 {code}"
        brand = self._first(raw.get("brands")) or "Open Food Facts"
        category = raw.get("main_category") or self._first(raw.get("categories")) or "公开食品商品"
        nutriments = raw.get("nutriments") or {}
        features = self._features(raw)
        specs = {
            "quantity": raw.get("quantity") or "未知",
            "nutrition_grade": raw.get("nutrition_grades") or "未知",
            "nova_group": str(raw.get("nova_group") or "未知"),
            "ecoscore_grade": raw.get("ecoscore_grade") or "未知",
            "energy_100g": self._nutriment(nutriments, "energy-kcal_100g", "kcal"),
            "fat_100g": self._nutriment(nutriments, "fat_100g", "g"),
            "sugars_100g": self._nutriment(nutriments, "sugars_100g", "g"),
            "salt_100g": self._nutriment(nutriments, "salt_100g", "g"),
            "allergens": raw.get("allergens") or "未标注",
            "countries": raw.get("countries") or "未标注",
        }
        return {
            "id": f"OFF:{code}",
            "name": name,
            "brand": brand,
            "category": category,
            "price": 0,
            "audience": ["公开商品数据分析", "食品商品运营", "RAG 真实数据演示"],
            "features": features,
            "specs": specs,
            "faq": [
                {
                    "question": "这个商品数据来自哪里？",
                    "answer": "该商品来自 Open Food Facts 公开数据库，字段由社区贡献，适合作为真实商品知识库演示数据。",
                },
                {
                    "question": "这些营养和成分信息可靠吗？",
                    "answer": "Open Food Facts 数据由用户自愿贡献，可能不完整或存在误差，回答时应保留来源和不确定性提示。",
                },
            ],
            "source": {
                "name": "Open Food Facts",
                "code": code,
                "url": raw.get("url") or f"{self.base_url}/product/{code}",
                "image_url": raw.get("image_url") or "",
                "license": "ODbL / DbCL / CC BY-SA images",
            },
            "external": True,
            "ingredients_text": raw.get("ingredients_text") or "",
        }

    def _get_json(self, path: str, params: dict[str, str]) -> dict[str, Any]:
        query = urllib.parse.urlencode(params)
        url = f"{self.base_url}{path}"
        if query:
            url = f"{url}?{query}"
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": self.user_agent,
                "Accept": "application/json",
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            details = exc.read().decode("utf-8", errors="ignore")
            raise RuntimeError(f"Open Food Facts HTTP {exc.code}: {details[:180]}") from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Open Food Facts request failed: {exc}") from exc

    @staticmethod
    def _first(value: Any) -> str:
        if not value:
            return ""
        if isinstance(value, list):
            return str(value[0]) if value else ""
        return str(value).split(",")[0].strip()

    @staticmethod
    def _nutriment(nutriments: dict[str, Any], key: str, unit: str) -> str:
        value = nutriments.get(key)
        if value is None or value == "":
            return "未知"
        return f"{value}{unit}"

    @staticmethod
    def _features(raw: dict[str, Any]) -> list[str]:
        features: list[str] = []
        if raw.get("nutrition_grades"):
            features.append(f"Nutri-Score {str(raw['nutrition_grades']).upper()}")
        if raw.get("nova_group"):
            features.append(f"NOVA {raw['nova_group']}")
        if raw.get("ecoscore_grade"):
            features.append(f"Eco-Score {str(raw['ecoscore_grade']).upper()}")
        for value in (raw.get("labels"), raw.get("categories"), raw.get("countries")):
            first = OpenFoodFactsClient._first(value)
            if first and first not in features:
                features.append(first[:36])
            if len(features) >= 5:
                break
        return features or ["公开商品数据", "真实 API 来源", "可用于 RAG 演示"]


class PublicDataHub:
    def __init__(self) -> None:
        self.open_food_facts = OpenFoodFactsClient()

    def sources(self) -> list[dict[str, Any]]:
        return [asdict(self.open_food_facts.source())]

    def search_products(self, source_id: str, query: str, limit: int = 8) -> dict[str, Any]:
        if source_id != "open_food_facts":
            raise ValueError(f"Unsupported public data source: {source_id}")
        return self.open_food_facts.search(query, limit=limit)

    def fetch_product(self, source_id: str, code: str) -> dict[str, Any] | None:
        if source_id != "open_food_facts":
            raise ValueError(f"Unsupported public data source: {source_id}")
        return self.open_food_facts.product(code)
