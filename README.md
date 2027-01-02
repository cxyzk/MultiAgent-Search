# MultiAgent-Search

主智能体按需调用联网搜索和本地知识库工具，并将天气查询交给天气子智能体。执行过程通过 SSE 实时展示。

不依赖 LangChain / LangGraph 等编排框架——agent 循环、工具调用、多智能体调度、RAG 检索、进度推送全部手写实现，用于深入理解 agent 系统的底层机制。

## 功能

- **任务调度**：主智能体选择工具或子智能体，汇总结果作答。
  - `tavily_search`：主智能体直接调用 Tavily API，时事查询走新闻索引并按天数过滤。
  - `weather_agent`：天气查询（Open-Meteo API，无需 key；支持当前实况、昨天/今天/明天/指定日期、多日预报与历史，国内外城市均可）
- **网页读取**：主智能体可按需用 `fetch_url` 读取链接，联网偏好不会限制工具权限。
- **知识库 RAG**：上传 `.md` / `.txt` / `.pdf` / `.html` 或粘贴文本，切块入库后检索，命中片段带引用回显
  - **结构感知切分**：按 Markdown 标题分层（`heading_path` 进每块前缀）、**代码围栏整体成块**、保留缩进与空行——切分是地基，切坏了精排也救不回来
  - **三种检索模式**（`RETRIEVER` 环境变量）：`bm25` 关键词 / `embedding` 语义 / `hybrid`（RRF 融合两路召回）
  - **两阶段检索**（`RERANK_ENABLED`）：先多召回 20 条，再交给 `bge-reranker-v2-m3` 精排取 top_k——实测把"碰巧含关键词"的片段换成真正答案片段
  - 开启 `QUERY_REWRITE_ENABLED` 后，清晰的短问直接检索，复杂问题同时检索原查询和最多 3 条改写
  - 主智能体通过 `kb_search` 检索管理员发布的共享文档，支持按标题或文档 ID 限定范围
  - Milvus 存储切片和向量，使用 Jieba 中文分词、标题加权、BM25 和余弦相似度检索
- **移动端适配**：响应式布局，`≤768px` 时侧边栏变抽屉、聊天区全屏，适配刘海屏安全区与 iOS 键盘
- **会话持久化**：会话与消息落盘 PostgreSQL（SQLAlchemy 2.0 async + asyncpg）。逐条保存提问、工具调用元数据、工具结果和最终回答。回填历史时只使用用户提问和最终回答。
- **多轮对话**：主智能体带上下文理解追问（"那上海呢？"），历史跨服务重启、页面刷新均可恢复；子智能体保持无状态、拿到的 query 永远自包含
- **多会话管理**：侧边栏列表 / 新建 / 切换；页面加载与断线重连后自动拉历史对齐，当前会话记在 localStorage
- **任务状态追踪**：每次提交在 `tasks` 表留档（`running → done / error / interrupted`，含错误原因与耗时）；进程重启时残留任务自动标记中断；前端"思考中"判定基于任务状态而非猜测
- **时效性搜索**：两个智能体的 prompt 注入当天日期；时事类查询走 Tavily 新闻索引（`topic=news` + `days` 过滤），结果携带 `published_date`
- **评测集**：断言调度行为与回答质量，支持单轮/多轮用例，报告存档供版本间 diff
- **自动化测试**：`pytest` 覆盖关键路径（会话 CRUD / 重命名持久化 / 任务状态流转 / 知识库上传检索 / SSE 生成器与队列），GitHub Actions 跑 CI——**测试防回归、评测量质量**，两者分工不同
- **可观测性**：每次 LLM 调用落 `llm_calls` 表（prompt / completion / **缓存命中** / 耗时 / agent 名），按 task 汇总后随 `result` 事件推给前端——回答下方显示"2 次调用 · 1.2k tokens · LLM 2.0s"
- **实时过程可视化**：调度决策、工具执行、最终回答通过 SSE 逐条推送（token 级流式），前端日志式呈现、断线自动重连
- **网络搜索**：主智能体默认按需联网。输入框的「工具 → 网络搜索」可临时提高查证优先级。简单查询直接调用 `tavily_search`，复杂任务可委派 `search_agent` 规划查询、评估来源并按需补搜。
- **执行轨迹**：搜索、天气和知识库步骤实时显示在对应提问下。结构化事件按任务写入 `task_trace_events`，刷新后可在聊天页展开查看。
- **聊天式前端**：Vue3 + TypeScript，Markdown 渲染 + 代码语法高亮

## 架构

```mermaid
graph TB
    U[用户] --> FE[Vue3 前端]
    FE -->|HTTP 请求和 SSE 订阅| API[FastAPI Router]
    API --> SVC[各模块 Service]
    SVC -->|TaskManager 调度| RUN[TaskRunner]
    RUN --> MA[main_agent 主智能体]
    MA -->|调度| WA[weather_agent]
    MA -->|普通工具调用| KS[kb_search]
    MA -->|tavily_search| TV[Tavily API]
    MA -->|复杂调研| SA[search_agent]
    SA -->|tavily_search| TV
    WA -->|get_weather| OM[Open-Meteo API]
    KS -->|检索 BM25 / 向量 / 混合| KB[(Milvus 切片与向量)]
    SVC --> REPO[各模块 Repository]
    MA -.->|消息与轨迹回调| RUN
    RUN -->|任务状态和消息| REPO
    KB -->|读取分块| REPO
    REPO <--> DB[(PostgreSQL)]
    RUN --> SSE[SSE 事件队列]
    SSE -->|进度、回答与结果| FE
```

