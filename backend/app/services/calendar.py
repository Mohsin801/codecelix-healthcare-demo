"""A link that opens Google Calendar with the appointment filled in. Free, without an account.

WhatsApp does not support .ics files, so a link is the calendar invite.
"""

from datetime import UTC, datetime
from urllib.parse import urlencode


def google_calendar_url(
    title: str, details: str, place: str, start: datetime, end: datetime
) -> str:
    """Put nothing about the patient in here: the link is opened on Google's website."""
    times = "/".join(moment.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ") for moment in (start, end))
    query = {"action": "TEMPLATE", "text": title, "dates": times}
    query |= {"details": details, "location": place}
    return "https://calendar.google.com/calendar/render?" + urlencode(query)
