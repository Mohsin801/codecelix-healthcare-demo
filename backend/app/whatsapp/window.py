"""Meta's rule: free replies only within 24 hours after the patient's last message."""

from datetime import UTC, datetime, timedelta

WINDOW = timedelta(hours=24)


def is_open(last_patient_message_at: datetime | None, now: datetime | None = None) -> bool:
    return bool(last_patient_message_at) and (
        (now or datetime.now(UTC)) < last_patient_message_at + WINDOW
    )
