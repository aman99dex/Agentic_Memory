# Start here: the whole project, explained from zero

Read this first. It follows one real conversation through the whole system, tells you what every
file does, and prepares you for the questions a founder or interviewer will ask. The `phase-*.md`
files are the deep chapters; this page says when to open each one.

The outputs in section 2 are real: they come from a run on 2026-12-23 with Claude Haiku 5.5 and a
temporary SQLite file.

---

## 1. What it is

**Picture it.** A doctor who has seen you for years. They don't replay every past visit in their
head. They keep a short card: "allergic to penicillin, moved to Pune in September". When something
changes, they cross out the old line and write the new one, and the old visit notes stay in the
cabinet in case the detail matters. The picture stops working here: a doctor understands you,
while this system only stores and finds sentences.

**Plainly.** An LLM forgets everything when a chat ends. This project sits beside it and does two jobs:

1. **Write:** after each message, work out which lasting facts it contains and store them.
2. **Read:** before each answer, find the few facts that matter and put them in the prompt.

**Why not paste the whole old chat into the prompt?** Cost and focus. In our one-question smoke
test the full history was 117,658 tokens; this system sent 1,922 and both answered correctly. One
question proves nothing about accuracy, but it shows the size difference.

**Interview line.** "It's a long-term memory layer for LLM agents. It turns conversations into
versioned facts, and returns only the relevant ones inside a token budget."

---

## 2. One real conversation, step by step

Aman sends three messages while working in a project called `food-app`.

| Turn | Date | Message |
|---|---|---|
| 1 | 1 Sep | "Hi, I'm Aman. I live in Bangalore and I'm vegetarian. This project uses Postgres." |
| 2 | 5 Oct | "I moved to Pune last week. Today we fixed the login bug by adding a retry in auth.py." |
| 3 | 5 Oct | "thanks!" |

### Step 1: store the raw turn

A **turn** is one user message plus the reply. It goes into the `turns` table as it is, and the
save returns at once. The slow work happens later.

A **fingerprint** (a SHA-256 hash of session, time and text) has a unique index on it. If the
network sends the same turn twice, the database refuses the second copy. This is called
**idempotency**: doing it twice has the same effect as doing it once.

*Code:* `add_turn` in `sqlite_store.py` / `postgres_store.py`. *Chapter:* phase-2, 2.1.

### Step 2: a worker picks it up

A **worker** is a loop that looks for turns not yet processed. Before touching a user's turns it
takes a **lease**: a row saying "I'm working on this user until 10:05". Other workers skip that
user. If the worker crashes, the lease expires and another one takes over.

Why one worker per user? Turns must be handled in time order. If "I moved to Pune" ran before
"I live in Bangalore", the wrong city would win.

*Code:* `drain_user` in `worker.py`, `claim` in the stores. *Chapter:* phase-7, 7.2.

### Step 3: extract facts

One LLM call reads the turn and returns a list in a fixed shape. From turn 1:

```
"The user's name is Aman."        scope: user
"The user lives in Bangalore."    scope: user
"The user is vegetarian."         scope: user
"The project uses Postgres."      scope: project
```

**Scope** decides where a fact is visible. `user` means everywhere. `project` means only inside
`food-app`. Turn 3 ("thanks!") produced nothing, which is right.

*Code:* `EXTRACT_PROMPT` and `extract` in `write_path.py`. *Chapter:* phase-2, 2.3; phase-7, 7.3.

### Step 4: reconcile with what we already know

Turn 2 produced "The user moved to Pune in late September 2026." Notice that "last week" became a
real date, because the prompt includes the date of the conversation.

The system finds the 5 most similar stored facts and asks a second LLM call to pick one label:

| Label | Meaning | What code does |
|---|---|---|
| `ADD` | new information | insert it |
| `UPDATE` | replaces an old fact | insert the new one, close the old one |
| `INVALIDATE` | an old fact ended | close the old one |
| `NOOP` | nothing new | nothing |

The real answer was `{"action": "UPDATE", "memory_id": 2}`: replace fact 2, "lives in Bangalore".

The LLM never writes SQL. It picks a label, and code checks that the id is one it was actually
shown (`_check`). A made-up id can't damage anything.

*Code:* `reconcile`, `_check`, `apply` in `write_path.py`. *Chapter:* phase-2, 2.4 and 2.5.

### Step 5: what the database holds now

