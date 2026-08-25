"""Google Trends 拉取 + 存档快照（signals 表）。

⚠️ 回溯修订防御（MODEL_MECHANISM §4.3a）：
每次拉取带 snapshot_id（= pulled_at），回测只用预测时点已存在的快照。
"""
from __future__ import annotations

import sqlite3
from datetime import datetime

import pandas as pd

from ..config import Config


def pull_signals(cfg: Config, conn: sqlite3.Connection,
                 keywords: list[str] | None = None) -> dict:
    """拉取 Trends 周值并月聚合入库。返回 {keyword: n_months} 统计。

    Trends 不可达/429 → 返回空 dict 且不抛异常（调用方降级 R1）。
    """
    if not keywords:
        keywords = _default_keywords(conn)
    snapshot_id = datetime.now().strftime("%Y%m%d%H%M%S")
    window_years = cfg.section("signals").get("window_years", 5)
    pulled_at = datetime.now().isoformat(timespec="seconds")
    stats = {}
    try:
        from pytrends.request import TrendReq
    except ImportError:
        return stats
    try:
        pytrends = TrendReq(hl="en-US", tz=0, timeout=(10, 25),
                            retries=2, backoff_factor=0.5)
    except Exception:
        return stats

    for kw in keywords:
        try:
            pytrends.build_payload([kw], timeframe=f"today {window_years}-y", geo="")
            df = pytrends.interest_over_time()
            if df is None or df.empty or "isPartial" not in df.columns:
                continue
            df = df.drop(columns=["isPartial"])
            monthly = df[kw].resample("ME").mean().dropna()
            rows = [(kw, m.strftime("%Y-%m"), float(v), pulled_at, snapshot_id)
                    for m, v in monthly.items()]
            conn.executemany(
                "INSERT OR REPLACE INTO signals(keyword, month, value, pulled_at, snapshot_id) "
                "VALUES(?,?,?,?,?)", rows)
            conn.commit()
            stats[kw] = len(rows)
        except Exception:
            continue  # 单关键词失败跳过（429 等）
    return stats


def _default_keywords(conn: sqlite3.Connection) -> list[str]:
    """从 taxonomy 词表策展默认关键词（子话题名去前缀）。"""
    rows = conn.execute("SELECT term FROM taxonomy WHERE status='active'").fetchall()
    kws = []
    for r in rows:
        t = r["term"]
        if ":" in t:
            kws.append(t.split(":", 1)[1].replace("-", " "))
    return kws[:40]  # 控制配额
