# 系统架构设计

> 模块边界、数据流、接口契约、失败降级与扩展方式。数学机制见 MODEL_MECHANISM.md；各路线取舍见 ROUTES.md。

## 1. 总体架构

```
┌────────────────────────────────────────────────────────────────────┐
│                       调度层（cron / CLI）                           │
│         每周：collect + annotate + signals pull                     │
│         每月 1 号：backtest(滚动) + report                          │
└───────────────┬────────────────────────────────────────────────────┘
                │
┌───────────────▼──────────┐   ┌────────────────┐   ┌─────────────────────────┐
│ collector                │──▶│ raw store      │──▶│ pipeline                │
│ 源适配器 × N（可插拔）     │   │ 不可变快照      │   │ 清洗 / 去重 / 三级标注    │
│ ielts-blog / ielts777 /  │   │ raw/{source}/  │   │ L1规则→L2统计→L3 LLM     │
│ xhd / reddit …           │   │ {fetch_date}/  │   │ （逐级降级）             │
└──────────────────────────┘   └────────────────┘   └───────────┬─────────────┘
                                                                 │
┌────────────────────────────────────────────────────────────────▼──────────┐
│                     storage（SQLite 主库 + parquet 特征）                    │
│   questions / taxonomy / variants / signals / predictions / metrics        │
└───────┬──────────────────────┬──────────────────────────┬─────────────────┘
        │                      │                          │
┌───────▼────────┐   ┌─────────▼─────────┐   ┌────────────▼───────────┐
│ features       │   │ models            │   │ eval                   │
│ 类别分布 /      │──▶│ R0..R4 统一       │──▶│ walk-forward 回测      │
│ 子话题时序 /    │   │ RouteModel 协议   │   │ 指标计算 + 基线对照     │
│ embedding 缓存 │   │ （注册制）         │   │ 防泄漏检查              │
└────────────────┘   └─────────┬─────────┘   └────────────┬───────────┘
                               │                          │
                     ┌─────────▼──────────────────────────▼─────┐
                     │ report                                   │
                     │ jinja2 模板 + matplotlib 图 + LLM 叙述层  │
                     │ （LLM 失败 → 纯模板降级）                 │
                     └──────────────────────────────────────────┘
```

## 2. 模块划分

