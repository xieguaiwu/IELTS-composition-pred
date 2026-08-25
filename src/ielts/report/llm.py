"""LLM 层：L3 标注 / 报告叙述（防幻觉数字校验）。

- 数字全部由代码计算，LLM 只叙述（MODEL_MECHANISM §4.4b）；
- 生成后自动校验：报告中数字必须能在输入 JSON 中找到，失败重试 ≤3 次，再失败回退模板；
- L3 标注：温度 0 + JSON 解析，失败回退 L2。
"""
from __future__ import annotations

import json
import os
import re
from typing import Any

import httpx

DEFAULT_TIMEOUT = 60.0


def _endpoint(cfg: dict) -> tuple[str, str, str]:
    provider = cfg.get("provider", "")
    base = cfg.get("base_url", "")
    model = cfg.get("model", "")
    if not base:
        base = {
            "deepseek": "https://api.deepseek.com/v1",
            "glm": "https://open.bigmodel.cn/api/paas/v4",
            "openai": "https://api.openai.com/v1",
        }.get(provider, "")
    if not model:
        model = {
            "deepseek": "deepseek-chat",
            "glm": "glm-4-flash",
            "openai": "gpt-4o-mini",
        }.get(provider, "")
    return provider, base, model


def _key(provider: str) -> str | None:
    env = {"deepseek": "DEEPSEEK_API_KEY", "glm": "GLM_API_KEY",
           "openai": "OPENAI_API_KEY"}.get(provider, "")
    return os.environ.get(env)


def _chat(cfg: dict, messages: list[dict], temperature: float = 0.0,
          max_tokens: int = 2000) -> str | None:
    provider, base, model = _endpoint(cfg)
    key = _key(provider)
    if not key or not base:
        return None
    try:
        r = httpx.post(
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": model, "messages": messages,
                  "temperature": temperature, "max_tokens": max_tokens},
            timeout=DEFAULT_TIMEOUT,
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]
    except Exception:
        return None


def _extract_numbers(text: str) -> set[str]:
    """报告中的数字集合（百分比/小数/整数）。"""
    out = set()
    for m in re.finditer(r"\d+(?:\.\d+)?%?", text):
        out.add(m.group(0).rstrip("%") if m.group(0).endswith("%") else m.group(0))
    return out


def validate_numbers(report_text: str, source_json: dict) -> bool:
    """防幻觉：报告数字 ⊆ 输入 JSON 数字（2 位小数容差，容忍 LLM 自然舍入）。

    - 含小数点的数字：round 到 2 位后必须能在源数据中找到（源同精度归一）
    - >24 的整数（数据引用，如样本量）：必须精确匹配
    小整数（排名/月份/数量，如 top-3、12 月）允许自由出现。
    """
    src_str = json.dumps(source_json, ensure_ascii=False)
    src_floats = {round(float(m), 2)
                  for m in re.findall(r"\d+\.\d+", src_str)}
    src_ints = set(re.findall(r"(?<![\d.])\d+(?![\d.])", src_str))

    unknown = set()
    for m in re.findall(r"\d+\.\d+", report_text):
        if round(float(m), 2) not in src_floats:
            unknown.add(m)
    for m in re.findall(r"(?<![\d.])\d{2,}(?![\d.])", report_text):
        if int(m) > 24 and m not in src_ints:
            unknown.add(m)
    return len(unknown) == 0


def narrate_report(cfg: dict, data: dict) -> str | None:
    """生成报告叙述段。失败/校验不过 → None（调用方回退模板）。"""
    if not cfg.get("provider"):
        return None
    prompt = (
        "你是雅思备考数据分析师。根据给定的结构化数据，用简洁中文写 3 段报告叙述："
        "①下月话题分布要点 ②子话题升温榜解读 ③数据质量与回测成绩提醒。"
        "铁律：只允许使用数据中出现的数字，禁止新增任何数字；不承诺任何原题命中。\n\n"
        f"数据:\n{json.dumps(data, ensure_ascii=False)}"
    )
    for _ in range(3):
        text = _chat(cfg, [{"role": "user", "content": prompt}])
        if text and validate_numbers(text, data):
            return text
    return None


# ---- L3 标注 ----

def l3_classify(text_en: str, fallback_cluster: str) -> dict | None:
    """L3 标注单题。返回 {topic_cluster, subtopic} 或 None（回退 L2/L1）。"""
    from ..config import load_config

    cfg = load_config()
    llm_cfg = cfg.section("llm")
    if not llm_cfg.get("provider"):
        return None
    prompt = (
        "将雅思写作 Task 2 题目分类。taxonomy 类别："
        "EDU教育/TECH_SOC科技社会/ENV环境/HEALTH健康/GOV_ECON政府经济/CRIME犯罪/WORK工作/OTHER其他。"
        "输出严格 JSON：{\"topic_cluster\":\"...\", \"subtopic\":\"cluster:short-name\"}。\n"
        f"题目：{text_en}\n"
        f"参考类别（规则引擎初判）：{fallback_cluster}"
    )
    for _ in range(2):
        out = _chat(llm_cfg, [{"role": "user", "content": prompt}], temperature=0.0, max_tokens=200)
        if not out:
            return None
        m = re.search(r"\{.*\}", out, re.S)
        if not m:
            continue
        try:
            d = json.loads(m.group(0))
            if d.get("topic_cluster") in ("EDU", "TECH_SOC", "ENV", "HEALTH",
                                          "GOV_ECON", "CRIME", "WORK", "OTHER"):
                return d
        except json.JSONDecodeError:
            continue
    return None
