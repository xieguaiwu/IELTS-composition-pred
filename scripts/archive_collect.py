#!/usr/bin/env python
"""一次性工具：从 ielts-blog 年度归档抓取 2020-2025 历史回忆文章。

分类分页 /recent-ielts-exams/page/N/ 在 N>60 时 404（WordPress 限制），
但年度归档 /YYYY/page/N/ 无此限制且每页含 ~11 篇回忆文章链接。
抓取 → 正文多题提取 → 直接入库（复用 clean/annotate 逻辑）。

用法: env PYTHONPATH=src python scripts/archive_collect.py [--years 2020-2025] [--pages 25]
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import httpx

from ielts.collector.ielts_blog import HEADERS, IeltsBlogAdapter
from ielts.collector.base import SourceError
from ielts.config import load_config
from ielts.db import init_db
from ielts.pipeline.annotate import annotate_batch
from ielts.pipeline.clean import clean_raw

ad = IeltsBlogAdapter(max_pages=1)  # 复用正文提取/日期/区域逻辑


def archive_links(client: httpx.Client, year: int, page: int) -> list[str]:
    url = f"https://www.ielts-blog.com/{year}/page/{page}/"
    try:
        r = client.get(url)
        r.raise_for_status()
    except Exception:
        return []
    html = r.text
    links = set(re.findall(r'href="(https://www\.ielts-blog\.com/recent-ielts-exams/[^"]+)"', html))
    return sorted(links)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", default="2020-2025")
    ap.add_argument("--pages", type=int, default=25)
    args = ap.parse_args()
    y0, y1 = (int(x) for x in args.years.split("-"))

    cfg = load_config()
    conn = init_db(cfg.db_path)
    cfg.ensure_dirs()
    client = httpx.Client(headers=HEADERS, timeout=30, follow_redirects=True)

    seen: set[str] = set()
    total_new = 0
    try:
        for year in range(y0, y1 + 1):
            for page in range(2, args.pages + 2):
                links = archive_links(client, year, page)
                if not links:
                    break  # 归档分页耗尽
                for url in links:
                    if url in seen:
                        continue
                    seen.add(url)
                    # 标题从 URL slug 推断（_fetch_article 需要 title 提取日期）
                    slug = url.rstrip("/").rsplit("/", 1)[-1]
                    try:
                        items = ad._fetch_article(client, url, slug.replace("-", " "), cfg.raw_dir)
                    except SourceError:
                        continue
                    for rq in items:
                        row = clean_raw(rq)
                        if row["task"] != "T2":
                            continue
                        if conn.execute("SELECT 1 FROM questions WHERE qid=?",
                                        (row["qid"],)).fetchone():
                            continue
                        conn.execute(
                            "INSERT INTO questions(qid, exam_date, date_precision, region, module, "
                            "task, qtype, topic_cluster, subtopic, text_en, text_orig, source, "
                            "source_url, recall_quality, annotated_by, collected_at) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (row["qid"], row["exam_date"], row["date_precision"], row["region"],
                             row["module"], row["task"], row["qtype"], row["topic_cluster"],
                             row["subtopic"], row["text_en"], row["text_orig"],
                             json.dumps([row["source"]]), row["source_url"],
                             row["recall_quality"], row["annotated_by"], row["collected_at"]))
                        conn.commit()
                        total_new += 1
                    time.sleep(0.3)
                print(f"{year}/page/{page}: 累计新题 {total_new}（去重后 {len(seen)} 链接）",
                      flush=True)
    finally:
        client.close()

    # 标注新题
    stats = annotate_batch(conn)
    n = conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
    print(f"完成: 新增 {total_new} 题，题库 {n} 题，标注 {stats}")


if __name__ == "__main__":
    main()
