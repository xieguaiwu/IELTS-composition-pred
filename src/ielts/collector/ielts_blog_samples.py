"""ielts-blog 范文分类适配器（语料扩展，非回忆题）。

范文题无考试日期（练习书题源），用途：L2 标注训练集 + 聚类词表扩展。
日期用发布月（date_precision=month），source 标记为 ielts-blog-sample，
回测与报告默认排除（见 cli.collect 的 sample 分支处理）。
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

import httpx

from .base import RawQuestion, SourceError, save_raw_snapshot
from .ielts_blog import HEADERS

_BAND_CATS = ["ielts-essays-band-9", "ielts-essays-band-8", "ielts-essays-band-7",
              "ielts-essays-band-6", "ielts-essays-band-5"]


class IeltsBlogSamplesAdapter:
    name = "ielts-blog-sample"

    def __init__(self, max_pages_per_band: int = 30, timeout: float = 30.0,
                 delay: float = 0.5):
        self.max_pages_per_band = max_pages_per_band
        self.timeout = timeout
        self.delay = delay

    def fetch(self, since: str, raw_dir: Path) -> list[RawQuestion]:
        client = httpx.Client(headers=HEADERS, timeout=self.timeout,
                              follow_redirects=True)
        out: list[RawQuestion] = []
        try:
            for cat in _BAND_CATS:
                for page_no in range(1, self.max_pages_per_band + 1):
                    if page_no == 1:
                        url = f"https://www.ielts-blog.com/category/ielts-writing-samples/{cat}/"
                    else:
                        url = f"https://www.ielts-blog.com/page/{page_no}/?cat={cat}"
                    try:
                        html = self._get_with_retry(client, url)
                    except SourceError:
                        break  # 分类/分页耗尽
                    links = self._essay_links(html, url)
                    if not links:
                        break
                    for href, title in links:
                        try:
                            rq = self._fetch_essay(client, href, title, raw_dir)
                            if rq is not None:
                                out.append(rq)
                                import time
                                time.sleep(self.delay)
                        except SourceError:
                            continue
                    import time
                    time.sleep(self.delay)
        finally:
            client.close()
        return out

    # ---- 内部 ----

    def _get_with_retry(self, client: httpx.Client, url: str) -> str:
        import time
        last: Exception | None = None
        for attempt in range(3):
            try:
                r = client.get(url)
                r.raise_for_status()
                return r.text
            except Exception as e:
                last = e
                time.sleep(2 * (attempt + 1))
        raise SourceError(f"GET {url} failed: {last}") from last

    @staticmethod
    def _essay_links(html: str, base: str) -> list[tuple[str, str]]:
        """范文文章链接：标题以 'IELTS essay, topic:' 开头（排除目录页）。"""
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html, "lxml")
        links = []
        for a in soup.select("h2.blog-entry-title a, h3.blog-entry-title a"):
            href = a.get("href")
            title = a.get_text(" ", strip=True)
            if href and title.lower().startswith("ielts essay"):
                links.append((urljoin(base, href), title))
        seen, uniq = set(), []
        for h, t in links:
            if h not in seen:
                seen.add(h)
                uniq.append((h, t))
        return uniq

    def _fetch_essay(self, client: httpx.Client, url: str, title: str,
                     raw_dir: Path) -> RawQuestion | None:
        html = self._get_with_retry(client, url)
        path = save_raw_snapshot(raw_dir, self.name, url, html)
        # h1 即题目：'IELTS essay, topic: XXX'
        m = re.match(r"IELTS essay,\s*topic:\s*(.+)", title, re.I)
        if not m:
            return None
        text = m.group(1).strip()
        if len(text) < 40:
            return None
        # 发布月（近似日期，date_precision=month）
        pub = ""
        m_date = re.search(r"datePublished[^,]*\"(\d{4}-\d{2})", html)
        if m_date:
            pub = m_date.group(1) + "-01"
        return RawQuestion(
            source=self.name, source_url=url,
            fetched_at=datetime.now().isoformat(timespec="seconds"),
            raw_text=text, raw_html_path=path,
            exam_date_hint=pub or None, region_hint="GLOBAL",
            meta={"title": title, "sample": True},
        )
