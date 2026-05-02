"""
结构化日志系统

两路输出：
  1. 人读文本日志：Rich 彩色终端 + logs/app.log（滚动）
  2. 机器读 JSON：每次搜索 session 单独存 logs/sessions/session_<id>.json
"""
from __future__ import annotations

import json
import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from rich.console import Console
from rich.logging import RichHandler

if TYPE_CHECKING:
    from shared.models import SearchSession

# ── 路径 ──────────────────────────────────────────────────────────────────────

def _get_logs_dir(base_dir: Optional[Path] = None) -> Path:
    """获取日志目录，base_dir 为 mcp_server/ 或 web_app/ 目录"""
    if base_dir:
        logs_dir = base_dir / "logs"
    else:
        logs_dir = Path(__file__).parent.parent / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    (logs_dir / "sessions").mkdir(exist_ok=True)
    return logs_dir


# ── 文本日志（Rich）────────────────────────────────────────────────────────────

_console = Console(stderr=True)


def setup_text_logger(
    name: str = "resourcefinder",
    level: int = logging.INFO,
    logs_dir: Optional[Path] = None,
) -> logging.Logger:
    """配置 Rich 文本日志，同时输出到终端和文件"""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger  # 已配置，直接返回

    logger.setLevel(level)

    # 终端（Rich 彩色）
    rich_handler = RichHandler(
        console=_console,
        rich_tracebacks=True,
        show_time=True,
        show_path=False,
    )
    rich_handler.setLevel(level)
    logger.addHandler(rich_handler)

    # 文件
    if logs_dir is None:
        logs_dir = _get_logs_dir()
    today = datetime.now().strftime("%Y-%m-%d")
    log_file = logs_dir / f"{today}.log"
    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setLevel(level)
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    )
    logger.addHandler(file_handler)

    return logger


# 默认 logger（在 shared 层使用）
log = setup_text_logger()


# ── Session JSON 日志 ──────────────────────────────────────────────────────────

def save_session_log(session: "SearchSession", logs_dir: Optional[Path] = None) -> Path:
    """将 SearchSession 序列化为 JSON 文件，保存到 logs/sessions/"""
    if logs_dir is None:
        logs_dir = _get_logs_dir()
    sessions_dir = logs_dir / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)

    file_path = sessions_dir / f"{session.session_id}.json"
    with open(file_path, "w", encoding="utf-8") as f:
        json.dump(session.to_dict(), f, ensure_ascii=False, indent=2)

    log.debug(f"Session log saved: {file_path}")
    return file_path


def load_session_log(session_id: str, logs_dir: Optional[Path] = None) -> Optional[dict]:
    """读取指定 session 的 JSON 日志"""
    if logs_dir is None:
        logs_dir = _get_logs_dir()
    file_path = logs_dir / "sessions" / f"{session_id}.json"
    if not file_path.exists():
        return None
    with open(file_path, encoding="utf-8") as f:
        return json.load(f)


def update_session_feedback(
    session_id: str,
    feedback: dict,
    logs_dir: Optional[Path] = None,
) -> bool:
    """给已保存的 session log 追加用户反馈"""
    data = load_session_log(session_id, logs_dir)
    if data is None:
        return False
    data["user_feedback"] = feedback
    if logs_dir is None:
        logs_dir = _get_logs_dir()
    file_path = logs_dir / "sessions" / f"{session_id}.json"
    with open(file_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return True


def list_sessions(
    logs_dir: Optional[Path] = None,
    limit: int = 20,
) -> list[dict]:
    """列出最近的 session 摘要（按时间倒序）"""
    if logs_dir is None:
        logs_dir = _get_logs_dir()
    sessions_dir = logs_dir / "sessions"
    if not sessions_dir.exists():
        return []

    files = sorted(sessions_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    result = []
    for f in files[:limit]:
        try:
            with open(f, encoding="utf-8") as fp:
                data = json.load(fp)
            result.append({
                "session_id": data.get("session_id"),
                "query": data.get("query"),
                "resource_type": data.get("resource_type"),
                "outcome": data.get("outcome"),
                "started_at": data.get("started_at"),
                "total_time_ms": data.get("total_time_ms"),
                "ai_chosen_title": data.get("ai_chosen", {}).get("title") if data.get("ai_chosen") else None,
                "has_feedback": data.get("user_feedback") is not None,
            })
        except Exception:
            continue
    return result
