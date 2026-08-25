"""SQLite 存储层：schema 建表 + 读写辅助。

DDL 对齐 ARCHITECTURE.md §4.2。
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS questions (
  qid TEXT PRIMARY KEY,
  exam_date TEXT NOT NULL,
  date_precision TEXT,
  region TEXT,
  module TEXT,
  task TEXT,
  qtype TEXT,
  topic_cluster TEXT,
  subtopic TEXT,
  text_en TEXT NOT NULL,
  text_orig TEXT,
  source TEXT,
  source_url TEXT,
  recall_quality TEXT,
  annotated_by TEXT,
  collected_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS taxonomy (
  term TEXT PRIMARY KEY,
  parent TEXT,
  status TEXT,
  added_at TEXT,
  added_by TEXT
);

CREATE TABLE IF NOT EXISTS signals (
  keyword TEXT,
  month TEXT,
  value REAL,
  pulled_at TEXT,
  snapshot_id TEXT,
  PRIMARY KEY (keyword, month, snapshot_id)
);

CREATE TABLE IF NOT EXISTS predictions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  model TEXT,
  version TEXT,
  target_month TEXT,
  payload JSON,
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS metrics (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  model TEXT,
  eval_window TEXT,
  metric TEXT,
  value REAL,
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS variants (
  qid TEXT,
  variant_qid TEXT,
  similarity REAL,
  PRIMARY KEY (qid, variant_qid)
);

CREATE TABLE IF NOT EXISTS raw_fetches (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source TEXT,
  fetched_at TEXT,
  raw_path TEXT,
  n_items INTEGER,
  status TEXT
);

CREATE INDEX IF NOT EXISTS idx_q_exam_date ON questions(exam_date);
CREATE INDEX IF NOT EXISTS idx_q_topic ON questions(topic_cluster);
CREATE INDEX IF NOT EXISTS idx_q_subtopic ON questions(subtopic);
"""


def connect(db_path: str | Path) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(db_path: str | Path) -> sqlite3.Connection:
    conn = connect(db_path)
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def integrity_check(db_path: str | Path) -> list[str]:
    """DB 损坏检测（ARCHITECTURE §5 降级矩阵）。"""
    conn = connect(db_path)
    rows = conn.execute("PRAGMA integrity_check").fetchall()
    conn.close()
    bad = [r[0] for r in rows if r[0] != "ok"]
    return bad
