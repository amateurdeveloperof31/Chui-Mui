"""Display helpers for timestamps stored by SQLite.

SQLite's ``CURRENT_TIMESTAMP`` is UTC text (``YYYY-MM-DD HH:MM:SS``);
these helpers convert to local time before formatting.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone


def parse_db_time(value) -> datetime | None:
    if value is None:
        return None

    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).strip())
        except ValueError:
            return None

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)

    return parsed.astimezone()


def short_label(value, now: datetime | None = None) -> str:
    """Compact list label: '4:05 PM', 'Yesterday', 'Mon', 'Nov 3'."""
    moment = parse_db_time(value)

    if moment is None:
        return ""

    now = now or datetime.now().astimezone()
    today = now.date()
    day = moment.date()

    if day == today:
        return moment.strftime("%I:%M %p").lstrip("0")

    if day == today - timedelta(days=1):
        return "Yesterday"

    if today - day < timedelta(days=7):
        return moment.strftime("%a")

    return f"{moment.strftime('%b')} {moment.day}"


def relative_label(value, now: datetime | None = None) -> str:
    """Activity-style label: 'just now', '5 min ago', '3 h ago', 'Nov 3'."""
    moment = parse_db_time(value)

    if moment is None:
        return ""

    now = now or datetime.now().astimezone()
    seconds = max(0, int((now - moment).total_seconds()))

    if seconds < 45:
        return "just now"

    if seconds < 3600:
        return f"{max(1, seconds // 60)} min ago"

    if seconds < 86400:
        return f"{seconds // 3600} h ago"

    if moment.date() == now.date() - timedelta(days=1):
        return "Yesterday"

    return short_label(value, now)
