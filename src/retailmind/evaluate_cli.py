from __future__ import annotations

import json

from .engine import RetailMindEngine


def main() -> None:
    engine = RetailMindEngine()
    report = engine.rag_report()
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
