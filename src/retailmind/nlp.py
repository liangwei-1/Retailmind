from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from typing import Any


POSITIVE_WORDS = {
    "方便",
    "舒服",
    "清晰",
    "省心",
    "不错",
    "好用",
    "很快",
    "精致",
    "强",
    "轻",
    "干净",
    "顺",
    "实用",
    "性价比",
    "完整",
    "友好",
    "明显",
}

NEGATIVE_WORDS = {
    "一般",
    "偏高",
    "不准",
    "发热",
    "断连",
    "贵",
    "吵",
    "声音大",
    "占地方",
    "不够",
    "刺眼",
    "没必要",
    "需要教",
    "不算",
}

ASPECT_KEYWORDS = {
    "续航": ["续航", "电池", "充电", "快充", "撑一天", "大半天"],
    "性能": ["性能", "编译", "游戏", "发热", "处理器", "内存", "卡"],
    "价格": ["价格", "贵", "性价比", "偏高", "便宜"],
    "物流包装": ["物流", "包装", "快递", "完整", "精致"],
    "客服售后": ["客服", "售后", "回复", "退换", "固件"],
    "清洁维护": ["清洗", "毛发", "集尘", "滚刷", "清理", "拖地"],
    "使用体验": ["舒服", "方便", "好用", "手感", "省心", "声音", "胀耳朵"],
    "屏幕显示": ["屏幕", "清晰", "护眼", "蓝光", "刺眼"],
    "降噪音质": ["降噪", "音质", "人声", "低频", "通勤"],
}

