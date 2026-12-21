# Windows 本地知识库

本机使用 Docker Compose 部署 Milvus Standalone 3.0.7，容器内嵌 etcd 并使用本地存储。后端和 DBX 均连接 http://127.0.0.1:19531 。[管理页面](http://127.0.0.1:9092/webui/) 仅供本机使用。

## 启动与检查

需要已启动的 Docker Desktop、Docker Compose 2.23.1 或更高版本、Python 3.12、项目根目录的 `.venv`、已配置的 `backend/.env` 和运行中的 PostgreSQL。初次设置新机器时先安装后端依赖。以下命令在项目根目录运行。

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\start-local.ps1
```

脚本通过 `compose.milvus.yaml` 启动服务并检查 REST 接口，再执行 Alembic 迁移并启动后端。已有后端进程时保留该进程。使用 `.\start-local.ps1 -MilvusOnly` 仅启动 Milvus。在项目根目录运行以下命令可检查或停止容器。

```powershell
docker compose -f compose.milvus.yaml ps
docker compose -f compose.milvus.yaml logs --tail 50
docker compose -f compose.milvus.yaml stop
```

| 配置 | 本机值 |
| --- | --- |
| `KB_BACKEND` | `milvus` |
| `MILVUS_URI` | `http://127.0.0.1:19531` |
| `MILVUS_TEXT_COLLECTION` | `kb_text_v1` |
| `MILVUS_VECTOR_COLLECTION` | `kb_bge_m3_v1` |
| `EMBEDDING_DIM` | `1024` |
| `EMBEDDING_MODEL` | `BAAI/bge-m3` |
| `RETRIEVER` | `hybrid` |

当前配置未开启认证，DBX 用户名和密码留空。宿主机端口 19531 和 9092 仅绑定回环地址。数据卷 `multiagent-search_milvus_data` 挂载到容器内的 `/var/lib/milvus`。停止或重建容器时保留此卷，避免使用 `down -v`。原文与恢复快照位于 `%LOCALAPPDATA%\MultiAgent-Search\knowledge`。备份时先停写，再联合备份 PostgreSQL、Milvus 数据卷和原文目录。

## 维护

以下命令使用项目虚拟环境，在 `backend` 下按需执行。

| 命令 | 作用 |
| --- | --- |
| `python -m alembic upgrade head` | 添加 `document_indexes` 表，保留旧数据 |
| `python -m scripts.milvus_index status` | 连接并检查集合，显示 PostgreSQL 发布状态和未迁移数量 |
| `python -m scripts.milvus_index migrate` | 从旧表按序复制文本与原有切片 ID，使用当前配置重新向量化。仅处理无索引记录的文档 |
| `python -m scripts.milvus_index recover` | 用快照重试 pending、failed 任务，继续清理 deleting 文档 |
| `python -m scripts.reindex_embeddings` | 从 Milvus 文本集合读取缺向量的已发布文档，按批补建，可中断后重新执行 |

旧环境未设置 `KB_BACKEND` 时保持 PostgreSQL 模式。迁移前先备份并暂停知识库写入，启动 Milvus 后执行数据库迁移和 `migrate`。有失败记录时运行 `recover`。确认未迁移数为零、无异常状态后将 `KB_BACKEND` 设为 `milvus` 并重启后端。迁移和恢复可能调用已配置的外部向量模型。旧表不自动删除。切换后新增的文档没有 PostgreSQL 切片，不能仅改配置回退，需先导回增量或恢复一致备份。

同一套 PostgreSQL 数据库与一对集合、一个 `KB_DATA_DIR` 配套使用。更换向量模型时使用新的向量集合名，更新维度并运行补建。旧向量集合需保留至校验结束，之后由管理员另行清理。维护脚本不自动删除旧集合。

## 写入与一致性

- `knowledge/indexing.py` 以文档 ID 派生本地目录，保存原始字节和切片快照。旧库迁移时只保留切片快照。PostgreSQL 短事务登记待发布任务，Milvus 写入和模型调用都在事务外进行。
- 当前文档上传后不可原地编辑。每份文档由 PostgreSQL 分配唯一索引版本。旧 ID 沿用原整数，新 ID 使用 `2^31 + version × 2^22 + seq`，校验 JavaScript 安全整数上限。两集合复用同一 ID，重复写入使用 upsert。
- 文本按批写入后校验文档、版本、ID、序号和内容。向量数量、维度和有效性通过校验后才写入。向量生成失败时发布可搜索的文本，补建完成后自动启用向量通道。文本失败返回 503，文档保持隐藏，等待恢复。
- 删除先在 PostgreSQL 下线，再清理集合和原文。请求或脚本中断时可重试。文件锁协调本机多个写入入口，避免同一集合并发写入。客户端在有界线程池中执行同步 RPC。
- `knowledge/repositories/document.py` 从 PostgreSQL 查询可见文档和版本。普通用户仅可检索共享文档，检索前按版本过滤，向外返回前复核文档与版本。撤销共享无需改写 Milvus。聊天记录、记忆、用户和登录会话继续留在 PostgreSQL。

## 检索与测试

`knowledge/repositories/chunk.py` 管理两个集合。文本集合保留原文、标题、顺序和含三份标题的检索文本，使用 Jieba 和 BM25。向量集合保存 COSINE 向量，采用 FLAT 精确检索。语义命中按切片 ID 批量回查正文。关键词通道对前 96 个候选（请求更多时按请求量）统一重算中文词频排名，结合可见切片总数并优先保留不同文档。混合模式继续使用 RRF 和可选精排。

在项目根目录运行包含真实 Milvus 集成测试的完整测试集。测试使用独立 PostgreSQL schema、随机命名的临时集合和模拟向量，不调用外部模型。

```powershell
.\start-local.ps1 -MilvusOnly
$env:TEST_MILVUS_URI = "http://127.0.0.1:19531"
Set-Location backend
..\.venv\Scripts\python.exe -m pytest -q
```

测试集包含 20 篇文档和 33 道题的 BM25 回归对比。测试时使用临时集合，测试结束后移除。

[Milvus Standalone 官方部署脚本](https://github.com/milvus-io/milvus/blob/v3.0.7/scripts/standalone_embed.sh) · [PyMilvus 3.0.5](https://pypi.org/project/pymilvus/3.0.5/)
