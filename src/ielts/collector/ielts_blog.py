"""ielts-blog.com 适配器。

页面正文由 JS 懒加载（WP Rocket），curl 拿不到正文；
但 JSON-LD schema 的 WebPage.description 含题目文本、datePublished 含日期——
这是稳定解析路径（2026-08 实测）。
"""
from __future__ import annotations

import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

import httpx

from .base import RawQuestion, SourceError, load_json_ld, save_raw_snapshot

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
}

_MONTHS = {
    "January": 1, "February": 2, "March": 3, "April": 4, "May": 5, "June": 6,
    "July": 7, "August": 8, "September": 9, "October": 10, "November": 11,
    "December": 12,
}


class IeltsBlogAdapter:
    name = "ielts-blog"

    def __init__(self, base_url: str = "https://www.ielts-blog.com/recent-ielts-exams/",
                 max_pages: int = 40, timeout: float = 30.0, delay: float = 1.0):
        self.base_url = base_url
        self.max_pages = max_pages
        self.timeout = timeout
        self.delay = delay

    def fetch(self, since: str, raw_dir: Path) -> list[RawQuestion]:
        client = httpx.Client(headers=HEADERS, timeout=self.timeout,
                              follow_redirects=True)
        out: list[RawQuestion] = []
        try:
            for page_no in range(1, self.max_pages + 1):
                if page_no == 1:
                    url = self.base_url
                else:
                    # 真实分页格式：/page/N/?cat=recent-ielts-exams（站点根，非分类目录）
                    cat = self.base_url.rstrip("/").rsplit("/", 1)[-1]
                    url = f"https://www.ielts-blog.com/page/{page_no}/?cat={cat}"
                html = self._get_with_retry(client, url)
                links = self._article_links(html, url)
                if not links:
                    break
                for href, title in links:
                    if not self._title_in_window(title, since):
                        continue
                    try:
                        out.extend(self._fetch_article(client, href, title, raw_dir))
                        time.sleep(self.delay)
                    except SourceError:
                        continue  # 单篇文章失败跳过
                time.sleep(self.delay * 2)
        finally:
            client.close()
        return out

    def _get_with_retry(self, client: httpx.Client, url: str) -> str:
        last: Exception | None = None
        for attempt in range(3):
            try:
                return self._get(client, url)
            except SourceError as e:
                last = e
                time.sleep(2 * (attempt + 1))
        raise last  # type: ignore[misc]

    # ---- 内部 ----

    def _get(self, client: httpx.Client, url: str) -> str:
        try:
            r = client.get(url)
            r.raise_for_status()
        except Exception as e:
            raise SourceError(f"GET {url} failed: {e}") from e
        return r.text

    @staticmethod
    def _article_links(html: str, base: str) -> list[tuple[str, str]]:
        """列表页文章链接：(href, title)。只取列表标题（blog-entry-title），
        避免 article a 宽选择器抓入侧边栏/推荐链接。"""
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html, "lxml")
        links = []
        for a in soup.select("h2.blog-entry-title a, h3.blog-entry-title a"):
            href = a.get("href")
            title = a.get_text(" ", strip=True)
            if href and title and "/recent-ielts-exams/" in href:
                links.append((urljoin(base, href), title))
        # 去重保序
        seen, uniq = set(), []
        for h, t in links:
            if h not in seen:
                seen.add(h)
                uniq.append((h, t))
        return uniq

    @staticmethod
    def _title_in_window(title: str, since: str) -> bool:
        """标题含 'Month YYYY' 或 'Month YYYY' 格式 → 时间窗过滤。"""
        m = re.search(r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(20\d\d)", title)
        if not m:
            return True  # 标题无日期则保守抓取
        month, year = _MONTHS[m.group(1)], int(m.group(2))
        sy = int(since[:4])
        return (year, month) >= (sy, 1)

    def _fetch_article(self, client: httpx.Client, url: str, title: str,
                       raw_dir: Path) -> list[RawQuestion]:
        """从文章正文提取全部 Writing Task 2 题（多题支持）。

        正文 div.entry-content 为静态 HTML（2026-08 实测），
        结构：'Writing task 2 (an essay)' 标记 + 题干段落（可能多段）。
        """
        # 排除聚合页（目录型文章，非单场回忆）
        if "worldwide" in title.lower() or "questions + topics" in title.lower():
            return []
        html = self._get(client, url)
        path = save_raw_snapshot(raw_dir, self.name, url, html)
        date_hint, region = self._date_region(title)
        if not date_hint:
            # 标题无日期 → fallback JSON-LD datePublished（发布日）
            ld = load_json_ld(html)
            web = next((d for d in ld if d.get("@type") in ("WebPage", "NewsArticle")), None)
            if web:
                pub = web.get("datePublished", "")
                date_hint = pub[:10] if pub else None

        texts = self._extract_task2_from_body(html)
        if not texts:
            # fallback：JSON-LD desc 摘要
            ld = load_json_ld(html)
            web = next((d for d in ld if d.get("@type") == "WebPage"), None)
            desc = web.get("description", "") if web else ""
            m = re.search(r"Writing task 2\s*(?:\(an essay\))?\s*(.*?)(?=Writing task 1|$)", desc, re.S | re.I)
            if m and len(m.group(1).strip()) >= 40:
                texts = [m.group(1).strip()]
        if not texts:
            return []

        out = []
        for text in texts:
            if len(text) < 40:
                continue
            out.append(RawQuestion(
                source=self.name, source_url=url,
                fetched_at=datetime.now().isoformat(timespec="seconds"),
                raw_text=text, raw_html_path=path,
                exam_date_hint=date_hint, region_hint=region,
                meta={"title": title},
            ))
        return out

    @staticmethod
    def _date_region(title: str) -> tuple[str | None, str]:
        date_hint = None
        tm = re.search(r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(20\d\d)", title)
        if tm:
            month, year = _MONTHS[tm.group(1)], tm.group(2)
            date_hint = f"{year}-{month:02d}-01"
        return date_hint, IeltsBlogAdapter._region_from_title(title)

    @staticmethod
    def _extract_task2_from_body(html: str) -> list[str]:
        """正文提取：'Writing task 2' 标记后的段落组，直到下一任务标记/相关文章。"""
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html, "lxml")
        node = soup.select_one("div.entry-content")
        if node is None:
            return []
        blocks = node.find_all(["p", "h2", "h3", "li"])
        texts: list[str] = []
        in_task2 = False
        buf: list[str] = []

        def flush() -> None:
            nonlocal buf
            joined = " ".join(buf).strip()
            if joined and len(joined) >= 40:
                texts.append(joined)
            buf = []

        for tag in blocks:
            t = tag.get_text(" ", strip=True)
            if not t:
                continue
            low = t.lower()
            if "writing task 2" in low:
                flush()
                in_task2 = True
                buf = []
                continue
            if re.search(r"writing task [13]", low) or "reading passage" in low or "speaking" in low:
                if in_task2:
                    flush()
                in_task2 = False
                continue
            # 相关文章预告/学生致谢段落过滤
            if re.match(r"(new ielts questions|latest ielts|recent ielts|we’re grateful|our kind student|according to)", low):
                if in_task2:
                    flush()
                in_task2 = False
                continue
            if in_task2 and len(t) > 15:
                buf.append(t)
        flush()
        return texts

    @staticmethod
    def _region_from_title(title: str) -> str:
        for kw, region in [("china", "CN"), ("oman", "GLOBAL"), ("india", "APAC"),
                           ("australia", "APAC"), ("canada", "NA"), ("usa", "NA"),
                           ("uk", "EU"), ("vietnam", "APAC")]:
            if kw in title.lower():
                return region
        return "UNKNOWN"
