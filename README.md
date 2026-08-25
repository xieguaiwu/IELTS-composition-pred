# IELTS Composition Topic Predictor

> 雅思写作 Task 2 话题趋势分析与备考辅助系统 —— 基于公开考生回忆数据，回答「最近哪些话题在升温、下个月话题分布大概什么样、明天考试可能考什么方向」。

![Python](https://img.shields.io/badge/Python-3.10%2B-blue) ![License](https://img.shields.io/badge/License-MIT-green)

## 这是什么 / 不是什么

**是**：一个趋势分析辅助备考工具。输出话题类别概率分布、子话题升温榜、题型分布，并附置信区间与历史回测成绩。

**不是**：

- ❌ 不是押题神器。具体题目原文不可预测，本系统不承诺任何原题命中。
- ❌ 不做官方题库逆向工程，不做任何考试作弊辅助。
- ❌ 所有预测都附带置信区间与历史回测成绩，不提供「保证」。

**可预测的（本系统输出）**：

1. 话题类别的概率分布（教育 / 科技与社会 / 环境 / 健康 / 政府经济 / 犯罪 / 工作…）
2. 子话题的升温方向（如「生成式 AI」「住房短缺」「远程办公」）
3. 题型分布（agree/disagree 等）

**不可预测的（显式放弃）**：具体题目原文、原题命中。

## 核心特性

| 模块 | 说明 |
|------|------|
| 数据采集 | ielts-blog / ielts777 / 可插拔 SourceAdapter 协议，原始 HTML 不可变快照 |
| 数据管道 | 清洗 → 去重（sha1 qid + 多源合并）→ 三级标注（L1 规则 → L2 朴素贝叶斯 → L3 LLM） |
| 预测模型 | R0 统计基线（Dirichlet 平滑）/ R1 子话题时序（Poisson z + Theil-Sen + Mann-Kendall）/ R2 外部信号（Google Trends 滞后融合，自动降级） |
| 回测框架 | walk-forward 滚动回测 + B1-B4 基线对照 + 8 项指标（top-1/KL/Brier/ECE/P@5…） |
| 明日预判 | `ielts tomorrow`：考试日前一天输出话题/子话题/题型预判 + LLM 综合解读 |
| LLM 防幻觉 | 报告中数字全部由代码计算，生成后自动数字比对校验，失败回退模板 |
| 部署 | cron 每周采集 + 每月报告，任何单点失败只降级不阻断 |

## 快速开始

```bash
# 1. 安装
git clone https://github.com/xieguaiwu/IELTS-composition-pred.git
cd IELTS-composition-pred
python -m venv .venv && source .venv/bin/activate
pip install -e .            # 或 pip install -r <见 pyproject.toml>

# 2. 采集（真实数据源）
ielts collect --since 2024-01-01
# 或使用合成数据演示全管道（无网络）
ielts collect --synth

# 3. 标注（L1 规则；配置 LLM 后可用 L3 提升质量）
ielts annotate
#   启用 LLM 标注（可选）：
#   export DEEPSEEK_API_KEY=your_key   # 或 GLM_API_KEY / OPENAI_API_KEY
#   ielts annotate --use-l3

# 4. 回测 + 基线对照
ielts backtest --route r1 --from 2025-01 --to 2026-06

# 5. 明日预判（考试日前一天）
ielts tomorrow --date 2026-08-26

# 6. 月度报告
ielts report --month 2026-09 --route r1

# 7. 数据质量
ielts quality
```

### LLM 配置（可选）

LLM 层用于：L3 高精度标注、报告/预判的叙述解读。API key 只从环境变量读取，**绝不入库**：

```yaml
# config.yaml
llm:
  provider: "deepseek"   # deepseek | glm | openai | ""（禁用）
```

```bash
export DEEPSEEK_API_KEY=your_key
```

## 系统架构

```
公开回忆题源 → 采集/清洗/三级标注 → SQLite 题库 → 特征(类别分布/子话题时序/外部热度)
→ 路线模型(R0统计 → R1聚类时序 → R2滞后融合) → walk-forward 回测 → 月度趋势报告
```

模块划分与接口契约见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)，数学机制见 [docs/MODEL_MECHANISM.md](docs/MODEL_MECHANISM.md)。

## 数据源

| 源 | 类型 | 说明 |
|----|------|------|
| [IELTS-Blog](https://www.ielts-blog.com/recent-ielts-exams/) | 考生回忆（全球） | 文章正文含全部听说读写题；分页受限时用年度归档 `/YYYY/page/N/` 抓取 |
| [IELTS777](https://www.ielts777.com/) | 回忆聚合 | 季度聚合页，含 Type/Topic/Exam date 元数据 |
| 合成源（内置） | 演示/测试 | 按真实分布采样，离线端到端验证 |

> 数据来源为考生回忆等非官方数据，存在回忆偏差与考区偏差。多源互证 + 报告质量声明缓解，无法消除。

## 技术路线（R0-R4）

| 路线 | 一句话 | 状态 |
|------|--------|------|
| R0 统计基线 | Dirichlet 平滑频率 + 条件分布 | ✅ 已实现 |
| R1 子话题雷达 | embedding 聚类 + 时序升温检测 | ✅ 已实现（聚类增强需 ≥1500 题） |
| R2 滞后信号 | Trends 热度滞后融合（Granger 过滤） | ✅ 已实现（信号不可达自动降级 R1） |
| R3 LLM 辅助 | L3 标注 / 报告解读 / 模拟题 | ✅ 标注+解读已实现（防幻觉护栏） |
| R4 深度时序 | LSTM/Transformer（条件触发） | ⏸ 数据 ≥3000 题且 R1/R2 饱和后启用 |

推荐实施顺序与完整对比见 [docs/ROUTES.md](docs/ROUTES.md)。

## 目录结构

```
├── src/ielts/            # 主代码
│   ├── collector/        # 数据源适配器（可插拔）
│   ├── pipeline/         # 清洗/去重/三级标注
│   ├── models/           # R0/R1/R2 路线模型
│   ├── eval/             # walk-forward 回测 + 基线 + 指标
│   ├── report/           # 月报渲染 + LLM 叙述（防幻觉）
│   ├── signals/          # Google Trends 存档快照
│   └── cli.py            # CLI 入口
├── scripts/              # 工具脚本（归档采集、数据修复）
├── docs/                 # 设计文档（架构/机制/路线/服务器要求）
├── config.yaml           # 主配置
├── sources.yaml          # 数据源注册表
└── models.yaml           # 模型注册表
```

## 免责声明

本系统输出为统计趋势估计，基于考生回忆等非官方数据，存在回忆偏差与考区偏差。预测结果仅供备考范围规划参考，不构成任何形式的考试内容承诺。

## License

[MIT](LICENSE)
