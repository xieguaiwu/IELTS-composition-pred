"""R0 统计基线：Dirichlet 平滑滚动频率 + 长期边际混合 + 题型条件分布。

公式见 MODEL_MECHANISM §4.1。
"""
from __future__ import annotations

from collections import Counter

import numpy as np
import pandas as pd

from ..taxonomy import PRIOR_MARGINAL, QTYPES, TOPIC_CLUSTERS
from .base import Prediction, RisingItem


class R0Model:
    name = "r0"

    def __init__(self, alpha: float = 20.0, lambda_mix: float = 0.15,
                 beta_qtype: float = 10.0, window_months: int = 24,
                 n_bootstrap: int = 1000, seed: int = 42):
        self.alpha = alpha
        self.lambda_mix = lambda_mix
        self.beta_qtype = beta_qtype
        self.window_months = window_months
        self.n_bootstrap = n_bootstrap
        self.seed = seed
        self._questions: pd.DataFrame | None = None
        self._prior = np.array([PRIOR_MARGINAL[c] for c in TOPIC_CLUSTERS])

    def fit(self, questions: pd.DataFrame, signals: pd.DataFrame | None = None) -> None:
        self._questions = questions.copy()
        # 十年全局边际（数据驱动 + 调研先验混合）
        if len(questions):
            counts = Counter(questions["topic_cluster"])
            total = sum(counts.values())
            emp = np.array([counts.get(c, 0) / total for c in TOPIC_CLUSTERS])
            self._prior = 0.5 * emp + 0.5 * self._prior

    def predict(self, month: str) -> Prediction:
        q = self._questions
        assert q is not None, "fit() first"
        y, m = int(month[:4]), int(month[5:7])
        # 训练窗：过去 window_months 个月（不含 month）
        end = pd.Timestamp(year=y, month=m, day=1) - pd.Timedelta(days=1)
        start = end - pd.DateOffset(months=self.window_months - 1)
        q = q[(q["exam_date"] >= start.strftime("%Y-%m-%d"))
              & (q["exam_date"] < f"{month}-01")].copy()
        q["ym"] = q["exam_date"].str[:7]

        # (a) Dirichlet 平滑
        n_k = np.array([(q["topic_cluster"] == c).sum() for c in TOPIC_CLUSTERS], dtype=float)
        n_total = n_k.sum()
        if n_total == 0:
            p_hat = self._prior.copy()
        else:
            p_hat = (n_k + self.alpha * self._prior) / (n_total + self.alpha)
        # 指数混合
        p_final = (1 - self.lambda_mix) * p_hat + self.lambda_mix * self._prior
        p_final = p_final / p_final.sum()
        dist = {c: float(p) for c, p in zip(TOPIC_CLUSTERS, p_final)}

        # (b) 题型条件分布
        qtype_dist = self._qtype_conditional(q)

        # 90% CI（bootstrap 按月重采样）
        ci = self._bootstrap_ci(q)

        return Prediction(dist=dist, rising=[], ci=ci, qtype_dist=qtype_dist,
                          meta={"model": "r0", "data_end": q["exam_date"].max() if len(q) else None,
                                "train_n": int(len(q)), "degraded": bool(len(q) == 0)})

    def _qtype_conditional(self, q: pd.DataFrame) -> dict[str, float]:
        # 全局 qtype 边际（文档：题型十年稳定，平滑频率即可）
        counts = Counter(q["qtype"]) if len(q) else Counter()
        total = sum(counts.values()) + self.beta_qtype * len(QTYPES)
        return {qt: (counts.get(qt, 0) + self.beta_qtype) / total for qt in QTYPES}

    def _bootstrap_ci(self, q: pd.DataFrame) -> dict[str, tuple[float, float]]:
        rng = np.random.default_rng(self.seed)
        months = sorted(q["ym"].unique()) if len(q) else []
        dists = []
        for _ in range(min(self.n_bootstrap, 500)):
            if not months:
                dists.append(self._prior)
                continue
            sampled = q[q["ym"].isin(rng.choice(months, size=len(months), replace=True))]
            n_k = np.array([(sampled["topic_cluster"] == c).sum() for c in TOPIC_CLUSTERS], dtype=float)
            n_total = n_k.sum()
            p = (n_k + self.alpha * self._prior) / (n_total + self.alpha) if n_total else self._prior
            p = (1 - self.lambda_mix) * p + self.lambda_mix * self._prior
            dists.append(p / p.sum())
        dists = np.array(dists)
        ci = {}
        for i, c in enumerate(TOPIC_CLUSTERS):
            lo, hi = np.percentile(dists[:, i], [5, 95])
            ci[c] = (float(lo), float(hi))
        return ci