| 模块 | 职责 | 输入 | 输出 | 技术选型 | 单点失败影响 |
|------|------|------|------|---------|-------------|
| collector | 拉取各源原始数据 | sources.yaml | raw/ 快照 | httpx + selectolax | 单源失败不影响其他源 |
| pipeline | 清洗 / 去重 / 三级标注 | raw/ | questions 表 | pandas + 规则 + L3 API | 阻塞下游（有上次结果兜底） |
| features | 特征计算与 embedding 缓存 | questions | features/*.parquet | SentenceTransformer | 降级 TF-IDF |
| signals | Trends 拉取与**存档快照** | keywords.yaml | signals 表 | pytrends | R2 降级为 R1 |
| models | R0-R4 实现 | features + signals | predictions 表 | sklearn / statsmodels / torch | 单路线失败回退低路线 |
| eval | 回测与指标 | predictions + questions | metrics 表 | 自研 harness | 无（离线任务） |
| report | 月报生成 | predictions + metrics | reports/YYYY-MM.md | jinja2 + matplotlib | LLM 失败 → 模板报告 |

## 3. 数据流（含失败路径）

```
[源A] [源B] [源C] ──fetch──▶ [raw/ 快照] ──clean/dedup──▶ [questions]
   │                            │                            │
   │ 源B失败:                    │ 页面被删:                  ├─▶ [features] ─▶ [models] ─▶ [predictions]
   │ 跳过+标记stale              │ 快照仍在,可重解析           │        ▲                │
   ▼                            ▼                            │        │                ▼
 报告注明「数据截至X」      无影响                          │   [signals]          [eval] ─▶ [metrics]
                                                             │     │ 可用?                │
                                                             │     ├─ yes → R2(w>0)      ▼
                                                             │     └─ no  → w=0,回退R1  [report] ─▶ 月报
                                                             │                  │
                                                             └── embedding缺失 ─┴─▶ TF-IDF 回退
```

## 4. 接口设计

### 4.1 源适配器协议（collector）

```python
class SourceAdapter(Protocol):
    name: str
    def fetch(self, since: date) -> list[RawQuestion]: ...

# RawQuestion = {
#   source: str, source_url: str, fetched_at: datetime,
#   raw_text: str, raw_html_path: Path, exam_date_hint: str | None,
# }
```

sources.yaml（新数据源 = 实现 adapter + 注册，无需改其他模块）：

```yaml
- name: ielts-blog
  enabled: true
  schedule: weekly            # weekly | post-exam+1d
  adapter: collector.adapters.ielts_blog.IeltsBlogAdapter
- name: xhd
  enabled: true
  schedule: post-exam+1d
  adapter: collector.adapters.xhd.XhdAdapter
```

### 4.2 存储接口

SQLite DDL 摘要（questions 全字段见 MODEL_MECHANISM §2.4）：

```sql
CREATE TABLE questions (
  qid TEXT PRIMARY KEY, exam_date TEXT NOT NULL, date_precision TEXT,
  region TEXT, module TEXT, task TEXT, qtype TEXT,
  topic_cluster TEXT, subtopic TEXT,
  text_en TEXT NOT NULL, text_orig TEXT,
  source TEXT, source_url TEXT, recall_quality TEXT,
  annotated_by TEXT, collected_at TEXT NOT NULL
);
CREATE TABLE taxonomy (
  term TEXT PRIMARY KEY, parent TEXT, status TEXT,   -- active / candidate / retired
  added_at TEXT, added_by TEXT
);
CREATE TABLE signals (
  keyword TEXT, month TEXT, value REAL,
  pulled_at TEXT, snapshot_id TEXT,                  # 存档快照，防 Trends 回溯修订
  PRIMARY KEY (keyword, month, snapshot_id)
);
CREATE TABLE predictions (
  id INTEGER PRIMARY KEY, model TEXT, version TEXT, target_month TEXT,
  payload JSON, created_at TEXT
);
CREATE TABLE metrics (
  id INTEGER PRIMARY KEY, model TEXT, eval_window TEXT,
  metric TEXT, value REAL, created_at TEXT
);
```

parquet 布局：`features/embeddings-{model_version}.parquet`（qid + dim_0..383）、`features/monthly_counts.parquet`（month × topic/subtopic 计数矩阵）。

### 4.3 模型接口（models）

```python
class RouteModel(Protocol):
    name: str            # "r0" | "r1" | "r2" | "r3-report" | "r4"
    def fit(self, questions: pd.DataFrame,
            signals: pd.DataFrame | None) -> None: ...
    def predict(self, month: str) -> Prediction: ...

# Prediction = {
#   dist: dict[str, float],            # 类别 → 概率
#   rising: list[RisingItem],          # 升温榜（含 r_i、证据链）
#   ci: dict[str, tuple[float,float]], # bootstrap 90% CI
#   meta: dict,                        # 模型版本、数据截止日、降级标记
# }
```

models.yaml 注册制：新路线实现协议 + 注册，即可被 backtest / report 自动调用。

### 4.4 CLI 接口

```
ielts collect  [--source NAME]                    # 采集（默认全部启用源）
ielts annotate [--since DATE]                     # 标注流水线（L1→L2→L3）
ielts signals pull                               # Trends 拉取 + 存档快照
ielts backtest --route r1 --from 2025-01 --to 2025-12
ielts report   --month 2026-09 [--route r2]       # 月报
ielts quality                                     # 数据质量报告（§2.5 指标）
```

### 4.5 配置

config.yaml：路径、DB 位置、embedding 模型名与版本、LLM provider（key 走环境变量引用，**绝不入库**）、回测默认窗口、bootstrap 次数。

## 5. 失败降级矩阵

| 故障 | 检测方式 | 降级动作 | 报告标注 |
|------|---------|---------|---------|
| 数据源不可达 | HTTP 5xx / 超时 >30s | 跳过该源，用其余源 + 缓存数据继续 | 「数据截至 X」 |
| 本月数据缺口 | 月覆盖率 <60% | bootstrap 比例提高，CI 加宽 | 「本月数据稀疏，置信区间已放宽」 |
| Trends 配额 / 失败 | 429 / 响应异常 | R2 权重 w→0，回退 R1 | 「外部信号缺失」 |
| LLM API 失败 | 重试 3 次失败 | 标注回退 L2；报告回退纯模板 | 「标注置信降低」 |
| embedding 模型缺失 | 启动自检 | TF-IDF 回退（聚类质量降级） | 「聚类质量降级」 |
| DB 损坏 | integrity check | 从 raw/ 全量重建（管道设计为幂等） | 重建日志附报告 |

设计原则：**任何单点失败都不阻断月报产出**，只降低质量并在报告头部声明。降级路径必须每季度干跑一次（防「救援路径从未走过」的假阳性）。

## 6. 可扩展性

| 扩展方向 | 做法 | 成本 |
|---------|------|------|
| 新数据源 | 实现 SourceAdapter + sources.yaml 注册 | 1-3 人日/源 |
| 新模型路线 | 实现 RouteModel + models.yaml 注册 | 按路线而定 |
| 新考试（TOEFL / PTE） | taxonomy profile + 采集器复用（回忆题模式相同） | 5-10 人日 |
| 数据量 ×10（>2 万题） | SQLite → DuckDB；采集加并发与限速 | 2-3 人日 |
| 多考区独立预测 | region 维度加入条件分布（§4.1a 的 W_t 按考区过滤） | 3-5 人日 |
| Web 界面 | report 模块加 HTML 渲染（jinja2 已就位） | 5-8 人日 |

## 7. 部署形态

| 形态 | 适用 | 配置要求 | 说明 |
|------|------|---------|------|
| 本机 cron | 开发 / 个人使用 | 任意 4 核 16GB（见 SERVER_REQUIREMENTS 最小档） | 每周 collect+annotate，每月 1 号 report |
| 轻量 VPS | 持续运行 | 2C4G，¥30-60/月 | R0-R3(API) 全流程 |
| GPU 按需租用 | R4 实验 | 4090，~¥2/小时 | 训练完即释放，不常驻 |

硬件细节与三档推荐配置见 [SERVER_REQUIREMENTS.md](SERVER_REQUIREMENTS.md)。
