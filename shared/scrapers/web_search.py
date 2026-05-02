"""
搜索引擎 API 爬虫
通过通用搜索引擎（Google/Bing/SerpAPI）搜索全网资源页面，提取其中的磁力链接

作为固定源的补充：当固定源结果不够好时，扩大搜索范围到整个互联网
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional
from urllib.parse import unquote

from bs4 import BeautifulSoup

from shared.models import Resource
from shared.scrapers.base import BaseScraper, make_resource_id, parse_format, parse_keywords, parse_quality, parse_size

# 磁力链接正则
MAGNET_RE = re.compile(r"magnet:\?xt=urn:btih:[a-zA-Z0-9]{32,40}[^\s\"'<>]*", re.IGNORECASE)


class WebSearchScraper(BaseScraper):
    """
    通用搜索引擎爬虫

    支持两种模式：
      1. SerpAPI（推荐，稳定）：需要 API Key，免费额度 100次/月
      2. Bing Web Search API：需要 Azure API Key
    """

    name = "web_search"
    display_name = "搜索引擎(全网)"

    def __init__(
        self,
        provider: str = "serpapi",     # serpapi / bing
        api_key: str = "",
        timeout: int = 20,
        max_results: int = 20,
        proxies: Optional[Dict[str, str]] = None,
    ):
        super().__init__(timeout=timeout, max_results=max_results, proxies=proxies)
        self.provider = provider
        self.api_key = api_key

    async def search(self, keyword: str) -> List[Resource]:
        if not self.api_key:
            return []

        # 构造搜索词：加上磁力相关关键词，引导搜索引擎找到资源页
        search_query = f"{keyword} magnet 磁力 下载"

        if self.provider == "serpapi":
            return await self._search_serpapi(search_query)
        elif self.provider == "bing":
            return await self._search_bing(search_query)
        else:
            return []

    async def _search_serpapi(self, query: str) -> List[Resource]:
        """通过 SerpAPI 搜索 Google 结果"""
        url = "https://serpapi.com/search.json"
        params = {
            "q": query,
            "api_key": self.api_key,
            "num": 20,
            "hl": "zh-CN",
        }

        async with self._build_client() as client:
            try:
                resp = await client.get(url, params=params)
                if resp.status_code != 200:
                    return []
                data = resp.json()
            except Exception:
                return []

        results: List[Resource] = []
        organic = data.get("organic_results", [])

        for item in organic:
            link = item.get("link", "")
            title = item.get("title", "")
            snippet = item.get("snippet", "")

            # 策略1：直接从搜索结果的 URL/snippet 中提取磁力链接
            magnets = MAGNET_RE.findall(f"{link} {snippet}")
            for mag in magnets:
                results.append(self._build_resource(title, mag))

            # 策略2：如果 URL 像是资源页，尝试访问提取磁力
            if self._looks_like_resource_page(link) and len(results) < self.max_results:
                page_resources = await self._extract_magnets_from_url(link)
                results.extend(page_resources)

        return results[:self.max_results]

    async def _search_bing(self, query: str) -> List[Resource]:
        """通过 Bing Web Search API 搜索"""
        url = "https://api.bing.microsoft.com/v7.0/search"
        headers = {"Ocp-Apim-Subscription-Key": self.api_key}
        params = {"q": query, "count": 20, "mkt": "zh-CN"}

        async with self._build_client() as client:
            try:
                resp = await client.get(url, headers=headers, params=params)
                if resp.status_code != 200:
                    return []
                data = resp.json()
            except Exception:
                return []

        results: List[Resource] = []
        pages = data.get("webPages", {}).get("value", [])

        for page in pages:
            link = page.get("url", "")
            title = page.get("name", "")
            snippet = page.get("snippet", "")

            magnets = MAGNET_RE.findall(f"{link} {snippet}")
            for mag in magnets:
                results.append(self._build_resource(title, mag))

            if self._looks_like_resource_page(link) and len(results) < self.max_results:
                page_resources = await self._extract_magnets_from_url(link)
                results.extend(page_resources)

        return results[:self.max_results]

    async def _extract_magnets_from_url(self, url: str) -> List[Resource]:
        """访问一个网页，提取其中所有磁力链接"""
        async with self._build_client() as client:
            try:
                resp = await client.get(url, timeout=10)
                if resp.status_code != 200:
                    return []
                html = resp.text
            except Exception:
                return []

        results: List[Resource] = []
        magnets = MAGNET_RE.findall(html)

        # 同时尝试从 HTML 结构中提取标题和大小信息
        soup = BeautifulSoup(html, "html.parser")

        for mag in set(magnets):  # 去重
            # 尝试从磁力链接的 dn 参数获取标题
            title = self._extract_dn_from_magnet(mag)
            if not title:
                title = soup.title.string.strip() if soup.title and soup.title.string else url

            # 尝试在页面中找到与该磁力关联的大小信息
            size_str = self._find_size_near_magnet(html, mag)

            results.append(self._build_resource(title, mag, size_str))

        return results

    def _build_resource(self, title: str, magnet: str, size_str: str = "") -> Resource:
        """从搜索引擎结果构建 Resource"""
        return Resource(
            id=make_resource_id(magnet, title),
            title=title,
            magnet=magnet,
            size_bytes=parse_size(size_str),
            seeders=-1,  # 搜索引擎结果通常拿不到做种数
            leechers=-1,
            source=self.name,
            file_format=parse_format(title),
            quality=parse_quality(title),
            keywords=parse_keywords(title),
        )

    @staticmethod
    def _looks_like_resource_page(url: str) -> bool:
        """判断 URL 是否像资源页（BT站、磁力站等）"""
        resource_domains = [
            "btdigg", "magnet", "torrent", "bt", "1337x",
            "rarbg", "nyaa", "piratebay", "rutracker",
            "btsow", "cililian", "cili", "acg",
        ]
        url_lower = url.lower()
        return any(d in url_lower for d in resource_domains)

    @staticmethod
    def _extract_dn_from_magnet(magnet: str) -> str:
        """从磁力链接提取 dn（Display Name）参数"""
        m = re.search(r"[&?]dn=([^&]+)", magnet)
        if m:
            return unquote(m.group(1)).replace("+", " ")
        return ""

    @staticmethod
    def _find_size_near_magnet(html: str, magnet: str) -> str:
        """在 HTML 中查找磁力链接附近的文件大小信息"""
        # 找到磁力链接在 HTML 中的位置，在前后 500 字符内找大小
        idx = html.find(magnet[:50])  # 用前50字符定位
        if idx < 0:
            return ""
        context = html[max(0, idx - 500): idx + 500]
        # 匹配常见大小格式
        m = re.search(r"(\d+\.?\d*)\s*(GB|MB|TB)", context, re.IGNORECASE)
        if m:
            return f"{m.group(1)} {m.group(2)}"
        return ""
