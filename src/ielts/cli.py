"""CLI 入口（ARCHITECTURE §4.4）：

    ielts collect  [--source NAME] [--since DATE]
    ielts annotate [--since DATE]
    ielts signals pull
    ielts backtest --route r0 --from 2024-01 --to 2025-12
    ielts report   --month 2026-09 [--route r2]
    ielts quality
"""
from __future__ import annotations

import importlib
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import click
import pandas as pd

from . import __version__
from .config import load_config
from .db import init_db
from .taxonomy import seed_taxonomy


def _cfg() -> object:
    from .config import load_config
    return load_config()


@click.group()
@click.version_option(__version__)
def main() -> None:
    """IELTS 作文题目预测系统 (R0-R3)。"""


@main.command()
@click.option("--source", default=None, help="只采集指定源（sources.yaml 的 name）")
@click.option("--since", default="2021-01-01", help="起始日期 YYYY-MM-DD")
@click.option("--synth", is_flag=True, help="使用合成数据源（测试/演示）")
def collect(source: str | None, since: str, synth: bool) -> None:
    """采集 → 清洗 → 入库 → 标注（全管道）。"""
    cfg = _cfg()
    conn = init_db(cfg.db_path)
    seed_taxonomy(conn)
    cfg.ensure_dirs()

    from .collector.base import SourceError
    from .pipeline.clean import clean_raw

    adapters = []
    if synth:
        from .collector.synth import SynthAdapter
        adapters.append(("synth", SynthAdapter(start="2021-01")))
    else:
        for s in cfg.sources:
            if source and s["name"] != source:
                continue
            if not source and not s.get("enabled", True):
                continue  # 仅默认全量时尊重 enabled；--source 显式指定则强制执行
            try:
                mod_name, cls_name = s["adapter"].rsplit(".", 1)
                mod = importlib.import_module(mod_name)
                cls = getattr(mod, cls_name)
                # 源配置透传给适配器构造函数（如 max_pages）
                init_vars = set(cls.__init__.__code__.co_varnames)
                kwargs = {k: v for k, v in s.items()
                          if k not in ("name", "enabled", "schedule", "adapter")
                          and k in init_vars}
                adapters.append((s["name"], cls(**kwargs)))
            except Exception as e:
                click.echo(f"⚠️ 源 {s['name']} 加载失败: {e}", err=True)

    total_new, total_skip = 0, 0
    import json as _json
    for name, adapter in adapters:
        try:
            raw_items = adapter.fetch(since, cfg.raw_dir)
        except SourceError as e:
            click.echo(f"⚠️ 源 {name} 抓取失败（跳过，不影响其他源）: {e}", err=True)
            continue
        new, dup = 0, 0
        for rq in raw_items:
            row = clean_raw(rq)
            if row["task"] != "T2":
                continue  # 本系统只做 Task 2（README §7）
            exists = conn.execute("SELECT 1 FROM questions WHERE qid=?", (row["qid"],)).fetchone()
            if exists:
                dup += 1
                continue
            # 多源合并：同一 qid 已存在 → 合并 source
            old = conn.execute("SELECT source FROM questions WHERE qid=?", (row["qid"],)).fetchone()
            if old:
                import json
                srcs = json.loads(old["source"])
                if row["source"] not in srcs:
                    srcs.append(row["source"])
                    conn.execute("UPDATE questions SET source=? WHERE qid=?",
                                 (json.dumps(srcs), row["qid"]))
                dup += 1
                continue
            conn.execute(
                "INSERT INTO questions(qid, exam_date, date_precision, region, module, task, "
                "qtype, topic_cluster, subtopic, text_en, text_orig, source, source_url, "
                "recall_quality, annotated_by, collected_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (row["qid"], row["exam_date"], row["date_precision"], row["region"],
                 row["module"], row["task"], row["qtype"], row["topic_cluster"],
                 row["subtopic"], row["text_en"], row["text_orig"],
                 _json.dumps([row["source"]]), row["source_url"], row["recall_quality"],
                 row["annotated_by"], row["collected_at"]))
            new += 1
        conn.commit()
        total_new += new
        total_skip += dup
        click.echo(f"✅ {name}: 新增 {new} 题, 跳过重复 {dup} 题")

    # 标注
    from .pipeline.annotate import annotate_batch
    stats = annotate_batch(conn, use_l3=False)
    click.echo(f"标注: {stats}")
    n = conn.execute("SELECT COUNT(*) n FROM questions").fetchone()["n"]
    click.echo(f"题库总计: {n} 题（本次新增 {total_new}, 重复 {total_skip}）")


