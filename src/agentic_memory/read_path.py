"""The read path: question -> rewrite -> search facts and turns -> pack (ADRs 0003, 0025).

Facts are the search keys; the original turns carry the detail, so they are what we hand back.
Turns are searched directly too: extraction skips what only the assistant said.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from agentic_memory.context import tokens as _tokens
from agentic_memory.fusion import rrf
from agentic_memory.rank import Rank
from agentic_memory.store import Kind, Memory, Retriever, Store, Turn
from agentic_memory.telemetry import tracer

FACTS = 20  # a fact is about 27 tokens, so 20 leave most of the budget for the turns
EPISODES = 10
TURNS = 20  # the most turns searched by their own words, and the most returned
# The most tokens each side of a turn gets when packed. Whole replies run to 500 or more, and then
# only 2 or 3 of the 10 turns found used to fit (ADR 0025).
USER_TOKENS = 200
ASSISTANT_TOKENS = 100
ReturnMode = Literal["facts", "turns", "both"]

REWRITE_PROMPT = """Rewrite a question so it can be searched on its own, and say whether it asks
about a past moment. The current date is {now}.

- search_text: replace pronouns and references ("she", "that", "it") using the recent conversation.
  Keep every concrete word. If the question is already clear, return it unchanged.
- as_of: only when the question asks what was true at a specific past time ("where did I live in
  March?"), that moment as an ISO 8601 date. Otherwise null. "Now" and "currently" are null.
- past_sessions: true only when the question asks what happened, was done or was discussed in
  earlier sessions ("what did we do yesterday?", "where did we leave the migration?"). False
  for questions about facts, preferences or the current state ("where do I live?").

Recent conversation (may be empty):
{context}

Question: {query}"""


class Query(BaseModel):
    search_text: str = Field(description="Self-contained search text")
    as_of: datetime | None = Field(default=None, description="Past moment asked about, or null")
    past_sessions: bool = Field(
        default=False, description="Asks what happened or was done in earlier sessions"
    )


@dataclass(frozen=True)
class Recall:
    text: str  # ready to paste into a prompt
    memories: list[Memory]
    turns: list[Turn]
    query: Query


def _fact_line(m: Memory) -> str:
    if m.kind == "episode":  # a summary of what happened in one session (ADR 0021)
        return f"- [{m.id}] session on {m.valid_from.date()}: {m.content}"
    return f"- [{m.id}] {m.content} (since {m.valid_from.date()})"


def excerpt(text: str, query: str, limit: int) -> str:
    """The part of `text` that shares the most words with the query, at most `limit` tokens."""
    if _tokens(text) <= limit:
        return text
    chars = limit * 4
    # ponytail: the first 4 letters stand in for a word's stem, so "bike" matches "bikes". Use a
    # real stemmer if excerpts turn out to miss the point.
    wanted = {w[:4] for w in re.findall(r"\w+", query.lower()) if len(w) > 3}
    pieces = [p for p in re.split(r"(?<=[.!?])\s+|\n+", text) if p.strip()] or [text]

    def shared(piece: str) -> int:
        return len(wanted & {w[:4] for w in re.findall(r"\w+", piece.lower())})

    first = max(range(len(pieces)), key=lambda i: shared(pieces[i]))  # ties: the earliest
    last, size = first, len(pieces[first])
    # Grow around the best piece: what follows it usually completes it, so that comes first.
    while last + 1 < len(pieces) and size + len(pieces[last + 1]) < chars:
        last += 1
        size += len(pieces[last]) + 1
    while first > 0 and size + len(pieces[first - 1]) < chars:
        first -= 1
        size += len(pieces[first]) + 1
    body = "\n".join(pieces[first : last + 1])
    cut_end = last + 1 < len(pieces) or len(body) > chars
    return ("[...] " if first else "") + body[:chars] + (" [...]" if cut_end else "")


def turn_block(t: Turn, query: str = "") -> str:
    user = excerpt(t.user_text, query, USER_TOKENS)
    assistant = excerpt(t.assistant_text, query, ASSISTANT_TOKENS)
    return f"[{t.occurred_at.date()}] user: {user}\nassistant: {assistant}"


def pack(
    memories: Sequence[Memory],
    turns: Sequence[Turn],
    budget: int,
    sessions_first: bool = False,
    query: str = "",
) -> str:
    """Greedy: facts (compact) first, then session summaries, then source turns, each in rank
    order, until the budget. For a question about past work, the summaries go first.

    Within each list it stops at the first item that doesn't fit, so a lower-ranked item never
    jumps ahead of a higher one. Whatever budget is left still goes to the next list.
    Summaries get their own heading: they are history, never current truth (ADR 0021).
    A long turn is cut to the part closest to `query`, so more turns fit (ADR 0025).
    """
    facts = ("Known facts:", [_fact_line(m) for m in memories if m.kind != "episode"])
    sessions = ("Past sessions:", [_fact_line(m) for m in memories if m.kind == "episode"])
    parts: list[str] = []
    used = 0
    for header, items in (
        *((sessions, facts) if sessions_first else (facts, sessions)),
        ("Source conversations:", [turn_block(t, query) for t in turns]),
    ):
        lines: list[str] = []
        for item in items:
            cost = _tokens(item)
            if used + cost > budget:
                break
            lines.append(item)
            used += cost
        if lines:
            parts.append(header + "\n" + "\n".join(lines))
    return "\n\n".join(parts)


async def recall(
    store: Store,
    query_llm: Any,
    user_id: str,
    query: str,
    *,
    now: datetime,
    context: Sequence[str] = (),
    budget: int = 1500,
    mode: ReturnMode = "both",
    retriever: Retriever = "hybrid",
    rank: Rank | None = None,
    rewrite: bool = True,
    namespace: str | None = None,
) -> Recall:
    """`rewrite=False` skips the LLM call: the query is searched as typed, with no time filter.
    With a namespace, only user-wide memories and that namespace's are searched (ADR 0021)."""
    with tracer.start_as_current_span("recall"):
        if rewrite:
            with tracer.start_as_current_span("recall.rewrite"):
                rewriter = query_llm.with_structured_output(Query)
                q: Query = await rewriter.ainvoke(
                    REWRITE_PROMPT.format(
                        now=now.date().isoformat(),
                        context="\n".join(context) or "(none)",
                        query=query,
                    )
                )
        else:
            q = Query(search_text=query)
        if q.as_of and q.as_of.tzinfo is None:  # the LLM gives a bare date; the DB wants a zone
            q = q.model_copy(update={"as_of": q.as_of.replace(tzinfo=UTC)})

        # A summary can mention a fact that has since changed ("said they live in Bangalore"),
        # so summaries are searched only when the question is about past work, and then on
        # their own, so the facts can't crowd them out of the top results (ADR 0021).
        async def find(kinds: tuple[Kind, ...], limit: int) -> list[Memory]:
            return await store.search(
                user_id,
                q.search_text,
                limit=limit,
                as_of=q.as_of,
                retriever=retriever,
                rank=rank,
                now=now,
                namespace=namespace,
                kinds=kinds,
            )

        with tracer.start_as_current_span("recall.search"):
            memories = await find(("episode",), EPISODES) if q.past_sessions else []
            # Facts fill what the summaries leave, which is always at least half.
            memories += await find(("fact",), FACTS - len(memories))
            by_words = (
                await store.search_turns(
                    user_id, q.search_text, limit=TURNS, as_of=q.as_of, namespace=namespace
                )
                if mode != "facts"
                else []
            )
        with tracer.start_as_current_span("recall.expand_and_pack"):
            # A turn found both ways, by its facts and by its own words, ranks highest.
            by_facts = list(dict.fromkeys(i for m in memories for i in m.source_turn_ids))
            turns = (
                await store.get_turns(user_id, rrf([by_facts, by_words])[:TURNS])
                if mode != "facts"
                else []
            )
            shown = memories if mode != "turns" else []
            text = pack(shown, turns, budget, sessions_first=q.past_sessions, query=q.search_text)
            return Recall(text, shown, turns, q)