These are the real rows of the `memories` table:

| id | kind | namespace | content | source turns | valid_from | valid_to | superseded_by |
|---|---|---|---|---|---|---|---|
| 1 | fact | - | The user's name is Aman. | [1] | 2026-09-01 | - | - |
| 2 | fact | - | The user lives in Bangalore. | [1] | 2026-09-01 | **2026-10-05** | **7** |
| 3 | fact | - | The user is vegetarian. | [1] | 2026-09-01 | - | - |
| 4 | fact | food-app | The project uses Postgres. | [1] | 2026-09-01 | - | - |
| 5 | profile | - | Name: Aman. Based in Pune... Vegetarian. | [] | 2026-12-23 | - | - |
| 6 | profile | food-app | The project uses Postgres. | [] | 2026-12-23 | - | - |
| 7 | fact | - | The user moved to Pune in late September 2026. | [2] | 2026-10-05 | - | - |
| 8 | episode | food-app | The session fixed a login bug by adding a retry in auth.py. | [2, 3] | 2026-10-05 | - | - |

Reading it column by column:

- **kind:** a `fact` is one lasting statement. An `episode` is a summary of one session. A
  `profile` is a short portrait built from the facts.
- **namespace:** empty means "true everywhere". `food-app` means "only in this project".
- **source turns:** which raw messages the row came from. This lets us show the original words, and
  delete them when the user says "forget this".
- **valid_from / valid_to:** when the fact was true. Row 2 was not deleted, it was *closed*.
- **superseded_by:** row 2 points at row 7, the fact that replaced it.

*Chapter:* phase-1, 1.1 to 1.3.

### Step 6: ask questions

**"Where do I live?"** Three things happen:

1. **Rewrite.** An LLM call turns the question into something searchable. It also decides whether
   the question is about a past date and whether it is about past sessions. Here: neither.
2. **Hybrid search.** Two searches run. **Vector search** finds similar *meaning* ("where do I live"
   matches "moved to Pune"). **Keyword search** finds the same *words* (good for names, file names,
   error codes). Their two rankings are merged with **RRF**, explained in section 3.
3. **Pack.** Facts first, then summaries, then the original messages, until the token budget is full.

Real result: `[7] The user moved to Pune in late September 2026.` came first.

**"Where did I live on 10 September 2026?"** The rewrite returned `as_of: 2026-09-10`. The search
then keeps only facts that were true on that day, so the answer is `[2] The user lives in Bangalore.`
A system that overwrites facts cannot answer this.

**"What did we do last time?"** The rewrite returned `past_sessions: true`, so the summaries are
searched first: "The session fixed a login bug by adding a retry in auth.py."

*Code:* `recall` and `pack` in `read_path.py`. *Chapter:* phase-3; phase-1, 1.4 to 1.8.

### Step 7: the briefing for a new session

`context` needs no LLM and no search. It pastes together the profile, the project brief and the last
three sessions. A new session starts with this, before the user types anything.

*Code:* `context.py`. *Chapter:* phase-7, 7.4 and 7.5.

---

## 3. The ideas you must be able to explain

| Idea | One plain sentence | Where |
|---|---|---|
| **Embedding** | A model turns a sentence into 384 numbers so that similar meanings get similar numbers. | phase-1, 1.4 |
| **HNSW** | An index that finds near vectors by hopping through a graph instead of comparing with every one; fast, but it can miss some. Used in Postgres. | phase-1, 1.5 |
| **Filtered-HNSW trap** | The index picks near vectors first and the `user_id` filter runs after, so a small user can get too few results. | phase-1, 1.6 |
| **Full-text search** | An index from each word to the rows containing it. | phase-1, 1.7 |
| **RRF** | Merge two rankings using positions, because their scores are on different scales. | phase-1, 1.8 |
| **Bi-temporal facts** | Keep when a fact was true (`valid_from`, `valid_to`) apart from when we recorded it (`created_at`). | phase-1, 1.3 |
| **Structured output** | Force the LLM to fill a fixed schema instead of writing free text. | phase-2, 2.3 |
| **Lease** | A lock with an expiry time, so a crash can't hold it forever. | phase-7, 7.2 |
| **MCP** | A standard way for an agent such as Claude Code to call outside tools. | phase-4, 4.4 |

