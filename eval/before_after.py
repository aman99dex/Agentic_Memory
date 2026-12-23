"""Bring the old code's run next to the new one's (used by .github/workflows/benchmark.yml).

    uv run python -m eval.before_after ../old/eval/results/recall-24-before.json

Relabels its `ours` rows so eval.report shows both, and prints the score on the questions the
change was tuned on (pilot-12) apart from the new ones: only the new ones are a fair test.
"""

import json
import sys
from pathlib import Path
from typing import Any

RESULTS = Path(__file__).resolve().parent / "results"
LABEL = "ours (before ADR 0025)"


def relabel(old: dict[str, Any]) -> dict[str, Any]:
    # The old harness counted evidence that was found but never packed, so it isn't comparable.
    rows = [
        r | {"system": LABEL, "evidence_recall": None} for r in old["rows"] if r["system"] == "ours"
    ]
    return old | {"rows": rows}


def split(rows: list[dict[str, Any]], tuned_on: set[str]) -> list[str]:
    out = ["system: right on the 12 tuning questions, right on the new questions, errors"]
    for system in dict.fromkeys(r["system"] for r in rows):
        mine = [r for r in rows if r["system"] == system]
        parts = []
        for tuned in (True, False):
            done = [r for r in mine if (r["question_id"] in tuned_on) == tuned]
            parts.append(f"{sum(bool(r['correct']) for r in done)}/{len(done)}")
        errors = sum(r["error"] is not None for r in mine)
        out.append(f"{system}: {parts[0]}, {parts[1]}, {errors}")
    return out


def _load(path: Path) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


if __name__ == "__main__":
    before = relabel(_load(Path(sys.argv[1])))
    (RESULTS / "recall-24-before.json").write_text(json.dumps(before, indent=1), encoding="utf-8")
    tuning = {r["question_id"] for r in _load(RESULTS / "pilot-12.json")["rows"]}
    print("\n".join(split(_load(RESULTS / "recall-24.json")["rows"] + before["rows"], tuning)))
