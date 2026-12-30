import secrets
import string

from pydantic import AwareDatetime, BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

CODE_ALPHABET = string.ascii_lowercase + string.digits
CODE_LENGTH = 5
MAX_RETRY_DELAY_SECONDS = 30


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class Booking(CamelModel):
    """A booking and its delivery state, kept in one record so both are saved atomically."""

    reservation_id: str
    guest: str
    confirmation_code: str
    next_attempt_at: AwareDatetime
    attempts: int = 0
    acknowledged_at: AwareDatetime | None = None  # None means delivery is pending


class DeliveryStats(CamelModel):
    """Totals over the stored bookings. Attempts count only once they have been saved."""

    total_bookings: int
    acknowledged: int
    pending: int
    pending_after_failure: int
    total_attempts: int
    additional_attempts: int  # attempts after the first one of each booking
    acknowledged_on_first_attempt: int
    acknowledged_after_retry: int


def delivery_stats(bookings: list[Booking]) -> DeliveryStats:
    acknowledged = [b.attempts for b in bookings if b.acknowledged_at]
    pending = [b.attempts for b in bookings if not b.acknowledged_at]
    attempts = acknowledged + pending
    return DeliveryStats(
        total_bookings=len(bookings),
        acknowledged=len(acknowledged),
        pending=len(pending),
        pending_after_failure=sum(n > 0 for n in pending),
        total_attempts=sum(attempts),
        additional_attempts=sum(max(n - 1, 0) for n in attempts),
        acknowledged_on_first_attempt=sum(n == 1 for n in acknowledged),
        acknowledged_after_retry=sum(n > 1 for n in acknowledged),
    )


def generate_code() -> str:
    """Return a random code. Uniqueness is enforced by the repository on insert."""
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def retry_delay(failed_attempts: int) -> int:
    """Seconds to wait after the nth failed attempt: 1, 2, 4, 8, 16, then 30 forever."""
    # Cap the exponent too: attempts are unlimited, so 2**n would grow without bound.
    return min(2 ** min(failed_attempts - 1, 5), MAX_RETRY_DELAY_SECONDS)
