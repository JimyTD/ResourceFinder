"""
资源评分系统
对通过过滤的资源进行多维度打分，输出 Top N 排序结果
"""
from __future__ import annotations

import math
import re
from typing import List, Optional

from shared.models import Resource, SearchSession


# ── 画质等级映射 ──────────────────────────────────────────────────────────────

QUALITY_SCORE = {
    "8K": 100,
    "4K": 90,
    "1080P": 70,
    "720P": 50,
    "480P": 30,
    "": 20,          # 未知画质
}

# 来自文件名的质量修正词
QUALITY_KEYWORD_BOOST = {
    "REMUX": 15,
    "BluRay": 10,
    "BDRip": 8,
    "WEBRip": 5,
    "WEBRIP": 5,
    "WEB-DL": 5,
    "HDTV": 3,
    "HDR": 3,
    "DolbyVision": 4,
    "DV": 2,
    "IMAX": 4,
}

QUALITY_KEYWORD_PENALTY = {
    "TS": -30,
    "TC": -30,
    "CAM": -30,
    "HDCAM": -25,
    "SCR": -20,
    "DVDScr": -20,
    "DVDSCR": -20,
    "Sample": -40,
    "Trailer": -40,
}

# 偏好格式（顺序即优先级）
FORMAT_SCORE = {
    ".mkv": 10,
    ".mp4": 8,
    ".avi": 5,
    ".rmvb": 4,
    ".ts": 2,
    ".wmv": 2,
}


# ── 评分器 ────────────────────────────────────────────────────────────────────

