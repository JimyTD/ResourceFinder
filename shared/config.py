"""
配置加载模块
支持从 config.yaml 读取配置，并提供默认值
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml


# 项目根目录
ROOT_DIR = Path(__file__).parent.parent


def _load_yaml(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


class Config:
    """全局配置，从 config.yaml 加载，支持环境变量覆盖"""

    def __init__(self, config_path: Optional[Path] = None):
        path = config_path or (ROOT_DIR / "config.yaml")
        raw = _load_yaml(path)
        self._raw = raw

        # ── 下载 ──────────────────────────────────────────────────
        # 下载配置由 downloader.py 通过 self._raw 直接读取

        # ── 搜索 ──────────────────────────────────────────────────
        search = raw.get("search", {})
        self.search_timeout: int = search.get("timeout", 15)
        self.search_max_concurrent: int = search.get("max_concurrent", 5)
        self.search_max_results_per_source: int = search.get("max_results_per_source", 20)

        # ── 过滤 ──────────────────────────────────────────────────
        filt = raw.get("filter", {})
        self.filter_min_seeders: int = filt.get("min_seeders", 1)
        self.filter_min_size_mb: float = filt.get("min_size_mb", 50)
        self.filter_max_size_gb: float = filt.get("max_size_gb", 0)
        self.filter_preferred_formats: List[str] = filt.get(
            "preferred_formats", [".mkv", ".mp4", ".avi", ".rmvb"]
        )

        # ── 代理 ──────────────────────────────────────────────────
        proxy = raw.get("proxy", {})
        self.proxy_enabled: bool = proxy.get("enabled", False)
        self.proxy_http: str = proxy.get("http", "")
        self.proxy_https: str = proxy.get("https", "")

        # ── Jackett ───────────────────────────────────────────────
        jackett = raw.get("jackett", {})
        self.jackett_enabled: bool = jackett.get("enabled", False)
        self.jackett_url: str = jackett.get("url", "http://localhost:9117")
        self.jackett_api_key: str = os.getenv("JACKETT_API_KEY", jackett.get("api_key", ""))

        # ── 搜索引擎 API（补充源）────────────────────────────────────
        ws = raw.get("web_search", {})
        self.web_search_enabled: bool = ws.get("enabled", False)
        self.web_search_provider: str = ws.get("provider", "serpapi")
        self.web_search_api_key: str = os.getenv("WEB_SEARCH_API_KEY", ws.get("api_key", ""))

        # ── Web App / LLM ─────────────────────────────────────────
        llm = raw.get("llm", {})
        self.llm_provider: str = llm.get("provider", "openai")
        self.llm_base_url: str = os.getenv("LLM_BASE_URL", llm.get("base_url", ""))
        self.llm_api_key: str = os.getenv("LLM_API_KEY", llm.get("api_key", ""))
        self.llm_model: str = llm.get("model", "gpt-4o-mini")

    @property
    def proxies(self) -> Optional[Dict[str, str]]:
        if not self.proxy_enabled:
            return None
        return {
            "http://": self.proxy_http or None,
            "https://": self.proxy_https or None,
        }


# 全局单例，直接 import 使用
_config: Optional[Config] = None


def get_config(config_path: Optional[Path] = None) -> Config:
    global _config
    if _config is None:
        _config = Config(config_path)
    return _config


def reload_config(config_path: Optional[Path] = None) -> Config:
    """强制重新加载配置（测试或热更新时用）"""
    global _config
    _config = Config(config_path)
    return _config