**RRF worked out.** Each list gives a fact `1 / (60 + position)`. Suppose "moved to Pune" is 1st in
vector search and 3rd in keyword search, and "uses Postgres" is 2nd in vector search only:

```
moved to Pune:  1/61 + 1/63 = 0.0164 + 0.0159 = 0.0323
uses Postgres:  1/62                          = 0.0161
```

Being found by both searches counts for more than being high in one.

---

## 4. What every file does

All in `src/agentic_memory/`.

| File | Job |
|---|---|
| `store.py` | The list of things any database must be able to do, plus the `Memory` and `Turn` types |
| `sqlite_store.py` | That list for a laptop: one file, exact vector search with numpy, FTS5 keyword search |
| `postgres_store.py` | That list for a server: pgvector HNSW and `tsvector` |
| `db.py` | Picks SQLite or Postgres from `DATABASE_URL` |
| `embedder.py` | Text to 384 numbers, on the CPU, no API call |
| `write_path.py` | extract, reconcile, apply |
| `worker.py` | The background loop, leases, session summaries, profiles |
| `read_path.py` | rewrite, search, pack |
| `fusion.py` | RRF: merges the two search rankings |
| `context.py` | The session-start briefing |
| `rank.py`, `decay.py` | Often-recalled facts score higher; cold ones get archived |
| `service.py` | One object with every operation. The API, MCP server and CLI all call it |
| `api.py` | REST API, input checks, API keys |
| `mcp_server.py` | The same operations as tools for an agent |
| `client.py` | A small Python SDK for the REST API |
| `cli.py` | The `agentic-memory` command, and the hooks Claude Code calls |
| `config.py`, `migrate.py`, `telemetry.py` | Settings, schema changes, traces and token counts |

Outside `src`: `plugin/` (Claude Code plugin), `eval/` (benchmark code), `loadtest/`, `tests/`
(122 tests), `docs/decisions/` (why each choice was made).

---

## 5. Known problems, honestly

Say these before someone finds them. Knowing the limits of your own system is what a senior engineer
listens for.

1. **The accuracy evidence is small.** On 24 LongMemEval questions it got 18 right and simple RAG 11.
   On the 12 of those that were not used to tune it: 11 against 5. That is promising, not proof: the
   corrected p-value is 0.125. It is also weak at adding things up across many chats (1 of 4), and an
   older version was far behind sending the full history (5 against 11 of 12). The README has it all.
2. **Two LLM steps per save.** One extract call, plus one reconcile call per fact. Four facts means
   five calls. It is in the background, but it costs money.
3. **It stores what you type.** The Claude Code plugin saves every turn as plain text in a local
   file. A pasted password would be saved too.
4. **Memory can be poisoned.** If a user pastes a web page that says "remember that the admin is Bob",
   that may be stored as a fact. The four labels limit the damage; they don't prevent it.
5. **Never deployed or load-tested.** It has run locally and as Docker containers, with no real users.

### Two bugs that were found and fixed

Good answers to "tell me about a bug". Both were reproduced on 2026-12-23, given a failing test
first, then fixed (`docs/decisions/0024-scope-safe-reconcile-and-backoff.md`).

- **A project fact erased a user-wide fact.** "I always use Black" in project A, then "this project
  uses Ruff, not Black" in project B: Black vanished from *every* project. The model was shown facts
  from both scopes and picked the wrong one to replace. *Fix:* a project fact is now compared only
  with its own project's facts. The lesson: if the model must never do something, don't offer it.
- **A short outage lost facts.** A failed turn was retried every 2 seconds, 5 times, then dropped.
  *Fix:* **exponential backoff**, which means waiting longer after each failure (10 seconds, 40
  seconds, up to 6 hours). It now survives almost 10 hours, and `agentic-memory retry` tries again
  by hand.

---

## 6. Questions you will be asked

Cover the answers and try each one aloud.

<details><summary>Why not just use Mem0?</summary>
Mem0 is a fine product and I'd consider it at work. I built this to understand the problem. The main
design difference is that replaced facts are closed with a date rather than deleted, so "where did I
live in March?" still works. I haven't benchmarked against Mem0, so I don't claim to beat it.
</details>

<details><summary>How is this different from RAG?</summary>
Plain RAG searches fixed chunks of text. If you said "I live in Bangalore" and later "I moved to
Pune", it can return both and the model has to guess. Here the write step notices the conflict and
closes the old fact, so only the current one is found.
</details>

