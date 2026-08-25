"""合成数据源：测试 / 演示 / 无网络环境回退。

生成与真实分布一致的模拟题（PRIOR_MARGINAL 采样 + 子话题轮转），
使整条管道（collect → annotate → backtest → report）可离线端到端验证。
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from pathlib import Path

from ..taxonomy import PRIOR_MARGINAL, QTYPES, SEED_TAXONOMY
from .base import RawQuestion, save_raw_snapshot

_SENTENCE_POOL = {
    "EDU": ["Some people think that schools should focus on academic subjects rather than practical skills.",
            "University education should be free for all citizens.",
            "Children should start learning a foreign language at primary school.",
            "Examinations are the best way to assess students' performance.",
            "Online courses will eventually replace traditional classrooms."],
    "TECH_SOC": ["Artificial intelligence will replace teachers in the future.",
                 "Social media has more negative effects than positive ones on young people.",
                 "Governments should regulate the use of personal data collected by companies.",
                 "The internet has made people less socially connected.",
                 "Children spend too much time on screens."],
    "ENV": ["International cooperation is essential to solve climate change.",
            "Plastic packaging should be banned worldwide.",
            "The loss of biodiversity is the most serious environmental problem today.",
            "Individuals can do little to protect the environment.",
            "Governments should invest more in renewable energy."],
    "HEALTH": ["Governments should tax unhealthy food and drinks.",
               "Mental health education should be part of the school curriculum.",
               "Public healthcare should be free for everyone.",
               "People should be responsible for their own health.",
               "Cities should build more facilities for elderly people."],
    "GOV_ECON": ["Rich countries should provide more financial aid to poor countries.",
                 "Governments should spend more on public transport than on roads.",
                 "Housing prices in big cities have become unaffordable for young people.",
                 "Space exploration is a waste of public money.",
                 "Governments should support the arts financially."],
    "CRIME": ["Prison is not the best way to deal with criminals; rehabilitation is better.",
              "Technology has made it easier for people to commit crimes.",
              "Young offenders should be treated differently from adults.",
              "CCTV cameras in public places reduce crime."],
    "WORK": ["Remote work will become the standard for most office jobs.",
             "The four-day working week benefits both employers and employees.",
             "People should change their careers several times during their working life.",
             "The gap between high and low salaries is too wide.",
             "Job satisfaction is more important than a high salary."],
    "OTHER": ["International tourism harms local communities.",
              "Professional athletes earn too much money.",
              "Advertising manipulates people's choices.",
              "Traditional customs will disappear with globalization.",
              "Charity organizations should be funded by governments."],
}

_QTYPE_TEXT = {
    "AGREE_DISAGREE": "To what extent do you agree or disagree?",
    "DISCUSS_BOTH": "Discuss both views and give your own opinion.",
    "ADV_DISADV": "Do the advantages outweigh the disadvantages?",
    "PROB_SOLUTION": "What are the causes and what solutions can you suggest?",
    "TWO_PART": "Why is this the case? What can be done about it?",
}


class SynthAdapter:
    """确定性伪随机合成源（seed 固定可复现）。"""

    name = "synth"

    def __init__(self, n_months: int = 48, per_month: tuple[int, int] = (3, 5),
                 start: str = "2021-01", seed: int = 42):
        self.n_months = n_months
        self.per_month = per_month
        self.start = start
        self.seed = seed

    def fetch(self, since: str, raw_dir: Path) -> list[RawQuestion]:
        rng = random.Random(self.seed)
        out: list[RawQuestion] = []
        y0, m0 = int(self.start[:4]), int(self.start[5:7])
        sy = int(since[:4])
        for i in range(self.n_months):
            year, month = y0 + (m0 - 1 + i) // 12, (m0 - 1 + i) % 12 + 1
            if year < sy:
                continue
            n = rng.randint(*self.per_month)
            for _ in range(n):
                cluster = rng.choices(list(PRIOR_MARGINAL.keys()),
                                      weights=list(PRIOR_MARGINAL.values()))[0]
                subtopic = rng.choice(SEED_TAXONOMY[cluster])
                qtype = rng.choices(QTYPES[:5], weights=[0.5, 0.15, 0.1, 0.1, 0.15])[0]
                stem = rng.choice(_SENTENCE_POOL[cluster])
                tail = _QTYPE_TEXT.get(qtype, "")
                text = f"{stem} {tail}".strip()
                day = rng.randint(1, 28)
                exam_date = f"{year:04d}-{month:02d}-{day:02d}"
                out.append(RawQuestion(
                    source=self.name,
                    source_url=f"synth://{year}-{month:02d}",
                    fetched_at=datetime.now().isoformat(timespec="seconds"),
                    raw_text=text, raw_html_path="",
                    exam_date_hint=exam_date, region_hint="GLOBAL",
                    meta={"qtype_hint": qtype, "topic_hint": cluster,
                          "subtopic_hint": subtopic},
                ))
        return out