### 分层和事务

| 层级 | 职责 | 以提交任务为例 |
| --- | --- | --- |
| Router | 接收请求、调用业务方法、映射 HTTP 错误 | `chat/router.py` 将会话不存在和正在生成分别映射为 404 和 409 |
| Service | 执行业务规则、协调异步任务、控制事务 | `TaskManager.start` 管理运行中的任务，`TaskRunner.prepare` 在同一事务中保存会话、任务和提问 |
| Repository | 读写数据、执行联表查询、管理行锁和游标 | `chat/repositories/` 下的会话、任务、消息仓储共享同一个 `AsyncSession`，按需 `flush()` |

普通请求通过 `deps.py` 装配服务。需要写入时，最外层业务方法使用 `transaction(db)` 统一提交或回滚。多个仓储参与同一操作时，由调用方传入同一数据库会话，仓储内部不提交事务。

后台任务使用会话工厂，每个写入阶段独立使用 `factory.begin()`。模型生成、向量化和 SSE 等待期间无需持有写事务。任务调度表和 SSE 队列保存在进程内，当前按单进程部署。

### 一次对话的执行顺序

```
用户提问 → POST /api/task，保存会话、running 任务和用户提问，提交后返回 session_id 和 task_id
        → 后台任务按上下文预算回填历史问答和记忆
        → 主智能体 function calling 调度子智能体 / 调用 kb_search
          · 涉及时效信息 → tavily_search 联网搜索
          · 涉及库内资料 → kb_search 检索本地知识库（命中则推 citations 事件）
        → 子智能体独立上下文中执行工具、消化结果，只返回摘要
        → 每条消息（assistant 中间轮 / tool 结果 / 最终回答）经 on_message 钩子增量落库
        → 保存回答的展示信息和任务终态，随后通过 SSE 推送 result、error 或 stopped
前端全程通过 SSE 接收 progress / tool_result / citations / token / result / error 事件
```

## 性能优化实录

系统跑通后发现一次"帮我搜索最近的热门消息"要 **~2 分钟**。通过事件日志定位到三个问题并修复：

| 问题 | 原因 | 修复 | 效果 |
|---|---|---|---|
| 一次提问触发 4 次搜索 | 主智能体无调度预算，模糊请求被穷举成多角度搜索 | 主智能体 prompt 增加调度预算（简单问题 ≤1 次、禁止同轮重复调度）与停止条件 | 搜索次数 4 → 1 |
| 子智能体内部反复搜索 | 子智能体循环继承 8 轮上限，无收敛约束 | 子智能体 prompt 硬性规定"只调用一次 tavily_search" | 单次子智能体调用耗时砍半 |
| 同轮多个工具调用串行执行 | 循环内逐个 `await` | 同轮无依赖的调用改为 `asyncio.gather` 并发；返回 `(tool_call, result)` 配对、按声明顺序回填 | 两桩各 1s 的工具：2.0s → 1.0s |

**结果：单次查询端到端延迟 ~2 分钟 → ~2 秒（约 98% 降低）**，且未改动任何核心逻辑——全部收益来自调度策略（prompt 约束）与并发化。

## 单次提问的执行限制

主 Agent、搜索 Agent、天气 Agent 和查询改写共用一次提问的调用预算。主图和天气图最多执行 8 轮工具调用。Tavily 搜索计入普通工具调用预算。配置见 `backend/.env.example`。

| 配置 | 默认值 | 约束 |
|---|---|---|
| `AGENT_TASK_TIMEOUT` | 600 秒 | 后台 Agent 执行期限 |
| `AGENT_MODEL_TIMEOUT` | 120 秒 | 等待模型响应的上限。流式调用每次收到数据后重新计时 |
| `AGENT_TOOL_TIMEOUT` | 25 秒 | 单次普通工具执行 |
| `AGENT_MAX_MODEL_CALLS` | 16 | 主 Agent、子 Agent 和查询改写的模型调用次数 |
| `AGENT_MAX_TOOL_CALLS` | 24 | 普通工具和子 Agent 调用次数 |
| `AGENT_CONTEXT_TOKENS` | 32000 | 组装主 Agent 首次请求时的上下文预算 |
| `AGENT_HISTORY_TOKENS` | 8000 | 会话摘要和最近问答合计的预算上限 |
| `AGENT_SUMMARY_TOKENS` | 1500 | 会话摘要上限，最多占本次历史预算的三分之一 |
| `AGENT_SUMMARY_TIMEOUT` | 12 秒 | 本轮增量整理历史的总时限 |
| `AGENT_TOOL_RESERVE_TOKENS` | 12000 | 为本轮工具返回内容预留的空间 |
| `AGENT_ANSWER_RESERVE_TOKENS` | 4000 | 为生成回答预留的空间 |
| `AGENT_MODEL_CONCURRENCY` / `AGENT_TOOL_CONCURRENCY` | 各 3 | 单次提问的模型调用槽位和普通工具执行槽位 |

