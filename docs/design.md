# ResourceFinder 项目设计文档

> 版本：v1.1  
> 日期：2026-04-26  
> 状态：设计阶段

---

## 一、项目概述

ResourceFinder 是一个智能资源搜索与下载工具。用户输入对某个资源的自然语言描述（如"帮我下载盗梦空间 4K"），系统自动完成**多源搜索 → 聚合去重 → 智能过滤与评分 → AI 决策最佳资源 → 调用迅雷下载**的全流程，无需人工干预。

### 核心价值

- **全自动**：默认不需要用户盯着选资源，系统自主判断并下载
- **越用越准**：完善的 Log 机制 + 反馈驱动的规则优化，搜索质量持续提升
- **双模式**：支持在 AI 客户端（CodeBuddy）中对话使用，也支持独立 Web 应用使用

---

## 二、整体架构

### 2.1 分层结构

两套模式**各自独立运行，部署环境不同**。`shared/` 是纯逻辑代码（无运行时依赖），不是一个服务，两套模式各自 `import` 使用，不存在运行时调用关系。

```
┌──────────────────────────────────────────────────────────┐
│                      用户入口（二选一）                      │
│                                                          │
│   模式 A：Web 应用（云服务器）    模式 B：MCP Server（本地）  │
│   浏览器访问，内置 AI             CodeBuddy 等 MCP 客户端   │
│   需配置 LLM API Key             借用宿主 AI，无需额外 Key  │
│   Docker 部署到云服务器           本地 Python 进程          │
└───────────────┬──────────────────────┬───────────────────┘
                │  各自 import，无运行时  │
                │  依赖，代码层面复用     │
                ▼                      ▼
┌──────────────────────────────────────────────────────────┐
│              shared/ 共享基础层（纯逻辑，不运行）            │
│                                                          │
│  scrapers/（爬虫）   filter_engine.py   scorer.py        │
│  models.py          logger.py          config.py        │
└──────────────────────────────────────────────────────────┘
```

### 2.2 两套模式说明

两套模式**完全独立运行，互不调用**，各自有独立的 `data/`（规则库）和 `logs/`（日志）目录。

| 对比项 | 模式 A（Web 应用） | 模式 B（MCP Server） |
|--------|-------------------|----------------------|
| 用户入口 | 浏览器 | CodeBuddy / 任意 MCP 客户端 |
| 运行位置 | **云服务器**（Docker 部署） | **本地电脑**（Python 进程） |
| AI 来源 | 内置，需配置 LLM API Key | 宿主 AI（CodeBuddy），无需额外 Key |
| AI 职责 | 意图理解 + 最终决策 | 由宿主 AI 完成 |
| 交互方式 | Web UI（输入框 + 结果列表） | 自然语言对话 |
| 自动化程度 | 全自动（默认）/ 确认模式 | 全自动（默认）/ 确认模式 |
| 数据目录 | 云服务器上独立的 data/ logs/ | 本地独立的 data/ logs/ |
| 开发优先级 | 后做（Phase 2） | **先做（Phase 1）** |

---

## 三、目录结构

```
ResourceFinder/
│
├── shared/                         # 共享基础层（纯逻辑，不单独运行）
│   ├── models.py                   # 数据模型（Resource、SearchSession、FilterRule 等）
│   ├── config.py                   # 配置加载
│   ├── logger.py                   # 结构化 Log 系统
│   ├── scorer.py                   # 规则评分引擎
│   ├── filter_engine.py            # 过滤规则执行引擎
│   └── scrapers/                   # 爬虫搜索源
│       ├── base.py                 # 爬虫基类
│       ├── magnetdog.py            # 磁力狗
│       ├── btdigg.py               # BTDigg
│       ├── btsow.py                # BT搜（可扩展）
│       └── jackett.py              # Jackett 适配器
│
├── mcp_server/                     # 模式 B：MCP Server（本地运行）
│   ├── server.py                   # MCP Server 入口（支持 stdio / SSE 双模式）
│   ├── tools.py                    # 暴露的 MCP tools 定义
│   ├── data/                       # 本地规则库和偏好（独立）
│   │   ├── filter_rules.yaml
│   │   └── preferences.yaml
│   └── logs/                       # 本地日志（独立）
│       ├── app.log
│       └── sessions/
│
├── web_app/                        # 模式 A：Web 应用（云服务器运行）
│   ├── app.py                      # FastAPI 入口
│   ├── ai_engine.py                # 内置 AI 决策引擎（LLM API）
│   ├── auto_pipeline.py            # 全自动流水线
│   ├── thunder_client.py           # 迅雷 MCP 客户端
│   ├── templates/                  # 前端模板
│   ├── data/                       # 云端规则库和偏好（独立）
│   │   ├── filter_rules.yaml
│   │   └── preferences.yaml
│   └── logs/                       # 云端日志（独立）
│       ├── app.log
│       └── sessions/
│
├── docs/
│   └── design.md                   # 本文档
│
├── config.yaml                     # 主配置文件（两套模式共用格式，各自读取）
├── requirements.txt                # Python 依赖
└── README.md                       # 快速上手指南
```

