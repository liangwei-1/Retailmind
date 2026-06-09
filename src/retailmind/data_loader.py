from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any


def load_products(data_dir: Path) -> list[dict[str, Any]]:
    with (data_dir / "products.json").open("r", encoding="utf-8") as file:
        return json.load(file)


def load_reviews(data_dir: Path) -> list[dict[str, Any]]:
    reviews: list[dict[str, Any]] = []
    with (data_dir / "reviews.csv").open("r", encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        for row in reader:
            reviews.append(
                {
                    "product_id": row["product_id"],
                    "rating": int(row["rating"]),
                    "text": row["text"].strip(),
                }
            )
    return reviews


def index_by_id(products: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {product["id"]: product for product in products}


def load_eval_cases(data_dir: Path) -> list[dict[str, Any]]:
    eval_path = data_dir / "rag_eval_cases.json"
    if not eval_path.exists():
        return []
    with eval_path.open("r", encoding="utf-8") as file:
        return json.load(file)
