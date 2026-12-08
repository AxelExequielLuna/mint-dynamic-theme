"""Light/dark mode scheduling helpers."""

import logging
import subprocess
from datetime import datetime, time, timedelta
from typing import Optional

log = logging.getLogger("mint-dynamic-theme")

DEFAULT_SCHEDULE = {"light_start": "07:00", "dark_start": "19:00"}


def parse_hhmm(value: str) -> time:
    """Parses ``HH:MM`` and raises ``ValueError`` with a clear message."""
    try:
        hours, minutes = value.strip().split(":", 1)
        return time(int(hours), int(minutes))
    except (AttributeError, TypeError, ValueError) as e:
        raise ValueError(f"invalid time {value!r}; expected HH:MM") from e


def is_dark_now(schedule: Optional[dict] = None, now: Optional[datetime] = None) -> bool:
    """Returns whether the schedule says it is dark right now."""
    schedule = schedule or DEFAULT_SCHEDULE
    now = now or datetime.now()

    try:
        light = parse_hhmm(str(schedule.get("light_start", "07:00")))
        dark = parse_hhmm(str(schedule.get("dark_start", "19:00")))
    except ValueError as e:
        log.warning("%s; using default schedule", e)
        light = parse_hhmm(DEFAULT_SCHEDULE["light_start"])
        dark = parse_hhmm(DEFAULT_SCHEDULE["dark_start"])

    current = now.time()
    if light == dark:
        return True

    # Light interval [light, dark) does not cross midnight.
    if light < dark:
        return not (light <= current < dark)

    # Light interval wraps midnight (e.g. 20:00 -> 06:00).
    return dark <= current < light


def seconds_until_next_change(
    schedule: Optional[dict] = None, now: Optional[datetime] = None
) -> float:
    """Returns the seconds until the next light/dark boundary.

    Both boundaries are checked, so the result is correct for schedules that
    wrap midnight (for example ``20:00`` -> ``06:00``). The value is always
    positive. When the schedule is invalid the default one is used; when both
    boundaries are equal (the product stays dark all day) a one hour fallback
    is returned so callers never spin.
    """
    schedule = schedule or DEFAULT_SCHEDULE
    now = now or datetime.now()

    try:
        light = parse_hhmm(str(schedule.get("light_start", "07:00")))
        dark = parse_hhmm(str(schedule.get("dark_start", "19:00")))
    except ValueError as e:
        log.warning("%s; using default schedule", e)
        light = parse_hhmm(DEFAULT_SCHEDULE["light_start"])
        dark = parse_hhmm(DEFAULT_SCHEDULE["dark_start"])

    if light == dark:
        return 3600.0

    best: Optional[float] = None
    for target in (light, dark):
        candidate = datetime.combine(now.date(), target, tzinfo=now.tzinfo)
        if candidate <= now:
            candidate += timedelta(days=1)
        delta = (candidate - now).total_seconds()
        if best is None or delta < best:
            best = delta

    return max(1.0, best if best is not None else 1.0)


def system_prefers_dark() -> Optional[bool]:
    """Best-effort read of the desktop color-scheme preference."""
    try:
        result = subprocess.run(
            ["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"],
            capture_output=True,
            text=True,
            check=True,
            timeout=2,
        )
    except Exception:
        return None

    value = result.stdout.strip().strip("'\"").lower()
    if value in ("prefer-dark", "dark"):
        return True
    if value in ("prefer-light", "light", "default"):
        return False
    return None


def resolve_mode(
    mode: Optional[str], schedule: Optional[dict] = None, now: Optional[datetime] = None
) -> str:
    """Resolves the configured mode to ``dark`` or ``light``."""
    mode = (mode or "dark").lower()
    if mode == "light":
        return "light"
    if mode == "dark":
        return "dark"

    if mode == "auto":
        preference = system_prefers_dark()
        if preference is not None:
            return "dark" if preference else "light"

    # ``schedule`` and the fallback for ``auto``.
    return "dark" if is_dark_now(schedule, now=now) else "light"
