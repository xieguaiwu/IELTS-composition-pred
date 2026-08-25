"""R0/R1/R2 模型测试（合成数据，端到端）。"""
import numpy as np
import pandas as pd
import pytest

from ielts.collector.synth import SynthAdapter
from ielts.models.r0 import R0Model
from ielts.models.r1 import R1Model
from ielts.models.r2 import R2Model
from ielts.pipeline.annotate import l1_classify, l1_subtopic
from ielts.pipeline.clean import clean_raw
from ielts.taxonomy import PRIOR_MARGINAL, TOPIC_CLUSTERS


@pytest.fixture(scope="module")
def questions_df():
    ad = SynthAdapter(n_months=48, per_month=(4, 6), start="2021-01")
    rows = [clean_raw(r) for r in ad.fetch("2021-01-01", None)]
    df = pd.DataFrame(rows)
    # L1 标注（模拟标注阶段）
    df["topic_cluster"] = df["text_en"].apply(l1_classify).fillna("OTHER")
    df["subtopic"] = df["text_en"].apply(l1_subtopic)
    return df


def test_r0_dist_valid(questions_df):
    m = R0Model()
    m.fit(questions_df[questions_df["exam_date"] < "2025-01-01"])
    p = m.predict("2025-01")
    assert abs(sum(p.dist.values()) - 1.0) < 1e-6
    assert set(p.dist.keys()) == set(TOPIC_CLUSTERS)
    # 先验注入：EDU 应显著
    assert p.dist["EDU"] > 0.1
    assert all(lo <= hi for lo, hi in p.ci.values())


def test_r0_prior_influence(questions_df):
    """合成数据按先验采样 → EDU/TECH_SOC 概率最高。"""
    m = R0Model()
    m.fit(questions_df[questions_df["exam_date"] < "2025-01-01"])
    p = m.predict("2025-01")
    top = max(p.dist, key=p.dist.get)
    assert top in ("EDU", "TECH_SOC", "ENV", "GOV_ECON", "WORK")  # 先验大簇


def test_r1_rising_structure(questions_df):
    m = R1Model(min_recent_count=1)  # 合成数据稀疏，放宽门槛验证机制
    m.fit(questions_df[questions_df["exam_date"] < "2025-01-01"])
    p = m.predict("2025-01")
    assert len(p.rising) <= 5
    assert len(p.rising) > 0
    scores = [r.score for r in p.rising]
    assert scores == sorted(scores, reverse=True)
    for r in p.rising:
        assert r.recent_count >= 1
        assert r.subtopic


def test_r2_degrades_without_signals(questions_df):
    """无信号 → 与 R1 等价（降级）。"""
    m1 = R1Model()
    m1.fit(questions_df[questions_df["exam_date"] < "2025-01-01"])
    m2 = R2Model()
    m2.fit(questions_df[questions_df["exam_date"] < "2025-01-01"], signals=None)
    p1, p2 = m1.predict("2025-01"), m2.predict("2025-01")
    assert p1.dist == p2.dist
    assert "degraded" in p2.meta


def test_r2_with_signals(questions_df):
    """合成信号存在 → 正常融合（不崩）。"""
    months = pd.date_range("2023-01", "2024-12", freq="ME").strftime("%Y-%m")
    sig = pd.DataFrame({
        "keyword": ["generative ai"] * len(months),
        "month": months,
        "value": np.sin(np.arange(len(months))) * 30 + 50,
        "pulled_at": ["2025-01-01T00:00:00"] * len(months),
        "snapshot_id": ["snap1"] * len(months),
    })
    m = R2Model()
    df = questions_df[questions_df["exam_date"] < "2025-01-01"]
    m.fit(df, sig)
    p = m.predict("2025-01")
    assert abs(sum(p.dist.values()) - 1.0) < 1e-6