class Scorer:
    """
    多维度评分器
    各维度分均为 0~100，加权求和后得综合分
    """

    # 默认权重
    DEFAULT_WEIGHTS = {
        "seeders": 0.25,
        "download_speed": 0.15,    # 新增：下载速度预估
        "file_quality": 0.25,
        "source_trust": 0.15,
        "size_reasonability": 0.10,
        "format_preference": 0.10,
    }

    # 搜索源可信度默认值
    DEFAULT_SOURCE_TRUST = {
        "magnetdog": 0.8,
        "btdigg": 0.7,
        "jackett": 0.9,
        "apibay": 0.85,
        "web_search": 0.5,
    }

    def __init__(self, rules: Optional[dict] = None):
        self._rules = rules or {}
        # 从规则库加载权重 & 可信度
        self._weights = {**self.DEFAULT_WEIGHTS, **self._rules.get("scoring_weights", {})}
        self._source_trust = {**self.DEFAULT_SOURCE_TRUST, **self._rules.get("source_trust", {})}
        # 偏好关键词加成
        self._prefer_keywords = {
            e["pattern"]: e.get("weight_boost", 1.2)
            for e in self._rules.get("prefer_keywords", [])
            if e.get("pattern")
        }

    def score_all(
        self,
        resources: List[Resource],
        session: Optional[SearchSession] = None,
        top_n: int = 10,
    ) -> List[Resource]:
        """对所有资源打分，返回按分数降序的 Top N"""
        for r in resources:
            self._score_one(r)

        sorted_resources = sorted(resources, key=lambda r: r.score, reverse=True)
        top = sorted_resources[:top_n]

        if session:
            session.add_step(
                "SCORING",
                candidates_count=len(resources),
                top_n=top_n,
                top_results=[
                    {
                        "rank": i + 1,
                        "title": r.title,
                        "size_gb": round(r.size_gb, 2),
                        "seeders": r.seeders,
                        "score": round(r.score, 2),
                        "score_detail": {k: round(v, 2) for k, v in r.score_detail.items()},
                    }
                    for i, r in enumerate(top[:5])
                ],
            )

        return top

    def _score_one(self, resource: Resource) -> None:
        w = self._weights

        s_seeders = self._score_seeders(resource.seeders)
        s_speed = self._score_download_speed(resource)
        s_quality = self._score_quality(resource)
        s_source = self._score_source_trust(resource.source)
        s_size = self._score_size(resource)
        s_format = self._score_format(resource.file_format)

        # 加权求和（各分已是 0~100 区间）
        total = (
            s_seeders * w.get("seeders", 0.25)
            + s_speed * w.get("download_speed", 0.15)
            + s_quality * w.get("file_quality", 0.25)
            + s_source * w.get("source_trust", 0.15)
            + s_size * w.get("size_reasonability", 0.10)
            + s_format * w.get("format_preference", 0.10)
        )

        # 偏好关键词加成（乘法）
        boost = 1.0
        for kw, factor in self._prefer_keywords.items():
            if re.search(re.escape(kw), resource.title, re.IGNORECASE):
                boost = max(boost, factor)
        total = min(100.0, total * boost)

        resource.score = round(total, 2)
        resource.score_detail = {
            "seeders": round(s_seeders * w.get("seeders", 0.25), 2),
            "download_speed": round(s_speed * w.get("download_speed", 0.15), 2),
            "file_quality": round(s_quality * w.get("file_quality", 0.25), 2),
            "source_trust": round(s_source * w.get("source_trust", 0.15), 2),
            "size_reasonability": round(s_size * w.get("size_reasonability", 0.10), 2),
            "format_preference": round(s_format * w.get("format_preference", 0.10), 2),
        }

    # ── 各维度评分 ────────────────────────────────────────────────────────────

    @staticmethod
    def _score_seeders(seeders: int) -> float:
        """做种数评分，使用对数缩放到 0~100"""
        if seeders <= 0:
            return 5.0  # 未知或 0 给极低分
        # log(1+x) 归一化：做种数 >=500 约等于满分
        return min(100.0, math.log(1 + seeders) / math.log(501) * 100)

    @staticmethod
    def _score_quality(resource: Resource) -> float:
        """画质评分：基础分 + 关键词加成/惩罚"""
        base = QUALITY_SCORE.get(resource.quality, 20)
        title = resource.title

        boost = 0
        for kw, val in QUALITY_KEYWORD_BOOST.items():
            if re.search(r"\b" + re.escape(kw) + r"\b", title, re.IGNORECASE):
                boost += val

        penalty = 0
        for kw, val in QUALITY_KEYWORD_PENALTY.items():
            if re.search(r"\b" + re.escape(kw) + r"\b", title, re.IGNORECASE):
                penalty += val   # val 已为负数

        return max(0.0, min(100.0, base + boost + penalty))

    def _score_source_trust(self, source: str) -> float:
        """搜索源可信度评分（0~1 → 0~100）"""
        trust = self._source_trust.get(source, 0.6)
        return trust * 100

    @staticmethod
    def _score_size(resource: Resource) -> float:
        """
        文件大小合理度评分
        太小（可能假资源）或特别大（可能是合集）都适当降分
        合理区间因画质而异
        """
        if resource.size_bytes <= 0:
            return 60.0  # 未知大小，中等分

        gb = resource.size_gb
        quality = resource.quality

        # 按画质设定合理大小区间 [min_gb, ideal_gb, max_gb]
        ranges = {
            "4K":    (2.0, 25.0, 120.0),
            "8K":    (10.0, 60.0, 200.0),
            "1080P": (0.5, 8.0, 40.0),
            "720P":  (0.3, 3.0, 15.0),
            "480P":  (0.1, 0.8, 5.0),
            "":      (0.1, 5.0, 50.0),
        }
        min_gb, ideal_gb, max_gb = ranges.get(quality, ranges[""])

        if gb < min_gb:
            # 小于最小值，线性降分
            return max(0.0, (gb / min_gb) * 50)
        elif gb <= ideal_gb:
            # 处于理想区间，满分
            return 100.0
        elif gb <= max_gb:
            # 超过理想但在允许范围内，线性降到 60
            ratio = (gb - ideal_gb) / (max_gb - ideal_gb)
            return 100.0 - ratio * 40
        else:
            # 超过最大值，可能是合集
            return max(40.0, 60.0 - (gb - max_gb) * 2)

    @staticmethod
    def _score_format(file_format: str) -> float:
        """文件格式偏好评分"""
        return FORMAT_SCORE.get(file_format.lower() if file_format else "", 5) * 10

    @staticmethod
    def _score_download_speed(resource: Resource) -> float:
        """
        下载速度预估评分

        综合考虑：
        1. Seeders/Leechers 比率 — 做种多下载少 = 不拥挤，速度快
        2. 做种数绝对值 — 低于 20 在国内环境基本很慢
        3. 文件大小惩罚 — 同等做种下，文件越大下载耗时越长
        """
        seeders = resource.seeders
        leechers = resource.leechers

        if seeders <= 0:
            return 10.0  # 未知做种数，给低分

        # ── 维度1：做种数绝对值（国内环境门槛更高）──
        # < 5: 很可能下不动; 5~20: 慢; 20~100: 还行; 100+: 快
        if seeders < 5:
            abs_score = 15.0
        elif seeders < 20:
            abs_score = 30.0 + (seeders - 5) * 2.0  # 30~60
        elif seeders < 100:
            abs_score = 60.0 + (seeders - 20) * 0.4  # 60~92
        else:
            abs_score = min(100.0, 92.0 + (seeders - 100) * 0.02)

        # ── 维度2：Seeders/Leechers 比率 ──
        if leechers <= 0:
            ratio_score = 70.0  # 未知 leechers，中性
        else:
            ratio = seeders / leechers
            # ratio > 2: 很充裕; 1~2: 正常; <1: 拥挤
            if ratio >= 2.0:
                ratio_score = 100.0
            elif ratio >= 1.0:
                ratio_score = 60.0 + (ratio - 1.0) * 40.0
            elif ratio >= 0.5:
                ratio_score = 30.0 + (ratio - 0.5) * 60.0
            else:
                ratio_score = max(10.0, ratio * 60.0)

        # ── 维度3：大小惩罚（同等做种下大文件更慢）──
        gb = resource.size_gb
        if gb <= 0:
            size_penalty = 0
        elif gb <= 5:
            size_penalty = 0       # 小文件不惩罚
        elif gb <= 20:
            size_penalty = (gb - 5) * 1.0   # 5~20GB: 轻微惩罚 0~15
        else:
            size_penalty = 15 + (gb - 20) * 0.5  # >20GB: 更多惩罚

        # 综合
        speed_score = abs_score * 0.5 + ratio_score * 0.5 - size_penalty
        return max(0.0, min(100.0, speed_score))
