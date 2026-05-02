"""
数据模型定义
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional


@dataclass
class Resource:
    """一条搜索结果资源"""
    id: str                          # 唯一标识（磁力 hash 或 title 哈希）
    title: str                       # 资源标题
    magnet: str                      # 磁力链接
    size_bytes: int                  # 文件大小（字节），-1 表示未知
    seeders: int                     # 做种数，-1 表示未知
    leechers: int                    # 下载数，-1 表示未知
    source: str                      # 来源站点标识（如 magnetdog、btdigg）
    file_format: str                 # 文件格式（.mkv/.mp4 等，从标题解析，可为空）
    quality: str                     # 画质标识（4K/2160P/1080P/720P 等，从标题解析，可为空）
    keywords: List[str]              # 从标题解析出的关键词列表
    score: float = 0.0               # 综合评分（评分后填入）
    score_detail: Dict[str, float] = field(default_factory=dict)  # 各维度评分明细
    fetched_at: datetime = field(default_factory=datetime.now)    # 抓取时间

    @property
    def size_gb(self) -> float:
        """文件大小（GB）"""
        if self.size_bytes <= 0:
            return 0.0
        return self.size_bytes / (1024 ** 3)

    @property
    def size_mb(self) -> float:
        """文件大小（MB）"""
        if self.size_bytes <= 0:
            return 0.0
        return self.size_bytes / (1024 ** 2)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "magnet": self.magnet,
            "size_bytes": self.size_bytes,
            "size_gb": round(self.size_gb, 2),
            "seeders": self.seeders,
            "leechers": self.leechers,
            "source": self.source,
            "file_format": self.file_format,
            "quality": self.quality,
            "keywords": self.keywords,
            "score": round(self.score, 2),
            "score_detail": self.score_detail,
            "fetched_at": self.fetched_at.isoformat(),
        }


@dataclass
class LogStep:
    """单个流程步骤的日志"""
    step: str                        # 步骤名称（SOURCE_RESULT / FILTER / SCORING 等）
    data: Dict[str, Any]             # 步骤详细数据
    timestamp: datetime = field(default_factory=datetime.now)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step": self.step,
            "timestamp": self.timestamp.isoformat(),
            **self.data,
        }


@dataclass
class SearchSession:
    """一次完整的搜索过程"""
    session_id: str
    query: str                       # 用户原始输入
    parsed_keywords: List[str]       # 解析后的搜索关键词
    resource_type: str               # movie / tv / software / game / other / auto
    sources_used: List[str] = field(default_factory=list)
    raw_count: int = 0               # 原始结果总数（聚合去重前）
    after_dedup_count: int = 0       # 去重后数量
    after_filter_count: int = 0      # 过滤后数量
    top_candidates: List[Resource] = field(default_factory=list)   # 最终候选（Top N）
    ai_chosen: Optional[Resource] = None    # AI / 系统选择的最终资源
    ai_reason: str = ""              # AI 决策理由
    outcome: str = "pending"         # pending / auto_download / user_selected / no_result / error
    started_at: datetime = field(default_factory=datetime.now)
    completed_at: Optional[datetime] = None
    steps: List[LogStep] = field(default_factory=list)
    user_feedback: Optional[Dict[str, Any]] = None  # 用户反馈（事后填入）
    error: Optional[str] = None      # 错误信息

    @property
    def total_time_ms(self) -> int:
        if self.completed_at:
            return int((self.completed_at - self.started_at).total_seconds() * 1000)
        return -1

    def add_step(self, step_name: str, **data) -> None:
        self.steps.append(LogStep(step=step_name, data=data))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "query": self.query,
            "parsed_keywords": self.parsed_keywords,
            "resource_type": self.resource_type,
            "sources_used": self.sources_used,
            "raw_count": self.raw_count,
            "after_dedup_count": self.after_dedup_count,
            "after_filter_count": self.after_filter_count,
            "top_candidates": [r.to_dict() for r in self.top_candidates],
            "ai_chosen": self.ai_chosen.to_dict() if self.ai_chosen else None,
            "ai_reason": self.ai_reason,
            "outcome": self.outcome,
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "total_time_ms": self.total_time_ms,
            "steps": [s.to_dict() for s in self.steps],
            "user_feedback": self.user_feedback,
            "error": self.error,
        }


@dataclass
class FilterRule:
    """一条过滤/偏好规则"""
    rule_id: str
    rule_type: str                   # filename_exclude / prefer_keyword / source_trust / size_rule / weight
    pattern: str                     # 关键词、来源名、或参数名
    value: Any                       # 规则值（排除=True，权重倍数=float，大小=数值等）
    reason: str = ""
    added_at: str = ""               # ISO 日期字符串
    added_by: str = "default"        # default / user_feedback / manual

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "rule_type": self.rule_type,
            "pattern": self.pattern,
            "value": self.value,
            "reason": self.reason,
            "added_at": self.added_at,
            "added_by": self.added_by,
        }


@dataclass
class RuleSuggestion:
    """反馈分析后生成的规则修改建议"""
    suggestion_id: str
    action: str                      # add / remove / modify
    rule_type: str
    pattern: str
    value: Any
    reason: str
    evidence: str                    # 基于哪条 session log 的哪个步骤

    def to_dict(self) -> Dict[str, Any]:
        return {
            "suggestion_id": self.suggestion_id,
            "action": self.action,
            "rule_type": self.rule_type,
            "pattern": self.pattern,
            "value": self.value,
            "reason": self.reason,
            "evidence": self.evidence,
        }
