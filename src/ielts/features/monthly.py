"""特征工程：月度计数矩阵 + embedding 缓存（MODEL_MECHANISM §3）。"""
from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd


def monthly_counts(conn: sqlite3.Connection,
                   start: str = "2020-01", end: str | None = None) -> pd.DataFrame:
    """questions → 月度计数（宽表：month × topic_cluster / subtopic）。

    返回 df 含列：month, cluster:<K>..., sub:<term>...
    """
    end = end or date.today().isoformat()
    rows = conn.execute(
        "SELECT exam_date, topic_cluster, subtopic FROM questions "
        "WHERE exam_date >= ? AND exam_date <= ?",
        (start + "-01", end),
    ).fetchall()
    clusters, subs = {}, {}
    for r in rows:
        m = r["exam_date"][:7]
        c = r["topic_cluster"] or "OTHER"
        clusters[m] = clusters.get(m, {})
        clusters[m][c] = clusters[m].get(c, 0) + 1
        s = r["subtopic"]
        if s:
            subs.setdefault(m, {})
            subs[m][s] = subs[m].get(s, 0) + 1
    months = sorted(set(clusters) | set(subs))
    all_clusters = sorted({c for d in clusters.values() for c in d})
    all_subs = sorted({s for d in subs.values() for s in d})
    df = pd.DataFrame({"month": months})
    for c in all_clusters:
        df[f"cluster:{c}"] = [clusters.get(m, {}).get(c, 0) for m in months]
    for s in all_subs:
        df[f"sub:{s}"] = [subs.get(m, {}).get(s, 0) for m in months]
    return df


def load_questions(conn: sqlite3.Connection, as_of: str | None = None) -> pd.DataFrame:
    """全量题目（可选截止日 = 防泄漏）。"""
    q = "SELECT * FROM questions"
    if as_of:
        q += f" WHERE exam_date < '{as_of}-01'"
    return pd.read_sql_query(q, conn)


def embed_texts(texts: list[str], model_name: str,
                cache_path: Path | None = None) -> np.ndarray:
    """SentenceTransformer 编码（L2 归一化），带 parquet 缓存。"""
    import numpy as np

    key_hash = str(abs(hash("|".join(texts[:5]))) % 10**10)
    cache_file = None
    if cache_path is not None and cache_path.exists():
        cache_file = cache_path
    if cache_file is not None:
        try:
            df = pd.read_parquet(cache_file)
            if len(df) == len(texts):
                cols = [c for c in df.columns if c.startswith("dim_")]
                return df[cols].to_numpy(dtype=np.float32)
        except Exception:
            pass
    try:
        from sentence_transformers import SentenceTransformer
        model = SentenceTransformer(model_name)
        vecs = model.encode(texts, normalize_embeddings=True,
                            show_progress_bar=False, batch_size=64)
    except Exception:
        # 降级：TF-IDF（ARCHITECTURE §5 降级矩阵）
        from sklearn.feature_extraction.text import TfidfVectorizer
        tf = TfidfVectorizer(max_features=384, stop_words="english")
        vecs = tf.fit_transform(texts).toarray().astype(np.float32)
        norms = np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-9
        vecs = vecs / norms
    if cache_path is not None:
        n = vecs.shape[1]
        df = pd.DataFrame(vecs, columns=[f"dim_{i}" for i in range(n)])
        df.insert(0, "qid", list(range(len(texts))))
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(cache_path, index=False)
    return vecs
