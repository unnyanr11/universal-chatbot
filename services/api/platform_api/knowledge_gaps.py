"""Consent-based, bounded runtime knowledge-gap reporting without AI or text copies."""

import re
import time

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_, select

from .context import assistant_scope, database
from .database import AnswerFeedback, Conversation, KnowledgeGapSample, Message, WidgetSession
from .faq import normalize_question

router = APIRouter(prefix="/v1")
WINDOW_SECONDS = 30 * 86400
SCAN_LIMIT = 500
RESULT_LIMIT = 20
# Basic exclusion only; this cannot identify every kind of personal information.
SENSITIVE = re.compile(r"@|https?://|www\.|(?:\d[\s().+-]*){7,}", re.I)


def record_sample(db, assistant_id, session_digest, question, answer, reason=""):
    widget = db.get(WidgetSession, session_digest)
    if (
        not widget
        or widget.preview
        or widget.assistant_id != assistant_id
        or len(question.text) > 300
        or not normalize_question(question.text)
        or SENSITIVE.search(question.text)
    ):
        return
    db.add(
        KnowledgeGapSample(
            answer_id=answer.id,
            question_id=question.id,
            assistant_id=assistant_id,
            reason=reason,
            expires_at=int(time.time()) + WINDOW_SECONDS,
        )
    )


@router.get("/assistants/{assistant_id}/knowledge-gaps")
def knowledge_gaps(scope=Depends(assistant_scope), db=Depends(database)):
    if scope[1].role not in {"owner", "administrator"}:
        raise HTTPException(403, "ROLE_FORBIDDEN")
    assistant_id = scope[0].id
    rows = db.execute(
        select(Message.text, KnowledgeGapSample.reason, AnswerFeedback.helpful)
        .select_from(KnowledgeGapSample)
        .join(Message, Message.id == KnowledgeGapSample.question_id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .outerjoin(AnswerFeedback, AnswerFeedback.message_id == KnowledgeGapSample.answer_id)
        .where(
            KnowledgeGapSample.assistant_id == assistant_id,
            Conversation.assistant_id == assistant_id,
            Message.role == "user",
            KnowledgeGapSample.expires_at > int(time.time()),
            or_(KnowledgeGapSample.reason != "", AnswerFeedback.helpful.is_(False)),
        )
        .order_by(KnowledgeGapSample.expires_at.desc(), KnowledgeGapSample.answer_id)
        .limit(SCAN_LIMIT + 1)
    ).all()
    groups = {}
    for question, reason, helpful in rows[:SCAN_LIMIT]:
        key = normalize_question(question)
        if not key or SENSITIVE.search(question):
            continue
        item = groups.setdefault(
            key, dict(question=question, occurrences=0, no_sources=0, faq_conflict=0, not_helpful=0)
        )
        item["occurrences"] += 1
        if reason in {"no_sources", "faq_conflict"}:
            item[reason] += 1
        if helpful is False:
            item["not_helpful"] += 1
    items = sorted(
        groups.values(), key=lambda item: (-item["occurrences"], item["question"].casefold())
    )
    return {
        "items": items[:RESULT_LIMIT],
        "window_days": 30,
        "sampled": min(len(rows), SCAN_LIMIT),
        "truncated": len(rows) > SCAN_LIMIT or len(items) > RESULT_LIMIT,
    }