---

## 四、共享基础层详细设计

### 4.1 数据模型（models.py）

**Resource**：一条搜索结果

```python
@dataclass
class Resource:
    id: str                    # 唯一标识（哈希）
    title: str                 # 资源标题
    magnet: str                # 磁力链接
    size_bytes: int            # 文件大小
    seeders: int               # 做种数
    leechers: int              # 下载数
    source: str                # 来源站点
    file_format: str           # 文件格式（.mkv/.mp4 等）
    quality: str               # 画质标识（4K/1080P/720P 等，从文件名解析）
    keywords: List[str]        # 从文件名解析出的关键词
    score: float               # 综合评分（评分后填入）
    score_detail: dict         # 评分明细（各维度分）
    fetched_at: datetime       # 抓取时间
```

**SearchSession**：一次完整搜索过程

```python
@dataclass
class SearchSession:
    session_id: str
    query: str                 # 用户原始输入
    parsed_keywords: List[str] # 解析后的搜索关键词
    resource_type: str         # movie / tv / software / game / other
    sources_used: List[str]
    raw_count: int             # 原始结果总数
    after_filter_count: int    # 过滤后数量
    top_candidates: List[Resource]  # 最终候选
    ai_chosen: Resource        # AI 选择的资源
    ai_reason: str             # AI 决策理由
    outcome: str               # auto_download / user_selected / cancelled
    started_at: datetime
    completed_at: datetime
    steps: List[LogStep]       # 各步骤 Log（见下）
```

### 4.2 多源搜索引擎

支持两类搜索源，可在 `config.yaml` 中启用/禁用：

**爬虫搜索源**（内置，开箱即用）：
- 磁力狗（magnetdog）
- BTDigg
- BT搜（btsow）
- 可扩展添加更多

**Jackett 适配器**（可选，需用户自行部署 Jackett）：
- 接入 Jackett 的标准 API，可聚合数百个 BT 站点
- 优先级高于内置爬虫，结果质量更好

搜索流程：
1. 并发请求所有启用的搜索源
2. 聚合所有结果
3. 基于磁力 Hash 去重
4. 进入过滤器

### 4.3 过滤与评分系统

**两层设计**：

**第一层：确定性规则过滤**（快速排除垃圾）

按顺序依次执行，每步记录 Log：

```
1. 文件名关键词排除   → 过滤枪版、样片、广告等
2. 最低做种数过滤    → 做种数 < 阈值的排除
3. 文件大小过滤      → 按资源类型设置合理范围
4. 文件格式过滤      → 可选，排除不需要的格式
5. 来源可信度过滤    → 可信度极低的来源结果排除
```

**第二层：综合评分排序**（对通过过滤的资源打分）

```
综合分 = 做种数得分     × 0.35
       + 画质得分       × 0.25
       + 来源可信度得分  × 0.20
       + 大小合理度得分  × 0.10
       + 格式偏好得分    × 0.10
```

各权重可通过用户反馈调整，持久化保存在 `data/filter_rules.yaml`。

**第三层：AI 最终决策**（从 Top N 候选中选最优）

- 在 MCP 模式下：由宿主 AI（CodeBuddy）读取 Top N 结果后决策
- 在 Web 模式下：由内置 LLM 决策
- AI 需判断：文件名语义（枪版/正式版/合集/花絮）、版本优劣、与用户需求的匹配度
- AI 决策结果和理由必须记录进 session log

### 4.4 过滤规则库（filter_rules.yaml）

