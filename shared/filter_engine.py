"""
过滤规则引擎
基于持久化的 filter_rules.yaml 对搜索结果进行逐步过滤，每步记录 Log
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

import yaml

from shared.models import FilterRule, Resource, SearchSession


# ── 默认规则 ──────────────────────────────────────────────────────────────────

DEFAULT_RULES: Dict[str, Any] = {
    "filename_exclude": [
        {"pattern": "TS", "reason": "枪版画质差", "added_by": "default"},
        {"pattern": "TC", "reason": "枪版画质差", "added_by": "default"},
        {"pattern": "CAM", "reason": "摄录版", "added_by": "default"},
        {"pattern": "HDCAM", "reason": "高清摄录版", "added_by": "default"},
        {"pattern": "SCR", "reason": "抢先版", "added_by": "default"},
        {"pattern": "DVDSCR", "reason": "DVD 抢先版", "added_by": "default"},
        {"pattern": "Sample", "reason": "样片", "added_by": "default"},
        {"pattern": "Trailer", "reason": "预告片", "added_by": "default"},
        {"pattern": "Teaser", "reason": "先行版预告", "added_by": "default"},
    ],
    "prefer_keywords": [
        {"pattern": "REMUX", "weight_boost": 1.5, "reason": "无损原盘"},
        {"pattern": "BluRay", "weight_boost": 1.2, "reason": "蓝光源"},
    ],
    "resource_rules": {
        "movie": {"min_size_gb": 1.0, "max_size_gb": 80.0, "min_seeders": 3},
        "tv_episode": {"min_size_mb": 200, "max_size_gb": 5.0, "min_seeders": 2},
        "software": {"min_size_mb": 10, "max_size_gb": 20.0, "min_seeders": 1},
        "game": {"min_size_gb": 0.5, "max_size_gb": 200.0, "min_seeders": 2},
        "other": {"min_size_mb": 1, "max_size_gb": 0, "min_seeders": 1},
    },
    "source_trust": {
        "magnetdog": 0.8,
        "btdigg": 0.7,
        "jackett": 0.9,
    },
    "scoring_weights": {
        "seeders": 0.35,
        "file_quality": 0.25,
        "source_trust": 0.20,
        "size_reasonability": 0.10,
        "format_preference": 0.10,
    },
}


# ── 规则加载 / 保存 ──────────────────────────────────────────────────────────

def load_rules(rules_path: Path) -> Dict[str, Any]:
    """加载规则文件，不存在时用默认规则初始化"""
    if rules_path.exists():
        with open(rules_path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        # 合并默认值（保证结构完整）
        for key, default_val in DEFAULT_RULES.items():
            if key not in data:
                data[key] = default_val
        return data
    else:
        # 创建默认文件
        rules_path.parent.mkdir(parents=True, exist_ok=True)
        save_rules(rules_path, DEFAULT_RULES)
        return {**DEFAULT_RULES}


def save_rules(rules_path: Path, rules: Dict[str, Any]) -> None:
    """保存规则到文件"""
    rules_path.parent.mkdir(parents=True, exist_ok=True)
    with open(rules_path, "w", encoding="utf-8") as f:
        yaml.dump(rules, f, default_flow_style=False, allow_unicode=True, sort_keys=False)


# ── 过滤引擎 ──────────────────────────────────────────────────────────────────

class FilterEngine:
    """
    过滤规则执行引擎
    按顺序执行多步过滤，每步记录到 SearchSession 的 log 中
    """

    def __init__(self, rules_path: Path):
        self._rules_path = rules_path
        self._rules = load_rules(rules_path)

    @property
    def rules(self) -> Dict[str, Any]:
        return self._rules

    def reload(self) -> None:
        """重新加载规则"""
        self._rules = load_rules(self._rules_path)

    def filter_all(
        self,
        resources: List[Resource],
        resource_type: str = "other",
        session: Optional[SearchSession] = None,
    ) -> List[Resource]:
        """
        执行所有过滤步骤，返回过滤后的资源列表
        每步结果记录到 session log
        """
        remaining = list(resources)

        # Step 1: 文件名关键词排除
        remaining, removed = self._filter_filename_exclude(remaining)
        if session:
            session.add_step(
                "FILTER",
                filter_name="filename_exclude",
                before=len(remaining) + len(removed),
                after=len(remaining),
                removed_count=len(removed),
                removed_samples=[
                    {"title": r.title, "matched_rule": reason}
                    for r, reason in removed[:5]
                ],
            )

        # Step 2: 最低做种数过滤
        type_rules = self._rules.get("resource_rules", {}).get(resource_type, {})
        min_seeders = type_rules.get("min_seeders", 1)
        remaining, removed_seed = self._filter_min_seeders(remaining, min_seeders)
        if session:
            session.add_step(
                "FILTER",
                filter_name=f"min_seeders(>={min_seeders})",
                before=len(remaining) + len(removed_seed),
                after=len(remaining),
                removed_count=len(removed_seed),
                removed_samples=[
                    {"title": r.title, "seeders": r.seeders}
                    for r in removed_seed[:5]
                ],
            )

        # Step 3: 文件大小过滤
        min_size, max_size = self._get_size_limits(resource_type)
        remaining, removed_size = self._filter_size(remaining, min_size, max_size)
        if session:
            session.add_step(
                "FILTER",
                filter_name=f"size({min_size}MB~{max_size}GB)",
                before=len(remaining) + len(removed_size),
                after=len(remaining),
                removed_count=len(removed_size),
                removed_samples=[
                    {"title": r.title, "size_gb": round(r.size_gb, 2)}
                    for r in removed_size[:5]
                ],
            )

        if session:
            session.after_filter_count = len(remaining)

        return remaining

    # ── 各过滤步骤 ────────────────────────────────────────────────────────────

    def _filter_filename_exclude(
        self, resources: List[Resource]
    ) -> Tuple[List[Resource], List[Tuple[Resource, str]]]:
        """按文件名排除关键词过滤"""
        exclude_patterns = self._rules.get("filename_exclude", [])
        kept: List[Resource] = []
        removed: List[Tuple[Resource, str]] = []

        for r in resources:
            matched = None
            for rule in exclude_patterns:
                pattern = rule.get("pattern", "")
                if pattern and re.search(r"\b" + re.escape(pattern) + r"\b", r.title, re.IGNORECASE):
                    matched = pattern
                    break
            if matched:
                removed.append((r, matched))
            else:
                kept.append(r)

        return kept, removed

    @staticmethod
    def _filter_min_seeders(
        resources: List[Resource], min_seeders: int
    ) -> Tuple[List[Resource], List[Resource]]:
        """过滤做种数不足的资源（-1 表示未知，保留）"""
        kept: List[Resource] = []
        removed: List[Resource] = []
        for r in resources:
            if r.seeders >= 0 and r.seeders < min_seeders:
                removed.append(r)
            else:
                kept.append(r)
        return kept, removed

    def _get_size_limits(self, resource_type: str) -> Tuple[float, float]:
        """获取指定资源类型的大小限制 (min_mb, max_gb)"""
        type_rules = self._rules.get("resource_rules", {}).get(resource_type, {})
        min_size_mb = type_rules.get("min_size_mb", 0) or 0
        min_size_gb = type_rules.get("min_size_gb", 0) or 0
        max_size_gb = type_rules.get("max_size_gb", 0) or 0
        # 统一为 MB
        min_mb = max(min_size_mb, min_size_gb * 1024)
        return min_mb, max_size_gb

    @staticmethod
    def _filter_size(
        resources: List[Resource], min_mb: float, max_gb: float
    ) -> Tuple[List[Resource], List[Resource]]:
        """过滤文件大小不合理的资源"""
        kept: List[Resource] = []
        removed: List[Resource] = []
        for r in resources:
            if r.size_bytes <= 0:
                # 大小未知，保留
                kept.append(r)
                continue
            mb = r.size_mb
            gb = r.size_gb
            if min_mb > 0 and mb < min_mb:
                removed.append(r)
            elif max_gb > 0 and gb > max_gb:
                removed.append(r)
            else:
                kept.append(r)
        return kept, removed

    # ── 规则管理 ──────────────────────────────────────────────────────────────

    def add_rule(
        self,
        rule_type: str,
        pattern: str,
        value: Any = True,
        reason: str = "",
    ) -> FilterRule:
        """添加一条规则并持久化"""
        rule_id = f"r_{uuid4().hex[:8]}"
        now = datetime.now().isoformat()[:10]

        if rule_type == "filename_exclude":
            entries = self._rules.setdefault("filename_exclude", [])
            # 去重
            if not any(e.get("pattern", "").lower() == pattern.lower() for e in entries):
                entries.append({
                    "pattern": pattern,
                    "reason": reason,
                    "added_at": now,
                    "added_by": "user_feedback",
                })
        elif rule_type == "prefer_keyword":
            entries = self._rules.setdefault("prefer_keywords", [])
            if not any(e.get("pattern", "").lower() == pattern.lower() for e in entries):
                entries.append({
                    "pattern": pattern,
                    "weight_boost": float(value) if value else 1.2,
                    "reason": reason,
                    "added_at": now,
                    "added_by": "user_feedback",
                })
        elif rule_type == "source_trust":
            self._rules.setdefault("source_trust", {})[pattern] = float(value)
        elif rule_type == "weight":
            self._rules.setdefault("scoring_weights", {})[pattern] = float(value)

        save_rules(self._rules_path, self._rules)

        return FilterRule(
            rule_id=rule_id,
            rule_type=rule_type,
            pattern=pattern,
            value=value,
            reason=reason,
            added_at=now,
            added_by="user_feedback",
        )

    def remove_rule(self, rule_type: str, pattern: str) -> bool:
        """删除一条规则并持久化"""
        if rule_type in ("filename_exclude", "prefer_keywords"):
            key = rule_type if rule_type == "filename_exclude" else "prefer_keywords"
            entries = self._rules.get(key, [])
            original_len = len(entries)
            self._rules[key] = [
                e for e in entries if e.get("pattern", "").lower() != pattern.lower()
            ]
            if len(self._rules[key]) < original_len:
                save_rules(self._rules_path, self._rules)
                return True
        elif rule_type == "source_trust":
            if pattern in self._rules.get("source_trust", {}):
                del self._rules["source_trust"][pattern]
                save_rules(self._rules_path, self._rules)
                return True
        return False

    def list_rules(self) -> List[FilterRule]:
        """列出所有规则"""
        result: List[FilterRule] = []
        idx = 0

        for entry in self._rules.get("filename_exclude", []):
            idx += 1
            result.append(FilterRule(
                rule_id=f"fe_{idx}",
                rule_type="filename_exclude",
                pattern=entry.get("pattern", ""),
                value=True,
                reason=entry.get("reason", ""),
                added_at=entry.get("added_at", ""),
                added_by=entry.get("added_by", "default"),
            ))

        for entry in self._rules.get("prefer_keywords", []):
            idx += 1
            result.append(FilterRule(
                rule_id=f"pk_{idx}",
                rule_type="prefer_keyword",
                pattern=entry.get("pattern", ""),
                value=entry.get("weight_boost", 1.2),
                reason=entry.get("reason", ""),
                added_at=entry.get("added_at", ""),
                added_by=entry.get("added_by", "default"),
            ))

        for src, trust in self._rules.get("source_trust", {}).items():
            idx += 1
            result.append(FilterRule(
                rule_id=f"st_{idx}",
                rule_type="source_trust",
                pattern=src,
                value=trust,
            ))

        for dim, weight in self._rules.get("scoring_weights", {}).items():
            idx += 1
            result.append(FilterRule(
                rule_id=f"sw_{idx}",
                rule_type="weight",
                pattern=dim,
                value=weight,
            ))

        return result
