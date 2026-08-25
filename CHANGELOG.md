# Changelog

## v1.1.0 (2026-08-25)

- **LLM 层启用**：L3 标注（DeepSeek/GLM/OpenAI）+ 报告/预判叙述，数字防幻觉校验（2 位小数容差）
- **数据扩充**：新增年度归档采集（`/YYYY/page/N/` 突破分类分页限制），2020-2025 历史题全覆盖
- **明日预判命令**：`ielts tomorrow --date YYYY-MM-DD`（R0 分布 + R1 升温榜 + 题型 + 季节 + LLM 解读）
- **日期修复**：标题无日期文章从 JSON-LD datePublished 恢复真实日期
- **题型推断增强**：双方观点对比模式（some…while others）识别

## v1.0.0 (2026-08-25)

- 全管道实现：采集（ielts-blog 正文多题提取 / ielts777 / 合成源）→ 清洗去重 → 三级标注 → SQLite 入库
- R0/R1/R2 模型 + walk-forward 回测（B1-B4 基线对照）+ 8 项指标
- 月报生成（jinja2 + matplotlib + LLM 叙述可选）
- CLI：collect / annotate / signals pull / backtest / report / quality / clusters
- 21 项单元测试