INTENT_CONFIGS: dict[str, dict[str, Any]] = {
    "system": {
        "label": "系统咨询",
        "keywords": ["你是谁", "你是什么", "哪个模型", "模型名称", "大模型", "llm", "你能做什么", "你会什么"],
        "strong_keywords": ["你是什么模型", "什么模型", "你是哪个模型", "你是谁", "系统状态"],
        "negative_keywords": [],
        "priority": 100,
        "tool_required": False,
        "agent_hint": "system_agent",
    },
    "price": {
        "label": "价格咨询",
        "keywords": ["价格", "多少元", "售价", "卖多少钱", "贵不贵", "便宜吗", "多少钱"],
        "strong_keywords": ["这款多少钱", "多少钱", "价格多少", "售价多少"],
        "negative_keywords": [],
        "priority": 70,
        "tool_required": False,
        "agent_hint": "qa_agent",
    },
    "market_trend": {
        "label": "热销趋势",
        "keywords": ["最火", "爆款", "热卖", "销量", "卖得最好", "排行榜", "排行", "最近", "热门"],
        "strong_keywords": ["最近卖得最火", "卖得最好", "销量最高", "热销榜", "排行榜"],
        "negative_keywords": ["不是销量", "不看销量"],
        "priority": 65,
        "tool_required": False,
        "agent_hint": "trend_agent",
    },
    "after_sale": {
        "label": "售后/投诉",
        "keywords": ["售后", "退货", "换货", "维修", "客服", "投诉", "坏了", "断连", "故障", "质量问题"],
        "strong_keywords": ["投诉", "坏了", "断连", "故障", "质量问题", "转人工", "人工客服"],
        "negative_keywords": [],
        "priority": 85,
        "tool_required": True,
        "agent_hint": "after_sale_agent",
    },
    "order": {
        "label": "订单查询",
        "keywords": ["订单", "下单", "支付", "买了", "订单号", "订单状态", "查一下订单"],
        "strong_keywords": ["订单号", "订单状态", "查订单", "我的订单"],
        "negative_keywords": ["物流", "快递", "发货", "配送", "到哪", "到哪里", "什么时候到", "多久到", "多久能到"],
        "priority": 80,
        "tool_required": True,
        "agent_hint": "support_agent",
    },
    "refund": {
        "label": "退款申请",
        "keywords": ["退款", "退钱", "仅退款", "退差价", "申请退款", "能退", "可以退", "能不能退"],
        "strong_keywords": ["我要退款", "申请退款", "仅退款", "能不能退", "可以退吗", "坏了能退"],
        "negative_keywords": ["不退款", "不用退款"],
        "priority": 90,
        "tool_required": True,
        "agent_hint": "support_agent",
    },
    "address": {
        "label": "地址修改",
        "keywords": ["改地址", "修改地址", "收货地址", "换地址", "地址错", "地址填错", "改收货"],
        "strong_keywords": ["改收货地址", "修改收货地址", "地址填错", "帮我改地址"],
        "negative_keywords": [],
        "priority": 88,
        "tool_required": True,
        "agent_hint": "support_agent",
    },
    "recommendation": {
        "label": "商品推荐",
        "keywords": ["推荐", "适合", "买哪", "选择", "学生", "通勤", "预算", "入手", "值得买"],
        "strong_keywords": ["帮我推荐", "给我推荐", "适合学生", "适合通勤", "买哪款", "值不值得买"],
        "negative_keywords": [],
        "priority": 55,
        "tool_required": False,
        "agent_hint": "recommendation_agent",
    },
    "search": {
        "label": "商品搜索",
        "keywords": ["有没有", "找", "搜索", "筛选", "想要", "有没有卖", "有没有推荐"],
        "strong_keywords": ["帮我找", "搜索一下", "筛选一下"],
        "negative_keywords": [],
        "priority": 45,
        "tool_required": False,
        "agent_hint": "recommendation_agent",
    },
    "logistics": {
        "label": "物流咨询",
        "keywords": ["物流", "快递", "发货", "多久到", "配送", "到哪", "到哪里", "什么时候到"],
        "strong_keywords": ["查物流", "物流到哪", "订单到哪", "订单到哪里", "快递到哪", "包裹到哪", "什么时候发货", "多久能到", "配送进度"],
        "negative_keywords": [],
        "priority": 82,
        "tool_required": True,
        "agent_hint": "support_agent",
    },
    "copywriting": {
        "label": "营销文案",
        "keywords": ["文案", "标题", "小红书", "种草", "营销", "广告", "卖点话术", "宣传语"],
        "strong_keywords": ["写一段文案", "小红书文案", "种草文案", "营销标题", "广告语"],
        "negative_keywords": [],
        "priority": 60,
        "tool_required": False,
        "agent_hint": "copywriting_agent",
    },
    "comparison": {
        "label": "商品对比",
        "keywords": ["对比", "区别", "哪个", "更好", "优缺点", "优点", "缺点", "风险"],
        "strong_keywords": ["有什么优缺点", "主要优缺点", "哪个更好", "区别是什么"],
        "negative_keywords": [],
        "priority": 58,
        "tool_required": False,
        "agent_hint": "recommendation_agent",
    },
    "review_insight": {
        "label": "评论洞察",
        "keywords": ["评论", "口碑", "差评", "好评", "槽点", "评价", "用户反馈", "大家怎么评价", "风险", "吐槽"],
        "strong_keywords": ["评论里", "差评多吗", "口碑怎么样", "大家评价怎么样", "用户反馈", "有什么槽点"],
        "negative_keywords": [],
        "priority": 68,
        "tool_required": False,
        "agent_hint": "review_insight_agent",
    },
    "qa": {
        "label": "商品问答",
        "keywords": ["怎么样", "是什么", "支持", "参数", "功能", "续航", "降噪", "音质", "规格"],
        "strong_keywords": ["支持什么", "参数是什么", "功能有哪些"],
        "negative_keywords": [],
        "priority": 10,
        "tool_required": False,
        "agent_hint": "qa_agent",
    },
}

INTENT_RULES = {
    intent: list(config.get("keywords", [])) + list(config.get("strong_keywords", []))
    for intent, config in INTENT_CONFIGS.items()
    if intent != "qa"
}

TOOL_INTENTS = {
    intent for intent, config in INTENT_CONFIGS.items() if bool(config.get("tool_required"))
}
WRITE_TOOL_INTENTS = {"refund", "address"}


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip()


