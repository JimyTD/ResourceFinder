"""
BTDigg 爬虫
搜索地址：https://btdigg.org/search?q=<keyword>
"""
from __future__ import annotations

import re
from typing import List

from bs4 import BeautifulSoup

from shared.models import Resource
from shared.scrapers.base import BaseScraper

_DOMAINS = [
    "https://btdigg.org",
    "https://www.btdigg.org",
]


class BTDiggScraper(BaseScraper):
    name = "btdigg"
    display_name = "BTDigg"

    async def search(self, keyword: str) -> List[Resource]:
        encoded = self.encode_keyword(keyword)
        results: List[Resource] = []

        async with self._build_client() as client:
            for domain in _DOMAINS:
                url = f"{domain}/search?q={encoded}&p=0"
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

        # BTDigg 结果行
        rows = (
            soup.select("table#torrents tr")
            or soup.select("div.torrent")
            or soup.select("ul.torrents li")
            or soup.select("div#search-results div.item")
        )

        for row in rows:
            try:
                # 标题 & 磁力
                title_el = (
                    row.select_one("a.torrent-name")
                    or row.select_one("td.name a")
                    or row.select_one("a[href*='info_hash']")
                    or row.select_one("a[href*='detail']")
                )
                if not title_el:
                    continue
                title = title_el.get_text(strip=True)
                if not title:
                    continue

                # 磁力链接：直接在 href 或 data 属性
                magnet = ""
                magnet_el = row.select_one("a[href^='magnet:']")
                if magnet_el:
                    magnet = magnet_el["href"]
                else:
                    # 尝试从 info_hash 重建磁力
                    hash_el = row.select_one("[data-hash]") or row.select_one("[data-infohash]")
                    if hash_el:
                        ih = hash_el.get("data-hash") or hash_el.get("data-infohash", "")
                        if ih:
                            magnet = f"magnet:?xt=urn:btih:{ih}&dn={self.encode_keyword(title)}"

                if not magnet:
                    continue

                # 大小
                size_str = ""
                size_el = (
                    row.select_one("td.size")
                    or row.select_one("span.size")
                    or row.select_one("[class*='size']")
                )
                if size_el:
                    size_str = size_el.get_text(strip=True)

                # 做种数
                seeders = -1
                seed_el = (
                    row.select_one("td.seeders")
                    or row.select_one("td.seed")
                    or row.select_one("span.seeders")
                )
                if seed_el:
                    try:
                        seeders = int(re.search(r"\d+", seed_el.get_text()).group())
                    except Exception:
                        pass

                # 下载数
                leechers = -1
                leech_el = row.select_one("td.leechers") or row.select_one("td.leech")
                if leech_el:
                    try:
                        leechers = int(re.search(r"\d+", leech_el.get_text()).group())
                    except Exception:
                        pass

                results.append(self._make_resource(title, magnet, size_str, seeders, leechers))

            except Exception:
                continue

        return results
