"""The worker's rules with a scripted model (no network), on both databases (ADRs 0020, 0021, 0024).

The real model runs in tests/test_local_mode.py; here we check what our code does with
whatever the model says: order, failures, leases, summaries, profiles.
"""

import re
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from agentic_memory.service import MemoryService
from agentic_memory.store import MAX_ATTEMPTS
from agentic_memory.worker import Worker
from agentic_memory.write_path import Decision, Fact, Facts, build_graph

JAN = datetime(2026, 1, 1, tzinfo=UTC)
REPO = "c:/code/shop"


class Scripted:
    """Extraction: one fact per turn, "The user said: <text>"; "boom" fails, "ok" has none,
    "project" makes it a project fact. Reconcile: always ADD. Text: a fixed summary."""

    def __init__(self, summary="Did things."):
        self.summary = summary
        self.prompts: list[str] = []

    def with_structured_output(self, schema):
        return SimpleNamespace(ainvoke=lambda prompt: self._structured(schema, prompt))

    async def _structured(self, schema, prompt):
        if schema is Decision:
            return Decision(action="ADD")
        said = re.search(r"^USER: (.*)$", prompt, re.M).group(1)
        if "boom" in said:
            raise RuntimeError("model unavailable")
        if said == "ok":
            return Facts(facts=[])
        scope = "project" if "project" in said else "user"
        return Facts(facts=[Fact(text=f"The user said: {said}", scope=scope)])

    async def ainvoke(self, prompt):
        self.prompts.append(prompt)
        return SimpleNamespace(content=self.summary)


@pytest.fixture
def user():
    return f"user-{uuid.uuid4().hex[:8]}"


def worker(store, llm):
    return Worker(store, build_graph(store, llm, llm), llm)


async def test_drain_processes_oldest_first_and_survives_a_failing_turn(any_store, user):
    store, llm = any_store, Scripted()
    late, _ = await store.add_turn(user, "s1", "I like tea", "", JAN + timedelta(hours=2), REPO)
    bad, _ = await store.add_turn(user, "s1", "boom", "", JAN + timedelta(hours=1), REPO)
    early, _ = await store.add_turn(user, "s1", "the project uses Rails", "", JAN, REPO)

    done = await worker(store, llm).drain_user(user)

    assert list(done) == [early, late]  # time order, and the failure didn't stop the rest
    assert (await store.stats(user))["queued"] == 1  # the failed turn waits for a retry
    project = await store.current_facts(user, REPO)
    assert [m.content for m in project] == ["The user said: the project uses Rails"]
    assert [m.content for m in await store.current_facts(user, None)] == [
        "The user said: I like tea"
    ]


async def test_drain_writes_the_session_summary_and_both_profiles(any_store, user):
    store, llm = any_store, Scripted("Set the project up with Rails.")
    await store.add_turn(user, "s1", "the project uses Rails", "", JAN, REPO)
    await store.add_turn(user, "s1", "I like tea", "", JAN + timedelta(minutes=5), REPO)

    await worker(store, llm).drain_user(user)

    episode = await store.derived(user, "episode", session_id="s1")
    assert episode.content == "Set the project up with Rails." and episode.namespace == REPO
    assert len(episode.source_turn_ids) == 2 and episode.valid_from == JAN
    assert await store.derived(user, "profile") is not None  # a user fact changed
    assert await store.derived(user, "profile", REPO) is not None  # a project fact changed
    profile_prompts = [p for p in llm.prompts if "Facts:" in p]
    assert any("I like tea" in p for p in profile_prompts)


async def test_a_session_summary_only_reads_new_turns(any_store, user):
    store, llm = any_store, Scripted("Summary.")
    await store.add_turn(user, "s1", "first thing", "", JAN)
    w = worker(store, llm)
    await w.drain_user(user)
    await store.add_turn(user, "s1", "second thing", "", JAN + timedelta(hours=1))
    await w.drain_user(user)

    last = [p for p in llm.prompts if "New turns:" in p][-1]
    assert "second thing" in last and "first thing" not in last
    assert len((await store.derived(user, "episode", session_id="s1")).source_turn_ids) == 2


async def test_a_session_with_nothing_worth_keeping_gets_no_summary(any_store, user):
    store = any_store
    await store.add_turn(user, "s1", "ok", "", JAN)
    await worker(store, Scripted("NONE")).drain_user(user)
    assert await store.derived(user, "episode", session_id="s1") is None
    assert await store.derived(user, "profile") is None  # no fact changed