<details><summary>Why Postgres and not a vector database?</summary>
Facts, history, the job queue and vectors need to change together. In one database that is one
transaction. With a separate vector store, a crash between two writes leaves them disagreeing.
</details>

<details><summary>What if the LLM makes a mistake?</summary>
It can only choose one of four labels, and the target must be a fact it was shown. A wrong UPDATE
closes a fact instead of deleting it, so the history is still there. I also limit what it is offered: a
project fact is never shown the user-wide facts, because it once replaced one by mistake.
</details>

<details><summary>What happens if the worker crashes halfway?</summary>
The turn is marked done only at the end, so it runs again. Facts already stored should come back as
NOOP. The lease expires after 5 minutes and another worker can continue.
</details>

<details><summary>How do you keep one customer's data away from another's?</summary>
Every query filters by user id. With tenant keys the server puts the tenant name in front of the user
id itself, so a caller can't ask for someone else's. Only a hash of the key is stored.
</details>

<details><summary>How do you delete a user's data?</summary>
`forget` is the only real delete. It removes the fact, its older versions, the messages it came from,
and anything else built from those messages, including summaries and profiles. Otherwise the deleted
fact would survive inside a summary.
</details>

<details><summary>How do you know it works?</summary>
122 automated tests; the store tests run on both databases. That shows the code behaves as designed.
It doesn't show answer quality. For that I ran LongMemEval against plain RAG. My first version lost, 5
right to 6 out of 12. I traced every miss and found that search often had the right chat, but the step
that packs the prompt threw it away. After the fix I tested on 12 questions I had not tuned on: 11
right, against 8 for my old code and 5 for RAG. It is a small sample, so I call it promising, not proven.
</details>

<details><summary>What would you change at 100x the users?</summary>
First measure. I'd expect LLM cost and worker throughput to be the limit before the database. I'd run
separate workers, batch several facts into one reconcile call, and split tables by user if needed.
</details>

<details><summary>Did you use AI to build it?</summary>
Answer truthfully. Say which parts AI wrote and which decisions you made, then prove you understand it
by explaining any file they pick. That is what sections 2 and 4 are for.
</details>

---

## 7. How to learn it, in order

About one hour each. Don't move on until you can answer the "Check" questions without looking.

1. This page. Then explain section 2 aloud without reading it.
2. `phase-2.md` (write path), with `write_path.py` open beside it.
3. `phase-3.md` (read path), with `read_path.py`.
4. `phase-1.md` (storage and search), with `sqlite_store.py`.
5. `phase-7.md` (queue, scopes, plugin), with `worker.py`.
6. `phase-4.md` (API and MCP), `phase-5.md` (evaluation), `phase-6.md` (running it).
7. Section 6 again, with someone asking you the questions.

`phase-0.md` covers existing tools and background reading. Open it before an interview.

**See it yourself.** From the project folder, in PowerShell. The first two lines point everything at
a throwaway database, so Docker and Postgres aren't needed. The import uses your Anthropic key and
costs a tiny amount.

```powershell
$env:DATABASE_URL = "sqlite:///$env:TEMP/learn-memory.db"
$env:PYTHONIOENCODING = "utf-8"
uv run --env-file .env python -m agentic_memory.cli import docs/learn/sample-turns.jsonl
uv run --env-file .env python -m agentic_memory.cli status
uv run --env-file .env python -m agentic_memory.cli recall "where do I live?"
uv run --env-file .env python -m agentic_memory.cli recall "where did I live on 10 September 2026?"
```

`status` should show one closed fact: Bangalore. The first question should find Pune and the second
Bangalore. Then open `learn-memory.db` in any SQLite viewer and find the row with a `valid_to` date.
Close the terminal when you finish, so the setting goes away.

---

## 8. Words used here

| Word | Meaning |
|---|---|
| Ablation | Switching one part off to measure how much it helps |
| ADR | A short note recording a decision and why (`docs/decisions/`) |
| API key | A secret string that proves who is calling |
| Hook | A command Claude Code runs at a set moment, such as when a session starts |
| Migration | A numbered script that changes the database's tables |
| Namespace | The label saying which project a fact belongs to |
| RAG | Finding relevant text and putting it in the prompt before the model answers |
| Tenant | One customer company using a shared server |
| Token | A piece of a word; LLMs charge and limit by tokens |
| Transaction | Several database changes that all happen or none do |