@main.command()
@click.option("--use-l3", is_flag=True, help="启用 LLM 标注（需配置 provider + API key）")
def annotate(use_l3: bool) -> None:
    """对未标注题目执行标注流水线（L1→L2→L3）。"""
    cfg = _cfg()
    conn = init_db(cfg.db_path)
    from .pipeline.annotate import annotate_batch
    stats = annotate_batch(conn, cfg_llm=cfg.section("llm") if use_l3 else None,
                           use_l3=use_l3)
    click.echo(f"标注完成: {stats}")


@main.command("signals")
@click.argument("action", type=click.Choice(["pull"]))
def signals_cmd(action: str) -> None:
    """外部信号：Trends 拉取 + 存档快照（失败自动降级，不阻断）。"""
    cfg = _cfg()
    conn = init_db(cfg.db_path)
    from .signals.trends import pull_signals
    stats = pull_signals(cfg, conn)
    if not stats:
        click.echo("⚠️ Trends 拉取失败或配额受限（R2 将自动降级为 R1）")
    else:
        click.echo(f"✅ 信号已存档: {len(stats)} 个关键词, 共 {sum(stats.values())} 个月值")


@main.command()
@click.option("--route", default="r1", help="模型路线 r0/r1/r2")
@click.option("--from", "from_", default=None, help="评估起始月 YYYY-MM")
@click.option("--to", default=None, help="评估结束月 YYYY-MM")
@click.option("--show", is_flag=True, help="打印逐月结果")
def backtest(route: str, from_: str | None, to: str | None, show: bool) -> None:
    """Walk-forward 回测 + 基线对照。"""
    cfg = _cfg()
    conn = init_db(cfg.db_path)
    bt = cfg.section("backtest")
    from_ = from_ or bt.get("eval_start", "2024-01")
    to = to or bt.get("eval_end", "2025-12")

    from .eval.backtest import _month_range, backtest_against_baselines, run_backtest
    months = _month_range(from_, to)

    model = _load_model(route)
    if model is None:
        click.echo(f"❌ 模型 {route} 未注册", err=True)
        sys.exit(1)

    click.echo(f"回测 {route} · {from_} → {to} ({len(months)} 个月)")
    result = run_backtest(conn, model, months)
    agg = result["aggregate"]
    click.echo(f"模型 {route}: " + " | ".join(f"{k}={v:.4f}" for k, v in agg.items()))

    click.echo("\n基线对照:")
    bases = backtest_against_baselines(conn, months)
    for name, vals in bases.items():
        click.echo(f"  {name}: " + " | ".join(f"{k}={v:.4f}" for k, v in vals.items() if k in ("top1", "top3", "kl", "brier")))
    if show:
        for row in result["by_month"]:
            click.echo(f"  {row.get('month')}: " + " | ".join(
                f"{k}={v:.3f}" for k, v in row.items() if isinstance(v, float)))


