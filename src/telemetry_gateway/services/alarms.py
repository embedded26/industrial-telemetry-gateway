"""High/low limit alarm evaluation with hysteresis (ISA-18.2 style raise/clear)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class AlarmDecision:
    raise_kind: str | None = None  # "high" | "low"
    clear_kinds: tuple[str, ...] = ()
    limit: float | None = None


def evaluate(
    value: float,
    low: float | None,
    high: float | None,
    hysteresis: float,
    active_kinds: set[str],
) -> AlarmDecision:
    """Decide which alarms to raise or clear for a new value.

    An alarm raises when the value crosses the limit and clears only after the value
    returns past the limit by `hysteresis`, preventing chattering near the threshold. It also
    clears when its limit was removed.
    """
    clear: list[str] = []
    if "high" in active_kinds and (high is None or value <= high - hysteresis):
        clear.append("high")
    if "low" in active_kinds and (low is None or value >= low + hysteresis):
        clear.append("low")

    if high is not None and value > high and "high" not in active_kinds:
        return AlarmDecision("high", tuple(clear), high)
    if low is not None and value < low and "low" not in active_kinds:
        return AlarmDecision("low", tuple(clear), low)
    return AlarmDecision(None, tuple(clear), None)


def outside_deadband(previous: float | None, value: float, deadband: float) -> bool:
    """True if a value changed enough to be stored (report-by-exception)."""
    if previous is None or deadband <= 0:
        return True
    return abs(value - previous) >= deadband
