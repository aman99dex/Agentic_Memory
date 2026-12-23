# 0025. Recall searches the original turns too, and packs excerpts of long ones

**Status:** Accepted, 2026-12-23. Builds the half of ADR 0003 that was missing ("at read time both
tables are searched").

## Context
Replaying the 7 questions `ours` got wrong in `pilot-12` showed three ways recall lost details:
1. **Found, then dropped.** Search found 7 to 10 source turns, but each was pasted in whole and
   assistant replies are long, so only 2 or 3 fit in 2,000 tokens.
2. **Never searchable.** Only facts were searched, and extraction skips what only the assistant said.
   A phone number and a website the assistant had given could not be found at all.
3. **Saved, but ranked too low.** "Bought a helmet for $120" was a fact, but not in the top 10.

## Options
**Searching turns:** (a) by meaning, embedding every turn; (b) by words, with full-text search;
(c) extract facts from assistant replies too.
**Long turns:** (a) a bigger budget; (b) keep only the user's side; (c) keep the part closest to the
question.

## Decision
- **Turns: words, option (b).** On the 6 tuning questions where both were tried, each ranked an
  answer in the top 3 for 5 of them. It needs no embedding when a turn is saved, and Postgres already had
  the index. SQLite gets one in migration 0003, which also indexes the turns already stored.
- Any word may match, and long turns are damped. Facts and words each rank the turns, and RRF (ADR
  0005) merges the two lists.
- **Long turns: option (c).** The user's side gets up to 200 tokens and the reply up to 100.
  `Recall.turns` still holds the full text.
- **20 facts instead of 10.** They cost about 270 more tokens.
- The evaluation now counts evidence only when the turn was packed, not merely found, so evidence
  recall is not comparable with runs before this change.

## Result
Old and new recall read the same memories on 24 questions (`recall-24`, tables in the README): 13
right before, 18 after, and no question got worse. The fix was designed on 12 of them; on the other
12 it went from 8 to 11. With 5 questions changed, the Holm-corrected p-value is 0.125, so this is
promising, not proven. Still wrong: totals across many chats, and one website the assistant named.

## Trade-off
- An old statement ("I live in Bangalore") can now be found by its words after it stopped being true.
  Turns are dated and come after the current facts, but the model has to read them that way.
- Word search misses a paraphrase that shares no words. Facts are still searched by meaning.
- An excerpt can cut something that mattered.

**In an interview:** "My benchmark showed the right conversation was often found and then thrown away
by the packer. I traced every miss before changing anything: excerpts, a direct search over the
original turns, and more facts."
