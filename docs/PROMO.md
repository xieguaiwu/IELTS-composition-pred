# IELTS-pred 宣传文案

> 项目：IELTS Composition Topic Predictor v1.1.0（MIT 开源）
> 定位基调：**诚实的数据工具，不是押题神器** —— 这是本项目最大的卖点，所有文案坚持这一点。

---

## 1. 一句话定位（候选）

1. 雅思写作 Task 2 话题趋势仪表盘：不押题，只把方向算给你看。
2. 用 425 道真题回忆、三级标注、四条回测基线，回答「下个月考什么方向」。
3. 市面上唯一敢给每个预测附置信区间和回测成绩的雅思备考工具。

---

## 2. 完整版宣传文案（产品主页 / 公众号长文）

### 雅思写作备考，最贵的不是课，是练错方向

你花三个月背了 20 篇「环境类」范文，结果连着两场考的都是科技与教育——不是你不努力，是方向判断从来靠猜。

**IELTS-pred 做的事很简单：把「猜」换成「算」。**

它持续采集全球考生回忆的雅思写作 Task 2 真题（2020–2026 六个考试年度，425 题），经过清洗、去重、三级标注（规则 → 朴素贝叶斯 → 大模型精标，99.8% 题目由 LLM 完成分类），建成结构化的题库——每一道题都有话题类别、子话题、题型、考试日期、来源记录。

然后，它回答三个问题：

**① 下个月，哪些话题在升温？**
系统对每个子话题做时序分析：突发信号（Poisson z 分数）+ 持续趋势（Theil-Sen 斜率）+ 稳健检验（Mann-Kendall），合成升温分，输出 top-5 升温榜。比如 2026-08 的预判中，「住房短缺」「城市住房」「旅游住宿」三个住房相关子话题集中升温——这种信号，刷机经的人看不到。

**② 明天考什么方向？**
考试日前一天输出「明日预判」：8 大话题类别的概率分布（附 90% 置信区间）、题型分布、历史同月参考，再由大模型写出人话解读。

**③ 这预测靠谱吗？**
这是它和其他「机经」最不一样的地方——**每个预测都附带证据**。类别概率有 bootstrap 置信区间，升温榜有近 3 月计数和趋势 t 值作证据链，每份报告附 walk-forward 回测成绩卡（8 项指标、对照 4 条基线），且全部通过防泄漏协议：训练只用预测时点之前的数据，外部信号只用历史快照。

### 为什么敢说它诚实？

- **数字全部由代码计算**。大模型只负责把表格讲成人话，生成后自动做数字比对校验，对不上就回退模板——防幻觉护栏，不是口头承诺。
- **Google Trends 信号做 Granger 因果检验**，过不了就不融合，信号不可达自动降级，任何单点失败只降级不阻断。
- **不做的也写清楚**：具体题目原文不可预测，R4 深度模型（LSTM/Transformer）在数据不足 3000 题前不启动——先承认边界，再谈能力。
- **全流程可审计**：MIT 开源、21 项单元测试、原始 HTML 快照不可变存档。

### 它不是什么

它不是押题神器，不承诺任何原题命中，不碰官方题库逆向。它是你的**备考范围规划器**：把有限的时间，花在正在升温的方向上。

> 数据会告诉你风从哪来。剩下的，交给你的笔。

**立即体验**：`ielts collect && annotate && tomorrow`，或每月 1 日看月度趋势报告，考前一天看明日预判。

---

## 3. 社交媒体短文案

### 3.1 小红书 / 微博版（~150 字）

考雅思写作，最怕练错方向 😩

我用一个开源工具替代了玄学机经：
📊 425 道真题回忆 → 大模型三级标注 → 时序升温检测
🔥 每月输出「子话题升温榜」：住房短缺、远程办公、生成式 AI……谁在升温一目了然
🎯 考前一天出「明日预判」：8 大话题概率 + 置信区间 + 题型分布
✅ 最戳我的是：每个预测附回测成绩，LLM 数字全部机器校验——**它承认自己不押题，但每个数字都有依据**

方向对了，努力才不浪费。开源地址见评论区 📌