```yaml
# 文件名排除关键词
filename_exclude:
  - pattern: "TS"
    reason: "枪版画质差"
    added_at: "2026-04-26"
    added_by: "user_feedback"
  - pattern: "CAM"
    reason: "摄录版"
    added_at: "2026-04-26"
    added_by: "default"
  - pattern: "Sample"
    reason: "样片"
    added_at: "2026-04-26"
    added_by: "default"

# 偏好关键词（评分加权）
prefer_keywords:
  - pattern: "REMUX"
    weight_boost: 1.5
    reason: "无损原盘质量最好"
  - pattern: "BluRay"
    weight_boost: 1.2

# 资源类型规则
resource_rules:
  movie:
    min_size_gb: 1.0
    max_size_gb: 80.0
    min_seeders: 3
  tv_episode:
    min_size_mb: 200
    max_size_gb: 5.0
    min_seeders: 2

# 搜索源可信度（0~1，越高越可信）
source_trust:
  magnetdog: 0.8
  btdigg: 0.7
  jackett: 0.9

# 评分权重（可通过反馈微调）
scoring_weights:
  seeders: 0.35
  file_quality: 0.25
  source_trust: 0.20
  size_reasonability: 0.10
  format_preference: 0.10
```

---

## 五、结构化 Log 系统

### 5.1 设计原则

- **人能看懂**：终端彩色输出 + 文本文件，便于排查问题
- **机器能解析**：每次搜索生成独立的 JSON session 文件，供反馈分析读取
- **每步都记录**：从搜索开始到下载完成，每个关键步骤都有日志

### 5.2 日志级别与场景

| 级别 | 场景 |
|------|------|
| `INFO` | 正常流程：搜索开始、每步过滤结果、AI决策、下载发送 |
| `WARN` | 异常但可继续：某个搜索源超时、结果数量异常少 |
| `ERROR` | 流程中断：所有搜索源失败、迅雷连接失败 |
| `DEBUG` | 详细数据：每条资源的原始信息、评分明细 |

### 5.3 JSON Session Log 结构

每次搜索在 `logs/sessions/` 下生成一个 JSON 文件：

```json
{
  "session_id": "sess_20260426_123001_abc123",
  "query": "盗梦空间 4K",
  "parsed_keywords": ["盗梦空间", "Inception", "4K"],
  "resource_type": "movie",
  "started_at": "2026-04-26T12:30:01",
  "completed_at": "2026-04-26T12:30:06",
  "total_time_ms": 5200,
  "outcome": "auto_download",

  "steps": [
    {
      "step": "SOURCE_RESULT",
      "source": "magnetdog",
      "raw_count": 45,
      "fetch_time_ms": 1820,
      "status": "success"
    },
    {
      "step": "FILTER",
      "filter_name": "filename_exclude",
      "before": 58,
      "after": 50,
      "removed_count": 8,
      "removed_samples": [
        {"title": "盗梦空间.TS.抢先版.mp4", "matched_rule": "TS"}
      ]
    },
    {
      "step": "SCORING",
      "candidates_count": 23,
      "top_5": [
        {
          "rank": 1,
          "title": "Inception.2010.4K.REMUX.DTS-HD.mkv",
          "size_gb": 52.1,
          "seeders": 412,
          "score": 95.2,
          "score_detail": {
            "seeders": 38.0,
            "file_quality": 25.0,
            "source_trust": 18.0,
            "size_reasonability": 9.5,
            "format_preference": 4.7
          }
        }
      ]
    },
    {
      "step": "AI_DECISION",
      "chosen_rank": 1,
      "chosen_title": "Inception.2010.4K.REMUX.DTS-HD.mkv",
      "reason": "4K REMUX 是最高质量无损版本，做种数最高，综合最优",
      "model": "deepseek-v3"
    },
    {
      "step": "DOWNLOAD_SENT",
      "target": "thunder_mcp",
      "status": "success"
    }
  ],

  "user_feedback": null
}
```

当用户反馈后，`user_feedback` 字段会被填充：

```json
"user_feedback": {
  "rating": "bad",
  "reason": "下载的资源是枪版，画质很差",
  "feedback_at": "2026-04-26T14:00:00",
  "rule_changes_triggered": [
    "filename_exclude: TS 规则已存在，做种数阈值从 3 提升至 5"
  ]
}
```

### 5.4 反馈分析利用 Log 的方式

当用户反馈某次搜索结果不好时，系统（AI 辅助）可以：

1. 读取对应 session 的 JSON log
2. 分析各步骤数据：
   - 搜索源是否覆盖到了好资源？
   - 过滤规则是否误杀了好资源？
   - 评分是否把垃圾资源排在了前面？
   - AI 决策是否选错了？
3. 给出**可操作的规则修改建议**
4. 用户确认后，更新 `filter_rules.yaml`

---

## 六、反馈改善机制

