"""采集器基础：SourceAdapter 协议 + RawQuestion 数据类。"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Protocol


@dataclass
class RawQuestion:
    """采集器统一输出（ARCHITECTURE §4.1）。"""
    source: str
    source_url: str
    fetched_at: str
    raw_text: str
    raw_html_path: str = ""
    exam_date_hint: str | None = None
    region_hint: str | None = None
    meta: dict = field(default_factory=dict)

    @property
    def qid(self) -> str:
        """精确去重键：sha1(归一化文本)[:16]。"""
        norm = " ".join(self.raw_text.split()).lower()
        return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:16]


class SourceAdapter(Protocol):
    name: str

    def fetch(self, since: str, raw_dir: Path) -> list[RawQuestion]:
        """抓取 since(YYYY-MM-DD) 之后的题目，原始 HTML 落盘 raw_dir。

        单源失败必须抛 SourceError（由调用方捕获隔离），不得吞掉。
        """
        ...


class SourceError(Exception):
    """数据源抓取失败（网络/解析/反爬）。"""


def save_raw_snapshot(raw_dir: Path, source: str, url: str, html: str) -> str:
    """原始快照落盘：raw/{source}/{fetch_date}/{sha1(url)[:10]}.html（不可变）。"""
    fetch_date = datetime.now().strftime("%Y-%m-%d")
    d = raw_dir / source / fetch_date
    d.mkdir(parents=True, exist_ok=True)
    fname = hashlib.sha1(url.encode()).hexdigest()[:10] + ".html"
    path = d / fname
    if not path.exists():
        path.write_text(html, encoding="utf-8", errors="ignore")
    return str(path)


def load_json_ld(html: str) -> list[dict]:
    """提取页面中所有 JSON-LD script 块（含 @graph 展开）。"""
    import re

    out = []
    for m in re.finditer(
        r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html, re.S | re.I,
    ):
        try:
            data = json.loads(m.group(1).strip())
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            if "@graph" in data and isinstance(data["@graph"], list):
                data = data["@graph"]
            else:
                data = [data]
        out.extend(d for d in data if isinstance(d, dict))
    return out
