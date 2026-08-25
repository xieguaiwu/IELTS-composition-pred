"""配置加载：config.yaml / sources.yaml / models.yaml → 对象。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class Config:
    root: Path
    data: dict[str, Any]
    sources: list[dict[str, Any]]
    models: list[dict[str, Any]]

    # ---- 路径（绝对） ----
    @property
    def raw_dir(self) -> Path:
        return self.root / self.data["paths"]["raw_dir"]

    @property
    def db_path(self) -> Path:
        return self.root / self.data["paths"]["db_path"]

    @property
    def features_dir(self) -> Path:
        return self.root / self.data["paths"]["features_dir"]

    @property
    def reports_dir(self) -> Path:
        return self.root / self.data["paths"]["reports_dir"]

    def section(self, name: str) -> dict[str, Any]:
        return self.data.get(name, {})

    def ensure_dirs(self) -> None:
        for d in (self.raw_dir, self.features_dir, self.reports_dir):
            d.mkdir(parents=True, exist_ok=True)


def load_config(root: str | Path | None = None) -> Config:
    """从项目根目录加载全部 YAML 配置。

    root 缺省时向上查找含 config.yaml 的目录（从 cwd 开始）。
    """
    root = Path(root) if root else _discover_root()
    data = yaml.safe_load((root / "config.yaml").read_text(encoding="utf-8"))
    sources = yaml.safe_load((root / "sources.yaml").read_text(encoding="utf-8")) or []
    models = yaml.safe_load((root / "models.yaml").read_text(encoding="utf-8")) or []
    return Config(root=root.resolve(), data=data, sources=sources, models=models)


def _discover_root() -> Path:
    cur = Path.cwd().resolve()
    for d in [cur, *cur.parents]:
        if (d / "config.yaml").exists():
            return d
    raise FileNotFoundError("config.yaml not found in cwd or any parent directory")


def llm_api_key(cfg: Config) -> str | None:
    """LLM API key 只从环境变量读取，绝不入库。"""
    provider = cfg.section("llm").get("provider", "")
    key_env = {
        "deepseek": "DEEPSEEK_API_KEY",
        "glm": "GLM_API_KEY",
        "openai": "OPENAI_API_KEY",
    }.get(provider, "")
    return os.environ.get(key_env) or None
