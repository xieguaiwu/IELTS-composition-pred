"""Walk-forward 回测框架（MODEL_MECHANISM §5）+ 基线对照 + 指标（§6）。

防泄漏硬约束（§5.3）：
- fit 只用预测月之前的数据；
- 外部信号只用预测时点已拉取的快照；
- 超参在训练期验证折上调（本框架不调参，仅评估固定超参模型）。
"""
from __future__ import annotations

import math
import sqlite3
from datetime import datetime

import numpy as np
import pandas as pd

from ..taxonomy import TOPIC_CLUSTERS, TOPIC_LABELS_ZH

METRIC_NAMES = ["top1", "top3", "kl", "brier", "ece", "p_at5", "r_at5"]


def load_snapshot_signals(conn: sqlite3.Connection, as_of: str) -> pd.DataFrame | None:
    """as_of(YYYY-MM) 之前已拉取的信号快照（防 Trends 回溯修订）。"""
    rows = conn.execute(
        "SELECT keyword, month, value, pulled_at, snapshot_id FROM signals "
        "WHERE pulled_at < ?", (as_of + "-01T00:00:00",)).fetchall()
    if not rows:
        return None
    return pd.DataFrame([dict(r) for r in rows])


def actual_monthly(conn: sqlite3.Connection, month: str) -> dict[str, float]:
    """评估月实际类别分布（题库最终版）。"""
    rows = conn.execute(
        "SELECT topic_cluster, COUNT(*) n FROM questions "
        "WHERE exam_date >= ? AND exam_date < ? GROUP BY topic_cluster",
        (month + "-01", _next_month(month))).fetchall()
    total = sum(r["n"] for r in rows)
    if total == 0:
        return {}
    return {r["topic_cluster"]: r["n"] / total for r in rows}


def _next_month(month: str) -> str:
    y, m = int(month[:4]), int(month[5:7])
    y2, m2 = (y + 1, 1) if m == 12 else (y, m + 1)
    return f"{y2:04d}-{m2:02d}-01"


def _month_range(start: str, end: str) -> list[str]:
    out = []
    y, m = int(start[:4]), int(start[5:7])
    ey, em = int(end[:4]), int(end[5:7])
    while (y, m) <= (ey, em):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


# ---- 基线 ----

def baseline_predictions(conn: sqlite3.Connection, months: list[str]) -> dict[str, dict[str, float]]:
    """B1 均匀 / B2 十年边际 / B3 持久性 / B4 季节边际。"""
    from ..taxonomy import PRIOR_MARGINAL

    out: dict[str, dict[str, float]] = {}
    prior = PRIOR_MARGINAL
    for i, m in enumerate(months):
        if i == 0:
            out[m] = {k: 1 / 8 for k in TOPIC_CLUSTERS}
            continue
        prev = actual_monthly_flat(conn, months[i - 1])
        out[m] = prev if prev else {k: 1 / 8 for k in TOPIC_CLUSTERS}
    return out


def actual_monthly_flat(conn: sqlite3.Connection, month: str) -> dict[str, float]:
    d = actual_monthly(conn, month)
    if not d:
        return {}
    return {k: d.get(k, 0.0) for k in TOPIC_CLUSTERS}


# ---- 指标 ----

def _dist_vector(d: dict[str, float]) -> np.ndarray:
    return np.array([d.get(k, 0.0) for k in TOPIC_CLUSTERS])


def kl_div(p: np.ndarray, q: np.ndarray) -> float:
    p = np.clip(p, 1e-12, 1)
    q = np.clip(q, 1e-12, 1)
    return float((p * np.log(p / q)).sum())


def metrics_for(pred_dist: dict[str, float], actual_dist: dict[str, float]) -> dict[str, float]:
    """单月指标（类别层）。"""
    p = _dist_vector(pred_dist)
    a = _dist_vector(actual_dist)
    top1 = float(np.argmax(p) == np.argmax(a))
    top3 = float(np.argmax(a) in np.argsort(p)[-3:])
    kl = kl_div(a, p)
    brier = float(np.mean((p - a) ** 2))
    # ECE（10 桶）
    n_bins, bins = 10, np.linspace(0, 1, 11)
    ece, n = 0.0, 0
    for lo, hi in zip(bins[:-1], bins[1:]):
        idx = (p >= lo) & (p < hi)
        if idx.any():
            acc = a[idx].mean()
            conf = p[idx].mean()
            ece += idx.sum() * abs(acc - conf)
            n += idx.sum()
    ece = ece / n if n else 0.0
    return {"top1": top1, "top3": top3, "kl": kl, "brier": brier, "ece": float(ece)}


def rising_metrics(pred_rising: list, actual_rising: list) -> dict[str, float]:
    """子话题升温榜 P@5 / R@5（MODEL_MECHANISM §6）。"""
    p5 = {r.subtopic for r in pred_rising[:5]}
    a5 = {r.subtopic for r in actual_rising[:5]}
    inter = p5 & a5
    return {"p_at5": len(inter) / 5, "r_at5": len(inter) / max(len(a5), 1)}


