"""子话题词表管理（taxonomy 表）。"""
from __future__ import annotations

import sqlite3

# 8 大类别受控枚举（MODEL_MECHANISM §1.1）
TOPIC_CLUSTERS = [
    "EDU", "TECH_SOC", "ENV", "HEALTH",
    "GOV_ECON", "CRIME", "WORK", "OTHER",
]

# 类别中文标签（报告用）
TOPIC_LABELS_ZH = {
    "EDU": "教育",
    "TECH_SOC": "科技与社会",
    "ENV": "环境",
    "HEALTH": "健康",
    "GOV_ECON": "政府/经济",
    "CRIME": "犯罪",
    "WORK": "工作",
    "OTHER": "其他",
}

# 十年全局边际先验（README 调研结论 2，归一化到 8 类）
PRIOR_MARGINAL = {
    "EDU": 0.22,
    "TECH_SOC": 0.20,
    "ENV": 0.18,
    "HEALTH": 0.15,
    "GOV_ECON": 0.15,
    "CRIME": 0.10,
    "WORK": 0.13,
    "OTHER": 0.02,
}
# 归一化（WORK 与 CRIME 有重叠区间，取文档口径近似）
_prior_sum = sum(PRIOR_MARGINAL.values())
PRIOR_MARGINAL = {k: v / _prior_sum for k, v in PRIOR_MARGINAL.items()}

QTYPES = [
    "AGREE_DISAGREE", "DISCUSS_BOTH", "ADV_DISADV",
    "PROB_SOLUTION", "TWO_PART", "OTHER",
]

# 初始子话题词表（种子：常见高频方向，随采集扩展）
SEED_TAXONOMY: dict[str, list[str]] = {
    "EDU": ["edu:technology-in-education", "edu:university-funding", "edu:online-learning",
            "edu:curriculum", "edu:exam-vs-skills", "edu:early-childhood"],
    "TECH_SOC": ["tech:generative-ai", "tech:social-media", "tech:privacy",
                 "tech:automation-jobs", "tech:screen-time", "tech:internet-news"],
    "ENV": ["env:climate-change", "env:plastic-waste", "env:biodiversity",
            "env:renewable-energy", "env:urban-greening"],
    "HEALTH": ["health:obesity", "health:mental-health", "health:public-healthcare",
               "health:diet-sugar", "health:elderly-care"],
    "GOV_ECON": ["gov:taxation", "gov:public-transport", "gov:housing",
                 "gov:international-aid", "gov:space-exploration"],
    "CRIME": ["crime:rehabilitation", "crime:technology-crime", "crime:youth-crime",
              "crime:surveillance"],
    "WORK": ["work:remote-work", "work:work-life-balance", "work:four-day-week",
             "work:career-change", "work:salary-gap"],
    "OTHER": ["other:tourism", "other:sports", "other:advertising",
              "other:tradition-modernity", "other:charity"],
}


def seed_taxonomy(conn: sqlite3.Connection, added_by: str = "seed") -> int:
    """写入种子词表（幂等）。返回新增数。"""
    n = 0
    for parent, terms in SEED_TAXONOMY.items():
        for t in terms:
            cur = conn.execute(
                "INSERT OR IGNORE INTO taxonomy(term, parent, status, added_at, added_by) "
                "VALUES(?,?,?,datetime('now'),?)",
                (t, parent, "active", added_by),
            )
            n += cur.rowcount
    conn.commit()
    return n


def active_terms(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    """返回 [(term, parent)] 活动词表。"""
    rows = conn.execute(
        "SELECT term, parent FROM taxonomy WHERE status='active' ORDER BY parent, term"
    ).fetchall()
    return [(r["term"], r["parent"]) for r in rows]