def tokenize(text: str) -> list[str]:
    text = normalize_text(text)
    groups = re.findall(r"[\u4e00-\u9fff]+|[a-z0-9]+", text)
    tokens: list[str] = []
    for group in groups:
        if re.fullmatch(r"[\u4e00-\u9fff]+", group):
            tokens.extend(group)
            tokens.extend(group[index : index + 2] for index in range(len(group) - 1))
            tokens.extend(group[index : index + 3] for index in range(len(group) - 2))
        else:
            tokens.append(group)
    return tokens


def classify_intent(text: str) -> dict[str, Any]:
    normalized = normalize_text(text)
    scores: dict[str, float] = {}
    matched_keywords: dict[str, list[str]] = {}
    earliest_positions: dict[str, int] = {}

    for intent, config in INTENT_CONFIGS.items():
        score = 0.0
        matches: list[str] = []
        positions: list[int] = []
        for keyword in config.get("keywords", []):
            position = normalized.find(str(keyword))
            if position >= 0:
                score += 1.0
                matches.append(str(keyword))
                positions.append(position)
        for keyword in config.get("strong_keywords", []):
            position = normalized.find(str(keyword))
            if position >= 0:
                score += 3.0
                matches.append(str(keyword))
                positions.append(position)
        for keyword in config.get("negative_keywords", []):
            if str(keyword) in normalized:
                score -= 2.0
        scores[intent] = max(0.0, score)
        matched_keywords[intent] = sorted(set(matches), key=matches.index)
        earliest_positions[intent] = min(positions) if positions else 999_999

    best_intent = _select_primary_intent(scores, earliest_positions)
    if scores.get(best_intent, 0.0) <= 0:
        best_intent = "qa"
        if scores.get("qa", 0.0) <= 0:
            scores["qa"] = 0.25

    secondary_intents = _select_secondary_intents(best_intent, scores, earliest_positions)
    top_score = scores.get(best_intent, 0.0)
    second_score = max((scores.get(intent, 0.0) for intent in scores if intent != best_intent), default=0.0)
    confidence = _intent_confidence(top_score, second_score)
    labels = {intent: str(config["label"]) for intent, config in INTENT_CONFIGS.items()}
    matched = {
        intent: keywords
        for intent, keywords in matched_keywords.items()
        if keywords and (intent == best_intent or intent in secondary_intents)
    }
    needs_clarification = _needs_clarification(scores)
    requires_tool = bool(INTENT_CONFIGS[best_intent].get("tool_required")) or any(
        bool(INTENT_CONFIGS[intent].get("tool_required")) for intent in secondary_intents
    )
    return {
        "intent": best_intent,
        "primary_intent": best_intent,
        "label": labels[best_intent],
        "confidence": confidence,
        "scores": {intent: round(score, 3) for intent, score in scores.items()},
        "secondary_intents": secondary_intents,
        "matched_keywords": matched,
        "routing_reason": _routing_reason(best_intent, secondary_intents, matched),
        "requires_tool": requires_tool,
        "needs_clarification": needs_clarification,
        "agent_hint": str(INTENT_CONFIGS[best_intent].get("agent_hint", "qa_agent")),
    }


def _select_primary_intent(scores: dict[str, float], positions: dict[str, int]) -> str:
    candidates = [intent for intent, score in scores.items() if score > 0]
    if not candidates:
        return "qa"
    return sorted(
        candidates,
        key=lambda intent: (
            -scores[intent],
            positions.get(intent, 999_999),
            -float(INTENT_CONFIGS[intent].get("priority", 0)),
        ),
    )[0]


def _select_secondary_intents(
    primary: str, scores: dict[str, float], positions: dict[str, int]
) -> list[str]:
    primary_score = scores.get(primary, 0.0)
    threshold = max(1.0, primary_score - 2.0)
    candidates = [
        intent
        for intent, score in scores.items()
        if intent != primary and score >= threshold and score > 0
    ]
    candidates.sort(
        key=lambda intent: (
            -scores[intent],
            positions.get(intent, 999_999),
            -float(INTENT_CONFIGS[intent].get("priority", 0)),
        )
    )
    return candidates[:3]


