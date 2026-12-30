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


def generate_code() -> str:
    """Return a random code. Uniqueness is enforced by the repository on insert."""
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def retry_delay(failed_attempts: int) -> int:
    """Seconds to wait after the nth failed attempt: 1, 2, 4, 8, 16, then 30 forever."""
    # Cap the exponent too: attempts are unlimited, so 2**n would grow without bound.
    return min(2 ** min(failed_attempts - 1, 5), MAX_RETRY_DELAY_SECONDS)
