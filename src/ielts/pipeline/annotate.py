"""三级标注流水线（MODEL_MECHANISM §2.3）。

L1 规则（关键词正则）→ L2 统计（朴素贝叶斯/最近邻）→ L3 LLM（可选）。
逐级降级：L3 失败 → L2；L2 未训练 → L1。
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime

from ..taxonomy import TOPIC_CLUSTERS

# ---- L1 规则：关键词 → 8 类 ----

_RULES: list[tuple[str, re.Pattern]] = [
    ("EDU", re.compile(r"\b(schools?|universit(?:y|ies)|colleges?|education|curriculum|students?|teachers?|classroom|academic|homework|exams?|tuition|literacy|preschool|kindergarten|learn)\b", re.I)),
    ("TECH_SOC", re.compile(r"\b(technolog(?:y|ies)|internet|artificial intelligence|ai\b|robots?|social media|smartphones?|computers?|online|digital|automation|screens?|privacy|data\b|cyber|information technology|gadgets?|apps?)\b", re.I)),
    ("ENV", re.compile(r"\b(environments?|climate|pollution|plastic|recycl|carbon|emission|biodiversity|species|energy|sustainable|global warming|waste|forests?|water|wildlife|ecosystem|animals?)\b", re.I)),
    ("HEALTH", re.compile(r"\b(health|obesity|diseases?|medical|healthcare|diet|nutrition|exercise|mental|stress|smoking|alcohol|drugs?|vaccin|hospitals?|doctors?|elderly|aging|ageing)\b", re.I)),
    ("GOV_ECON", re.compile(r"\b(governments?|tax(?:es|ation)?|econom(?:y|ic)|public transport|infrastructure|housing|welfare|pension|subsid|budgets?|funding|polic(?:y|ies)|regulation|international aid|space exploration|unemployment benefit)\b", re.I)),
    ("WORK", re.compile(r"\b(jobs?|work\b|careers?|employees?|employers?|salary|workplace|remote work|work-life|workforce|occupation|professionals?|unemployment|businesses?|startup|working hours|leaders?|directors?|organizations?|management|colleagues?)\b", re.I)),
    ("GOV_ECON", re.compile(r"\b(governments?|tax(?:es|ation)?|econom(?:y|ic)|public transport|infrastructure|housing|welfare|pension|subsid|budgets?|funding|polic(?:y|ies)|regulation|international aid|international cooperation|space exploration|unemployment benefit|imports?|exports?|trade\b|local products?|old buildings?|heritage|urban)\b", re.I)),
    ("CRIME", re.compile(r"\b(crime|criminals?|prison|offenders?|police|law\b|justice|punish|rehabilitat|vandalism|theft|surveillance)\b", re.I)),
    ("TECH_SOC", re.compile(r"\b(technolog(?:y|ies)|internet|artificial intelligence|ai\b|robots?|social media|smartphones?|computers?|online|digital|automation|screens?|privacy|data\b|cyber|information technology|gadgets?|apps?|news editors?|journalists?|television|newspapers?|broadcast|media\b)\b", re.I)),
    ("EDU", re.compile(r"\b(schools?|universit(?:y|ies)|colleges?|education|curriculum|students?|teachers?|classroom|academic|homework|exams?|tuition|literacy|preschool|kindergarten|learn|foreign language|language learning|bilingual)\b", re.I)),
    ("HEALTH", re.compile(r"\b(health|obesity|diseases?|medical|healthcare|diet|nutrition|exercise|mental|stress|smoking|alcohol|drugs?|vaccin|hospitals?|doctors?|elderly|aging|ageing|fast food|convenient food|processed food|physical activities?|sedentary)\b", re.I)),
    ("ENV", re.compile(r"\b(environments?|climate|pollution|plastic|recycl|carbon|emission|biodiversity|species|energy|sustainable|global warming|waste|forests?|water|wildlife|ecosystem|animals?|noise)\b", re.I)),
    ("OTHER", re.compile(r"\b(music|art\b|artists?|culture|cultural|tradition|holidays?|festivals?|sports?|extreme sports|ambition|success|happiness|consumer|own a car|advertis(?:ing|ements?)|tourism|tourists?|travel|charity|volunteer|family|marriage|children at a later age|gender)\b", re.I)),
]


def l1_classify(text_en: str) -> str | None:
    """关键词正则，命中多个取最长匹配类。返回 None = 未命中。"""
    best, best_len = None, 0
    for cluster, pat in _RULES:
        m = pat.search(text_en)
        if m:
            ln = len(m.group(0))
            if ln > best_len:
                best, best_len = cluster, ln
    return best


# ---- L1b：子话题关键词（受控词表种子级） ----

_SUBTOPIC_RULES: list[tuple[str, re.Pattern]] = [
    ("tech:generative-ai", re.compile(r"\b(generative ai|chatgpt|large language model|artificial intelligence will)\b", re.I)),
    ("tech:social-media", re.compile(r"\b(social media|facebook|instagram|tiktok|online platform)\b", re.I)),
    ("tech:screen-time", re.compile(r"\b(screen time|video game|smartphone use|device)\b", re.I)),
    ("tech:automation-jobs", re.compile(r"\b(automation|robots will|machines replace|artificial intelligence.*job)\b", re.I)),
    ("edu:online-learning", re.compile(r"\b(online course|distance learning|e-learning|online education)\b", re.I)),
    ("edu:technology-in-education", re.compile(r"\b(technology in education|computers in schools|ai in education)\b", re.I)),
    ("edu:university-funding", re.compile(r"\b(university.*(free|fee|funding|cost)|tuition fee)\b", re.I)),
    ("env:climate-change", re.compile(r"\b(climate change|global warming|greenhouse)\b", re.I)),
    ("env:plastic-waste", re.compile(r"\b(plastic|packaging waste|single-use)\b", re.I)),
    ("env:biodiversity", re.compile(r"\b(biodiversity|species extinct|wildlife|plant and animal)\b", re.I)),
    ("env:renewable-energy", re.compile(r"\b(renewable|solar|wind power|clean energy)\b", re.I)),
    ("health:mental-health", re.compile(r"\b(mental health|stress|anxiety|depression|well-being)\b", re.I)),
    ("health:obesity", re.compile(r"\b(obesity|sugar tax|unhealthy food|junk food)\b", re.I)),
    ("health:public-healthcare", re.compile(r"\b(healthcare|medical care|public health)\b", re.I)),
    ("gov:public-transport", re.compile(r"\b(public transport|public transportation|metro|bus system)\b", re.I)),
    ("gov:housing", re.compile(r"\b(housing|house prices|affordable.*home|rent)\b", re.I)),
    ("work:remote-work", re.compile(r"\b(remote work|work from home|telecommuting)\b", re.I)),
    ("work:four-day-week", re.compile(r"\b(four-day|4-day|shorter working week)\b", re.I)),
    ("work:work-life-balance", re.compile(r"\b(work-life balance|work life balance|leisure time)\b", re.I)),
    ("crime:rehabilitation", re.compile(r"\b(rehabilitat|prison.*(educat|train)|offender.*reform)\b", re.I)),
    ("other:tourism", re.compile(r"\b(tourism|tourist|travel industry)\b", re.I)),
    ("other:advertising", re.compile(r"\b(advertis|commercial)\b", re.I)),
    ("other:tradition-modernity", re.compile(r"\b(tradition|traditional culture|customs|heritage)\b", re.I)),
]


def l1_subtopic(text_en: str) -> str | None:
    for term, pat in _SUBTOPIC_RULES:
        if pat.search(text_en):
            return term
    return None


# ---- L2 统计（朴素贝叶斯，MODEL_MECHANISM §4.1c） ----

class NaiveBayesL2:
    """词袋朴素贝叶斯：训练于已标注题，用于批量标注。

    防泄漏（§5.3 规则 1）：训练集只含预测时点之前的数据（由调用方保证）。
    """

    def __init__(self, alpha: float = 1.0):
        self.alpha = alpha
        self.prior: dict[str, float] = {}
        self.word_prob: dict[str, dict[str, float]] = {}
        self.vocab: set[str] = set()

    def fit(self, texts: list[str], labels: list[str]) -> "NaiveBayesL2":
        import numpy as np

        n = len(texts)
        self.prior = {c: (sum(1 for l in labels if l == c) + 0.1) / (n + 0.1 * 8) for c in TOPIC_CLUSTERS}
        counts: dict[str, dict[str, int]] = {c: {} for c in TOPIC_CLUSTERS}
        for text, label in zip(texts, labels):
            if label not in counts:
                continue
            for w in set(self._tokens(text)):
                counts[label][w] = counts[label].get(w, 0) + 1
                self.vocab.add(w)
        v = len(self.vocab)
        self.word_prob = {
            c: {w: (counts[c].get(w, 0) + self.alpha) / (sum(counts[c].values()) + self.alpha * v)
                for w in self.vocab}
            for c in TOPIC_CLUSTERS
        }
        return self

    def predict(self, text: str) -> str:
        import math

        best, best_score = None, -math.inf
        for c in TOPIC_CLUSTERS:
            s = math.log(self.prior[c])
            for w in set(self._tokens(text)):
                s += math.log(self.word_prob[c].get(w, self.alpha / (self.alpha * (len(self.vocab) + 1))))
            if s > best_score:
                best, best_score = c, s
        return best or "OTHER"

    @staticmethod
    def _tokens(text: str) -> list[str]:
        return re.findall(r"[a-z']{2,}", text.lower())


# ---- 标注编排 ----

def annotate_batch(conn: sqlite3.Connection, cfg_llm: dict | None = None,
                   use_l3: bool = False) -> dict:
    """对 questions 表未标注行执行标注流水线。返回统计。

    use_l3=True 且提供 LLM 配置时调用 L3（外部实现于 report/llm.py 的 l3_classify）。
    """
    stats = {"l1": 0, "l2": 0, "l3": 0, "unmatched": 0}

    rows = conn.execute(
        "SELECT qid, text_en, topic_cluster FROM questions WHERE topic_cluster IS NULL"
    ).fetchall()
    if not rows:
        return stats

    # L2 训练集 = 已有标注行（防泄漏由调用方确保训练窗口正确）
    labeled = conn.execute(
        "SELECT text_en, topic_cluster FROM questions "
        "WHERE topic_cluster IS NOT NULL AND topic_cluster IN "
        + "(" + ",".join("?" * 8) + ")",
        TOPIC_CLUSTERS,
    ).fetchall()
    nb = None
    if len(labeled) >= 30:
        nb = NaiveBayesL2().fit([r["text_en"] for r in labeled],
                                [r["topic_cluster"] for r in labeled])

    l3_fn = None
    if use_l3 and cfg_llm:
        try:
            from ..report.llm import l3_classify
            l3_fn = l3_classify
        except ImportError:
            l3_fn = None

    for r in rows:
        text = r["text_en"]
        cluster = l1_classify(text)
        method = "rule"
        if cluster is None and nb is not None:
            cluster = nb.predict(text)
            method = "nb"
        if cluster is None:
            cluster = "OTHER"
            method = "fallback"
        subtopic = l1_subtopic(text)
        if l3_fn is not None and cluster:
            try:
                res = l3_fn(text, cluster)
                if res and res.get("topic_cluster"):
                    cluster = res["topic_cluster"]
                    subtopic = res.get("subtopic") or subtopic
                    method = "llm"
            except Exception:
                pass  # L3 失败回退 L1/L2
        conn.execute(
            "UPDATE questions SET topic_cluster=?, subtopic=?, annotated_by=? WHERE qid=?",
            (cluster, subtopic, method, r["qid"]),
        )
        if method == "rule":
            stats["l1"] += 1
        elif method == "nb":
            stats["l2"] += 1
        elif method == "llm":
            stats["l3"] += 1
        elif method == "fallback":
            stats["unmatched"] += 1
    conn.commit()
    return stats
