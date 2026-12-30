import re
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.domain import Booking, generate_code, retry_delay


def test_code_is_five_lowercase_alphanumeric_characters():
    for _ in range(1000):
        assert re.fullmatch(r"[a-z0-9]{5}", generate_code())


def test_retry_delay_doubles_then_stays_capped():
    assert [retry_delay(n) for n in range(1, 9)] == [1, 2, 4, 8, 16, 30, 30, 30]
    assert retry_delay(1_000_000) == 30


def test_booking_survives_a_json_round_trip_in_camel_case():
    booking = Booking(
        reservation_id="R123",
        guest="ana@example.com",
        confirmation_code="a2b34",
        next_attempt_at=datetime(2026, 12, 29, tzinfo=UTC),
    )

    stored = booking.model_dump_json(by_alias=True)

    assert '"confirmationCode":"a2b34"' in stored
    assert Booking.model_validate_json(stored) == booking


def test_booking_rejects_timestamps_without_a_timezone():
    with pytest.raises(ValidationError):
        Booking(
            reservation_id="R123",
            guest="ana@example.com",
            confirmation_code="a2b34",
            next_attempt_at=datetime(2026, 12, 29),
        )
