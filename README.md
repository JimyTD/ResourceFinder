# ResourceFinder

智能资源搜索与下载工具——输入描述，自动搜索、过滤、评分，一步到位。

## 功能特性

- **多源搜索**：内置磁力狗、BTDigg 爬虫 + 可选 Jackett 聚合
- **智能过滤**：规则引擎自动排除枪版、假资源等低质量结果
- **综合评分**：做种数、画质、来源可信度、文件大小多维度打分
- **全自动模式**：默认自动选择最佳资源，无需人工干预
- **越用越准**：完善的 Log + 反馈机制，规则持续优化
- **双模式**：MCP Server（CodeBuddy 对话） + Web 应用（浏览器）

## 快速开始

### 1. 安装依赖

```bash
cd ResourceFinder
pip install -r requirements.txt
```

### 2. MCP Server 模式（推荐）

在 CodeBuddy 的 MCP 配置中添加：

```json
{
  "mcpServers": {
    "resource-finder": {
      "command": "python",
      "args": ["d:/Attempt/ResourceFinder/mcp_server/server.py", "--mode", "stdio"]
    }
  }
}
```

然后在 CodeBuddy 对话中即可使用：
- "帮我搜索盗梦空间 4K 资源"
- "帮我下载星际穿越 1080P"
- "上次那个资源是枪版，帮我加个过滤规则"

### 3. SSE 模式（持久服务）

```bash
python mcp_server/server.py --mode sse --port 8765
```

在 CodeBuddy MCP 配置中：
```json
{
  "mcpServers": {
    "resource-finder": {
      "type": "sse",
      "url": "http://localhost:8765/sse"
    }
  }
}
```

## MCP 工具列表

| 工具 | 说明 |
|------|------|
| `search_resources` | 搜索资源，返回评分排序结果 |
| `search_and_download` | 搜索并自动选择最佳资源 |
| `get_resource_magnet` | 获取指定资源的磁力链接 |
| `list_filter_rules` | 查看所有过滤规则 |
| `add_filter_rule` | 添加过滤/偏好规则 |
| `remove_filter_rule` | 删除规则 |
| `get_search_history` | 查看搜索历史 |
| `get_session_log` | 查看搜索详细日志 |
| `add_feedback` | 对搜索结果打好评/差评 |

## 配置

主配置文件：`config.yaml`

关键配置项：
- **Jackett**：如有 Jackett 服务，在 `jackett` 节配置 URL 和 API Key
- **代理**：需要代理时在 `proxy` 节配置
- **迅雷 MCP**：后续对接，在 `thunder_mcp` 节配置 SSE 链接

## 目录结构

```
ResourceFinder/
├── shared/              # 共享基础层（爬虫、过滤、评分、日志）
├── mcp_server/          # MCP Server（本地运行）
│   ├── server.py        # 入口（stdio / SSE）
│   ├── tools.py         # 工具定义
│   ├── data/            # 本地规则库
│   └── logs/            # 本地日志
├── web_app/             # Web 应用（后续开发）
├── docs/design.md       # 设计文档
├── config.yaml          # 主配置
└── requirements.txt     # 依赖
```

## 反馈改善

搜索质量不好？通过反馈让工具越用越准：

1. 使用 `add_feedback` 标记结果好坏
2. 使用 `get_session_log` 查看详细搜索过程
3. 使用 `add_filter_rule` 添加新的过滤/偏好规则

所有规则持久化保存在 `mcp_server/data/filter_rules.yaml`，下次搜索自动生效。
