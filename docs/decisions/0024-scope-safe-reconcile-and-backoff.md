# 0024. Project facts never close user-wide ones; failed turns wait before a retry

**Status:** Accepted, 2026-12-23. Changes two details: which facts reconcile compares (ADR 0021)
and how failures are retried (ADR 0020).

## Context
Two bugs, both reproduced before the fix:
1. **A project erased a user-wide preference.** "I always format my Python with Black" in project
   A, then "in this project we use Ruff, not Black" in project B. Reconcile showed the model both
   scopes, the model answered UPDATE, and the Black fact was closed for every project (4 runs of 4).
2. **A short outage lost facts.** The worker polls every 2 seconds and gave up after 5 failures, so
   about 8 seconds without the LLM provider was enough to abandon a turn.

## Options
**Scope:** (a) tell the model in the prompt; (b) show it both scopes but refuse the cross-scope
label in code; (c) compare a project fact only with its own project's facts.
**Retries:** (a) more attempts; (b) stop a user's queue at the first failure; (c) wait longer after
each failure.

## Decision
- **Scope: option (c).** A prompt is a request, not a guarantee. With (b) the model can spend its
  one answer on a user-wide fact and miss the project fact it should have replaced.
- A user-wide fact is still compared with the current project's facts: "from now on I use Ruff
  everywhere" may close this project's Black fact.
- **Retries: option (c).** `turns.retry_at` holds the next try: 10 s, 40 s, 3 min, 11 min, 43 min,
  3 h, 6 h, so 8 attempts span almost 10 hours. `agentic-memory retry` makes failed turns due now.
- **Order is kept.** A user is picked up when *any* of their turns is due, and all their waiting
  turns are then tried oldest first. A turn tried before its time doesn't use up an attempt, so a
  chatty user can't burn through the retries during an outage.

## Trade-off
- "The project uses Black" is now stored even when the user-wide fact already says so. That is
  right when the preference changes later, and a small repetition until then.
- A turn that can never succeed is tried again with each new message, up to its 8 attempts or
  about 10 hours. It costs one call each time and doesn't block the turns after it.

**In an interview:** "The model could close a fact in the wrong scope, so I took the choice away
from it instead of rewording the prompt. Retries back off for hours, but turns still apply in order."
