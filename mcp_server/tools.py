"""
MCP Tools 定义
所有暴露给 AI 客户端（CodeBuddy 等）的工具函数
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from shared.config import get_config
from shared.downloader import BaseDownloader, create_downloader
from shared.logger import (
    list_sessions,
    load_session_log,
    update_session_feedback,
)
from shared.search_engine import SearchEngine


# ── 数据目录 ──────────────────────────────────────────────────────────────────

MCP_DIR = Path(__file__).parent
DATA_DIR = MCP_DIR / "data"
LOGS_DIR = MCP_DIR / "logs"

# 懒初始化
_engine: Optional[SearchEngine] = None
_downloader: Optional[BaseDownloader] = None


def _get_engine() -> SearchEngine:
    global _engine
    if _engine is None:
        _engine = SearchEngine(data_dir=DATA_DIR, logs_dir=LOGS_DIR)
    return _engine


def _get_downloader() -> BaseDownloader:
    global _downloader
    if _downloader is None:
        _downloader = create_downloader(get_config())
    return _downloader


# ── Tool 实现 ─────────────────────────────────────────────────────────────────

async def tool_search_resources(
    query: str,
    resource_type: str = "other",
    keywords: Optional[List[str]] = None,
    top_n: int = 10,
    force_web_search: bool = False,
) -> Dict[str, Any]:
    """
    搜索资源（不自动下载）
    返回按评分排序的 Top N 结果列表
    """
    engine = _get_engine()
    session = await engine.search(
        query=query,
        keywords=keywords,
        resource_type=resource_type,
        top_n=top_n,
        force_web_search=force_web_search,
    )

    return {
        "session_id": session.session_id,
        "query": session.query,
        "resource_type": session.resource_type,
        "total_raw": session.raw_count,
        "after_filter": session.after_filter_count,
        "result_count": len(session.top_candidates),
        "results": [
            {
                "rank": i + 1,
                "id": r.id,
                "title": r.title,
                "magnet": r.magnet,
                "size_gb": round(r.size_gb, 2),
                "seeders": r.seeders,
                "quality": r.quality,
                "source": r.source,
                "score": r.score,
                "score_detail": r.score_detail,
            }
            for i, r in enumerate(session.top_candidates)
        ],
        "outcome": session.outcome,
        "total_time_ms": session.total_time_ms,
    }


async def tool_search_and_download(
    query: str,
    resource_type: str = "other",
    keywords: Optional[List[str]] = None,
    force_web_search: bool = False,
) -> Dict[str, Any]:
    """
    搜索并自动选择最佳资源，准备下载
    当前返回最佳资源的磁力链接（迅雷 MCP 对接后会直接触发下载）
    """
    result = await tool_search_resources(
        query=query,
        resource_type=resource_type,
        keywords=keywords,
        top_n=5,
        force_web_search=force_web_search,
    )

    if not result["results"]:
        return {
            **result,
            "auto_selected": None,
            "message": "未找到符合条件的资源",
        }

    best = result["results"][0]

    # 自动下载
    downloader = _get_downloader()
    dl_result = await downloader.add_magnet(best["magnet"])

    return {
        "session_id": result["session_id"],
        "auto_selected": best,
        "magnet": best["magnet"],
        "download": dl_result,
        "message": (
            f"已自动选择最佳资源：{best['title']}\n"
            f"大小: {best['size_gb']}GB | 做种: {best['seeders']} | 评分: {best['score']}\n"
            f"下载状态: {dl_result['message']}"
        ),
        "total_candidates": result["result_count"],
        "total_time_ms": result["total_time_ms"],
    }


async def tool_get_resource_magnet(resource_id: str, session_id: str) -> Dict[str, Any]:
    """
    获取指定资源的磁力链接（用于手动选择后下载）
    """
    session_data = load_session_log(session_id, LOGS_DIR)
    if not session_data:
        return {"error": f"未找到 session: {session_id}"}

    candidates = session_data.get("top_candidates", [])
    for c in candidates:
        if c.get("id") == resource_id:
            return {
                "title": c["title"],
                "magnet": c["magnet"],
                "message": f"磁力链接: {c['magnet']}",
            }

    return {"error": f"未在 session {session_id} 中找到资源 {resource_id}"}


async def tool_download_magnet(magnet: str, save_path: str = "") -> Dict[str, Any]:
    """
    直接下载一个磁力链接（通过 qBittorrent / aria2）
    """
    downloader = _get_downloader()
    result = await downloader.add_magnet(magnet, save_path)
    return result


async def tool_download_status() -> Dict[str, Any]:
    """
    获取下载器当前状态（连接性、速度等）
    """
    downloader = _get_downloader()
    available = await downloader.is_available()
    if not available:
        return {
            "connected": False,
            "backend": downloader.name,
            "message": f"{downloader.name} 未连接，请确认已启动",
        }
    # qBittorrent 额外获取速度
    if hasattr(downloader, "get_status"):
        status = await downloader.get_status()
        return {"connected": True, "backend": downloader.name, **status}
    return {"connected": True, "backend": downloader.name}


def tool_list_filter_rules() -> Dict[str, Any]:
    """查看所有过滤规则"""
    engine = _get_engine()
    rules = engine.filter_engine.list_rules()
    return {
        "rules": [r.to_dict() for r in rules],
        "total": len(rules),
    }


def tool_add_filter_rule(
    rule_type: str,
    pattern: str,
    value: Any = True,
    reason: str = "",
) -> Dict[str, Any]:
    """
    添加过滤规则

    rule_type 可选:
      - filename_exclude: 文件名排除关键词（如 "TS" 表示过滤枪版）
      - prefer_keyword: 偏好关键词（提升该关键词资源的评分）
      - source_trust: 搜索源可信度（0~1 的浮点数）
      - weight: 评分权重调整
    """
    engine = _get_engine()
    rule = engine.filter_engine.add_rule(rule_type, pattern, value, reason)
    return {
        "success": True,
        "rule": rule.to_dict(),
        "message": f"已添加规则: [{rule_type}] {pattern} = {value}",
    }


def tool_remove_filter_rule(rule_type: str, pattern: str) -> Dict[str, Any]:
    """删除过滤规则"""
    engine = _get_engine()
    ok = engine.filter_engine.remove_rule(rule_type, pattern)
    return {
        "success": ok,
        "message": f"已删除规则: [{rule_type}] {pattern}" if ok else f"未找到规则: [{rule_type}] {pattern}",
    }


def tool_get_search_history(limit: int = 10) -> Dict[str, Any]:
    """查看搜索历史"""
    sessions = list_sessions(LOGS_DIR, limit=limit)
    return {
        "history": sessions,
        "total": len(sessions),
    }


def tool_get_session_log(session_id: str) -> Dict[str, Any]:
    """获取指定 session 的详细日志"""
    data = load_session_log(session_id, LOGS_DIR)
    if not data:
        return {"error": f"未找到 session: {session_id}"}
    return data


def tool_add_feedback(
    session_id: str,
    rating: str,
    reason: str = "",
) -> Dict[str, Any]:
    """
    为某次搜索添加反馈

    rating: "good" / "bad"
    reason: 反馈原因描述
    """
    from datetime import datetime

    feedback = {
        "rating": rating,
        "reason": reason,
        "feedback_at": datetime.now().isoformat(),
    }
    ok = update_session_feedback(session_id, feedback, LOGS_DIR)
    if ok:
        return {
            "success": True,
            "message": f"反馈已记录: {rating} - {reason}",
            "tip": "你可以根据反馈内容使用 add_filter_rule 来添加过滤规则改善搜索质量",
        }
    return {"success": False, "error": f"未找到 session: {session_id}"}
