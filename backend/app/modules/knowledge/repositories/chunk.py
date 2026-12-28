"""Milvus 的文本和向量集合。所有查找都限定在调用方提供的可见版本中。"""
import json

from app.core.config import settings
from app.db.milvus import TIMEOUT, milvus

BATCH = 128
TEXT_FIELDS = ["chunk_id", "document_id", "version", "seq", "title", "content"]


def _batches(rows):
    for offset in range(0, len(rows), BATCH):
        yield rows[offset:offset + BATCH]


def _where(doc_id: str, version: int):
    return f"document_id == {json.dumps(doc_id)} and version == {int(version)}"


def _select(client, name, expr, fields, limit=BATCH):
    # Standalone 默认的有界一致性可能在删除后仍读到旧切片。
    return list(client.query(name, filter=expr, output_fields=fields, limit=limit,
                             consistency_level="Strong", timeout=TIMEOUT))


def _keys(items):
    return {(r["chunk_id"], r["document_id"], r["version"]) for r in items}


def _store(client, name, rows):
    for batch in _batches(rows):
        client.upsert(name, batch, timeout=TIMEOUT)
    for batch in _batches(rows):
        ids = [row["chunk_id"] for row in batch]
        actual = _select(client, name, f"chunk_id in {ids}", ["chunk_id", "document_id", "version"])
        if _keys(actual) != _keys(batch):
            raise ValueError("切片回读校验失败")


class ChunkRepository:
    async def put_text(self, rows: list[dict]):
        await milvus.run(lambda c: _store(c, settings.milvus_text_collection, rows), write=True)

    async def neighbors(self, positions: set[tuple[str, int, int]]):
        """按同文档、同版本、相邻序号一次取回原文，不假设旧数据的主键连续。"""
        if not positions:
            return []
        expr = " or ".join(
            f"({_where(doc, version)} and seq == {int(seq)})"
            for doc, version, seq in sorted(positions)
        )
        return await milvus.run(lambda client: _select(
            client, settings.milvus_text_collection, expr, TEXT_FIELDS, limit=len(positions),
        ))

    async def put_vectors(self, rows: list[dict], vectors: list[list[float]]):
        data = [
            dict(chunk_id=row["chunk_id"], document_id=row["document_id"], version=row["version"], dense=vector)
            for row, vector in zip(rows, vectors, strict=True)
        ]
        await milvus.run(lambda c: _store(c, settings.milvus_vector_collection, data), write=True)

    async def read(self, index):
        def load(client):
            records = []
            for start in range(0, index.chunk_count, BATCH):
                expr = _where(index.document_id, index.version)
                expr += f" and seq >= {start} and seq < {start + BATCH}"
                records.extend(_select(client, settings.milvus_text_collection, expr, TEXT_FIELDS))
            records.sort(key=lambda r: r["seq"])
            if [r["seq"] for r in records] != list(range(index.chunk_count)):
                raise ValueError("切片序号不完整")
            return records
        return await milvus.run(load)

    async def delete(self, index):
        def remove(client):
            expr = _where(index.document_id, index.version)
            names = (index.vector_collection, settings.milvus_vector_collection, settings.milvus_text_collection)
            for name in dict.fromkeys(names):
                if not client.has_collection(name, timeout=TIMEOUT):
                    continue
                client.load_collection(name, timeout=TIMEOUT)
                # 按主键删除，并校验删除结果。
                while ids := _select(client, name, expr, ["chunk_id"]):
                    client.delete(name, ids=[item["chunk_id"] for item in ids], timeout=TIMEOUT)
                    if _select(client, name, f"{expr} and chunk_id == {ids[0]['chunk_id']}", ["chunk_id"]):
                        raise ValueError("切片未删除")
        await milvus.run(remove, write=True)

    async def search(self, query, visible: dict[str, int], limit: int, *, dense: bool):
        if not visible or limit <= 0:
            return []

        def find(client):
            name = settings.milvus_vector_collection if dense else settings.milvus_text_collection
            # version 是 PostgreSQL 分配的唯一正整数。回查再校验文档 ID。
            versions = list(visible.values())
            matches = client.search(
                name, data=[query], anns_field="dense" if dense else "sparse",
                filter=f"version in {versions}", limit=min(limit, 16384),
                output_fields=["document_id", "version"], consistency_level="Strong", timeout=TIMEOUT,
            )[0]
            ranked = {}
            for hit in matches:
                entity = hit["entity"]
                if visible.get(entity["document_id"]) != entity["version"]:
                    continue
                score = float(hit["distance"])
                if dense and score < 0.3:
                    continue
                ranked[hit["chunk_id"]] = score
            by_id = {}
            for batch in _batches(list(ranked)):
                rows = _select(client, settings.milvus_text_collection, f"chunk_id in {batch}", TEXT_FIELDS)
                for row in rows:
                    if visible.get(row["document_id"]) == row["version"]:
                        by_id[row["chunk_id"]] = row
            if len(by_id) != len(ranked):
                raise ValueError("索引与正文不一致")
            return [dict(by_id[key], score=round(score, 5)) for key, score in ranked.items()]
        return await milvus.run(find)
