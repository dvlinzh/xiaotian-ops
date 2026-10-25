from __future__ import annotations

import zlib

_FALLBACK = "亲，您说的是哪方面呀？您把想办的事跟我说说，我这边帮您看～"


def _pick(options: tuple[str, ...], seed: str) -> str:
    return options[zlib.crc32(seed.encode("utf-8")) % len(options)]


def greeting(message: str) -> str:
    if "早安" in message or "早上" in message:
        return "早上好，在的亲～"
    if "中午" in message:
        return "中午好，在的亲～"
    if "下午" in message:
        return "下午好，在的亲～"
    if "晚上" in message:
        return "晚上好，在的亲～"
    return _pick(
        (
            "您好，在的，有什么可以帮到您～",
            "在的亲，您说～",
            "在的，您找我们是想问点什么呀？",
        ),
        message,
    )


def ambiguous(message: str) -> str:
    return _pick(
        (
            "您好亲，请问需要咨询什么？",
            "在的亲，有什么可以帮到您？",
            "您好，您说，我这边帮您看～",
        ),
        message,
    )


def unclear(message: str) -> str:
    return _pick(
        (
            "嗯？您好？",
            "您好？在的～",
            "在的，您说～",
        ),
        message,
    )


def identity_question(message: str) -> str:
    return _pick(
        (
            "我不是真人哦，我是天天周末这边的智能客服，您的事我一样帮您处理～",
            "不是真人哈，我是这边的智能客服，您说，我帮您看～",
            "我是智能客服，不是真人哦；您有什么问题直接说，我帮您处理～",
        ),
        message,
    )


def human_request(message: str) -> str:
    return _pick(
        (
            "在的亲，您说，我这边帮您看～",
            "在的，您说，我听着呢～",
            "好的亲，您说，我这边帮您处理～",
        ),
        message,
    )


def change_query(message: str) -> str:
    return _pick(
        (
            "改期、查订单这类我先帮您登记一下，稍后请供应商/领导帮您看～",
            "这个我先帮您记下来，稍后请供应商/领导帮您处理～",
            "好的，我这边先帮您登记，供应商/领导看到后会帮您看～",
        ),
        message,
    )


def offtopic_weather(message: str) -> str:
    return _pick(
        (
            "亲，这边不清楚哦～",
            "这个我还真看不了，您那边天气怎么样呀？",
            "亲，天气我这边查不到哦，您是想安排周末出去玩吗？",
        ),
        message,
    )


def offtopic_travel(message: str) -> str:
    return _pick(
        (
            "亲，您是想去哪儿玩呀？您在哪个城市，大概几个人？",
            "可以的呀，您大概想去哪边玩？先跟我说说城市和人数，我帮您看看～",
            "好呀，您从哪个城市出发，想去哪儿玩？我帮您参谋参谋～",
        ),
        message,
    )


def invalid_order(message: str) -> str:
    return _pick(
        (
            "您好亲，这单没查到，是不是电话或者订单号弄错了？",
            "亲，我这边没查到这一单，您方便再核对一下手机号或订单号吗？",
            "您好亲，这个订单号我这边没查到，您看看是不是号码记错了？",
        ),
        message,
    )


def evidence_request(evidence_types: str, message: str) -> str:
    types = evidence_types or "就诊记录、就医付款凭证"
    return _pick(
        (
            f"这个产品供应商那边需要有证明材料才能退，比如{types}。您方便发图片给我吗？",
            f"先别着急，这个产品得供应商那边看到证明材料才能退，比如{types}；您发我看看？",
            f"这个产品供应商那边需要有证明材料才能退哦，比如{types}。您方便拍给我吗？",
        ),
        message,
    )


def render(kind: str, message: str = "", facts: dict | None = None) -> str:
    facts = facts or {}
    if kind == "greeting":
        return greeting(message)
    if kind == "ambiguous":
        return ambiguous(message)
    if kind == "unclear":
        return unclear(message)
    if kind == "identity_question":
        return identity_question(message)
    if kind == "human_request":
        return human_request(message)
    if kind == "change_query":
        return change_query(message)
    if kind == "offtopic_weather":
        return offtopic_weather(message)
    if kind == "offtopic_travel":
        return offtopic_travel(message)
    if kind == "invalid_order":
        return invalid_order(message)
    if kind == "evidence_request":
        return evidence_request(str(facts.get("evidence_types") or ""), message)
    return _FALLBACK
