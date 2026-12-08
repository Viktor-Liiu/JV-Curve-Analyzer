"""Typed display-only axis-limit state for J-V previews and exports."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class EffectivePlotLimits:
    """Concrete finite bounds applied to a Matplotlib axes."""

    x_min: float
    x_max: float
    y_min: float
    y_max: float

    def __post_init__(self) -> None:
        values = (self.x_min, self.x_max, self.y_min, self.y_max)
        if not all(math.isfinite(value) for value in values):
            raise ValueError("Axis limits must be finite numbers.")
        if self.x_min >= self.x_max:
            raise ValueError("X minimum must be smaller than X maximum.")
        if self.y_min >= self.y_max:
            raise ValueError("Y minimum must be smaller than Y maximum.")


@dataclass(frozen=True, slots=True)
class PlotLimits:
    """Persistent auto/manual axis-limit choice, separate from plot artists."""

    auto: bool = True
    x_min: float | None = None
    x_max: float | None = None
    y_min: float | None = None
    y_max: float | None = None

    def __post_init__(self) -> None:
        values = (self.x_min, self.x_max, self.y_min, self.y_max)
        if self.auto:
            if any(value is not None for value in values):
                raise ValueError("Automatic axis limits must not include manual bounds.")
            return
        if any(value is None for value in values):
            raise ValueError("Manual axis limits require all four bounds.")
        self.to_effective()

    @classmethod
    def auto_limits(cls) -> PlotLimits:
        """Create the default automatic display-range state."""
        return cls()

    @classmethod
    def manual(
        cls,
        x_min: float,
        x_max: float,
        y_min: float,
        y_max: float,
    ) -> PlotLimits:
        """Create and validate a manual display-range state."""
        return cls(
            auto=False,
            x_min=float(x_min),
            x_max=float(x_max),
            y_min=float(y_min),
            y_max=float(y_max),
        )

    def to_effective(self) -> EffectivePlotLimits | None:
        """Return concrete manual bounds, or ``None`` while auto mode is active."""
        if self.auto:
            return None
        if self.x_min is None or self.x_max is None or self.y_min is None or self.y_max is None:
            raise ValueError("Manual axis limits require all four bounds.")
        return EffectivePlotLimits(
            x_min=float(self.x_min),
            x_max=float(self.x_max),
            y_min=float(self.y_min),
            y_max=float(self.y_max),
        )


DEFAULT_PLOT_LIMITS = PlotLimits()


__all__ = ["DEFAULT_PLOT_LIMITS", "EffectivePlotLimits", "PlotLimits"]
