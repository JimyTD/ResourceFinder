"""
Jackett 适配器
需要用户自行部署 Jackett 服务，并在 config.yaml 中配置 jackett.url 和 jackett.api_key
Jackett API 文档：https://github.com/Jackett/Jackett#api
"""
from __future__ import annotations

from typing import List, Optional

from shared.models import Resource
from shared.scrapers.base import BaseScraper, parse_size


class JackettScraper(BaseScraper):
    name = "jackett"
    display_name = "Jackett"

    def __init__(
        self,
        jackett_url: str = "http://localhost:9117",
        api_key: str = "",
        timeout: int = 20,
        max_results: int = 40,
        proxies: Optional[dict] = None,
    ):
        super().__init__(timeout=timeout, max_results=max_results, proxies=proxies)
        self.jackett_url = jackett_url.rstrip("/")
        self.api_key = api_key

    async def search(self, keyword: str) -> List[Resource]:
        if not self.api_key:
            return []

        # Jackett Torznab 聚合搜索端点
        url = (
            f"{self.jackett_url}/api/v2.0/indexers/all/results"
            f"?apikey={self.api_key}&Query={self.encode_keyword(keyword)}"
            f"&_=0"
        )

        results: List[Resource] = []
        async with self._build_client() as client:
            try:
                resp = await client.get(url)
                if resp.status_code != 200:
                    return []
                data = resp.json()
                results = self._parse(data)
            except Exception:
                return []

        return results[: self.max_results]

    def _parse(self, data: dict) -> List[Resource]:
        """解析 Jackett JSON 响应"""
        results: List[Resource] = []
        items = data.get("Results", [])

        for item in items:
            try:
                title = item.get("Title", "").strip()
                if not title:
                    continue

                # 磁力链接
                magnet = item.get("MagnetUri", "") or ""
                if not magnet:
                    # 有时只有 Link（种子文件链接），跳过
                    continue

                # 大小（Jackett 返回字节数）
                size_bytes = item.get("Size", -1) or -1

                # 做种/下载
                seeders = item.get("Seeders", -1)
                if seeders is None:
                    seeders = -1
                leechers = item.get("Peers", -1)
                if leechers is None:
                    leechers = -1

                resource = self._make_resource(
                    title=title,
                    magnet=magnet,
                    seeders=int(seeders),
                    leechers=int(leechers),
                )
                # Jackett 直接给字节数，覆盖 parse_size 的结果
                if size_bytes > 0:
                    resource.size_bytes = int(size_bytes)

                results.append(resource)

            except Exception:
                continue

        return results
