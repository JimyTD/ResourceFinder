"""
ResourceFinder MCP Server 入口

支持两种运行模式：
  - stdio: CodeBuddy 自动管理进程（推荐）
  - sse:   手动启动 HTTP 服务，持久运行

用法：
  python mcp_server/server.py --mode stdio
  python mcp_server/server.py --mode sse --port 8765
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

# 确保项目根目录在 sys.path 中
ROOT_DIR = Path(__file__).parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from mcp_server.tools import (
    tool_add_feedback,
    tool_add_filter_rule,
    tool_download_magnet,
    tool_download_status,
    tool_get_resource_magnet,
    tool_get_search_history,
    tool_get_session_log,
    tool_list_filter_rules,
    tool_remove_filter_rule,
    tool_search_and_download,
    tool_search_resources,
)

# ── MCP Server 定义 ──────────────────────────────────────────────────────────

app = Server("resource-finder")


# ── Tools 注册 ────────────────────────────────────────────────────────────────

@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="search_resources",
            description=(
                "搜索网络资源（电影、电视剧、软件、游戏等）。"
                "返回按综合评分排序的 Top N 结果列表，包含标题、大小、做种数、评分和磁力链接。"
                "采用两阶段搜索策略：先搜固定源（磁力站），结果不够时自动扩展到全网搜索引擎。"
                "不会自动下载，适合需要手动选择的场景。"
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "搜索描述，如 '盗梦空间 4K'",
                    },
                    "resource_type": {
                        "type": "string",
                        "enum": ["movie", "tv", "software", "game", "other"],
                        "description": "资源类型，影响过滤规则。默认 other",
                        "default": "other",
                    },
                    "keywords": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选，已解析的搜索关键词列表（如 ['盗梦空间', 'Inception', '4K']）。不传时直接用 query 搜索。",
                    },
                    "top_n": {
                        "type": "integer",
                        "description": "返回 Top N 结果数，默认 10",
                        "default": 10,
                    },
                    "force_web_search": {
                        "type": "boolean",
                        "description": "强制启用全网搜索引擎（不管固定源结果是否够用）。默认 false",
                        "default": False,
                    },
                },
                "required": ["query"],
            },
        ),
        Tool(
            name="search_and_download",
            description=(
                "搜索资源并自动选择评分最高的最佳资源。"
                "全自动模式：搜索 → 过滤 → 评分 → 自动选出最佳 → 返回磁力链接。"
                "采用两阶段搜索：固定源优先，不够时全网搜索引擎补充。"
                "迅雷 MCP 对接后可直接触发下载。"
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "搜索描述，如 '星际穿越 1080P'",
                    },
                    "resource_type": {
                        "type": "string",
                        "enum": ["movie", "tv", "software", "game", "other"],
                        "default": "other",
                    },
                    "keywords": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选，已解析的搜索关键词列表",
                    },
                    "force_web_search": {
                        "type": "boolean",
                        "description": "强制启用全网搜索引擎。默认 false",
                        "default": False,
                    },
                },
                "required": ["query"],
            },
        ),
        Tool(
            name="get_resource_magnet",
            description="获取指定资源的磁力链接，用于手动选择后下载。需要 session_id 和 resource_id。",
            inputSchema={
                "type": "object",
                "properties": {
                    "session_id": {"type": "string", "description": "搜索 session ID"},
                    "resource_id": {"type": "string", "description": "资源 ID"},
                },
                "required": ["session_id", "resource_id"],
            },
        ),
        Tool(
            name="list_filter_rules",
            description="查看当前所有过滤规则，包括文件名排除词、偏好关键词、搜索源可信度、评分权重等。",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="add_filter_rule",
            description=(
                "添加一条过滤规则，用于改善搜索质量。\n"
                "rule_type 可选值：\n"
                "- filename_exclude: 文件名排除词（如 'TS' 过滤枪版）\n"
                "- prefer_keyword: 偏好关键词（提升评分，value 为权重倍数如 1.5）\n"
                "- source_trust: 搜索源可信度（value 为 0~1 浮点数）\n"
                "- weight: 评分维度权重调整（pattern 为维度名，value 为权重值）"
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "rule_type": {
                        "type": "string",
                        "enum": ["filename_exclude", "prefer_keyword", "source_trust", "weight"],
                    },
                    "pattern": {"type": "string", "description": "规则关键词或标识"},
                    "value": {"description": "规则值（排除规则可省略，偏好/可信度/权重为数值）"},
                    "reason": {"type": "string", "description": "添加原因（供后续分析）"},
                },
                "required": ["rule_type", "pattern"],
            },
        ),
        Tool(
            name="remove_filter_rule",
            description="删除一条过滤规则。",
            inputSchema={
                "type": "object",
                "properties": {
                    "rule_type": {
                        "type": "string",
                        "enum": ["filename_exclude", "prefer_keyword", "source_trust"],
                    },
                    "pattern": {"type": "string"},
                },
                "required": ["rule_type", "pattern"],
            },
        ),
        Tool(
            name="get_search_history",
            description="查看最近的搜索历史记录。",
            inputSchema={
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "返回条数，默认 10", "default": 10},
                },
            },
        ),
        Tool(
            name="get_session_log",
            description=(
                "获取指定搜索 session 的完整日志，包含每步的过滤数据、评分明细、AI 决策等。"
                "用于分析搜索质量问题和优化规则。"
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "session_id": {"type": "string"},
                },
                "required": ["session_id"],
            },
        ),
        Tool(
            name="add_feedback",
            description=(
                "为某次搜索添加反馈（好评/差评），帮助改善搜索质量。"
                "反馈会记录到 session log 中，后续可基于反馈调整过滤规则。"
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "session_id": {"type": "string"},
                    "rating": {"type": "string", "enum": ["good", "bad"]},
                    "reason": {"type": "string", "description": "反馈原因"},
                },
                "required": ["session_id", "rating"],
            },
        ),
        Tool(
            name="download_magnet",
            description=(
                "直接下载一个磁力链接。通过 qBittorrent（或 aria2）添加下载任务。"
                "需要 qBittorrent 已启动并开启 Web UI。"
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "magnet": {"type": "string", "description": "磁力链接"},
                    "save_path": {"type": "string", "description": "可选，保存路径"},
                },
                "required": ["magnet"],
            },
        ),
        Tool(
            name="download_status",
            description="获取下载器（qBittorrent/aria2）的连接状态和当前下载速度。",
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    """分发 tool 调用"""
    try:
        result: Any = None

        if name == "search_resources":
            result = await tool_search_resources(**arguments)
        elif name == "search_and_download":
            result = await tool_search_and_download(**arguments)
        elif name == "get_resource_magnet":
            result = await tool_get_resource_magnet(**arguments)
        elif name == "list_filter_rules":
            result = tool_list_filter_rules()
        elif name == "add_filter_rule":
            result = tool_add_filter_rule(**arguments)
        elif name == "remove_filter_rule":
            result = tool_remove_filter_rule(**arguments)
        elif name == "get_search_history":
            result = tool_get_search_history(**arguments)
        elif name == "get_session_log":
            result = tool_get_session_log(**arguments)
        elif name == "add_feedback":
            result = tool_add_feedback(**arguments)
        elif name == "download_magnet":
            result = await tool_download_magnet(**arguments)
        elif name == "download_status":
            result = await tool_download_status()
        else:
            result = {"error": f"Unknown tool: {name}"}

        text = json.dumps(result, ensure_ascii=False, indent=2)
        return [TextContent(type="text", text=text)]

    except Exception as e:
        error_text = json.dumps({"error": str(e)}, ensure_ascii=False)
        return [TextContent(type="text", text=error_text)]


# ── 入口 ──────────────────────────────────────────────────────────────────────

async def run_stdio():
    """stdio 模式：通过 stdin/stdout 与 AI 客户端通信"""
    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, app.create_initialization_options())


async def run_sse(host: str = "0.0.0.0", port: int = 8765):
    """SSE 模式：启动 HTTP 服务"""
    from mcp.server.sse import SseServerTransport
    from starlette.applications import Starlette
    from starlette.routing import Mount, Route
    import uvicorn

    sse = SseServerTransport("/messages/")

    async def handle_sse(request):
        async with sse.connect_sse(request.scope, request.receive, request._send) as streams:
            await app.run(streams[0], streams[1], app.create_initialization_options())

    starlette_app = Starlette(
        routes=[
            Route("/sse", endpoint=handle_sse),
            Mount("/messages/", app=sse.handle_post_message),
        ],
    )

    config = uvicorn.Config(starlette_app, host=host, port=port, log_level="info")
    server = uvicorn.Server(config)
    await server.serve()


def main():
    parser = argparse.ArgumentParser(description="ResourceFinder MCP Server")
    parser.add_argument(
        "--mode",
        choices=["stdio", "sse"],
        default="stdio",
        help="运行模式：stdio（默认，AI 客户端管理）或 sse（HTTP 服务）",
    )
    parser.add_argument("--host", default="0.0.0.0", help="SSE 模式监听地址")
    parser.add_argument("--port", type=int, default=8765, help="SSE 模式监听端口")
    args = parser.parse_args()

    if args.mode == "stdio":
        asyncio.run(run_stdio())
    else:
        asyncio.run(run_sse(args.host, args.port))


if __name__ == "__main__":
    main()
