from __future__ import annotations

from typing import Any


TARGETS = {
    "model_accuracy": 0.95,
    "quantity_accuracy": 0.98,
}


def _match_score(expected: dict[str, Any], actual: dict[str, Any]) -> int:
    score = 0
    if expected.get("model") and str(expected.get("model")) == str(actual.get("model")):
        score += 3
    if expected.get("quantity") is not None and expected.get("quantity") == actual.get("quantity"):
        score += 2
    return score


def align_records(
    expected: list[dict[str, Any]],
    actual: list[dict[str, Any]],
) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
    """Order-preserving maximum-weight alignment of expected and actual records."""
    expected_count = len(expected)
    actual_count = len(actual)
    dp = [[0] * (actual_count + 1) for _ in range(expected_count + 1)]
    choice = [[0] * (actual_count + 1) for _ in range(expected_count + 1)]

    for i in range(1, expected_count + 1):
        for j in range(1, actual_count + 1):
            best = dp[i - 1][j]
            move = 1
            if dp[i][j - 1] > best:
                best = dp[i][j - 1]
                move = 2
            pair_score = dp[i - 1][j - 1] + _match_score(expected[i - 1], actual[j - 1])
            if pair_score > best:
                best = pair_score
                move = 3
            dp[i][j] = best
            choice[i][j] = move

    pairs: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    i, j = expected_count, actual_count
    while i > 0 or j > 0:
        if i == 0:
            j -= 1
            continue
        if j == 0:
            pairs.append((expected[i - 1], None))
            i -= 1
            continue
        move = choice[i][j]
        if move == 3:
            pairs.append((expected[i - 1], actual[j - 1]))
            i -= 1
            j -= 1
        elif move == 2:
            j -= 1
        else:
            pairs.append((expected[i - 1], None))
            i -= 1
    pairs.reverse()
    return pairs


def evaluate_records(
    expected: list[dict[str, Any]],
    actual: list[dict[str, Any]],
) -> dict[str, Any]:
    filtered_actual = [
        record
        for record in actual
        if not record.get("is_deleted")
        and str(record.get("status") or "") != "ignored"
    ]
    pairs = align_records(expected, filtered_actual)
    total = len(expected)
    counts = {
        "model_correct": 0,
        "quantity_correct": 0,
        "full_correct": 0,
    }
    errors: list[dict[str, Any]] = []

    for expected_record, actual_record in pairs:
        model_ok = bool(
            actual_record is not None
            and expected_record.get("model")
            and str(actual_record.get("model")) == str(expected_record.get("model"))
        )
        quantity_ok = bool(
            actual_record is not None
            and expected_record.get("quantity") is not None
            and actual_record.get("quantity") == expected_record.get("quantity")
        )
        counts["model_correct"] += int(model_ok)
        counts["quantity_correct"] += int(quantity_ok)
        full_ok = model_ok and quantity_ok
        counts["full_correct"] += int(full_ok)
        if not full_ok:
            errors.append(
                {
                    "expected": expected_record,
                    "actual": (
                        {
                            "model": actual_record.get("model"),
                            "quantity": actual_record.get("quantity"),
                            "raw_text": actual_record.get("raw_text"),
                        }
                        if actual_record is not None
                        else None
                    ),
                }
            )

    def ratio(numerator: int, denominator: int) -> float:
        return numerator / denominator if denominator else 1.0

    return {
        "expected_total": total,
        "actual_total": len(filtered_actual),
        "counts": counts,
        "model_accuracy": ratio(counts["model_correct"], total),
        "quantity_accuracy": ratio(counts["quantity_correct"], total),
        "full_record_accuracy": ratio(counts["full_correct"], total),
        "errors": errors,
    }


def aggregate_metrics(results: list[dict[str, Any]]) -> dict[str, Any]:
    expected_total = sum(int(result["expected_total"]) for result in results)
    actual_total = sum(int(result["actual_total"]) for result in results)
    counts = {
        key: sum(int(result["counts"][key]) for result in results)
        for key in (
            "model_correct",
            "quantity_correct",
            "full_correct",
        )
    }

    def ratio(numerator: int, denominator: int) -> float:
        return numerator / denominator if denominator else 1.0

    metrics = {
        "expected_total": expected_total,
        "actual_total": actual_total,
        "counts": counts,
        "model_accuracy": ratio(counts["model_correct"], expected_total),
        "quantity_accuracy": ratio(counts["quantity_correct"], expected_total),
        "full_record_accuracy": ratio(counts["full_correct"], expected_total),
        "targets_met": {},
    }
    for key, target in TARGETS.items():
        metrics["targets_met"][key] = {
            "target": target,
            "actual": metrics[key],
            "met": metrics[key] >= target,
        }
    return metrics
