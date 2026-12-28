"""Resolve web references against saved tool results in the current conversation."""
from app.core.context import current_task, current_user
from app.db.session import SessionLocal
from app.modules.knowledge.retrieval.retriever import tokenize
from ..repositories.recall import RecallRepository
from ..schemas import RecallArgs
from ..utils.evidence import _key, _sources, reference_urls


async def recall_evidence(source_number: int | None = None, query: str = "", top_k: int = 3) -> dict:
    args = RecallArgs(source_number=source_number, query=query, top_k=top_k)
    session_id = (current_task.get() or {}).get("session_id")
    if not session_id:
        return {"sources": [], "note": "当前没有历史会话"}
    terms = set(tokenize(args.query)) if args.query.strip() and not args.source_number else set()
    candidates = {}
    async with SessionLocal() as db:
        repo = RecallRepository(db, current_user.get().id)
        async with repo.stream_evidence(session_id) as rows:
            messages = []
            async for message in rows:
                if messages and messages[-1].task_id != message.task_id:
                    messages.clear()
                if message.tool_calls or message.role == "tool":
                    messages.append(message)
                    continue
                sources = _sources(messages)
                messages.clear()
                if not sources:
                    continue
                urls = message.reference_urls
                if urls is None:
                    urls = reference_urls(message.content)
                if args.source_number:
                    if args.source_number > len(urls):
                        return {"sources": [], "note": "最近的回答没有该序号的引用，请确认来源"}
                    url = urls[args.source_number - 1]
                    source = sources.get(_key(url))
                    if not source:
                        return {"sources": [], "note": "该引用缺少已保存的证据片段", "url": url}
                    return {
                        "sources": [source], "source_number": args.source_number,
                        "reference_order": [
                            {"number": i, "url": link, "title": sources.get(_key(link), {}).get("title", "")}
                            for i, link in enumerate(urls, 1)
                        ],
                    }
                if not terms and args.query.strip():
                    return {"sources": [], "note": "请提供具体的主题关键词"}
                if not terms:
                    ordered = [sources[_key(url)] for url in urls if _key(url) in sources]
                    return {"sources": (ordered or list(sources.values()))[:args.top_k]}
                for key, source in sources.items():
                    text = f"{source['title']} {source['url']} {source['content']}".casefold()
                    score = sum(len(term) for term in terms if term in text)
                    if score and key not in candidates:
                        candidates[key] = (score, source)
    ranked = sorted(candidates.values(), key=lambda pair: pair[0], reverse=True)
    return {"sources": [source for _, source in ranked[:args.top_k]]}
