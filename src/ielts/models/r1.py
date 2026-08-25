"""R1 子话题雷达：embedding 聚类（可选）+ 时序升温检测。

公式见 MODEL_MECHANISM §4.2。
升温分 r_i = 0.4·z_i(Poisson 突发) + 0.4·τ_i(趋势 t) + 0.2·MK_i(稳健趋势)。
"""
from __future__ import annotations

import warnings
from collections import Counter

import numpy as np
import pandas as pd
from scipy import stats as sps

from ..taxonomy import TOPIC_CLUSTERS
from .base import Prediction, RisingItem
from .r0 import R0Model

# 主路径不依赖聚类：子话题 = L1 规则词表（subtopic 字段）
# 聚类增强在数据量 ≥1500 题时由 cli 触发 build_clusters()（§4.2a）


class R1Model:
    name = "r1"

    def __init__(self, ewma_halflife: int = 6, trend_window: int = 24,
                 topk: int = 5, min_recent_count: int = 3,
                 w_z: float = 0.4, w_tau: float = 0.4, w_mk: float = 0.2,
                 n_bootstrap: int = 200, seed: int = 42):
        self.ewma_halflife = ewma_halflife
        self.trend_window = trend_window
        self.topk = topk
        self.min_recent_count = min_recent_count
        self.w_z, self.w_tau, self.w_mk = w_z, w_tau, w_mk
        self.n_bootstrap = n_bootstrap
        self.seed = seed
        self._questions: pd.DataFrame | None = None
        self._r0 = R0Model()

    def fit(self, questions: pd.DataFrame, signals: pd.DataFrame | None = None) -> None:
        self._questions = questions.copy()
        self._r0.fit(self._questions)

    def predict(self, month: str) -> Prediction:
        q = self._questions
        assert q is not None, "fit() first"
        # 截止数据（不含 month）
        q = q[q["exam_date"] < f"{month}-01"].copy()
        q["ym"] = q["exam_date"].str[:7]
        months = sorted(q["ym"].unique())

        # 1) 子话题月计数序列
        series: dict[str, dict[str, int]] = {}
        for r in q.itertuples():
            s = r.subtopic
            if not s or pd.isna(s):
                continue
            series.setdefault(s, {})
            series[s][r.ym] = series[s].get(r.ym, 0) + 1

        # 2) 升温分
        rising: list[RisingItem] = []
        for sub, counts in series.items():
            # 近 3 月计数（过滤小样本噪声，§4.2b 准入门槛）
            recent3 = sum(counts.get(m, 0) for m in months[-3:])
            if recent3 < self.min_recent_count:
                continue
            z = self._poisson_z(counts, months)
            tau = self._trend_t(counts, months)
            mk = self._mann_kendall(counts, months)
            if np.isnan(z): z = 0.0
            if np.isnan(tau): tau = 0.0
            if np.isnan(mk): mk = 0.0
            r_i = self.w_z * z + self.w_tau * tau + self.w_mk * mk
            rising.append(RisingItem(
                subtopic=sub, score=float(r_i), recent_count=int(recent3),
                trend_t=float(tau),
                evidence={"z": float(z), "mk": float(mk),
                          "counts": {m: counts.get(m, 0) for m in months[-6:]}},
            ))
        rising.sort(key=lambda x: x.score, reverse=True)
        rising = rising[: self.topk]

        # 3) 类别分布 = R0 内核
        r0_pred = self._r0.predict(month)

        # 4) 升温榜排名区间（bootstrap）
        rank_ci = self._bootstrap_rank_ci(rising, q)

        meta = {"model": "r1", "data_end": q["exam_date"].max() if len(q) else None,
                "train_n": int(len(q)), "n_subtopics": len(series),
                "rank_ci": rank_ci}
        return Prediction(dist=r0_pred.dist, rising=rising, ci=r0_pred.ci,
                          qtype_dist=r0_pred.qtype_dist, meta=meta)

    # ---- 信号 ----

    def _poisson_z(self, counts: dict[str, int], months: list[str]) -> float:
        """(n_t − μ̂(t−1)) / √(μ̂(t−1)+1)，μ̂ = EWMA（半衰期 halflife 月）。"""
        decay = 0.5 ** (1 / self.ewma_halflife)
        mu: float | None = None
        for m in months:
            n = counts.get(m, 0)
            if mu is None:
                mu = n
            else:
                mu = decay * mu + (1 - decay) * n
        if mu is None or mu <= 0:
            return 0.0
        last = counts.get(months[-1], 0) if months else 0
        return (last - mu) / np.sqrt(mu + 1)

    def _trend_t(self, counts: dict[str, int], months: list[str]) -> float:
        """24 月窗 Theil-Sen 斜率 t 统计量。"""
        win = months[-self.trend_window:]
        if len(win) < 6:
            return 0.0
        y = np.array([counts.get(m, 0) for m in win], dtype=float)
        x = np.arange(len(y))
        # Theil-Sen 斜率 + 显著性（对斜率做符号检验 → 近正态 z）
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            res = sps.theilslopes(y, x)
        slope = res[0]
        # 用 Kendall τ 的 z 值作为显著性代理（稳健，非参数）
        tau, p = sps.kendalltau(x, y)
        z = sps.norm.ppf(1 - p / 2) * np.sign(tau) if p > 0 else 0.0
        return float(z) if slope != 0 else 0.0

    def _mann_kendall(self, counts: dict[str, int], months: list[str]) -> float:
        win = months[-self.trend_window:]
        if len(win) < 6:
            return 0.0
        y = np.array([counts.get(m, 0) for m in win], dtype=float)
        n = len(y)
        s = 0
        for i in range(n):
            for j in range(i + 1, n):
                s += np.sign(y[j] - y[i])
        var = n * (n - 1) * (2 * n + 5) / 18
        if var == 0:
            return 0.0
        z = (s - 1) / np.sqrt(var) if s > 0 else (s + 1) / np.sqrt(var) if s < 0 else 0.0
        return float(z)

    def _bootstrap_rank_ci(self, rising: list[RisingItem], q: pd.DataFrame) -> dict[str, list[int]]:
        """升温榜 bootstrap 排名区间（MODEL_MECHANISM §5.4）。"""
        rng = np.random.default_rng(self.seed)
        subs = [r.subtopic for r in rising]
        if not subs:
            return {}
        months = sorted(q["ym"].unique())
        if len(months) < 4:
            return {s: [i + 1, i + 1] for i, s in enumerate(subs)}
        ranks = {s: [] for s in subs}
        for _ in range(self.n_bootstrap):
            m_sample = rng.choice(months, size=len(months), replace=True)
            scores = {s: 0.0 for s in subs}
            for s in subs:
                counts = q[q["subtopic"] == s]
                cnt = {m: int((counts["ym"] == m).sum()) for m in m_sample}
                scores[s] = self._poisson_z(cnt, sorted(m_sample))
            order = sorted(subs, key=lambda s: -scores[s])
            for rank, s in enumerate(order, 1):
                ranks[s].append(rank)
        return {s: [int(np.percentile(rs, 5)), int(np.percentile(rs, 95))]
                for s, rs in ranks.items()}
