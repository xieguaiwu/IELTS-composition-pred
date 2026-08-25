"""模型协议层（ARCHITECTURE §4.3）：RouteModel + Prediction。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

import pandas as pd


@dataclass
class RisingItem:
    subtopic: str
    score: float
    recent_count: int
    trend_t: float
    evidence: dict = field(default_factory=dict)


@dataclass
class Prediction:
    dist: dict[str, float]                     # 类别 → 概率
    rising: list[RisingItem]                   # 升温榜
    ci: dict[str, tuple[float, float]] = field(default_factory=dict)  # bootstrap 90% CI
    qtype_dist: dict[str, float] = field(default_factory=dict)
    meta: dict = field(default_factory=dict)   # 版本/数据截止/降级标记


class RouteModel(Protocol):
    name: str

    def fit(self, questions: pd.DataFrame,
            signals: pd.DataFrame | None = None) -> None: ...

    def predict(self, month: str) -> Prediction: ...
