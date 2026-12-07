"""Aggregate-only analytics with small-cell suppression (PRD 11.2, 8.4)."""

from collections.abc import Sequence
from typing import Any

MIN_THRESHOLD = 5


def threshold_for(config: dict[str, Any]) -> int:
    return max(MIN_THRESHOLD, int(config.get("min_cell_size", MIN_THRESHOLD)))


def suppress(cells: list[dict[str, Any]], threshold: int) -> list[dict[str, Any]]:
    """Hide counts below the threshold; add complementary suppression when one cell is hidden.

    With a single suppressed cell its value could be recovered as total minus the rest, so
    the next-smallest visible cell is hidden as well.
    """
    out = [dict(cell, suppressed=False) for cell in cells]
    for cell in out:
        if 0 < cell["count"] < threshold:
            cell["count"] = None
            cell["suppressed"] = True
            cell["suppressed_reason"] = f"fewer than {threshold}"
    hidden = [c for c in out if c["suppressed"]]
    visible = [c for c in out if not c["suppressed"] and c["count"]]
    if len(hidden) == 1 and visible:
        smallest = min(visible, key=lambda c: c["count"])
        smallest["count"] = None
        smallest["suppressed"] = True
        smallest["suppressed_reason"] = "complementary"
    return out


def suppress_total(count: int, threshold: int) -> int | None:
    return count if count == 0 or count >= threshold else None


def rate(numerator: int, denominator: int, threshold: int) -> float | None:
    if denominator < threshold or (0 < numerator < threshold):
        return None
    return round(numerator / denominator, 3) if denominator else None


def count_map(rows: Sequence[Any]) -> dict[Any, int]:
    return {row[0]: int(row[1]) for row in rows}
