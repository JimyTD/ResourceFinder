"""
磁力狗 (magnetdog) 爬虫
搜索地址：https://www.magnetdog.net/search?q=<keyword>
"""
from __future__ import annotations

import re
from typing import List

from bs4 import BeautifulSoup

from shared.models import Resource
from shared.scrapers.base import BaseScraper

# 磁力狗可能会换域名，备用域名列表
_DOMAINS = [
    "https://www.magnetdog.net",
    "https://magnetdog.net",
]


class MagnetDogScraper(BaseScraper):
    name = "magnetdog"
    display_name = "磁力狗"

    async def search(self, keyword: str) -> List[Resource]:
        encoded = self.encode_keyword(keyword)
        results: List[Resource] = []

        async with self._build_client() as client:
            for domain in _DOMAINS:
                url = f"{domain}/search?q={encoded}"
                try:
                    resp = await client.get(url)
                    if resp.status_code != 200:
                        continue
                    results = self._parse(resp.text)
                    if results:
                        break
                except Exception:
                    continue

        return results[: self.max_results]

    def _parse(self, html: str) -> List[Resource]:
        soup = BeautifulSoup(html, "html.parser")
        results: List[Resource] = []

        # 磁力狗的结果列表容器（class 可能随版本变化）
        items = soup.select("div.item") or soup.select("ul.list li") or soup.select("div.result-item")

        for item in items:
            try:
                # 标题
                title_el = item.select_one("a.title") or item.select_one("a[href*='detail']") or item.select_one("a")
                if not title_el:
                    continue
                title = title_el.get_text(strip=True)
                if not title:
                    continue

                # 磁力链接
                magnet = ""
                magnet_el = item.select_one("a[href^='magnet:']")
                if magnet_el:
                    magnet = magnet_el["href"]
                else:
                    # 有时磁力在 data 属性里
                    for el in item.select("[data-magnet]"):
                        magnet = el.get("data-magnet", "")
                        break

                if not magnet:
                    continue

                # 文件大小
                size_str = ""
                size_el = (
                    item.select_one("span.size")
                    or item.select_one(".file-size")
                    or item.select_one("[class*='size']")
                )
                if size_el:
                    size_str = size_el.get_text(strip=True)

                # 做种数
                seeders = -1
                seed_el = item.select_one("span.seed") or item.select_one("[class*='seed']")
                if seed_el:
                    try:
                        seeders = int(re.search(r"\d+", seed_el.get_text()).group())
                    except Exception:
                        pass

                results.append(self._make_resource(title, magnet, size_str, seeders))

            except Exception:
                continue

        return results
