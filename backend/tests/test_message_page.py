from app.db.models import Message
from app.modules.chat.services.session import SessionService


async def test_message_pages_keep_recent_turns_and_cursor(db_session):
    service = SessionService(db_session)
    await service.ensure_session("paged")
    for index in range(12):
        db_session.add(Message(session_id="paged", role="user", content=f"问{index}"))
        db_session.add(Message(session_id="paged", role="assistant", content=f"答{index}"))
    await db_session.commit()

    first = await service.list_messages("paged", limit=20)
    assert [item["content"] for item in first["items"]] == [
        text for index in range(2, 12) for text in (f"问{index}", f"答{index}")
    ]
    assert first["has_more"] is True
    assert first["next_cursor"] == first["items"][0]["id"]

    older = await service.list_messages("paged", before=first["next_cursor"], limit=20)
    assert [item["content"] for item in older["items"]] == ["问0", "答0", "问1", "答1"]
    assert older["has_more"] is False
    assert older["next_cursor"] is None


async def test_message_page_keeps_question_with_answer(db_session):
    service = SessionService(db_session)
    await service.ensure_session("split")
    for index in range(3):
        db_session.add(Message(session_id="split", role="user", content=f"问{index}"))
        db_session.add(Message(session_id="split", role="assistant", content=f"答{index}"))
    await db_session.commit()

    page = await service.list_messages("split", limit=3)
    assert [item["content"] for item in page["items"]] == ["问1", "答1", "问2", "答2"]
    assert page["has_more"] is True