@main.command()
@click.option("--month", default=None, help="报告月 YYYY-MM（默认下一月）")
@click.option("--route", default="r1")
def report(month: str | None, route: str) -> None:
    """生成月度趋势报告。"""
    cfg = _cfg()
    conn = init_db(cfg.db_path)
    bt = cfg.section("backtest")
    if month is None:
        today = pd.Timestamp.now()
        month = (today.replace(day=1) + pd.DateOffset(months=1)).strftime("%Y-%m")

    model = _load_model(route)
    if model is None:
        click.echo(f"❌ 模型 {route} 未注册", err=True)
        sys.exit(1)

    # fit：全部历史（截止当月）
    df = pd.read_sql_query("SELECT * FROM questions WHERE exam_date < ?",
                           conn, params=(month + "-01",))
    sig = None
    if route == "r2":
        from .eval.backtest import load_snapshot_signals
        sig = load_snapshot_signals(conn, month)
    model.fit(df, sig)
    pred = model.predict(month)

    # 上期分布（环比）
    from .eval.backtest import _month_range, _prev_month, actual_monthly_flat, run_backtest
    pred.meta["prev_dist"] = actual_monthly_flat(conn, _prev_month(month))

    # 回测成绩卡
    months = _month_range(bt.get("eval_start", "2024-01"), _prev_month(month))[-12:]
    from .eval.backtest import run_backtest
    bt_result = run_backtest(conn, _load_model(route), months)

    from .report.render import generate_report, quality_metrics
    quality = quality_metrics(cfg, conn)
    out = generate_report(cfg, month, pred, bt_result["aggregate"], quality,
                          qtype_dist=pred.qtype_dist)
    click.echo(f"✅ 报告已生成: {out}")


@main.command("tomorrow")
@click.option("--date", default=None, help="目标考试日 YYYY-MM-DD（默认明天）")
@click.option("--no-llm", is_flag=True, help="跳过 LLM 叙述（纯统计）")
def tomorrow(date: str | None, no_llm: bool) -> None:
    """明日作文题目预判：统计趋势 + LLM 综合（诚实声明，非押题）。"""
    cfg = _cfg()
    conn = init_db(cfg.db_path)
    from datetime import date as _date, timedelta
    target = _date.fromisoformat(date) if date else _date.today() + timedelta(days=1)
    tm = target.strftime("%Y-%m")

    df = pd.read_sql_query(
        "SELECT exam_date, topic_cluster, subtopic, qtype, text_en FROM questions "
        "WHERE exam_date < ?", conn, params=(target.strftime("%Y-%m-%d"),))
    if df.empty:
        click.echo("❌ 题库为空，先运行 ielts collect")
        return

    # 1) 近期分布（R0 内核）
    from .models.r0 import R0Model
    r0 = R0Model()
    r0.fit(df)
    pred = r0.predict(tm)

    # 2) 升温榜（放宽门槛适配小数据）
    from .models.r1 import R1Model
    r1 = R1Model(min_recent_count=1)
    r1.fit(df)
    r1p = r1.predict(tm)

    # 3) 季节参考（历史同月）
    season = {}
    sm = target.strftime("%m")
    sdf = df[df["exam_date"].str[5:7] == sm]
    if len(sdf) >= 5:
        from collections import Counter
        c = Counter(sdf["topic_cluster"])
        tot = sum(c.values())
        season = {k: v / tot for k, v in c.items()}

    # 4) 题型
    from collections import Counter as _C
    qt = _C(df["qtype"])
    qtotal = sum(qt.values()) or 1
    qtype_dist = {k: v / qtotal for k, v in qt.items()}

    # 5) 输出
    now = pd.Timestamp.now().strftime("%Y-%m-%d %H:%M")
    lines = [
        f"# 明日 IELTS Writing Task 2 预判 · {target.isoformat()} ({target.strftime('%A')})",
        "",
        f"> 生成：{now} ｜ 数据截止：{df['exam_date'].max()} ｜ 样本：{len(df)} 题 ｜ 模型：r0+r1 ｜ LLM：{'开' if not no_llm and cfg.section('llm').get('provider') else '关'}",
        "",
        "> ⚠️ 诚实声明：以下为统计趋势估计（基于考生回忆的非官方数据），非押题承诺。机考每日均有场次，纸笔考试在周六。",
        "",
        "## 话题类别概率（近期趋势）",
        "",
        "| 类别 | 概率 | 90% CI |",
        "|------|-----:|--------|",
    ]
    for c, p in sorted(pred.dist.items(), key=lambda kv: -kv[1]):
        lo, hi = pred.ci.get(c, (0, 0))
        lines.append(f"| {c} | {p*100:.1f}% | {lo*100:.1f}%–{hi*100:.1f}% |")
    lines += ["", "## 子话题升温榜（近 3 月活跃）", ""]
    if r1p.rising:
        lines.append("| 排名 | 子话题 | 升温分 | 近3月计数 |")
        lines.append("|-----:|--------|-------:|---------:|")
        for i, r in enumerate(r1p.rising, 1):
            lines.append(f"| {i} | {r.subtopic} | {r.score:.3f} | {r.recent_count} |")
    else:
        lines.append("_近期无活跃子话题（数据稀疏，升温榜未达门槛）_")
    lines += ["", "## 题型分布", ""]
    for qt_, p in sorted(qtype_dist.items(), key=lambda kv: -kv[1])[:4]:
        lines.append(f"- {qt_}: {p*100:.1f}%")
    if season:
        lines += ["", "## 历史同月参考", ""]
        for c, p in sorted(season.items(), key=lambda kv: -kv[1])[:3]:
            lines.append(f"- {c}: {p*100:.1f}%")

    # LLM 叙述
    if not no_llm and cfg.section("llm").get("provider"):
        data = {"date": target.isoformat(), "dist": pred.dist,
                "rising": [{"subtopic": r.subtopic, "score": round(r.score, 3),
                             "recent_count": r.recent_count} for r in r1p.rising],
                "qtype": qtype_dist, "n": len(df)}
        from .report.llm import narrate_report
        txt = narrate_report(cfg.section("llm"), data)
        if txt:
            lines += ["", "## LLM 综合解读", "", txt]

    click.echo("\n".join(lines))


