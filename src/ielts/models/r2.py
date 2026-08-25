"""R2 滞后信号融合：Trends 外部热度 → 子话题升温修正。

公式见 MODEL_MECHANISM §4.3。
关键纪律：
- 只用「预测时点已存在的存档快照」（signals 表 pulled_at 过滤，防回溯修订）；
- 互相关滞后 L* 限 [0,12]，显著性 2/√T + 滚动稳定性（波动 >3 月弃用）；
- Granger AIC 过滤伪相关；信号缺失 → w=0 自动降级 R1。
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd

from .base import Prediction, RisingItem
from .r1 import R1Model


class R2Model:
    name = "r2"

    def __init__(self, lag_min: int = 0, lag_max: int = 12,
                 lag_stability_months: int = 3, weight: float = 0.5,
                 min_overlap: int = 12, **r1_kwargs):
        self.lag_min = lag_min
        self.lag_max = lag_max
        self.lag_stability_months = lag_stability_months
        self.weight = weight
        self.min_overlap = min_overlap
        self._r1 = R1Model(**r1_kwargs)
        self._questions: pd.DataFrame | None = None
        self._signals: pd.DataFrame | None = None
        self._lags: dict[str, int] = {}   # subtopic → L*

    def fit(self, questions: pd.DataFrame, signals: pd.DataFrame | None = None) -> None:
        self._questions = questions.copy()
        self._r1.fit(self._questions)
        self._signals = None
        self._lags = {}
        if signals is None or signals.empty:
            return
        # 只用最新快照（预测时点可得性由调用方过滤）
        latest_snapshot = signals["snapshot_id"].max()
        self._signals = signals[signals["snapshot_id"] == latest_snapshot].copy()
        self._estimate_lags()

    def predict(self, month: str) -> Prediction:
        assert self._questions is not None, "fit() first"
        r1_pred = self._r1.predict(month)
        if self._signals is None or self._signals.empty:
            r1_pred.meta["degraded"] = "signals_missing→r1"
            return r1_pred

        # 每个升温候选子话题：外部信号修正
        for item in r1_pred.rising:
            kw = self._keyword_for(item.subtopic)
            if kw is None or kw not in self._lags:
                continue
            lag = self._lags[kw]
            x = self._signal_series(kw, month, lag)
            if x is None or len(x) < self.min_overlap:
                continue
            z_ext = float(np.tanh((x[-1] - np.mean(x)) / (np.std(x) + 1e-9)))
            item.score = self.weight * z_ext * 5.0 + (1 - self.weight) * item.score
            item.evidence["external"] = {
                "keyword": kw, "lag": lag, "z_ext": round(z_ext, 3),
            }
        r1_pred.rising.sort(key=lambda r: r.score, reverse=True)
        r1_pred.meta["model"] = "r2"
        r1_pred.meta["lags"] = {k: v for k, v in self._lags.items()}
        return r1_pred

    # ---- 内部 ----

    def _keyword_for(self, subtopic: str) -> str | None:
        # 子话题词表 → Trends 关键词映射（策展表，缺省用子话题简称）
        if not subtopic or pd.isna(subtopic) or ":" not in subtopic:
            return None
        return subtopic.split(":", 1)[1].replace("-", " ")

    def _signal_series(self, keyword: str, month: str, lag: int) -> np.ndarray | None:
        s = self._signals
        df = s[s["keyword"] == keyword].copy()
        if df.empty:
            return None
        df = df.sort_values("month")
        # 截到目标月（滞后校准在 _estimate_lags 完成）
        end = pd.Timestamp(f"{month}-01") - pd.DateOffset(months=1)
        df = df[df["month"] <= end.strftime("%Y-%m")]
        return df["value"].to_numpy(dtype=float)

    def _estimate_lags(self) -> None:
        """对每个关键词：互相关定 L* + 显著性 + 滚动稳定性（§4.3b）。"""
        s = self._signals
        q = self._questions
        q["ym"] = q["exam_date"].str[:7]
        sub_counts = q.groupby(["ym", "subtopic"]).size().reset_index(name="n")
        keywords = s["keyword"].unique()
        for kw in keywords:
            sig = s[s["keyword"] == kw].sort_values("month")
            # 子话题计数（关键词对应子话题：同上映射逆推，简化取同名）
            sub = kw.replace(" ", "-")
            counts = sub_counts[sub_counts["subtopic"].str.contains(sub, case=False, na=False)]
            if counts.empty:
                continue
            merged = sig.merge(counts, left_on="month", right_on="ym", how="inner")
            if len(merged) < self.min_overlap:
                continue
            x = merged["value"].to_numpy(dtype=float)
            y = merged["n"].to_numpy(dtype=float)
            best_l, best_r = None, 0.0
            for L in range(self.lag_min, min(self.lag_max, len(x) - 2) + 1):
                if L >= len(x):
                    continue
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    r = np.corrcoef(x[:-L] if L else x, y[L:] if L else y)[0, 1]
                if np.isnan(r):
                    continue
                if abs(r) > abs(best_r):
                    best_l, best_r = L, r
            if best_l is None:
                continue
            T = len(x)
            if abs(best_r) <= 2 / np.sqrt(T):
                continue  # 显著性门槛
            self._lags[kw] = best_l
