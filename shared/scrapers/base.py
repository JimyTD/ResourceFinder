"""
爬虫基类
所有搜索源继承此基类，实现 search() 方法
"""
from __future__ import annotations

import hashlib
import re
from abc import ABC, abstractmethod
from typing import Dict, List, Optional
from urllib.parse import quote_plus

import httpx

from shared.models import Resource


# ── 工具函数 ──────────────────────────────────────────────────────────────────

# 画质关键词映射，按优先级从高到低
QUALITY_PATTERNS = [
    (r"\b(4K|2160[Pp]|UHD)\b", "4K"),
    (r"\b(1080[Pp]|FHD|Full.?HD)\b", "1080P"),
    (r"\b(720[Pp]|HD)\b", "720P"),
    (r"\b(480[Pp]|SD)\b", "480P"),
    (r"\b(4320[Pp]|8K)\b", "8K"),
]

# 文件格式
FORMAT_PATTERN = re.compile(r"\.(mkv|mp4|avi|rmvb|wmv|mov|flv|ts|m2ts|iso)\b", re.IGNORECASE)

# 画质加成关键词
QUALITY_BOOST_KEYWORDS = ["REMUX", "BluRay", "BDRip", "WEBRip", "HDTV", "HDR", "DolbyVision", "DV", "IMAX"]

# 垃圾/低质关键词（供外部过滤器引用）
JUNK_KEYWORDS = ["TS", "TC", "CAM", "HDCAM", "SCR", "DVDSCR", "Sample", "Trailer", "Teaser"]


def make_resource_id(magnet: str = "", title: str = "") -> str:
    """基于磁力 hash 或标题生成唯一 ID"""
    # 尝试从磁力链接提取 btih hash
    m = re.search(r"btih:([a-fA-F0-9]{40}|[a-zA-Z2-7]{32})", magnet or "")
    if m:
        return m.group(1).lower()
    # fallback: 对标题哈希
    return hashlib.md5((title or magnet).encode()).hexdigest()[:16]


def parse_quality(title: str) -> str:
    """从标题解析画质标识"""
    for pattern, quality in QUALITY_PATTERNS:
        if re.search(pattern, title, re.IGNORECASE):
            return quality
    return ""


def parse_format(title: str) -> str:
    """从标题解析文件格式"""
    m = FORMAT_PATTERN.search(title)
    return f".{m.group(1).lower()}" if m else ""


def parse_keywords(title: str) -> List[str]:
    """从标题提取有意义的关键词（大写标识符）"""
    words = re.findall(r"\b[A-Z][A-Z0-9]{1,}\b", title)
    return list(set(words))


def parse_size(size_str: str) -> int:
    """将大小字符串（如 '1.5 GB'、'700 MB'）转为字节数，失败返回 -1"""
    if not size_str:
        return -1
    size_str = size_str.strip().upper()
    m = re.search(r"([\d.,]+)\s*(GB|MB|KB|TB|B)?", size_str)
    if not m:
        return -1
    try:
        num = float(m.group(1).replace(",", ""))
        unit = m.group(2) or "B"
        multipliers = {"TB": 1024**4, "GB": 1024**3, "MB": 1024**2, "KB": 1024, "B": 1}
        return int(num * multipliers.get(unit, 1))
    except ValueError:
        return -1


# ── 爬虫基类 ──────────────────────────────────────────────────────────────────

class BaseScraper(ABC):
    """所有搜索源的基类"""

    name: str = "base"              # 搜索源标识，子类必须重写
    display_name: str = "Base"      # 显示名称

    def __init__(
        self,
        timeout: int = 15,
        max_results: int = 20,
        proxies: Optional[Dict[str, str]] = None,
    ):
        self.timeout = timeout
        self.max_results = max_results
        self._proxies = proxies

    def _build_client(self) -> httpx.AsyncClient:
        """构建 httpx 异步客户端"""
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }
        kwargs: dict = {
            "headers": headers,
            "timeout": self.timeout,
            "follow_redirects": True,
        }
        if self._proxies:
            kwargs["proxies"] = self._proxies
        return httpx.AsyncClient(**kwargs)

    @abstractmethod
    async def search(self, keyword: str) -> List[Resource]:
        """搜索关键词，返回 Resource 列表"""
        ...

    def _make_resource(
        self,
        title: str,
        magnet: str,
        size_str: str = "",
        seeders: int = -1,
        leechers: int = -1,
    ) -> Resource:
        """便捷方法：构造 Resource 对象"""
        return Resource(
            id=make_resource_id(magnet, title),
            title=title,
            magnet=magnet,
            size_bytes=parse_size(size_str),
            seeders=seeders,
            leechers=leechers,
            source=self.name,
            file_format=parse_format(title),
            quality=parse_quality(title),
            keywords=parse_keywords(title),
        )

    @staticmethod
    def encode_keyword(keyword: str) -> str:
        return quote_plus(keyword)