@main.command()
def quality() -> None:
    """数据质量报告。"""
    cfg = _cfg()
    conn = init_db(cfg.db_path)
    from .report.render import quality_metrics
    q = quality_metrics(cfg, conn)
    for k, v in q.items():
        click.echo(f"  {k}: {v}")


@main.command("clusters")
def build_clusters() -> None:
    """R1 聚类增强：embedding → UMAP → HDBSCAN（数据 ≥1500 题时启用）。"""
    cfg = _cfg()
    conn = init_db(cfg.db_path)
    n = conn.execute("SELECT COUNT(*) n FROM questions").fetchone()["n"]
    if n < 1500:
        click.echo(f"题库 {n} 题 < 1500，聚类暂不启用（MODEL_MECHANISM §4.2a 数据需求）")
        return
    df = pd.read_sql_query("SELECT qid, text_en, topic_cluster FROM questions", conn)
    texts = df["text_en"].tolist()
    model_name = cfg.section("embedding").get("model")
    cache = cfg.features_dir / f"embeddings-{model_name.split('/')[-1]}.parquet"
    from .features.monthly import embed_texts
    vecs = embed_texts(texts, model_name, cache_path=cache)
    click.echo(f"embedding: {vecs.shape}")
    try:
        import hdbscan
        import umap
    except ImportError:
        click.echo("⚠️ 需要 umap-learn + hdbscan（pip install umap-learn hdbscan）")
        return
    red = umap.UMAP(n_neighbors=15, n_components=10, metric="cosine",
                    random_state=42).fit_transform(vecs)
    cl = hdbscan.HDBSCAN(min_cluster_size=8, metric="euclidean").fit(red)
    n_clusters = len(set(cl.labels_)) - (1 if -1 in cl.labels_ else 0)
    click.echo(f"聚类: {n_clusters} 个簇（噪声 {int((cl.labels_ == -1).sum())} 题）")


def _load_model(route: str):
    """从 models.yaml 注册表加载模型实例。"""
    cfg = _cfg()
    entry = next((m for m in cfg.models if m["name"] == route and m.get("enabled", True)), None)
    if entry is None:
        return None
    mod_name, cls_name = entry["class"].rsplit(".", 1)
    mod = importlib.import_module(mod_name)
    cls = getattr(mod, cls_name)
    params = cfg.section(route)
    return cls(**{k: v for k, v in params.items()
                  if k in cls.__init__.__code__.co_varnames})


if __name__ == "__main__":
    main()
