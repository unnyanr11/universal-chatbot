"""Provisional text events followed by an authoritative, access-checked final result."""

import json
import re
import time
from contextlib import aclosing

from fastapi.responses import StreamingResponse
from sqlalchemy import select

from .context import widget_active
from .database import Conversation, Membership, Message, Session, SupportTicket
from .inference import ProviderUnavailable, stream_completion


def event(kind, payload):
    return f"event: {kind}\ndata: {json.dumps(payload)}\n\n"


def chat_stream(
    request,
    assistant,
    session,
    conversation_id,
    question,
    evidence,
    prompt,
    *,
    provider=None,
    mode="local",
    share_for_improvement=False,
):
    from .knowledge import citations

    assistant_id, project_id = assistant.id, assistant.project_id
    session_digest, user_id = session.digest, session.user_id

    async def events():
        from .database import Project
        from .token_usage import measured_attempt

        yield event("meta", {"conversation_id": conversation_id, "provisional": True})
        answer = ""
        try:
            selected = provider if provider is not None else request.app.state.provider
            with measured_attempt(request.app.state.sessions, assistant_id, selected):
                async with aclosing(stream_completion(selected, prompt)) as tokens:
                    async for token in tokens:
                        if await request.is_disconnected():
                            return
                        answer += token
                        if len(answer) > 16000:
                            raise ProviderUnavailable("Output budget exceeded")
                        yield event("token", {"text": token})
            with request.app.state.sessions() as db:
                current = db.get(Session, session_digest)
                project = db.get(Project, project_id)
                if (
                    not current
                    or not widget_active(db, session_digest, assistant_id)
                    or current.expires_at <= time.time()
                    or not project
                    or not db.get(Membership, (user_id, project.organization_id))
                ):
                    yield event("error", {"code": "SESSION_OR_ACCESS_REVOKED"})
                    return
                conversation = db.get(Conversation, conversation_id)
                if (
                    not conversation
                    or conversation.user_id != user_id
                    or conversation.assistant_id != assistant_id
                ):
                    yield event("error", {"code": "CONVERSATION_REMOVED"})
                    return
                active = citations(db, [e["chunk_id"] for e in evidence], assistant_id)
                handoff = db.scalar(
                    select(SupportTicket).where(
                        SupportTicket.conversation_id == conversation_id,
                        SupportTicket.state.in_(["open", "assigned"]),
                    )
                )
                numbers = [int(n) for n in re.findall(r"\[(\d+)\]", answer)]
                if handoff:
                    answer, active = "Automated replies paused for human support.", []
                elif len(active) != len(evidence):
                    answer, active = "The sources changed. Please ask again.", []
                elif not numbers or any(n < 1 or n > len(evidence) for n in numbers):
                    answer, active = (
                        "The model did not return valid citations. Please use source passage mode.",
                        [],
                    )
                question_record = Message(
                    conversation_id=conversation_id, role="user", text=question
                )
                db.add(question_record)
                answer_record = Message(
                    conversation_id=conversation_id,
                    role="assistant",
                    text=answer,
                    citation_ids=json.dumps([c["chunk_id"] for c in active]),
                )
                db.add(answer_record)
                db.flush()
                answer_id = answer_record.id
                if share_for_improvement and not handoff:
                    from .knowledge_gaps import record_sample

                    record_sample(db, assistant_id, session_digest, question_record, answer_record)
                db.commit()
            yield event(
                "result",
                {
                    "message_id": answer_id,
                    "conversation_id": conversation_id,
                    "text": answer,
                    "citations": active,
                    "mode": mode,
                    "generation_streaming": True,
                },
            )
        except ProviderUnavailable as exc:
            yield event("error", {"code": exc.code})
        yield event("done", {})

    return StreamingResponse(
        events(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
    )
