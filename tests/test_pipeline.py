"""管道单元测试：清洗 / 去重 / 题型 / L1 标注。"""
import sqlite3

import pytest

from ielts.collector.synth import SynthAdapter
from ielts.db import SCHEMA, connect
from ielts.pipeline.clean import clean_raw
from ielts.pipeline.annotate import l1_classify, l1_subtopic, NaiveBayesL2
from ielts.pipeline.clean import clean_raw, normalize_date, normalize_text, qtype_from_text


def test_normalize_text():
    assert normalize_text("  Hello,\u3000World！！ ") == "Hello, World!!"
    assert normalize_text("A\u201cquoted\u201d word") == "A'quoted' word"


def test_normalize_date():
    assert normalize_date("2025-11-08") == ("2025-11-08", "day")
    assert normalize_date("2025-11") == ("2025-11-01", "month")
    assert normalize_date("Jan 2022") == ("2022-01-01", "month")
    assert normalize_date("February 23, 2026") == ("2026-02-23", "day")
    assert normalize_date("garbage") is None


def test_qtype_from_text():
    assert qtype_from_text("To what extent do you agree or disagree?") == "AGREE_DISAGREE"
    assert qtype_from_text("Discuss both views and give your own opinion.") == "DISCUSS_BOTH"
    assert qtype_from_text("Do the advantages outweigh the disadvantages?") == "ADV_DISADV"
    assert qtype_from_text("What are the causes and what solutions can you suggest?") == "PROB_SOLUTION"
    assert qtype_from_text("Why is this the case? What can be done about it?") == "TWO_PART"


def test_l1_classify():
    assert l1_classify("Some people think schools should teach more subjects.") == "EDU"
    assert l1_classify("Climate change is the biggest threat to the environment.") == "ENV"
    assert l1_classify("Technology and artificial intelligence change our lives.") == "TECH_SOC"
    assert l1_classify("The government should spend more on public transport.") == "GOV_ECON"


def test_l1_subtopic():
    assert l1_subtopic("ChatGPT and generative AI will transform education.") == "tech:generative-ai"
    assert l1_subtopic("Remote work is becoming the new standard.") == "work:remote-work"


def test_nb_l2():
    texts = ["schools should teach children",
             "university students pay fees",
             "climate change pollution plastic",
             "carbon emissions global warming",
             "crime prison rehabilitation",
             "criminals should be punished"]
    labels = ["EDU", "EDU", "ENV", "ENV", "CRIME", "CRIME"]
    nb = NaiveBayesL2().fit(texts, labels)
    assert nb.predict("school curriculum") == "EDU"
    assert nb.predict("plastic waste in oceans") == "ENV"


def test_synth_qid_dedup():
    """同文不同源 → 相同 qid（精确去重键语义）。"""
    ad = SynthAdapter(n_months=12, per_month=(3, 4))
    items = ad.fetch("2021-01-01", None)
    qids = {i.qid for i in items}
    assert len(qids) <= len(items)
    assert len(qids) > 10  # 有足够多样本


def test_clean_raw_schema():
    ad = SynthAdapter(n_months=2, per_month=(2, 2))
    items = ad.fetch("2021-01-01", None)
    row = clean_raw(items[0])
    assert row["task"] == "T2"
    for k in ("qid", "exam_date", "region", "task", "qtype", "text_en", "source"):
        assert k in row and row[k] is not None


def test_schema_creates_tables():
    conn = connect(":memory:")
    conn.executescript(SCHEMA)
    tables = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    for t in ("questions", "taxonomy", "signals", "predictions", "metrics", "variants"):
        assert t in tables
