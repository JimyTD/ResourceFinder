"""
搜索引擎聚合层
负责并发调用多个搜索源，聚合去重，调用过滤和评分

两阶段搜索策略：
  阶段1（固定源，高优先级）：磁力狗、BTDigg、Jackett — 快速、结构化、有做种数
  阶段2（搜索引擎，补充源）：SerpAPI/Bing 全网搜索 — 范围广、兜底

只有在阶段1结果不够好时（数量少或质量低）才触发阶段2
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional
from uuid import uuid4

from shared.config import Config, get_config
from shared.filter_engine import FilterEngine
from shared.logger import log, save_session_log
from shared.models import Resource, SearchSession
from shared.scorer import Scorer
from shared.scrapers.apibay import ApiBayScraper
from shared.scrapers.base import BaseScraper
from shared.scrapers.btdigg import BTDiggScraper
from shared.scrapers.jackett import JackettScraper
from shared.scrapers.magnetdog import MagnetDogScraper
from shared.scrapers.web_search import WebSearchScraper

# 阶段1结果数低于此值时，触发阶段2
PHASE2_TRIGGER_THRESHOLD = 3


class SearchEngine:
    """
    核心搜索引擎：两阶段搜索 → 聚合去重 → 过滤 → 评分

    用法:
        engine = SearchEngine(data_dir=Path("mcp_server/data"), logs_dir=Path("mcp_server/logs"))
        session = await engine.search("盗梦空间 4K", resource_type="movie")
    """

    def __init__(
        self,
        data_dir: Path,
        logs_dir: Path,
        config: Optional[Config] = None,
    ):
        self._config = config or get_config()
        self._data_dir = data_dir
        self._logs_dir = logs_dir

        # 过滤引擎
        rules_path = data_dir / "filter_rules.yaml"
        self._filter_engine = FilterEngine(rules_path)

        # 评分器
        self._scorer = Scorer(rules=self._filter_engine.rules)

        # 初始化搜索源（分两阶段）
        self._primary_scrapers = self._build_primary_scrapers()
        self._secondary_scraper = self._build_secondary_scraper()

    @property
    def filter_engine(self) -> FilterEngine:
        return self._filter_engine

    def _build_primary_scrapers(self) -> List[BaseScraper]:
        """阶段1：固定源（高优先级）"""
        cfg = self._config
        scrapers: List[BaseScraper] = []

        # ApiBay（TPB API镜像）— 国内直连可用，数据完整
        scrapers.append(ApiBayScraper(
            timeout=cfg.search_timeout,
            max_results=cfg.search_max_results_per_source,
            proxies=cfg.proxies,
        ))

        # 磁力狗 & BTDigg — 备选，国内可能不可用
        scrapers.append(MagnetDogScraper(
            timeout=cfg.search_timeout,
            max_results=cfg.search_max_results_per_source,
            proxies=cfg.proxies,
        ))
        scrapers.append(BTDiggScraper(
            timeout=cfg.search_timeout,
            max_results=cfg.search_max_results_per_source,
            proxies=cfg.proxies,
        ))

        if cfg.jackett_enabled and cfg.jackett_api_key:
            scrapers.append(JackettScraper(
                jackett_url=cfg.jackett_url,
                api_key=cfg.jackett_api_key,
                timeout=cfg.search_timeout,
                max_results=cfg.search_max_results_per_source * 2,
                proxies=cfg.proxies,
            ))

        return scrapers

    def _build_secondary_scraper(self) -> Optional[WebSearchScraper]:
        """阶段2：搜索引擎（补充源）"""
        cfg = self._config
        if cfg.web_search_enabled and cfg.web_search_api_key:
            return WebSearchScraper(
                provider=cfg.web_search_provider,
                api_key=cfg.web_search_api_key,
                timeout=cfg.search_timeout + 5,  # 搜索引擎需要更长超时
                max_results=cfg.search_max_results_per_source,
                proxies=cfg.proxies,
            )
        return None

    async def search(
        self,
        query: str,
        keywords: Optional[List[str]] = None,
        resource_type: str = "other",
        top_n: int = 10,
        force_web_search: bool = False,
    ) -> SearchSession:
        """
        执行一次完整搜索流程

        Args:
            query: 用户原始输入
            keywords: 已解析的搜索关键词列表（可选）
            resource_type: 资源类型
            top_n: 最终返回的 Top N 结果数
            force_web_search: 强制使用搜索引擎（跳过阈值判断）
        """
        session_id = f"sess_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid4().hex[:6]}"
        search_keywords = keywords or [query]

        session = SearchSession(
            session_id=session_id,
            query=query,
            parsed_keywords=search_keywords,
            resource_type=resource_type,
        )

        log.info(f"🔍 Search started: query='{query}' type={resource_type} keywords={search_keywords}")

        try:
            # ── 阶段1：固定源搜索 ─────────────────────────────────────
            log.info("── Phase 1: Primary sources (fixed) ──")
            primary_results = await self._concurrent_search(
                self._primary_scrapers, search_keywords, session, phase="primary"
            )

            # 先对阶段1结果去重+过滤，看看质量如何
            deduped_p1 = self._dedup(primary_results)
            filtered_p1 = self._filter_engine.filter_all(list(deduped_p1), resource_type)

            session.add_step(
                "PHASE1_SUMMARY",
                raw_count=len(primary_results),
                after_dedup=len(deduped_p1),
                after_filter=len(filtered_p1),
                threshold=PHASE2_TRIGGER_THRESHOLD,
                phase2_needed=len(filtered_p1) < PHASE2_TRIGGER_THRESHOLD or force_web_search,
            )
            log.info(
                f"  Phase 1 result: {len(primary_results)} raw → "
                f"{len(deduped_p1)} dedup → {len(filtered_p1)} filtered"
            )

            # ── 阶段2：搜索引擎补充（按需触发） ────────────────────────
            secondary_results: List[Resource] = []
            if (len(filtered_p1) < PHASE2_TRIGGER_THRESHOLD or force_web_search) and self._secondary_scraper:
                log.info("── Phase 2: Web search engine (supplementary) ──")
                secondary_results = await self._concurrent_search(
                    [self._secondary_scraper], search_keywords, session, phase="secondary"
                )
                log.info(f"  Phase 2 result: {len(secondary_results)} additional resources")
            elif not self._secondary_scraper and len(filtered_p1) < PHASE2_TRIGGER_THRESHOLD:
                log.info("  Phase 2 skipped: web search not configured (set web_search in config.yaml)")

            # ── 聚合所有结果 ───────────────────────────────────────────
            all_resources = primary_results + secondary_results
            deduped = self._dedup(all_resources)
            session.raw_count = len(all_resources)
            session.after_dedup_count = len(deduped)

            session.add_step(
                "MERGE_DEDUP",
                total_raw=len(all_resources),
                primary_count=len(primary_results),
                secondary_count=len(secondary_results),
                after_dedup=len(deduped),
                duplicates_removed=len(all_resources) - len(deduped),
            )
            log.info(
                f"🔗 Merged: {len(primary_results)} primary + "
                f"{len(secondary_results)} secondary → {len(deduped)} after dedup"
            )

            # ── 过滤（完整流程，带 log） ───────────────────────────────
            filtered = self._filter_engine.filter_all(deduped, resource_type, session)
            log.info(f"🚫 Filtered: {len(deduped)} → {len(filtered)}")

            # ── 评分排序 ───────────────────────────────────────────────
            if filtered:
                top_results = self._scorer.score_all(filtered, session, top_n)
                session.top_candidates = top_results
                if top_results:
                    log.info(
                        f"📊 Scored: Top 1 = '{top_results[0].title}' "
                        f"(score={top_results[0].score}, seeders={top_results[0].seeders})"
                    )
            else:
                session.top_candidates = []
                log.warning("⚠️ No resources left after filtering")

            session.outcome = "pending" if session.top_candidates else "no_result"

        except Exception as e:
            session.outcome = "error"
            session.error = str(e)
            log.error(f"❌ Search error: {e}")

        session.completed_at = datetime.now()
        session.sources_used = (
            [s.name for s in self._primary_scrapers]
            + ([self._secondary_scraper.name] if secondary_results else [])
        )

        save_session_log(session, self._logs_dir)
        log.info(f"✅ Search completed in {session.total_time_ms}ms, outcome={session.outcome}")

        return session

    async def _concurrent_search(
        self,
        scrapers: List[BaseScraper],
        keywords: List[str],
        session: SearchSession,
        phase: str = "primary",
    ) -> List[Resource]:
        """并发调用指定的搜索源列表"""
        all_results: List[Resource] = []

        async def _search_one(scraper: BaseScraper, keyword: str) -> List[Resource]:
            start = datetime.now()
            try:
                results = await scraper.search(keyword)
                elapsed = int((datetime.now() - start).total_seconds() * 1000)
                session.add_step(
                    "SOURCE_RESULT",
                    phase=phase,
                    source=scraper.name,
                    keyword=keyword,
                    raw_count=len(results),
                    fetch_time_ms=elapsed,
                    status="success",
                )
                log.info(f"  📡 [{phase}] {scraper.display_name}: {len(results)} results ({elapsed}ms)")
                return results
            except Exception as e:
                elapsed = int((datetime.now() - start).total_seconds() * 1000)
                session.add_step(
                    "SOURCE_RESULT",
                    phase=phase,
                    source=scraper.name,
                    keyword=keyword,
                    raw_count=0,
                    fetch_time_ms=elapsed,
                    status=f"error: {e}",
                )
                log.warning(f"  ⚠️ [{phase}] {scraper.display_name} failed: {e}")
                return []

        tasks = [
            _search_one(scraper, kw)
            for scraper in scrapers
            for kw in keywords
        ]

        results_list = await asyncio.gather(*tasks)
        for results in results_list:
            all_results.extend(results)

        return all_results

    @staticmethod
    def _dedup(resources: List[Resource]) -> List[Resource]:
        """基于 id（磁力 hash）去重，保留第一个出现的"""
        seen: Dict[str, bool] = {}
        deduped: List[Resource] = []
        for r in resources:
            if r.id not in seen:
                seen[r.id] = True
                deduped.append(r)
        return deduped
