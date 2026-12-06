"""本地语义向量：字符 n-gram 哈希 + 业务同义词扩展。

不依赖外部 embedding 模型，换机就能跑；同一段文本每次得到同一个向量。
检索的「语义通道」用它算余弦相似度，关键词通道仍按原词算 BM25。
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter

DIM = 384
KIND = "local-hash-v1"

REFUND_TERMS: tuple[str, ...] = (
    "退款", "退票", "退钱", "退费", "退款申请", "能退", "可退", "退吗", "退改", "退订",
)
RESCHEDULE_TERMS: tuple[str, ...] = (
    "改期", "改签", "改日期", "换日期", "换票", "改到", "换个时间",
)

# 客服场景里常见的同义说法：命中任意一个，整组都补进语义词表。
SYNONYM_GROUPS: tuple[tuple[str, ...], ...] = (
    REFUND_TERMS,
    RESCHEDULE_TERMS,
    ("入园", "入场", "进场", "验票", "刷证", "核销"),
    ("发票", "开票", "报销凭证"),
    ("到账", "退回", "退款到账", "多久到", "几天到"),
    ("儿童", "小孩", "孩子", "未成年人", "身高"),
    ("老人", "老年", "长辈", "长者"),
    ("停车", "车位", "停车场"),
    ("不可抗力", "台风", "暴雨", "地震", "红色预警", "天气原因"),
    ("材料", "证明", "凭证", "就诊记录", "病历"),
    ("手续费", "扣费", "服务费", "损失费"),
    ("取消", "退订", "撤销", "不去了"),
    ("演出", "剧场", "剧目", "开演", "场次"),
    ("酒店", "民宿", "住宿", "入住", "房型"),
    ("景区", "乐园", "景点", "门票", "园区"),
    ("研学", "营地", "亲子营", "一日游", "集合"),
    ("预约", "约满", "抢票", "余位"),
    ("优惠券", "代金券", "券"),
)


def _matched_groups(text: str) -> list[tuple[str, ...]]:
    lowered = (text or "").lower()
    groups: list[tuple[str, ...]] = []
    for group in SYNONYM_GROUPS:
        if any(item in lowered for item in group):
            groups.append(group)
    # 单字「退 / 改」本身就是意图：中文双字词表抓不到「怎么退」。
    if "退" in lowered and REFUND_TERMS not in groups:
        groups.append(REFUND_TERMS)
    if "改" in lowered and RESCHEDULE_TERMS not in groups:
        groups.append(RESCHEDULE_TERMS)
    return groups

_CJK = re.compile(r"[\u4e00-\u9fff]+")
_WORD = re.compile(r"[a-z0-9]+")
# 单字意图词：中文双字切分抓不到「退」「改」这类核心动作，单独补进去。
INTENT_CHARS = frozenset("退改住演停开券证价")


def raw_terms(text: str) -> list[str]:
    """关键词通道用的词：中文按 2 字片段，英文按词，另补单字意图词。"""
    lowered = (text or "").lower()
    terms = [word for word in _WORD.findall(lowered) if len(word) > 1]
    for sequence in _CJK.findall(lowered):
        if len(sequence) <= 2:
            terms.append(sequence)
        else:
            terms.extend(sequence[index : index + 2] for index in range(len(sequence) - 1))
        terms.extend(char for char in sequence if char in INTENT_CHARS)
    return [term for term in terms if term]


def semantic_terms(text: str) -> Counter:
    lowered = (text or "").lower()
    weights: Counter = Counter()
    for word in _WORD.findall(lowered):
        if len(word) > 1:
            weights[word] += 1.2
    for sequence in _CJK.findall(lowered):
        for char in sequence:
            weights[char] += 0.35
        for index in range(len(sequence) - 1):
            weights[sequence[index : index + 2]] += 1.0
    for group in _matched_groups(text):
        for item in group:
            weights[item] += 0.8
    return weights


def expand_terms(text: str) -> list[str]:
    """关键词通道的查询扩展：命中一组同义词时，把整组加入检索词。"""
    terms = raw_terms(text)
    for group in _matched_groups(text):
        for item in group:
            if len(item) >= 2 and item not in terms:
                terms.append(item)
    return terms


def _bucket(token: str) -> tuple[int, int]:
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
    value = int.from_bytes(digest, "big")
    return value % DIM, 1 if (value >> 32) & 1 else -1


def embed(text: str) -> list[float]:
    vector = [0.0] * DIM
    for token, weight in semantic_terms(text).items():
        index, sign = _bucket(token)
        vector[index] += sign * float(weight)
    norm = math.sqrt(sum(value * value for value in vector))
    if norm <= 0:
        return vector
    return [round(value / norm, 6) for value in vector]


def embed_many(texts: list[str]) -> tuple[list[list[float]], str]:
    return [embed(text) for text in texts], KIND


def cosine(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    total = 0.0
    for a, b in zip(left, right):
        total += a * b
    return total