### 3.2 知乎版（~400 字）

**雅思作文预测，为什么我说"统计趋势"比"押题机经"靠谱**

先亮结论：具体题目不可预测，官方题库不公开、回忆题重复率 <5%，任何声称"命中原题"的都是幸存者偏差。但话题方向是另一回事——它是分布级的规律，可学、可测、可回测。

我做了个开源系统（IELTS-pred），核心就三件事：

1. **数据**：持续采集全球考生回忆（2020–2026 共 425 题），sha1 去重 + 多源互证，规则/贝叶斯/LLM 三级标注，99.8% 由大模型精标；
2. **模型**：R0 统计基线（Dirichlet 平滑）→ R1 时序雷达（embedding 聚类 + Poisson z + Mann-Kendall 升温检测）→ R2 外部信号（Google Trends 滞后融合，Granger 因果过滤，不可达自动降级）；
3. **裁判**：walk-forward 滚动回测，对照 4 条基线、8 项指标，附 bootstrap 置信区间——**预测没有回测成绩，就不该进报告**。

最值得说的设计：LLM 只负责解读，数字全部由代码计算，生成后自动比对校验，失败回退模板。防幻觉是工程实现，不是口头承诺。

方向判断这件事，让数据说话。它不保证你考到原题，但保证你的复习范围不是拍脑袋。

---

## 4. Developer Pitch（GitHub / 开源社区，English）

**IELTS-pred — A data-driven trend radar for IELTS Writing Task 2, built on honest statistics instead of hype.**

- **Pipeline**: pluggable source adapters (IELTS-Blog, IELTS777) → immutable raw snapshots → sha1 dedup + multi-source merge → 3-tier annotation (rules → Naive Bayes → LLM, 424/425 questions LLM-labeled)
- **Models**: R0 Dirichlet-smoothed baseline → R1 subtopic radar (384-d embeddings + UMAP/HDBSCAN clustering, Poisson-z + Theil-Sen + Mann-Kendall trend fusion) → R2 Google Trends lagged fusion with Granger-causality gating and automatic degradation
- **Honesty by design**: walk-forward backtests vs 4 baselines, 8 metrics, bootstrap 90% CIs, strict leakage rules (train-on-past-only, snapshot-only signals), LLM narration with machine-verified numbers and template fallback
- **Engineering**: 21 unit tests, graceful-degradation matrix, cron-ready CLI (`collect/annotate/backtest/report/tomorrow`), MIT licensed, everything auditable end-to-end
- **R4 (LSTM/Transformer)** is deliberately gated behind ≥3000 questions — we'd rather be honest than overfit.

---

## 5. 技术底座速览（给合作伙伴 / 技术评审看的一页）

| 维度 | 事实 |
|------|------|
| 数据规模 | 425 题（2020–2026，全球回忆题），157MB 原始快照，SQLite 8 表结构化 |
| 标注体系 | L1 规则（兜底）→ L2 朴素贝叶斯（批量）→ L3 LLM（精标，424/425 题） |
| 特征 | 384 维 MiniLM embedding、月度计数、EWMA 统计、季节项、Trends 外部热度 |
| 模型路线 | R0 统计基线 / R1 时序雷达 / R2 滞后融合（三级降级矩阵） |
| 评估协议 | walk-forward + B1–B4 基线 + 8 指标（top-1/top-3/KL/Brier/ECE/P@5/recall/提前量）+ bootstrap CI |
| 防幻觉 | 数字代码计算 + LLM 叙述 + 生成后自动比对 + 模板回退 |
| 质量门槛 | 21 项单元测试、防泄漏 5 条硬约束、回测不过不进生产 |
| 部署 | cron 每周采集 + 每月报告，任何单点失败只降级不阻断 |
| 开源 | MIT，GitHub: xieguaiwu/IELTS-composition-pred |

---

## 6. 使用场景文案（短句，供 Banner / 落地页复用）

- 「不押题，把方向算给你看」
- 「每个预测，都附证据链」
- 「考前 24 小时，看明天的风向」
- 「425 道真题，算出 8 大话题的下一个月」
- 「LLM 只讲人话，数字只信代码」
