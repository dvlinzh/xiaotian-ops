"""售前/行程槽位的确定性抽取；模型不可用时也能记住城市、人数、同行人、日期与天数。"""

from __future__ import annotations

import re

from ..text import normalize_text

CITY_NAMES = (
    "深圳",
    "广州",
    "北京",
    "上海",
    "杭州",
    "成都",
    "武汉",
    "南京",
    "西安",
    "重庆",
    "苏州",
    "天津",
    "长沙",
    "珠海",
    "东莞",
    "佛山",
    "惠州",
    "厦门",
    "青岛",
    "昆明",
    "哈尔滨",
    "沈阳",
    "郑州",
    "合肥",
    "福州",
    "济南",
    "大连",
    "宁波",
    "无锡",
)

CN_NUMBERS = {
    "一": 1,
    "两": 2,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
}

_CN_NUM = "一两二三四五六七八九十"
PEOPLE_RE = re.compile(rf"([{_CN_NUM}\d])\s*个?\s*人")
PEOPLE_WEI_RE = re.compile(rf"([{_CN_NUM}\d])\s*位")
DAYS_RE = re.compile(rf"([{_CN_NUM}\d])\s*天")
DATE_PATTERN_RE = re.compile(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]")
BUDGET_RE = re.compile(r"预算\s*(\d{2,5})")
BUDGET_RANGE_RE = re.compile(r"(\d{2,5})\s*(?:元|块)?\s*(?:以内|左右|以下)")

DATE_HINTS = ("今天", "明天", "后天", "周末", "下周末", "周六", "周日", "下周六", "下周日")

COMPANION_PATTERNS = (
    ("情侣", ("情侣", "约会", "二人世界")),
    ("亲子", ("亲子", "带孩子", "孩子", "小朋友", "宝宝", "带娃")),
    ("朋友", ("朋友", "闺蜜", "同事", "同学")),
    ("家人", ("家人", "父母", "爸妈", "老人", "长辈")),
)

PREFERENCE_KEYWORDS = (
    "温泉",
    "博物馆",
    "展览",
    "美术馆",
    "动物园",
    "海洋馆",
    "古镇",
    "乐园",
    "爬山",
    "登山",
    "海边",
    "演出",
    "夜游",
    "露营",
    "采摘",
)


def _to_int(value: str) -> int | None:
    if value.isdigit():
        number = int(value)
    else:
        number = CN_NUMBERS.get(value)
    if number is None or not 1 <= number <= 20:
        return None
    return number


def _people(text: str) -> int | None:
    for pattern in (PEOPLE_RE, PEOPLE_WEI_RE):
        match = pattern.search(text)
        if match:
            number = _to_int(match.group(1))
            if number is not None:
                return number
    return None


def _days(text: str) -> int | None:
    match = DAYS_RE.search(text)
    if not match:
        return None
    return _to_int(match.group(1))


def _companions(text: str) -> str | None:
    for label, hints in COMPANION_PATTERNS:
        if any(hint in text for hint in hints):
            return label
    return None


def _date(text: str) -> str | None:
    match = DATE_PATTERN_RE.search(text)
    if match:
        return f"{int(match.group(1))}月{int(match.group(2))}日"
    for hint in DATE_HINTS:
        if hint in text:
            return hint
    return None


def _budget(text: str) -> int | None:
    for pattern in (BUDGET_RE, BUDGET_RANGE_RE):
        match = pattern.search(text)
        if match:
            return int(match.group(1))
    return None


def _preferences(text: str) -> list[str]:
    return [keyword for keyword in PREFERENCE_KEYWORDS if keyword in text]


def extract_travel_slots(message: str) -> dict:
    """返回本轮能确定的 travel 槽位；抽不到的键不出现，原话由调用方保留。"""
    text = normalize_text(message or "")
    if not text:
        return {}
    travel: dict = {}
    city = next((name for name in CITY_NAMES if name in text), None)
    if city:
        travel["city"] = city
    people = _people(text)
    if people is not None:
        travel["people"] = people
    companions = _companions(text)
    if companions:
        travel["companions"] = companions
    date = _date(text)
    if date:
        travel["date"] = date
    days = _days(text)
    if days is not None:
        travel["duration"] = days
    budget = _budget(text)
    if budget is not None:
        travel["budget"] = budget
    preferences = _preferences(text)
    if preferences:
        travel["preference"] = preferences
    return travel