### 6.1 反馈类型

| 反馈类型 | 触发方式 | 对应操作 |
|----------|----------|----------|
| 负反馈（资源质量差） | 描述问题 | 新增排除规则 / 提升最低做种阈值 |
| 正反馈（资源质量好） | 描述优点 | 提升关键词权重 / 加入偏好 |
| 规则直接修改 | 明确说规则 | 直接修改过滤参数 |
| 来源质量反馈 | 某个来源总出问题 | 降低来源可信度 / 禁用来源 |
| 权重调整 | AI 辅助分析建议 | 调整评分权重 |

### 6.2 反馈流程

```
用户反馈（自然语言）
        ↓
AI 读取关联的 session log
        ↓
定位问题环节（过滤 / 评分 / AI决策）
        ↓
生成具体的规则修改建议（+理由）
        ↓
用户确认（Y/N，或调整建议）
        ↓
更新 filter_rules.yaml
        ↓
下次搜索生效
```

### 6.3 反馈在两种模式下的入口

**MCP Server 模式（CodeBuddy）**：
- 直接对话："上次那个资源是枪版，太差了"
- CodeBuddy 调用 `get_session_log()` → `add_filter_rule()` 工具完成处理

**Web 模式**：
- 每条搜索结果旁有 👍 / 👎 按钮
- 点击 👎 后弹出反馈框填写原因
- 可进入"规则管理"页面查看和手动编辑所有规则

---

## 七、MCP Server 详细设计

### 7.0 运行方式

MCP Server 运行在**本地电脑**，支持两种模式，通过启动参数切换：

**stdio 模式（推荐，零配置）**
```bash
python mcp_server/server.py --mode stdio
```
- CodeBuddy 自动管理进程的启动和关闭
- 在 CodeBuddy MCP 配置中添加：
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

**SSE 模式（持久运行，响应更快）**
```bash
python mcp_server/server.py --mode sse --port 8765
```
- 需要手动先启动服务
- 在 CodeBuddy MCP 配置中添加：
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

> 日常推荐 **stdio 模式**：CodeBuddy 配置一次，后续零操作，自动管理进程。

### 7.1 暴露的 Tools

```python
# 搜索资源（不自动下载）
search_resources(
    query: str,                  # 搜索描述
    resource_type: str = "auto", # movie / tv / software / game / auto
    auto_download: bool = False, # 是否自动下载最优结果
    preferences: dict = {}       # 临时偏好（覆盖默认配置）
) -> SearchResult

# 搜索并自动下载最优资源（全自动模式）
search_and_download(
    query: str,
    resource_type: str = "auto",
    preferences: dict = {}
) -> DownloadResult

# 下载指定资源
download_resource(
    resource_id: str             # 从 search_resources 结果中获取
) -> DownloadResult

# 查看过滤规则
list_filter_rules() -> List[FilterRule]

# 添加过滤规则
add_filter_rule(
    rule_type: str,              # filename_exclude / prefer_keyword / source_trust 等
    pattern: str,
    value: any,
    reason: str = ""
) -> FilterRule

# 删除过滤规则
remove_filter_rule(rule_id: str) -> bool

# 更新评分权重
update_scoring_weights(weights: dict) -> dict

# 获取搜索历史
get_search_history(limit: int = 10) -> List[SearchSession]

# 获取指定 session 的详细 log
get_session_log(session_id: str) -> SearchSession

# 分析某次搜索并给出规则改善建议
analyze_session(
    session_id: str,
    feedback: str               # 用户对该次结果的评价
) -> List[RuleSuggestion]
```

### 7.2 典型对话示例

**全自动下载**：
> 你：帮我下载盗梦空间 4K  
> CodeBuddy 调用：`search_and_download(query="盗梦空间 4K", resource_type="movie")`  
> 返回：已下载「Inception.2010.4K.REMUX.mkv」(52GB，做种412)

**手动选择**：
> 你：帮我搜一下星际穿越，先别下  
> CodeBuddy 调用：`search_resources(query="星际穿越", auto_download=False)`  
> 展示结果列表，等你指定下载哪个

**反馈优化**：
> 你：上次下的那个盗梦空间是枪版，帮我看看怎么回事  
> CodeBuddy 调用：`get_session_log(session_id="最近一次")`  
> 分析后：`add_filter_rule(rule_type="filename_exclude", pattern="TS", reason="枪版")`

---

## 八、Web 应用详细设计

### 8.1 全自动流水线

