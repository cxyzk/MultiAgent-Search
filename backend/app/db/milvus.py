"""本机 Milvus Standalone 客户端。同步 SDK 在工作线程执行，同一数据目录的写入串行化。"""
import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from threading import Lock

from filelock import FileLock
from pymilvus import DataType, Function, FunctionType, MilvusClient

from app.core.config import settings

logger = logging.getLogger(__name__)
TIMEOUT = 10


class IndexUnavailable(Exception):
    pass


def _create(client, name, *, dense):
    schema = client.create_schema(auto_id=False, enable_dynamic_field=False)
    schema.add_field("chunk_id", DataType.INT64, is_primary=True)
    schema.add_field("document_id", DataType.VARCHAR, max_length=64)
    schema.add_field("version", DataType.INT64)
    indexes = client.prepare_index_params()
    if dense:
        schema.add_field("dense", DataType.FLOAT_VECTOR, dim=settings.embedding_dim)
        indexes.add_index(field_name="dense", index_type="FLAT", metric_type="COSINE")
    else:
        schema.add_field("seq", DataType.INT64)
        schema.add_field("title", DataType.VARCHAR, max_length=1024)
        schema.add_field("content", DataType.VARCHAR, max_length=65535)
        schema.add_field("search_text", DataType.VARCHAR, max_length=65535, enable_analyzer=True,
                         analyzer_params={"tokenizer": "jieba"})
        schema.add_field("sparse", DataType.SPARSE_FLOAT_VECTOR)
        schema.add_function(Function(name="bm25_fn", function_type=FunctionType.BM25,
                                     input_field_names=["search_text"], output_field_names=["sparse"]))
        indexes.add_index(field_name="sparse", index_type="SPARSE_INVERTED_INDEX", metric_type="BM25")
    client.create_collection(name, schema=schema, index_params=indexes, timeout=TIMEOUT)


def _prepare(client):
    for name, dense in [(settings.milvus_text_collection, False), (settings.milvus_vector_collection, True)]:
        if not client.has_collection(name, timeout=TIMEOUT):
            _create(client, name, dense=dense)
        meta = client.describe_collection(name, timeout=TIMEOUT)
        fields = {field["name"]: field for field in meta["fields"]}
        expected = {"chunk_id", "document_id", "version"}
        expected.update({"dense"} if dense else {"title", "seq", "content", "search_text", "sparse"})
        if not expected.issubset(fields) or not fields["chunk_id"]["is_primary"]:
            raise ValueError(f"Milvus 集合结构不匹配 {name}")
        if dense and int(fields["dense"]["params"]["dim"]) != settings.embedding_dim:
            raise ValueError("向量维度已变化，请使用新的向量集合")
        client.load_collection(name, timeout=TIMEOUT)


class LocalMilvus:
    def __init__(self):
        self.client = None
        self._lock = Lock()
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="milvus")

    def _connect(self):
        with self._lock:
            if self.client is None:
                settings.kb_data_dir.mkdir(parents=True, exist_ok=True)
                with self._writer():
                    client = MilvusClient(uri=settings.milvus_uri, timeout=4)
                    try:
                        _prepare(client)
                    except Exception:
                        client.close()
                        raise
                    self.client = client
            return self.client

    @staticmethod
    def _writer():
        return FileLock(settings.kb_data_dir / "milvus.write.lock", timeout=30)

    def _execute(self, operation, write):
        client = None
        try:
            client = self._connect()
            return self._execute_once(client, operation, write)
        except Exception as exc:
            # 服务重启后集合处于 released 状态。重新加载后仅重试幂等操作。
            if client is not None and "released" in str(exc):
                try:
                    with self._writer():
                        _prepare(client)
                    return self._execute_once(client, operation, write)
                except Exception as retry_exc:
                    raise IndexUnavailable("Milvus 集合恢复失败") from retry_exc
            logger.warning("Milvus 操作失败 (%s)", type(exc).__name__)
            raise IndexUnavailable("知识库索引暂时不可用") from exc

    def _execute_once(self, client, operation, write):
        if write:
            with self._writer():
                return operation(client)
        return operation(client)

    async def run(self, operation, *, write=False):
        return await asyncio.get_running_loop().run_in_executor(
            self._pool, partial(self._execute, operation, write)
        )

    async def start(self):
        await self.run(lambda client: None)

    async def close(self):
        def disconnect():
            with self._lock:
                if self.client is not None:
                    self.client.close()
                    self.client = None
        await asyncio.to_thread(disconnect)


milvus = LocalMilvus()
