"""清洗与去重（MODEL_MECHANISM §2.2）。"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime

from ..collector.base import RawQuestion

_FULLWIDTH = str.maketrans(
    "０１２３４５６７８９ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ，。！？：；（）",
    "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz,.!?:;()",
)

_WHITESPACE_RE = re.compile(r"\s+")
_QUOTE_RE = re.compile(r"[\u2018\u2019\u201c\u201d\u201e\u201f]")


def normalize_text(text: str) -> str:
    """HTML 剥离 + 全角→半角 + 空白折叠 + 引号统一（§2.2 规则 1）。"""
    from bs4 import BeautifulSoup

    if "<" in text and ">" in text:
        text = BeautifulSoup(text, "lxml").get_text(" ", strip=True)
    text = text.translate(_FULLWIDTH)
    text = _QUOTE_RE.sub("'", text)
    text = unicodedata.normalize("NFKC", text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    return text


_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11,
    "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7,
    "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def normalize_date(hint: str | None, precision: str = "day") -> tuple[str, str] | None:
    """各种日期提示 → (ISO date, precision)。解析失败返回 None。"""
    if not hint:
        return None
    h = hint.strip()
    # YYYY-MM-DD / YYYY-MM
    m = re.match(r"^(\d{4})-(\d{2})(?:-(\d{2}))?$", h)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        d = int(m.group(3)) if m.group(3) else 1
        p = "day" if m.group(3) else "month"
        return f"{y:04d}-{mo:02d}-{d:02d}", p
    # Month YYYY / Month D, YYYY
    m = re.match(r"^([A-Za-z]+)\s+(\d{1,2})?,?\s*(\d{4})$", h)
    if m:
        mo = _MONTHS.get(m.group(1).lower())
        if not mo:
            return None
        y = int(m.group(3))
        d = int(m.group(2)) if m.group(2) else 1
        p = "day" if m.group(2) else "month"
        return f"{y:04d}-{mo:02d}-{d:02d}", p
    # ISO datetime
    try:
        dt = datetime.fromisoformat(h)
        return dt.date().isoformat(), "day"
    except ValueError:
        pass
    return None


def infer_task(text_en: str) -> str:
    """Task 1/2 推断（本系统只保留 T2，见 README §7）。"""
    t = text_en.lower()
    if "writing task 2" in t or "essay" in t:
        return "T2"
    if re.search(r"\b(graph|chart|table|map|diagram|letter)\b", t) and "writing task 1" in t:
        return "T1"
    return "T2"  # 采集器只采 essay 类，默认 T2


def qtype_from_text(text_en: str) -> str:
    """题型推断（辅助标注，L1 层）。"""
    t = text_en.lower()
    if "do you agree or disagree" in t or "to what extent" in t or "do you think" in t:
        return "AGREE_DISAGREE"
    if "discuss both views" in t or "discuss both" in t:
        return "DISCUSS_BOTH"
    if "advantages outweigh" in t or "advantages and disadvantages" in t or "benefits" in t and "drawbacks" in t:
        return "ADV_DISADV"
    if ("problem" in t or "cause" in t or "causes" in t) and ("solution" in t or "solve" in t):
        return "PROB_SOLUTION"
    if "why" in t and ("what" in t or "how" in t):
        return "TWO_PART"
    if "what are the reasons" in t or "why is this" in t:
        return "TWO_PART"
    # 双方观点对比（some...others/while）
    if re.search(r"(some people|others?)\b.*\b(while others?|others? (believe|think|say))", t):
        return "DISCUSS_BOTH"
    if re.search(r"\b(some people|many people).*\b(while|whereas)\b.*\b(others?|another view)", t):
        return "DISCUSS_BOTH"
    return "OTHER"


def clean_raw(rq: RawQuestion) -> dict:
    """RawQuestion → 入库行（清洗后）。"""
    text_en = normalize_text(rq.raw_text)
    text_orig = rq.raw_text if rq.meta.get("orig_lang") == "zh" else None
    exam = normalize_date(rq.exam_date_hint) or (date.today().isoformat(), "day")
    qtype = rq.meta.get("qtype_hint") or qtype_from_text(text_en)
    return {
        "qid": rq.qid,
        "exam_date": exam[0],
        "date_precision": exam[1],
        "region": rq.region_hint or "UNKNOWN",
        "module": "UNKNOWN",
        "task": infer_task(text_en),
        "qtype": qtype,
        "topic_cluster": None,   # 标注阶段填
        "subtopic": None,
        "text_en": text_en,
        "text_orig": text_orig,
        "source": rq.source,
        "source_url": rq.source_url,
        "recall_quality": "MED",
        "annotated_by": None,
        "collected_at": rq.fetched_at,
    }
