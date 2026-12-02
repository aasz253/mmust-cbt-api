from __future__ import annotations

from typing import Any

DEFAULT_GRADING_SCALE: list[dict[str, Any]] = [
    {"grade": "A", "min": 70, "max": 100},
    {"grade": "B", "min": 60, "max": 69},
    {"grade": "C", "min": 50, "max": 59},
    {"grade": "D", "min": 40, "max": 49},
    {"grade": "E", "min": 0, "max": 39},
]


def normalize_scale(scale: list[Any] | None) -> list[dict[str, Any]]:
    if not scale:
        return [band.copy() for band in DEFAULT_GRADING_SCALE]
    normalized: list[dict[str, Any]] = []
    for band in scale:
        if isinstance(band, dict):
            normalized.append(
                {
                    "grade": str(band.get("grade", "")).strip().upper(),
                    "min": int(band.get("min", 0)),
                    "max": int(band.get("max", 100)),
                }
            )
        else:
            normalized.append(
                {"grade": band.grade.strip().upper(), "min": band.min, "max": band.max}
            )
    normalized = [band for band in normalized if band["grade"]]
    if not normalized:
        return [band.copy() for band in DEFAULT_GRADING_SCALE]
    return sorted(normalized, key=lambda band: band["min"], reverse=True)


def grade_for_percentage(percentage: float, scale: list[Any] | None) -> str:
    bands = normalize_scale(scale)
    for band in bands:
        if band["min"] <= percentage <= band["max"]:
            return band["grade"]
    # Fall back to the nearest lower band, then the lowest band.
    lower = [band for band in bands if band["min"] <= percentage]
    return lower[0]["grade"] if lower else bands[-1]["grade"]