def _intent_confidence(top_score: float, second_score: float) -> float:
    if top_score <= 0:
        return 0.45
    gap = max(0.0, top_score - second_score)
    confidence = 0.52 + min(top_score, 6.0) * 0.06 + min(gap, 4.0) * 0.04
    return round(min(0.95, confidence), 3)


def _needs_clarification(scores: dict[str, float]) -> bool:
    active_write_intents = [
        intent for intent in WRITE_TOOL_INTENTS if scores.get(intent, 0.0) >= 2.0
    ]
    if len(active_write_intents) < 2:
        return False
    values = [scores[intent] for intent in active_write_intents]
    return max(values) - min(values) <= 1.5


def _routing_reason(
    primary: str, secondary: list[str], matched_keywords: dict[str, list[str]]
) -> str:
    primary_terms = "、".join(matched_keywords.get(primary, [])[:4]) or "默认商品问答"
    reason = f"主意图 {primary} 命中：{primary_terms}。"
    if secondary:
        reason += f" 同时识别到子意图：{', '.join(secondary)}。"
    if bool(INTENT_CONFIGS[primary].get("tool_required")):
        reason += " 该意图需要业务工具支持。"
    return reason


def sentiment_score(text: str, rating: int | None = None) -> dict[str, Any]:
    normalized = normalize_text(text)
    positives = [word for word in POSITIVE_WORDS if word in normalized]
    negatives = [word for word in NEGATIVE_WORDS if word in normalized]
    score = len(positives) - len(negatives)
    if rating is not None:
        score += (rating - 3) * 0.75
    if score > 0.4:
        label = "正向"
    elif score < -0.4:
        label = "负向"
    else:
        label = "中性"
    confidence = 1 / (1 + math.exp(-abs(score)))
    return {
        "label": label,
        "score": round(float(score), 3),
        "confidence": round(float(confidence), 3),
        "positive_words": positives,
        "negative_words": negatives,
    }


def extract_aspects(text: str, rating: int | None = None) -> list[dict[str, Any]]:
    normalized = normalize_text(text)
    sentiment = sentiment_score(text, rating)
    aspects: list[dict[str, Any]] = []
    for aspect, keywords in ASPECT_KEYWORDS.items():
        hits = [keyword for keyword in keywords if keyword in normalized]
        if hits:
            aspects.append(
                {
                    "aspect": aspect,
                    "polarity": sentiment["label"],
                    "keywords": hits,
                }
            )
    return aspects


def analyze_text(text: str, rating: int | None = None) -> dict[str, Any]:
    return {
        "text": text,
        "sentiment": sentiment_score(text, rating),
        "intent": classify_intent(text),
        "aspects": extract_aspects(text, rating),
    }


def summarize_reviews(reviews: list[dict[str, Any]]) -> dict[str, Any]:
    distribution = Counter()
    aspect_stats: dict[str, Counter[str]] = defaultdict(Counter)
    pros: list[str] = []
    cons: list[str] = []
    ratings: list[int] = []
    for review in reviews:
        ratings.append(review["rating"])
        analysis = analyze_text(review["text"], review["rating"])
        label = analysis["sentiment"]["label"]
        distribution[label] += 1
        for aspect in analysis["aspects"]:
            aspect_stats[aspect["aspect"]][label] += 1
        if label == "正向" and len(pros) < 3:
            pros.append(review["text"])
        if label == "负向" and len(cons) < 3:
            cons.append(review["text"])

    top_aspects = []
    for aspect, counter in aspect_stats.items():
        total = sum(counter.values())
        top_aspects.append(
            {
                "aspect": aspect,
                "total": total,
                "positive": counter["正向"],
                "neutral": counter["中性"],
                "negative": counter["负向"],
            }
        )
    top_aspects.sort(key=lambda item: item["total"], reverse=True)

    return {
        "count": len(reviews),
        "average_rating": round(sum(ratings) / len(ratings), 2) if ratings else 0,
        "sentiment_distribution": dict(distribution),
        "top_aspects": top_aspects[:6],
        "pros": pros,
        "cons": cons,
    }
