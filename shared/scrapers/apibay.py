"""
ApiBay 爬虫（The Pirate Bay API 镜像）
API 地址：https://apibay.org/q.php?q=<keyword>&cat=<category>

特点：
  - 纯 JSON API，无需解析 HTML
  - 返回数据完整：标题、大小、做种数、info_hash
  - 国内直连可用
  - 资源丰富（全球最大 BT 站之一的镜像）
"""
from __future__ import annotations

from typing import Dict, List, Optional
from urllib.parse import quote_plus

from shared.models import Resource
from shared.scrapers.base import BaseScraper, make_resource_id, parse_format, parse_keywords, parse_quality

# apibay 分类码
# 200 = Video (All), 201 = Movies, 202 = TV, 300 = Games, 400 = Applications
CATEGORY_MAP = {
    "movie": "201",
    "tv": "205",
    "software": "300",
    "game": "400",
    "other": "0",  # 0 = 全部
}

# 备用域名
_DOMAINS = [
    "https://apibay.org",
    "https://apibay.se",
]


class ApiBayScraper(BaseScraper):
    name = "apibay"
    display_name = "ApiBay(TPB)"

    def __init__(
        self,
        timeout: int = 15,
        max_results: int = 30,
        proxies: Optional[Dict[str, str]] = None,
        resource_type: str = "other",
    ):
        super().__init__(timeout=timeout, max_results=max_results, proxies=proxies)
        self._resource_type = resource_type

    async def search(self, keyword: str, resource_type: str = "") -> List[Resource]:
        rtype = resource_type or self._resource_type
        cat = CATEGORY_MAP.get(rtype, "0")
        encoded = quote_plus(keyword)
        results: List[Resource] = []

        async with self._build_client() as client:
            for domain in _DOMAINS:
                url = f"{domain}/q.php?q={encoded}&cat={cat}"
                try:
                    resp = await client.get(url)
                    if resp.status_code != 200:
                        continue
                    data = resp.json()
                    if isinstance(data, list):
                        results = self._parse(data)
                        if results:
                            break
                except Exception:
                    continue

        return results[:self.max_results]

    def _parse(self, data: list) -> List[Resource]:
        results: List[Resource] = []

        for item in data:
            try:
                name = item.get("name", "").strip()
                if not name or name == "No results returned":
                    continue

                info_hash = item.get("info_hash", "")
                if not info_hash:
                    continue

                # 构建磁力链接
                magnet = (
                    f"magnet:?xt=urn:btih:{info_hash}"
                    f"&dn={quote_plus(name)}"
                )

                # 大小（API 直接返回字节数）
                size_bytes = int(item.get("size", 0) or 0)

                # 做种/下载
                seeders = int(item.get("seeders", -1) or -1)
                leechers = int(item.get("leechers", -1) or -1)

                resource = Resource(
                    id=info_hash.lower(),
                    title=name,
                    magnet=magnet,
                    size_bytes=size_bytes,
                    seeders=seeders,
                    leechers=leechers,
                    source=self.name,
                    file_format=parse_format(name),
                    quality=parse_quality(name),
                    keywords=parse_keywords(name),
                )
                results.append(resource)

            except Exception:
                continue

        return results