主 Agent 从最近完成的问答开始回填历史，跳过失败和中断的任务。系统提示词、工具定义和当前问题占用的空间越多，留给历史的预算越少。最近一轮单独超限时，按需节选首尾并标明省略，原文保留在聊天记录中。预算按每 3 个 UTF-8 字节约 1 个 Token 估算，实际用量以模型返回的统计为准。工具和回答的预留量只参与历史窗口计算。

追问时若有完整问答移出窗口，主 Agent 会先整理会话记忆。摘要按会话保存在 `session_memories`，包括目标、约束、决定、待解决问题和背景。每次只合并上一版摘要与新移出的问答，删除会话时一并删除。摘要模型调用计入本轮用量，超时或格式校验失败时沿用此前的摘要与最近问答，后续追问再尝试更新。

新会话的前几轮还会带上最近一次已完成聊天的短摘要，包括标题、时间、主题和最近问答。空会话不会覆盖这份摘要。用户说继续或接着上次话题时，主 Agent 优先依据这份摘要；当前问题换成新主题时按新问题回答。关闭长期记忆后不再携带上次会话。

账号长期记忆按整篇保存，最多 10000 字。主 Agent 每轮看到当前全文，需要更新时通过 `manage_memory` 提交改写后的完整文本。用户明确要求本轮不要改记忆时，工具会拒绝写入。

子 Agent 的入口由任务期限约束。它内部的模型和普通工具调用分别使用对应槽位。同批工具结果按调用声明顺序写入消息。工具超时会作为工具结果交给 Agent，任务超时会写入任务状态并推送 SSE 错误。

## 会话持久化设计

表结构由 `backend/migrations` 管理。修改 ORM 后，在 backend 目录执行 `python -m alembic revision --autogenerate -m "change"`，审查生成的脚本，再执行 `python -m alembic upgrade head`。几个核心决策：