```
用户输入描述
      ↓
内置 LLM 解析意图
（提取关键词、识别资源类型、理解偏好）
      ↓
多源并发搜索
      ↓
过滤 + 评分
      ↓
内置 LLM 从 Top 5 中选最优
（分析文件名语义、判断版本质量）
      ↓
调用下载器（迅雷/qBittorrent/aria2）
      ↓
通知用户结果
```

### 8.2 支持的 AI API

可在 `config.yaml` 中配置，支持：
- OpenAI（GPT-4o 等）
- DeepSeek（deepseek-v3 / deepseek-r1）
- 通义千问（qwen-max 等）
- 任何兼容 OpenAI 接口格式的服务

### 8.3 页面功能

- **搜索页**：输入框 + 全自动/确认模式切换
- **结果页**：资源列表（含评分明细）+ 手动下载按钮 + 👍👎 反馈
- **规则管理页**：查看/编辑所有过滤规则和权重
- **历史记录页**：搜索历史 + 关联 session log 查看

---

## 九、下载器

### 9.1 三后端支持

| 后端 | 调用方式 | 特点 |
|------|----------|------|
| **迅雷（默认）** | 本地 exe 唤起 (`D:\Thunder\Program\Thunder.exe`) | P2SP 加速，速度最快 |
| **qBittorrent** | Web API (`localhost:8080`) | 开源免费，无限速，纯 BT |
| **aria2** | JSON-RPC (`localhost:6800`) | 轻量命令行，多协议 |

通过 `config.yaml` 的 `download.backend` 切换，代码全部保留互不影响。

### 9.2 配置示例

```yaml
download:
  backend: "thunder"       # thunder / qbittorrent / aria2
  thunder:
    exe_path: "D:\\Thunder\\Program\\Thunder.exe"
  qbittorrent:
    url: "http://localhost:8080"
    username: "admin"
    password: "123456"
  aria2:
    rpc_url: "http://localhost:6800/jsonrpc"
    secret: ""
```

---

## 十、搜索源（已验证）

### 10.1 固定源（阶段1，高优先级）

| 搜索源 | 类型 | 国内可用 | 数据完整度 |
|--------|------|----------|-----------|
| **ApiBay (TPB API)** | JSON API | ✅ 直连 | 标题、大小、做种数、hash |
| 磁力狗 | HTML 爬虫 | ❌ 域名被封 | 备用（需代理） |
| BTDigg | HTML 爬虫 | ❌ 连接失败 | 备用（需代理） |
| Jackett | API 适配 | 需自行部署 | 最完整 |

### 10.2 补充源（阶段2，按需触发）

| 搜索源 | 类型 | 触发条件 |
|--------|------|----------|
| SerpAPI / Bing | 搜索引擎 API | 阶段1过滤后结果 < 3 条 |

### 10.3 两阶段搜索策略

```
阶段1：ApiBay + (磁力狗) + (BTDigg) + (Jackett)
    ↓ 过滤后结果 < 3 或 force_web_search=true
阶段2：SerpAPI / Bing 全网搜索提取磁力链接
    ↓
合并去重 → 过滤 → 评分 → Top N
```

---

## 十一、开发状态

### Phase 1 ✅ 已完成

- [x] shared/：数据模型、配置、爬虫基类
- [x] shared/scrapers/：ApiBay（可用）+ 磁力狗 + BTDigg + Jackett + WebSearch
- [x] shared/filter_engine.py：过滤规则引擎
- [x] shared/scorer.py：评分系统（含下载速度预估）
- [x] shared/logger.py：结构化 Log 系统
- [x] shared/downloader.py：三后端下载器（迅雷/qBittorrent/aria2）
- [x] mcp_server/：MCP Server 可运行，11 个 tools
- [x] 端到端验证通过：搜索 → 过滤 → 评分 → 迅雷下载

### Phase 2：待开发

- [ ] Web 应用（FastAPI + 前端）
- [ ] 内置 LLM 决策引擎
- [ ] Skill 化封装

---

## 十二、技术栈

| 层次 | 技术选型 |
|------|----------|
| 语言 | Python 3.14 |
| 网络请求 | httpx（异步） |
| HTML 解析 | BeautifulSoup4（html.parser） |
| Web 框架 | FastAPI（Phase 2） |
| MCP SDK | mcp（官方 Python SDK） |
| 下载器 | 迅雷本地唤起 / qBittorrent Web API / aria2 RPC |
| 配置管理 | PyYAML |
| 日志 | Rich + JSON session |
| 异步 | asyncio + anyio |