async def test_a_held_lease_makes_another_worker_back_off(any_store, user):
    store = any_store
    await store.add_turn(user, "s1", "I like tea", "", JAN)
    assert await store.claim(user, "someone-else", datetime.now(UTC), 60)
    assert await worker(store, Scripted()).drain_user(user) == {}
    assert (await store.stats(user))["queued"] == 1


async def test_ingest_queues_by_default_and_waits_when_asked(any_store, user):
    service = MemoryService(any_store, Scripted(), Scripted())
    saved = await service.ingest(user, "s1", "I like tea", occurred_at=JAN)
    assert saved.new and saved.steps is None
    assert (await any_store.stats(user))["queued"] == 1

    waited = await service.ingest(user, "s1", "I like coffee", occurred_at=JAN, wait=True)
    assert [s["fact"] for s in waited.steps] == ["The user said: I like coffee"]
    assert (await any_store.stats(user))["queued"] == 0  # the earlier turn went too

    again = await service.ingest(user, "s1", "I like coffee", occurred_at=JAN, wait=True)
    assert not again.new and again.steps == []  # a retry does nothing twice


def test_an_empty_reply_means_no_facts_and_the_model_is_still_asked_for_the_list():
    """Haiku answers about 1% of turns with nothing to remember as {} instead of {"facts": []}."""
    assert Facts.model_validate({}).facts == []
    assert Facts.model_json_schema()["required"] == ["facts"]
    with pytest.raises(ValidationError):
        Facts.model_validate({"fact": "The user likes tea."})  # malformed, not empty: retry it


class Replacer(Scripted):
    """Reconcile: always `action` on the first fact it is shown (ADD when shown none)."""

    def __init__(self, action):
        super().__init__()
        self.action = action

    async def _structured(self, schema, prompt):
        if schema is Decision:
            shown = re.search(r"^\[(\d+)\]", prompt, re.M)
            return (
                Decision(action=self.action, memory_id=int(shown[1]))
                if shown
                else (Decision(action="ADD"))
            )
        return await super()._structured(schema, prompt)


@pytest.mark.parametrize("action", ["UPDATE", "INVALIDATE"])
async def test_a_project_fact_never_closes_a_user_wide_one(any_store, user, action):
    store = any_store
    black = await store.add(user, "The user formats Python with Black.", [1], JAN)
    text = "this project formats Python with Ruff"
    await store.add_turn(user, "s1", text, "", JAN + timedelta(days=1), REPO)

    await worker(store, Replacer(action)).drain_user(user)

    assert [m.id for m in await store.current_facts(user, None)] == [black]
    assert [m.content for m in await store.current_facts(user, REPO)] == [f"The user said: {text}"]


async def test_a_project_fact_still_replaces_its_own_projects_fact(any_store, user):
    store = any_store
    await store.add(user, "The user formats Python with Black.", [1], JAN)
    old = await store.add(user, "The project formats Python with Black.", [2], JAN, REPO)
    text = "this project formats Python with Ruff"
    await store.add_turn(user, "s1", text, "", JAN + timedelta(days=1), REPO)

    await worker(store, Replacer("UPDATE")).drain_user(user)

    assert (await store.get(user, old)).superseded_by is not None
    assert len(await store.current_facts(user, REPO)) == 1


async def test_an_outage_does_not_use_up_a_turns_retries(any_store, user):
    """Draining again and again while the model is down counts as one failure, not many."""
    store = any_store
    await store.add_turn(user, "s1", "boom", "", JAN)
    w = worker(store, Scripted())
    for _ in range(MAX_ATTEMPTS + 2):
        await w.drain_user(user)
    assert (await store.stats(user))["failed"] == 0
    assert user not in await store.pending_users(datetime.now(UTC))  # the poll leaves it alone


async def test_after_an_outage_turns_are_still_applied_oldest_first(any_store, user):
    store = any_store
    old, _ = await store.add_turn(user, "s1", "I live in Bangalore", "", JAN)
    await store.finish_turn(old, datetime.now(UTC), "ConnectionError: down")  # waiting to retry
    new, _ = await store.add_turn(user, "s1", "I live in Pune", "", JAN + timedelta(days=1))
    assert user in await store.pending_users(datetime.now(UTC))  # the new turn is due now
    assert list(await worker(store, Scripted()).drain_user(user)) == [old, new]