空库也可以直接执行 `docs/init.sql`，脚本会记录 Alembic 版本 `a09c314b852d`，无需手动 stamp。执行前按脚本中的说明填写管理员邮箱和 Argon2id 密码哈希，详见[账号与登录方案](docs/账号与登录方案.md)。已有数据库请使用 `python -m alembic upgrade head`。升级前请确认文档可供所有登录用户检索，并按[旧库升级说明](docs/Milvus本地部署与知识库设计.md#旧库升级)处理。仅当旧库由原六表脚本创建且尚未记录迁移版本时，先执行 `python -m alembic stamp 2741ec0e4ae4`。

升级到 `31cad6fe4580` 时，旧聊天和知识库时间默认按 PostgreSQL 会话的 `TimeZone` 转换。如果旧应用使用了不同的本地时区，请显式指定，例如 `python -m alembic -x legacy_timestamp_timezone=Asia/Shanghai upgrade head`。旧登录会话的过期时间固定按 UTC 转换。

### 执行轨迹查询

原始工具参数只在本轮执行时使用。SSE 和历史轨迹展示步骤、状态、耗时、结果数量和来源。历史追问从 `messages` 读取已保存的工具证据。

迁移 `e3d8b0294a61` 清除历史调用参数、由参数生成的步骤详情和工具结果中的检索词字段。迁移 `a09c314b852d` 清除轨迹中的输出和原始错误文本，保留步骤状态、来源和消息记录。降级无法恢复这些已移除的数据。

`task_trace_steps` 视图按 `(task_id, step_id)` 合并事件，每一步展示最后一条事件的状态。中断时可能只写入了开始事件，判断任务是否仍在运行需同时看 `tasks.status`。

```sql
SELECT step_id, parent_step_id, step, start_seq, latest_seq, status, duration_ms
FROM task_trace_steps
WHERE task_id = '替换为任务ID'
ORDER BY start_seq;
```

### 历史来源追问

主 Agent 可用 `recall_evidence` 查询当前用户、当前会话中已完成任务的搜索和网页证据。按编号查询时，使用最近一轮取得网页证据的回答，优先采用参考来源列表的顺序。新回答将 URL 顺序写入 `messages.reference_urls`，旧回答按需解析 Markdown。按主题查询时，工具匹配已保存的标题、URL 和正文片段，默认返回 3 条。无需联网即可查阅这些历史资料。

- **调用记录**保留调用 ID、类型和工具名。历史引用通过 `tool_call_id` 关联保存的来源和结果，回填 LLM 只取**文本轮**（`role IN (user, assistant)`、`tool_calls IS NULL`、`content != ''`）。
- **事件流模型**：一条消息一行（不是一问一答一行），`tool_call_id` 负责配对"调用声明 ↔ 调用结果"；一次询问落库行数 = 1 (user) + R (assistant 行) + T (tool 行)
- **增量落库**：`on_message` 钩子在每条消息产生的瞬间写库，而非跑完一次性写入——中途崩溃保留现场，运行状态可实时查询

## 知识库 RAG

### Windows 本机启动

安装后端依赖、配置好 `backend/.env` 和 PostgreSQL 后，在项目根目录运行 `.\start-local.ps1`。请先启动 Docker Desktop。脚本通过 Docker Compose 启动 Milvus Standalone（本机 19530 端口），执行 Alembic 迁移，随后启动后端。已有后端进程时保留该进程。只启动 Milvus 可使用 `.\start-local.ps1 -MilvusOnly`。

知识库统一使用 Milvus 保存切片文本、中文 BM25 索引和语义向量。PostgreSQL 保存文档元数据、权限和索引状态。详见[本机安装、升级和故障恢复](docs/Milvus本地部署与知识库设计.md)。

### 检索流程

管理员负责上传、删除和调试。所有登录用户都可以通过主智能体检索已发布的共享资料。上传者不决定文档的可见性。

`kb_search` 与管理员的 `POST /api/kb/search` 都支持可选的 `title` 和 `document_id`。完整标题相同的多份文档都会参与检索，指定 ID 可以限定一份。两项同时给出时取交集。PostgreSQL 先查询符合条件的已发布版本，再通过 Milvus 的 `version in [...]` 限定关键词和向量召回。无匹配时直接返回空，精排前和对外返回前复核版本。

### 主智能体与检索工具

| | 内部要决策吗 | 结论 |
|---|---|---|
| `search_agent` | 规划检索、评估来源、补充证据 | 搜索子智能体 |
| `tavily_search` | 查询选择和证据判断由主智能体负责 | 普通工具 |
| `weather_agent` | 不要（一次 API + 格式化） | 严格说也不需要 |
| `kb_search` | 主智能体判断证据是否足够 | 普通工具 |

主智能体直接读取命中片段。工具返回 `ok`、`partial`、`empty` 或 `error`。未覆盖全部已识别的报错码，或普通查询的词面覆盖不足一半时，`partial` 提醒主智能体核对原文并视需要补查。这个信号不能判断答案正确性。

只有聊天工具会按需改写、合并候选、检查报错码和补充上下文。管理员调试接口和固定评测直接使用基础检索及配置的精排，便于单独评估召回效果。

### 切分与检索

- **切分**（`chunker.py`，结构感知）：
  - 按 Markdown 标题分层，每块自动带 `## 章节` 前缀（BM25 与向量都能利用层级信息）
  - **代码围栏（```）整体成块**，超长时按行切并给每块补成对围栏——代码块不会被腰斩
  - **保留缩进与空行**（旧版按行 strip 会把代码和段落结构全毁掉）
  - overlap 只在"正文超长续切"时保留最后一整行；**标题 / 代码块 / 文档结束是硬边界，不重叠**（否则会产生重复块）
- **文本构造**：入库时把 `标题 + 正文` 一起索引/编码——正文常是代码，标题是唯一的中文线索
- **三种检索器**（`Retriever` Protocol，`RETRIEVER` 切换）：

  | 模式 | 实现 | 特点 |
  |---|---|---|
  | `bm25` | Milvus BM25 + 候选重排 | Jieba 中文分词、标题加权和文档去重 |
  | `embedding` | `BAAI/bge-m3` 向量（硅基流动，1024 维） | 语义近似可召回（问"语义搜索"能命中"向量检索"）；Milvus FLAT 索引，余弦相似度 |
  | `hybrid` | BM25 + 向量两路，RRF 融合 | 关键词与语义互补；两路都认可的结果排最前 |

- **两阶段检索**（`reranked_retriever.py` + `rerank.py`）：先召回 20 条候选，再调 `bge-reranker-v2-m3` 精排取 `top_k`。实测同一 query：「多智能体怎么调度」召回阶段 Top1 是"碰巧含关键词"的文档开头（BM25 11.09），精排后变成真正答案所在的「功能」节（relevance 0.88）；rerank 失败自动降级为召回顺序
- 启用查询改写后，超过 60 字、含模糊指代等表达或有多个问号的查询才调用改写模型。始终保留传入工具的原查询，最多增加 3 条去重后的改写。并行召回后按切片 ID 合并，原查询与全部改写各占一半排名权重，最后按原查询统一精排。改写失败时原查询仍参与检索。
- BM25 过滤仅匹配「问题」「解决」等泛词的噪声。对 `ERR-1234`、`ORA-00942` 等已识别的错误码，要求候选标题或正文至少匹配一个完整代码。普通术语保留语义召回。
- 前两个命中可附带同文档同版本的相邻原文 `context`。每侧最多 200 字，保留切片 ID，跳过已命中片段和检测到的新章节。
- **索引**：Milvus 按文档增量写入，文本校验通过后发布
- **不硬凑**：BM25 要求 `score > 0`、向量要求余弦 `≥ 0.3`，不相关查询返回空
- **降级**：embedding 调用失败（网络 / 429）不阻塞入库——该文档退化为 BM25 可检索，之后可跑 `scripts/reindex_embeddings.py` 补向量

### 文档解析（PDF / HTML）

- **Markdown / 纯文本**：直接解码（UTF-8 → GB18030 回退）
- **PDF**：`pypdf` 逐页提取文字（纯 Python、无外部依赖）。**只提取文字层**——扫描件/图片型 PDF 抽不出内容，会返回"内容为空"
- **HTML**：标准库 `HTMLParser` 转 Markdown（h1-h6 → `#`、`<pre>` → ``` 围栏、`<li>` → `- `），让下游的结构感知切分对网页同样生效
  - 跳过 `style` / `head`；**内联 `<script>` 保留为 ```js 代码块**（"这个动画怎么实现的"要靠它），外链脚本不产生空块
  - 用 `utf-8-sig` 解码顺带吃掉 BOM
- **一个现实提醒**：视觉型页面（动画 / 图表 / 游戏）抽出来的文字本来就很少——"没内容"往往是源文件没有可检索文本，而不是解析失败

### 踩过的坑：只索引 content 导致"搜标题搜不到"

知识库里明明有《LRU 缓存 双链表写法》，搜"缓存"/"双链表"/"LRU" 却**全部 0 命中**，agent 于是回答"知识库里没有这部分内容"——**它在说假话，知识库其实有**。

根因：`_rebuild()` 里 `tokens = tokenize(content)`，`Document.title` 虽然 SELECT 出来了但只用于展示，**从没进过索引**。而该文档正文是**纯 C++ 代码**，一个中文字都没有，中文信息全在标题里。

修复后：

| 查询 | 修复前 | 修复后 |
|---|---|---|
| `缓存` | 0 条 | 3 条，top《LRU 缓存 双链表写法》3.0754 |
| `双链表` | 0 条 | 3 条，top 同上 6.1508 |
| `今天晚饭吃什么` | 0 条 | 0 条（回归正确） |

> 习惯：**只要正文可能是代码/英文，就必须把标题纳入索引**；检索类功能一定要用"已知存在于库中的内容"做召回测试。详见本地 `docs/参考文档/problem.md`（踩坑记录，未入库）。

### 空结果必须显式告知

知识库未命中时，`kb_search` 会明确提示主智能体本地资料不足，本轮获准联网时可按需调用 `tavily_search`。

## 移动端适配

`≤768px` 时切换为移动布局，桌面端交互完全不受影响。

**核心问题：`index.html` 缺 viewport meta**。没有它，手机浏览器按 980px 虚拟宽度渲染再整体缩小，导致响应式断点永远不生效、字体被缩得很小。

```html
<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />
```

**布局方案：三段式固定**

不用 `position: fixed`（会和 iOS 键盘打架），而是让 flex 容器吃满高度，中间消息区独占剩余空间并自己滚动——header 和输入框天然不动。

```css
.app-shell { height: 100vh; height: 100dvh; }   /* dvh 跟随地址栏收放 */

@media (max-width: 768px) {
  .app-body    { height: 100%; overflow: hidden; }
  .app-header  { padding-top: env(safe-area-inset-top); }      /* 刘海 */
  .message-list{ overflow-y: auto; overscroll-behavior: contain; }
  .input-bar   { margin-bottom: calc(12px + env(safe-area-inset-bottom)); }  /* 底部横条 */
  .chat-input  { font-size: 16px; }   /* < 16px 时 iOS 会自动放大页面 */
}
```

**侧边栏改抽屉**：`position: fixed` + `transform: translateX(-100%)`，宽度 `82vw`（上限 300px），配遮罩，点会话项自动收起。

**触摸交互的三个坑**

| 现象 | 原因 | 修复 |
|---|---|---|
| 点击时闪一下背景色 | 浏览器默认 tap highlight | `-webkit-tap-highlight-color: transparent` |
| 点完背景色不恢复 | 手机上 `:hover` 会"粘住" | 用 `@media (hover: hover)` 限定悬停样式 |
| **三点菜单在手机上永久不可见** | `opacity: 0` 只在 `:hover` 时显示，触摸设备没有 hover | `@media (hover: none)` 下改为常驻 `opacity: 0.55` |

最后一条是隐藏的功能缺陷：手机上根本没法重命名/删除会话。关掉 tap highlight 后必须用 `:active` 自己补按下反馈，否则点击毫无视觉响应。

**手机访问**：Vite 配置 `host: '0.0.0.0'`，同一 WiFi 下手机浏览器打开 `http://<电脑局域网IP>:5173` 即可（前端全用 `/api` 相对路径，走代理无跨域问题）。

## 任务状态与崩溃恢复
每次提交在 `tasks` 表留一条执行记录：`running` → `done` / `error`（附错误原因与耗时）；进程被杀来不及收尾的任务，由下次启动批量标记为 `interrupted`（启动善后）。前端重连后按任务状态（而非聊天记录）恢复"思考中"判定，中断的任务会显示提示条。任务记录只随会话删除级联清理。

### 网页重连与重新生成

后台单进程按会话保留运行中任务的一份内存快照。刷新或重连时，网页通过 SSE 的 `checkpoint` 事件补回已有正文、思考内容和引用，搜索与天气子图的进度从原有任务轨迹加载。任务结束即释放快照，无需额外数据库连接池或检查点表。

搜索工具始终可用。默认按需联网，明确要求搜索或问题依赖实时信息时直接联网。「网络搜索」偏好只保留在当前页面内存中，刷新后恢复按需联网。选中时，`POST /api/task` 携带临时提示 `"search_preference": "prefer_search"`，任务记录不保存该偏好。用户明确要求不联网时，仍可回查会话中已保存的证据。

最近一次生成失败或意外中断时，「重新生成」调用 `POST /api/session/{session_id}/tasks/{last_id}/retry`。服务端核对最后一次任务 ID，复用原提问和深度思考选项，按需联网。每次生成单独记录执行轨迹和用量。SSE 的 `started` 事件携带 `last_id`，各标签页原地替换失败提示。主动停止仍保留部分回答。详见[第五阶段实施方案](docs/第五阶段实施方案.md)。

## 流式推送迁移实录（WebSocket → SSE）

推送是纯单向流（进度 / token / 结果），而客户端上行全是普通 HTTP——WebSocket 的双向通道只用了一半。迁移到 SSE 后，`EventSource` 自带断线重连（手写重连逻辑整个删掉），服务端从"连接字典 + accept 循环"简化为"会话队列 + StreamingResponse"。

SSE 的"永不结束的响应"这一特性，在迁移中踩了两个坑：

**坑 1：vite dev 代理攒包**（页面刷新后历史约 20 秒才显示）

- **排查**（逐层探测法）：直连后端响应头 `t+0.59s`；经 vite 代理 `t+15.47s`，且与第一条 keepalive 同刻到达——代理一直攒着响应头，直到第一块数据才转发，而首块数据恰好是 15 秒后的心跳
- **修复**：`generate()` 开头立即 `yield ": connected\n\n"`（SSE 注释行，浏览器忽略），让代理在连接瞬间就 flush 响应头

**坑 2：Ctrl+C 退出卡在 "Waiting for connections to close"**（uvicorn 优雅关闭等不到"永不结束"的流）

- **根因**：uvicorn 关闭流程为"请求所有连接关闭 → 等连接清空 → lifespan 清理"；SSE 连接不会自己结束，而 `timeout_graceful_shutdown` 默认为无限等待——于是卡住，直到二次强制退出（`reload` 模式的重启同样受影响）
- **修复**：`uvicorn.run(..., timeout_graceful_shutdown=3)`——宽限 3 秒后强制取消残留任务，干脆退出

**共性本质**：流式链路的每一层都可能缓冲（浏览器 / dev 代理 / nginx / 网关）——nginx 侧由 `X-Accel-Buffering: no` 响应头防住，dev 代理侧靠"连接即吐一行"防住；而"永不结束的连接"与"优雅关闭"天然矛盾，服务器平滑重启要靠显式超时划边界。

## 工程习惯笔记

重构与测试过程中被真实事故训练出来的四条习惯：

- **跨文件改名/搬家：改完必搜**——Python 无编译期检查，漏改的调用点只会在运行时爆（`AttributeError`）；用 IDE 的 Rename（`Shift+F6`）自动扫全项目，或改完 `grep -rn "旧名"` 一遍
- **提交前"三连"**——`git status`（看清范围，特别留意 `??` 未跟踪文件）；`git diff --cached --stat`（确认暂存区恰好只装当前主题）；分主题提交时用 `git restore --staged` 撤出不属于本主题的改动
- **重构的验证网**——`grep` 残留 → `import` 冒烟 → 静态检查（mypy）→ 端到端跑一条真实链路；四层各自拦截不同级别的错误（引用残留 / 启动失败 / 属性不存在 / 行为回归）
- **测试分层**——单元（生成器 / 队列 / 纯函数，快而稳）→ 集成（`ASGITransport` + 短请求，验 API 契约）→ e2e（真实浏览器 / 进程，验长连接与交互）；"测不了"往往不是写错了，是**这一层不该用这种工具测**

## 评测集

prompt 和调度策略的每次改动都用同一套用例量化，避免"感觉上变好了"。

```bash
cd backend
python -m evals.runner                       # 全量
python -m evals.runner multi_turn_coref_001  # 只跑指定用例（调 prompt 时用）
```

用例写在 `evals/cases.yml`：单轮用例是一问 + expect；多轮用例用 `turns` 数组，历史逐轮累积喂给主智能体（与线上回填策略一致）。expect 支持的断言：

| 字段 | 含义 |
|---|---|
| `subagents` | 本轮应该调度哪些子智能体（精确匹配） |
| `max_tool_calls` | 本轮工具调用次数上限（调度预算） |
| `must_contain` | 回答必须包含的关键词（全部命中） |
| `any_contain` | 回答命中任一即可的关键词 |
| `max_latency_s` | 本轮耗时上限 |

每轮报告存档在 `evals/results/report_*.json`，供不同版本之间 diff 对比。

### 两条实战教训

- **结构全过 ≠ 内容正确**：`tavily_search` 曾因 key 里一个多余空格（`"content "`）把所有正文取成空串，4 个用例照样 4/4 通过——调度、预算、延迟全对，回答却是一封道歉信。结构性断言之外，必须保留 `answer_preview` 人肉复核这一层。
- **对自由生成文本逐字断言必然 flaky**：模型这轮写"温度"、下轮写"气温"，逐字断言今天过明天就挂。断言要锚定稳定产物——实体名、数值单位、来源 URL；措辞类关键词用 `any_contain` 兜底。

## 快速开始

```bash
# 后端（建议 Python 3.12，与 CI 一致）
cd backend
python -m venv .venv && .venv/Scripts/activate   # Windows；macOS/Linux 用 source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                            # 填入 LLM 与 Tavily 的 key
docker compose -f ../compose.milvus.yaml up -d --wait  # 启动本机 Milvus
python -m alembic upgrade head                    # 先创建 PostgreSQL 空库并设置 .env 中的 DB_URL
python run.py                                     # 服务起在 :8001
pip install -r requirements-dev.txt               # 测试依赖（pytest / pytest-asyncio）
python -m pytest                                  # 跑测试（每次在独立的临时 schema 中运行，需要 CREATE 权限）

# 前端（Node 18+）
cd frontend
npm install
npm run dev                                       # 页面起在 :5173，/api 已代理到后端
```

需要配置的环境变量（见 `backend/.env.example`）：

| 变量 | 说明 |
|---|---|
| `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL` | 任意 OpenAI 兼容模型（DeepSeek / 通义均实测可用） |
| `TAVILY_API_KEY` | 联网搜索用，[tavily.com](https://tavily.com) 免费档每月 1000 次 |
| `DB_URL` | PostgreSQL 异步连接串，例如 `postgresql+asyncpg://app_user:change_me@127.0.0.1:5432/multiagent` |
| `MILVUS_URI` | 知识库连接地址，默认 `http://127.0.0.1:19530` |
| `EMBEDDING_BASE_URL` / `EMBEDDING_API_KEY` / `EMBEDDING_MODEL` | 向量检索（硅基流动 `BAAI/bge-m3`）；不配则自动退化为纯 BM25 |
| `RETRIEVER` | 检索模式：`bm25`（默认）/ `embedding` / `hybrid` |
| `RERANK_ENABLED` / `RERANK_MODEL` | 两阶段检索的精排（硅基流动 `BAAI/bge-reranker-v2-m3`）；默认关闭 |
| `QUERY_REWRITE_ENABLED` | 按需查询改写，触发时增加一次 LLM 调用，默认关闭 |

### 手机访问（同一局域网）

Vite 已配置 `host: '0.0.0.0'`，手机连同一个 WiFi 后直接访问：

```
http://<电脑局域网IP>:5173
```

查当前 IP：

```powershell
Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.InterfaceAlias -eq 'WLAN' }
```

> 注意：`crypto.randomUUID()` 只在安全上下文（HTTPS / localhost）可用，普通 HTTP 下为 `undefined`。项目已用 `shortId()` 做三级降级（`randomUUID` → `getRandomValues` → `Math.random`），否则手机上会白屏。

### 使用知识库

管理员负责上传和管理文档。所有登录用户都能在聊天中检索和引用已发布文档，包括升级前未共享的文档。

1. 使用管理员账号打开账号菜单，进入「设置 → 管理员设置 → 知识库」。手机端在设置列表底部点「知识库」。普通用户看不到管理入口。
2. 上传 `.md` / `.txt` / `.pdf` / `.html`（≤5MB）或粘贴文本——可点选也可直接拖拽
3. 点文档可展开查看切分结果，也可用「检索调试」直接看当前检索器的命中排序
4. 回到聊天，问库内相关内容即可——主智能体会自动调 `kb_search`，回答下方可展开「参考片段」

> 上传成功即可检索。首次启用向量或向量调用失败后，在 backend 目录执行 `python -m scripts.reindex_embeddings` 补建。

## API 一览

完整的请求/响应结构、字段类型、错误码、SSE 事件字段表见本地 `docs/参考文档/api-contract.md`（接口契约，未入库）。

| 方法 | 路径 | 说明 |
|---|---|---|
| `POST` | `/api/task` | 首问仅传 `query`，后端创建会话并返回 `session_id` 和 `task_id`。追问带已有 `session_id` |
| `GET` | `/api/events/{session_id}` | 首问追加 `?first_task={task_id}` 补发建连前的事件（单进程缓存 60 秒）。事件包括 `started` / `progress` / `tool_result` / `citations` / `token` / `result` / `error` |
| `GET` | `/api/session` | 会话列表（最近活跃在前，含标题） |
| `GET` | `/api/session/{id}/messages` | 指定会话的展示用历史（文本轮、正序） |
| `GET` | `/api/session/{id}/tasks` | 会话的任务记录（状态 / 错误 / 耗时） |
| `PATCH` | `/api/session/{id}` | 重命名会话 |
| `DELETE` | `/api/session/{id}` | 删除会话（消息级联清理） |
| `POST` | `/api/kb/documents` | 上传文档（multipart：`file` 或 `content` + `title`，≤5MB UTF-8） |
| `GET` | `/api/kb/documents` | 文档列表（含 `chunk_count`） |
| `GET` | `/api/kb/documents/{id}` | 文档详情（含全部分块内容） |
| `DELETE` | `/api/kb/documents/{id}` | 删除文档（分块级联清理） |
| `POST` | `/api/kb/search` | 检索调试（不经过 agent，直接看当前检索器的命中排序） |
| `GET` | `/health` | 健康检查（**不在 `/api` 前缀下**） |

> ⚠️ 两个易错点：`/kb/search` 是 **POST + JSON** 不是 GET；上传用 `FormData` 时**不要手动设 `Content-Type`**，否则没有 boundary 会 422。

## 技术栈

- **后端**：Python / FastAPI（SSE 流式推送，StreamingResponse）/ OpenAI 兼容 SDK（异步） / httpx / SQLAlchemy 2.0 async + asyncpg / PyMilvus（切片与向量检索） / pypdf（PDF 解析） / tavily-python（搜索 SDK） / python-multipart（文件上传） / PyYAML（评测用例） / pytest + pytest-asyncio（测试）
- **前端**：Vue3（script setup）/ TypeScript / Vite / axios + EventSource / marked + highlight.js + DOMPurify
- **代码分层** 后端按业务模块组织，认证、会话、记忆和知识库采用 `Router → Service → Repository` 三层结构。
- **CI**：GitHub Actions（push / PR 自动跑 pytest）
- **智能体编排** 使用 LangGraph 组织执行图，项目实现工具调度、上下文隔离、BM25 检索和 RRF 融合。

## 项目结构

```
backend/
  app/
    router.py     注册各模块路由和权限依赖
    modules/
      auth/       账号与登录
        router.py / schemas.py      登录、注册、用户管理接口及请求响应结构
        service.py                  登录、注册、验证码和用户管理业务
        repositories/               账号、登录会话、验证码缓存的读写
        deps.py                     身份和权限依赖
        utils/                      密码哈希、令牌和验证码图片生成
      chat/       会话、任务与 SSE
        router.py / schemas.py                  会话、任务和 SSE 接口及数据结构
        services/                               会话与任务操作、任务调度、Agent 执行和 SSE 推送
        repositories/                           会话、消息、任务和轨迹的读写
      agent/      LangGraph 执行图、子智能体与工具
        utils/          工具标记清理和执行轨迹记录
      knowledge/  知识库
        router.py       接收上传、校验请求、映射 HTTP 错误
        deps.py         为知识库服务注入请求级会话
        services/       文档管理、检索、索引发布、补建、删除与失败恢复
        repositories/   PostgreSQL 文档目录、Milvus 切片和本地文件
        retrieval/      BM25、向量、混合检索与重排
        utils/          文档文本提取与切分
      memory/     会话记忆与个人记忆
        router.py / schemas.py            记忆接口、请求响应及工具参数结构
        services/                         会话摘要、账号记忆、上次会话和历史资料回查
        repositories/                     会话历史、个人记忆、历史研究与引用查询
        tools/                            提供给 Agent 的记忆工具
        utils/                            历史窗口计算和引用来源解析
      skill/      技能加载与调用
        router.py / schemas.py            技能接口及数据结构
        service.py                        技能清单和正文读取业务
        repositories/                     从文件加载技能
        tools/                            提供给 Agent 的技能加载工具
    db/           ORM 模型、会话工厂与事务管理
    core/         配置、请求上下文、模型调用和用量统计（usage / usage_repository）
  evals/          评测：runner + cases.yml + results/
  tests/          pytest：conftest（隔离库 / client / mock agent）+ 会话 / 任务 / 知识库 / SSE
frontend/
  src/
    api/
      index.ts    axios 实例及账号、会话、知识库接口
    router.ts     页面路由
    views/        ChatView / SettingsView / LoginView / RegisterView
    components/   ChatBubble / KbPanel / ConfirmDialog / PromptDialog / 图标
    types/        types.ts（SSE 事件的联合类型）
    App.vue       主界面：会话管理 + SSE 消费 + 移动端抽屉
docs/
  api-contract.md 前后端接口契约（唯一依据）
  problem.md      踩坑记录
  init.sql        PostgreSQL 空库初始化脚本，含业务表、管理员初始记录和 Alembic 版本表
```

## Roadmap

- [x] 评测集：固化测试用例，量化 prompt 与调度策略改动的影响
- [x] 多轮对话：主智能体带上下文做指代消解
- [x] 流式输出（token 级打字机效果）
- [x] 会话持久化：PostgreSQL 保存消息与执行轨迹，多会话侧边栏支持刷新和断线重连后回放
- [x] 任务状态追踪：任务状态落库（含崩溃自动标记），重连后可查"是否有任务在跑"
- [x] **知识库 RAG**：文档上传 / 切分 / BM25 检索 / 引用回显（`kb_search` 工具）
- [x] **移动端适配**：响应式抽屉布局、安全区、触摸交互
- [x] **接口契约文档**：前后端字段级对照 + 时序图
- [x] **自动化测试与 CI**：pytest 覆盖关键路径（独立测试库 + mock LLM），GitHub Actions 自动运行
- [x] **Embedding 检索器与混合检索**：bge-m3 向量 + RRF 融合，`RETRIEVER` 三模式切换
- [x] **知识库检索增强**：结构感知切分（标题层级 / 代码围栏）、PDF-HTML 解析、rerank 两阶段、查询改写
- [x] 中文分词换 `jieba`（2-gram 会产生 `存的`/`的双` 这类噪声 token；换后 BM25 **Hit@1 81.8%→87.9%、Hit@5 97%→100%、MRR 0.889→0.925**，33 题评测）
- [ ] 代码执行子智能体（Docker 沙箱）
- [ ] NL2SQL 子智能体
