"""ielts777.com 适配器。

季度聚合页（2021 起），每季度 15-25 道 Task 2 真题，
结构：题目 <p> 段落 + <td>Type: X Topic: Y 📖 Exam date: Jan 2022</td> 元数据行。
静态 HTML，无 JS 依赖（2026-08 实测）。
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

import httpx

from .base import RawQuestion, SourceError, save_raw_snapshot

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
}

_MONTHS = {
    "January": 1, "February": 2, "March": 3, "April": 4, "May": 5, "June": 6,
    "July": 7, "August": 8, "September": 9, "October": 10, "November": 11,
    "December": 12,
}

_QTYPE_MAP = {
    "Argument": "AGREE_DISAGREE",
    "Opinion": "AGREE_DISAGREE",
    "Discuss": "DISCUSS_BOTH",
    "Two Questions": "TWO_PART",
    "Two-Part": "TWO_PART",
    "Advantages": "ADV_DISADV",
    "Problem": "PROB_SOLUTION",
    "Solution": "PROB_SOLUTION",
}

# ielts777 的 Topic 枚举 → 我们的 8 类
_TOPIC_MAP = {
    "Education": "EDU", "School": "EDU", "University": "EDU",
    "Technology": "TECH_SOC", "Media and Technology": "TECH_SOC",
    "Internet": "TECH_SOC", "Media": "TECH_SOC",
    "Environment": "ENV", "Environmental": "ENV",
    "Health": "HEALTH", "Health and Fitness": "HEALTH", "Healthcare": "HEALTH",
    "Government": "GOV_ECON", "Government Spending": "GOV_ECON",
    "Economy": "GOV_ECON", "Money": "GOV_ECON", "Taxation": "GOV_ECON",
    "Crime": "CRIME", "Law": "CRIME",
    "Work": "WORK", "Jobs": "WORK", "Business": "WORK",
    "Culture": "OTHER", "Entertainment": "OTHER", "Travel": "OTHER",
    "Tourism": "OTHER", "Sports": "OTHER", "Family": "OTHER",
    "Society": "OTHER", "Places": "OTHER", "Cities": "OTHER",
    "Food": "OTHER", "Housing": "OTHER", "Animals": "OTHER",
    "Art": "OTHER", "Advertising": "OTHER", "Communication": "OTHER",
    "Gender": "OTHER", "Globalization": "OTHER", "Space": "OTHER",
    "Children": "OTHER", "Lifestyle": "OTHER",
}


class Ielts777Adapter:
    name = "ielts777"

    def __init__(self, task2_url: str = "https://www.ielts777.com/writing/real-exam-questions/task2.html",
                 task1_url: str = "https://www.ielts777.com/writing/real-exam-questions/task1.html",
                 timeout: float = 30.0, delay: float = 1.0):
        self.task2_url = task2_url
        self.task1_url = task1_url
        self.timeout = timeout
        self.delay = delay

    def fetch(self, since: str, raw_dir: Path) -> list[RawQuestion]:
        client = httpx.Client(headers=HEADERS, timeout=self.timeout,
                              follow_redirects=True)
        out: list[RawQuestion] = []
        try:
            for task, list_url in [("T2", self.task2_url), ("T1", self.task1_url)]:
                if task == "T1":
                    continue  # v1.0 只采 Task 2（README 非目标：Task 1 预测不做）
                html = self._get(client, list_url)
                save_raw_snapshot(raw_dir, self.name, list_url, html)
                for href in self._quarter_links(html, list_url):
                    if not self._quarter_in_window(href, since):
                        continue
                    try:
                        out.extend(self._fetch_quarter(client, href, raw_dir))
                        import time
                        time.sleep(self.delay * 2)
                    except SourceError:
                        continue
        finally:
            client.close()
        return out

    # ---- 内部 ----

    def _get(self, client: httpx.Client, url: str) -> str:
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
    def _quarter_links(html: str, base: str) -> list[str]:
        """列表页中季度聚合页链接（含 task2/ 路径）。"""
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html, "lxml")
        links = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if re.search(r"/task2/\d+-20\d\d-q\d-essay\.html$", href):
                links.append(urljoin(base, href))
        # 去重保序
        seen, uniq = set(), []
        for h in links:
            if h not in seen:
                seen.add(h)
                uniq.append(h)
        return uniq

    @staticmethod
    def _quarter_in_window(url: str, since: str) -> bool:
        m = re.search(r"/(\d+)-20(\d\d)-q(\d)-essay", url)
        if not m:
            return True
        year = 2000 + int(m.group(2))
        sy = int(since[:4])
        return year >= sy - 1  # 含前一年（Q4 可能跨年）

    def _fetch_quarter(self, client: httpx.Client, url: str, raw_dir: Path) -> list[RawQuestion]:
        html = self._get(client, url)
        path = save_raw_snapshot(raw_dir, self.name, url, html)
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html, "lxml")
        ip = soup.find("div", class_="item-page")
        if ip is None:
            raise SourceError(f"item-page container not found in {url}")

        # 遍历：<p> 题目 + <td> 元数据
        items: list[RawQuestion] = []
        pending_text: list[str] = []
        pending_meta: dict | None = None

        def flush() -> None:
            nonlocal pending_text, pending_meta
            if pending_text and pending_meta:
                text = " ".join(pending_text)
                exam_date = pending_meta.get("exam_date")
                if exam_date and len(text) > 40:
                    items.append(RawQuestion(
                        source=self.name, source_url=url,
                        fetched_at=datetime.now().isoformat(timespec="seconds"),
                        raw_text=text, raw_html_path=path,
                        exam_date_hint=exam_date,
                        region_hint="GLOBAL",
                        meta={"qtype_hint": pending_meta.get("qtype"),
                              "topic_hint": pending_meta.get("topic")},
                    ))
            pending_text, pending_meta = [], None

        for tag in ip.find_all(["p", "td", "h3", "h4"]):
            t = tag.get_text(" ", strip=True)
            if not t:
                continue
            if tag.name == "td" and "Exam date" in t:
                flush()
                pending_meta = self._parse_meta(t)
            elif tag.name in ("p", "h3", "h4") and len(t) > 25:
                # 跳过导言段
                if t.startswith("Here is a collection") or "IELTS Writing Part" in t:
                    continue
                pending_text.append(t)
        flush()
        return items

    @staticmethod
    def _parse_meta(td_text: str) -> dict | None:
        """'Type: Argument Topic: Education 📖 Exam date: Jan 2022' → dict。

        Type 值止于 'Topic:'（贪心到 📖 会把 Topic 吞进 Type）。
        """
        m_type = re.search(r"Type:\s*([^📖]+?)\s*Topic:", td_text)
        m_topic = re.search(r"Topic:\s*([^📖]+)", td_text)
        m_date = re.search(r"Exam date:\s*([A-Za-z]+)\s+(\d{4})", td_text)
        if not (m_date and m_type):
            return None
        month, year = _MONTHS.get(m_date.group(1), 1), int(m_date.group(2))
        exam_date = f"{year:04d}-{month:02d}-01"
        qtype = _QTYPE_MAP.get(m_type.group(1).strip(), "OTHER")
        topic_hint = m_topic.group(1).strip() if m_topic else ""
        return {"qtype": qtype, "topic": topic_hint, "exam_date": exam_date}

    @staticmethod
    def topic_hint_to_cluster(topic_hint: str) -> str | None:
        """元数据 Topic → 8 类（辅助 L1 标注）。"""
        if not topic_hint:
            return None
        return _TOPIC_MAP.get(topic_hint.strip(), None)
