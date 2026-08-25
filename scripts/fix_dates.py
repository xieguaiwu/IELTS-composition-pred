#!/usr/bin/env python
"""一次性修复：归档采集的题被 clean 默认成今天（标题无日期）。

raw 快照路径 = raw/{source}/{fetch_date}/{sha1(url)[:10]}.html（source_url 反推）。
"""
import hashlib, sqlite3, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from ielts.collector.base import load_json_ld

db = '/opt/ielts-pred/data/ielts.db'
raw_dir = Path('/opt/ielts-pred/data/raw')
conn = sqlite3.connect(db)
conn.row_factory = sqlite3.Row
rows = conn.execute(
    "SELECT qid, source_url, collected_at FROM questions WHERE exam_date >= '2026-06-01'").fetchall()
fixed, missing = 0, 0
for r in rows:
    # 快照路径反推：raw/ielts-blog/{fetch_date}/{sha1[:10]}.html
    fetch_date = r['collected_at'][:10]
    snap = raw_dir / 'ielts-blog' / fetch_date / (hashlib.sha1(r['source_url'].encode()).hexdigest()[:10] + '.html')
    if not snap.exists():
        missing += 1
        continue
    html = snap.read_text(encoding='utf-8', errors='ignore')
    ld = load_json_ld(html)
    web = next((d for d in ld if d.get('@type') in ('WebPage', 'NewsArticle')), None)
    if not web:
        missing += 1
        continue
    pub = web.get('datePublished', '')
    if pub[:10] and pub[:10] != '2026-08-25':
        conn.execute('UPDATE questions SET exam_date=? WHERE qid=?', (pub[:10], r['qid']))
        fixed += 1
conn.commit()
print(f'修正 {fixed} 题，缺失快照/无日期 {missing} 题')
for row in conn.execute("SELECT substr(exam_date,1,4) y, COUNT(*) n FROM questions GROUP BY y ORDER BY y"):
    print(f'  {row[0]}: {row[1]}')
