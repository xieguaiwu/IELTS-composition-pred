"""月度报告生成（jinja2 + matplotlib + 可选 LLM 叙述）。

输出结构对齐 MODEL_MECHANISM §7。LLM 失败 → 纯模板（ARCHITECTURE §5 降级）。
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from ..config import Config
from .llm import narrate_report

TEMPLATE = """# IELTS 作文题目预测月报 · {{ month }}

> 生成时间：{{ generated_at }} ｜ 模型：{{ meta.model }} ｜ 数据截止：{{ meta.data_end or 'N/A' }}（训练样本 {{ meta.train_n }} 题）
{% if meta.degraded %}⚠️ 降级标记：{{ meta.degraded }}{% endif %}

## 1. 下月话题分布预测

| 类别 | 概率 | 90% CI | 环比 |
|------|-----:|--------|------|
{% for c, p in dist_table %}| {{ c }} | {{ "%.1f%%"|format(p*100) }} | {{ "%.1f%%"|format(ci[c][0]*100) }}–{{ "%.1f%%"|format(ci[c][1]*100) }} | {{ delta[c] }} |
{% endfor %}

## 2. 子话题升温榜 top-5

| 排名 | 子话题 | 升温分 | 近3月计数 | 趋势 t | 排名区间 |
|-----:|--------|-------:|---------:|-------:|---------|
{% for r in rising_table %}| {{ loop.index }} | {{ r.subtopic }} | {{ "%.3f"|format(r.score) }} | {{ r.recent_count }} | {{ "%.2f"|format(r.trend_t) }} | {{ r.rank_ci }} |
{% endfor %}

{% if llm_narrative %}
## 3. LLM 解读

{{ llm_narrative }}
{% endif %}

## 4. 题型分布（参考）

{% for qt, p in qtype_table %}- {{ qt }}: {{ "%.1f%%"|format(p*100) }}
{% endfor %}

## 5. 数据质量声明

- 本月新增：{{ quality.new }} 题 ｜ 月覆盖率：{{ "%.0f%%"|format(quality.coverage*100) }} ｜ 多源互证率：{{ "%.0f%%"|format(quality.multi_source*100) }}
- 数据截止日：{{ quality.data_cutoff }}

## 6. 回测成绩卡（近 {{ backtest_months }} 月滚动）

| 指标 | 值 |
|------|---:|
{% for k, v in backtest.items() %}| {{ k }} | {{ "%.4f"|format(v) }} |
{% endfor %}

## 7. 免责声明

{{ disclaimer }}
"""


def generate_report(cfg: Config, month: str, prediction,
                    backtest_agg: dict, quality: dict,
                    qtype_dist: dict | None = None) -> Path:
    """生成 reports/YYYY-MM.md + 分布图。返回报告路径。"""
    from jinja2 import Template

    cfg.ensure_dirs()
    meta = prediction.meta or {}
    dist = prediction.dist
    ci = prediction.ci or {k: (0, 0) for k in dist}
    prev = meta.get("prev_dist") or {}
    delta = {}
    for c, p in dist.items():
        d = p - prev.get(c, 0.0)
        delta[c] = f"+{d*100:.1f}pp" if d > 0 else f"{d*100:.1f}pp"

    dist_table = sorted(dist.items(), key=lambda kv: -kv[1])
    rising_table = [
        {"subtopic": r.subtopic, "score": r.score, "recent_count": r.recent_count,
         "trend_t": r.trend_t,
         "rank_ci": str(meta.get("rank_ci", {}).get(r.subtopic, "-"))}
        for r in prediction.rising
    ]
    qtype = qtype_dist or {}
    qtype_table = sorted(qtype.items(), key=lambda kv: -kv[1])

    # LLM 叙述（可选，失败自动省略）
    llm_narrative = None
    llm_cfg = cfg.section("llm")
    if llm_cfg.get("provider"):
        data_for_llm = {"month": month, "dist": dist, "rising": rising_table,
                        "backtest": backtest_agg, "quality": quality}
        llm_narrative = narrate_report(llm_cfg, data_for_llm)

    tmpl = Template(TEMPLATE)
    md = tmpl.render(
        month=month,
        generated_at=pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"),
        meta=meta, dist_table=dist_table, ci=ci, delta=delta,
        rising_table=rising_table, llm_narrative=llm_narrative,
        qtype_table=qtype_table,
        quality=quality, backtest=backtest_agg,
        backtest_months=len(backtest_agg) and "-",
        disclaimer=cfg.section("report").get("disclaimer", ""),
    )
    out = cfg.reports_dir / f"{month}.md"
    out.write_text(md, encoding="utf-8")
    _plot_dist(cfg, month, dist, ci)
    return out


def _plot_dist(cfg: Config, month: str, dist: dict, ci: dict) -> None:
    labels = list(dist.keys())
    vals = [dist[k] * 100 for k in labels]
    errs = [[(vals[i] - ci[k][0] * 100) if k in ci else 0,
             (ci[k][1] * 100 - vals[i]) if k in ci else 0] for i, k in enumerate(labels)]
    fig, ax = plt.subplots(figsize=(10, 5))
    ax.bar(labels, vals, yerr=list(zip(*errs)) if errs else None,
           capsize=4, color="#4c72b0")
    ax.set_ylabel("概率 (%)")
    ax.set_title(f"IELTS Writing Task 2 话题分布预测 · {month}")
    ax.set_ylim(0, max(vals) * 1.3 + 5)
    fig.tight_layout()
    fig.savefig(cfg.reports_dir / f"{month}_dist.png", dpi=130)
    plt.close(fig)


def quality_metrics(cfg: Config, conn) -> dict:
    """数据质量度量（MODEL_MECHANISM §2.5）。"""
    rows = conn.execute("SELECT COUNT(*) n, MIN(exam_date) d0, MAX(exam_date) d1 FROM questions").fetchone()
    n = rows["n"] or 0
    multi = conn.execute(
        "SELECT COUNT(*) n FROM questions WHERE json_array_length(source) >= 2").fetchone()["n"]
    # 月覆盖率：中国笔试口径 ~40 场/年 → 有题月份/应有月份
    months = conn.execute("SELECT DISTINCT substr(exam_date,1,7) m FROM questions").fetchall()
    if n and rows["d0"]:
        import math
        d0 = pd.Timestamp(rows["d0"]); d1 = pd.Timestamp(rows["d1"])
        expected = max((d1.year - d0.year) * 12 + d1.month - d0.month + 1, 1)
        coverage = len(months) / expected
    else:
        coverage = 0.0
    return {
        "new": n,
        "coverage": coverage,
        "multi_source": multi / n if n else 0.0,
        "data_cutoff": rows["d1"] or "N/A",
        "total": n,
    }
