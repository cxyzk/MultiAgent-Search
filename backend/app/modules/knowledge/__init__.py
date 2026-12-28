"""知识库模块：文档解析、切分、向量化入库、检索、删除。

对外入口只有两个：
- router.py   HTTP 层
- services/   业务层

retrieval/ 是内部实现，别的模块不要直接 import 某个具体检索器，
要检索请走 retrieval.factory.get_retriever()（按配置选 BM25/向量/混合 + rerank）。
"""