# ---- 回测主流程 ----

def run_backtest(conn: sqlite3.Connection, model, months: list[str],
                 actual_rising_by_month: dict[str, list] | None = None) -> dict:
    """逐月 walk-forward。model 每次 predict 前 fit（只用当月之前数据）。

    actual_rising_by_month 可选：{month: [RisingItem-like]} 真实升温榜（评估用）。
    """
    all_preds, all_metrics = [], []
    for m in months:
        df = pd.read_sql_query(
            "SELECT * FROM questions WHERE exam_date < ?",
            conn, params=(m + "-01",))
        if df.empty:
            continue
        sig = load_snapshot_signals(conn, m)
        model.fit(df, sig)
        try:
            pred = model.predict(m)
        except Exception as e:  # 单月失败记录，不中断回测
            all_metrics.append({"month": m, "error": str(e)})
            continue
        actual = actual_monthly(conn, m)
        if not actual:
            continue
        mt = metrics_for(pred.dist, actual)
        if actual_rising_by_month and pred.rising:
            mt.update(rising_metrics(pred.rising, actual_rising_by_month.get(m, [])))
        mt["month"] = m
        all_preds.append({"model": model.name, "target_month": m,
                          "payload": pred.dist, "meta": pred.meta})
        all_metrics.append(mt)

    # 落盘
    created = datetime.now().isoformat(timespec="seconds")
    for p in all_preds:
        conn.execute(
            "INSERT INTO predictions(model, version, target_month, payload, created_at) "
            "VALUES(?,?,?,?,?)",
            (p["model"], "1.0.0", p["target_month"], str(p["payload"]), created))
    for mt in all_metrics:
        for k, v in mt.items():
            if k in ("month", "error") or not isinstance(v, (int, float)):
                continue
            conn.execute(
                "INSERT INTO metrics(model, eval_window, metric, value, created_at) "
                "VALUES(?,?,?,?,?)",
                (model.name, mt.get("month"), k, float(v), created))
    conn.commit()

    mdf = pd.DataFrame(all_metrics)
    if mdf.empty or "top1" not in mdf.columns:
        return {"months": [], "aggregate": {}, "by_month": all_metrics}
    agg = {k: float(mdf[k].mean()) for k in METRIC_NAMES if k in mdf.columns}
    return {"months": [m for m in all_metrics], "aggregate": agg, "by_month": all_metrics}


def backtest_against_baselines(conn: sqlite3.Connection, months: list[str]) -> dict:
    """运行全部基线并聚合比较（回测主入口会输出对比卡）。"""
    results = {}
    for name, fn in [("B1_uniform", lambda m: {k: 1 / 8 for k in TOPIC_CLUSTERS}),
                     ("B2_marginal", lambda m: _marginal_dist(conn, m)),
                     ("B3_persistence", lambda m: _persist_dist(conn, m)),
                     ("B4_seasonal", lambda m: _seasonal_dist(conn, m))]:
        agg = {"top1": [], "top3": [], "kl": [], "brier": []}
        for m in months:
            actual = actual_monthly_flat(conn, m)
            if not actual:
                continue
            pred = fn(m)
            mt = metrics_for(pred, actual)
            for k in agg:
                agg[k].append(mt[k])
        results[name] = {k: float(np.mean(v)) if v else float("nan") for k, v in agg.items()}
    return results


def _marginal_dist(conn: sqlite3.Connection, month: str) -> dict[str, float]:
    rows = conn.execute(
        "SELECT topic_cluster, COUNT(*) n FROM questions WHERE exam_date < ? "
        "GROUP BY topic_cluster", (month + "-01",)).fetchall()
    total = sum(r["n"] for r in rows) or 1
    return {r["topic_cluster"]: r["n"] / total for r in rows}


def _persist_dist(conn: sqlite3.Connection, month: str) -> dict[str, float]:
    d = actual_monthly_flat(conn, _prev_month(month))
    return d or {k: 1 / 8 for k in TOPIC_CLUSTERS}


def _seasonal_dist(conn: sqlite3.Connection, month: str) -> dict[str, float]:
    m_prev = _prev_month(month)
    prev_year = f"{int(m_prev[:4]) - 1}{m_prev[4:]}"
    rows = conn.execute(
        "SELECT topic_cluster, COUNT(*) n FROM questions WHERE exam_date >= ? AND exam_date < ? "
        "GROUP BY topic_cluster", (prev_year + "-01", _next_month(prev_year))).fetchall()
    total = sum(r["n"] for r in rows) or 1
    if not rows:
        return _marginal_dist(conn, month)
    return {r["topic_cluster"]: r["n"] / total for r in rows}


def _prev_month(month: str) -> str:
    y, m = int(month[:4]), int(month[5:7])
    y2, m2 = (y - 1, 12) if m == 1 else (y, m - 1)
    return f"{y2:04d}-{m2:02d}"
