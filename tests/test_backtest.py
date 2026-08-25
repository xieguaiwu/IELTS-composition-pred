"""回测框架测试：walk-forward + 基线 + 指标。"""
import sqlite3

import numpy as np
import pandas as pd
import pytest

from ielts.collector.synth import SynthAdapter
from ielts.db import SCHEMA
from ielts.eval.backtest import (actual_monthly, backtest_against_baselines,
                                 kl_div, load_snapshot_signals, metrics_for,
                                 run_backtest)
from ielts.models.r0 import R0Model
from ielts.models.r1 import R1Model
from ielts.pipeline.annotate import l1_classify
from ielts.pipeline.clean import clean_raw


@pytest.fixture(scope="module")
def conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    ad = SynthAdapter(n_months=48, per_month=(4, 6), start="2021-01")
    for r in ad.fetch("2021-01-01", None):
        row = clean_raw(r)
        row["topic_cluster"] = l1_classify(row["text_en"]) or "OTHER"
        row["subtopic"] = None
        conn.execute(
            "INSERT OR IGNORE INTO questions(qid, exam_date, date_precision, region, module, task, "
            "qtype, topic_cluster, subtopic, text_en, text_orig, source, source_url, "
            "recall_quality, annotated_by, collected_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (row["qid"], row["exam_date"], row["date_precision"], row["region"],
             row["module"], row["task"], row["qtype"], row["topic_cluster"],
             row["subtopic"], row["text_en"], row["text_orig"], row["source"],
             row["source_url"], row["recall_quality"], row["annotated_by"],
             row["collected_at"]))
    conn.commit()
    return conn


def test_metrics_for():
    pred = {"EDU": 0.5, "TECH_SOC": 0.2, "ENV": 0.1, "HEALTH": 0.1,
            "GOV_ECON": 0.05, "CRIME": 0.02, "WORK": 0.02, "OTHER": 0.01}
    actual = {"EDU": 0.6, "TECH_SOC": 0.1, "ENV": 0.1, "HEALTH": 0.05,
              "GOV_ECON": 0.05, "CRIME": 0.03, "WORK": 0.05, "OTHER": 0.02}
    mt = metrics_for(pred, actual)
    assert mt["top1"] == 1.0
    assert 0 <= mt["brier"] <= 0.11  # K=8 范围 [0, 0.109]
    assert mt["kl"] >= 0


def test_kl_div():
    p = np.array([0.5, 0.5])
    assert kl_div(p, p) == pytest.approx(0.0, abs=1e-9)


def test_run_backtest_r0(conn):
    months = ["2024-01", "2024-02", "2024-03"]
    res = run_backtest(conn, R0Model(), months)
    assert len(res["by_month"]) == 3
    agg = res["aggregate"]
    assert "top1" in agg and "kl" in agg
    assert 0 <= agg["top1"] <= 1


def test_run_backtest_r1(conn):
    months = ["2024-01", "2024-02", "2024-03"]
    res = run_backtest(conn, R1Model(), months)
    assert "p_at5" not in res["aggregate"] or res["aggregate"]["p_at5"] >= 0
    # predictions 已落盘
    n = conn.execute("SELECT COUNT(*) n FROM predictions").fetchone()["n"]
    assert n >= 3


def test_backtest_baselines(conn):
    months = ["2024-01", "2024-02", "2024-03"]
    bases = backtest_against_baselines(conn, months)
    assert set(bases) == {"B1_uniform", "B2_marginal", "B3_persistence", "B4_seasonal"}
    for v in bases.values():
        assert 0 <= v["top1"] <= 1


def test_actual_monthly(conn):
    d = actual_monthly(conn, "2024-01")
    assert d and abs(sum(d.values()) - 1.0) < 1e-9


def test_snapshot_signals(conn):
    conn.execute(
        "INSERT INTO signals(keyword, month, value, pulled_at, snapshot_id) "
        "VALUES('ai', '2024-01', 50, '2025-01-01T00:00:00', 's1')")
    conn.execute(
        "INSERT INTO signals(keyword, month, value, pulled_at, snapshot_id) "
        "VALUES('ai', '2024-02', 60, '2025-01-01T00:00:00', 's1')")
    conn.commit()
    sig = load_snapshot_signals(conn, "2024-03")   # 2024-03 时点尚无快照
    assert sig is None
    sig = load_snapshot_signals(conn, "2025-02")   # 快照已存在
    assert sig is not None and len(sig) == 2
