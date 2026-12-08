"""Presentation-only metric formatting."""

from __future__ import annotations

import math

MISSING_VALUE = "\N{EM DASH}"


def format_value(value: float | None, decimals: int, unit: str = "") -> str:
    """Format a finite metric at the requested UI precision."""
    if value is None or not math.isfinite(value):
        return MISSING_VALUE
    suffix = f" {unit}" if unit else ""
    return f"{value:.{decimals}f}{suffix}"


def format_voc(value: float | None) -> str:
    return format_value(value, 4, "V")


def format_jsc(value: float | None) -> str:
    return format_value(value, 2, "mA cm\N{SUPERSCRIPT MINUS}\N{SUPERSCRIPT TWO}")


def format_ff(value: float | None) -> str:
    return format_value(value, 4)


def format_pce(value: float | None) -> str:
    if value is None or not math.isfinite(value):
        return MISSING_VALUE
    return f"{value:.2f}%"


def format_vmpp(value: float | None) -> str:
    return format_value(value, 4, "V")


def format_jmpp(value: float | None) -> str:
    return format_value(value, 2, "mA cm\N{SUPERSCRIPT MINUS}\N{SUPERSCRIPT TWO}")


def format_pmax(value: float | None) -> str:
    return format_value(value, 2, "mW cm\N{SUPERSCRIPT MINUS}\N{SUPERSCRIPT TWO}")
