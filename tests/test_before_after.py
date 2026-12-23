from eval.before_after import LABEL, relabel, split


def row(qid, system, correct, error=None):
    return {
        "question_id": qid,
        "system": system,
        "correct": correct,
        "error": error,
        "evidence_recall": 1.0,
    }


def test_old_rows_sit_beside_new_ones_and_new_questions_are_counted_apart():
    old = relabel({"name": "b", "rows": [row("q1", "ours", False), row("q2", "ours", None, "x")]})
    assert {r["system"] for r in old["rows"]} == {LABEL}
    assert all(r["evidence_recall"] is None for r in old["rows"])
    new = [row("q1", "ours", True), row("q2", "ours", True)]
    assert split(new + old["rows"], {"q1"})[1:] == ["ours: 1/1, 1/1, 0", f"{LABEL}: 0/1, 0/1, 1"]
