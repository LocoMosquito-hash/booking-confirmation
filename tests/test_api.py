from datetime import UTC, datetime

import httpx
import pytest

from app.main import create_app
from app.repository import JsonBookingRepository

BOOKING = {"reservationId": "R123", "guest": "ana@example.com"}


@pytest.fixture
def repository(tmp_path):
    return JsonBookingRepository(tmp_path / "bookings.json")


@pytest.fixture
async def client(repository):
    transport = httpx.ASGITransport(app=create_app(repository))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def stored_bookings(repository):
    return await repository.due(datetime.now(UTC))


async def test_post_stores_the_booking_without_revealing_the_code(
    client, repository, monkeypatch
):
    # Fixed, because a random code could match response text, like "accep" in "accepted".
    monkeypatch.setattr("app.repository.generate_code", lambda: "z9z9z")
    response = await client.post("/bookings", json=BOOKING)

    [booking] = await stored_bookings(repository)
    assert response.status_code == 202
    assert response.json() == {"reservationId": "R123", "status": "accepted"}
    assert booking.confirmation_code not in response.text + str(response.headers)


async def test_get_returns_the_booking_before_and_after_acknowledgement(
    client, repository
):
    await client.post("/bookings", json=BOOKING)
    [booking] = await stored_bookings(repository)

    pending = await client.get(f"/{booking.confirmation_code}")
    booking.acknowledged_at = datetime.now(UTC)
    await repository.save(booking)
    acknowledged = await client.get(f"/{booking.confirmation_code}")

    assert pending.status_code == 200
    assert pending.json() == BOOKING | {"deliveryStatus": "pending"}
    assert acknowledged.json() == BOOKING | {"deliveryStatus": "acknowledged"}


async def test_code_matching_a_default_docs_path_returns_the_booking(
    client, monkeypatch
):
    monkeypatch.setattr("app.repository.generate_code", lambda: "redoc")
    await client.post("/bookings", json=BOOKING)

    response = await client.get("/redoc")

    assert response.headers["content-type"] == "application/json"
    assert response.json() == BOOKING | {"deliveryStatus": "pending"}


async def test_unknown_code_returns_404(client):
    assert (await client.get("/zzzzz")).status_code == 404


async def test_replay_is_accepted_without_a_second_booking(client, repository):
    first = await client.post("/bookings", json=BOOKING)
    replay = await client.post("/bookings", json=BOOKING)

    assert (replay.status_code, replay.json()) == (first.status_code, first.json())
    assert len(await stored_bookings(repository)) == 1


async def test_reservation_of_another_guest_returns_409(client):
    await client.post("/bookings", json=BOOKING)

    response = await client.post(
        "/bookings", json=BOOKING | {"guest": "ben@example.com"}
    )

    assert response.status_code == 409
    assert "ana@example.com" not in response.text


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"reservationId": "R123"},
        {"guest": "ana@example.com"},
        BOOKING | {"reservationId": "   "},
        BOOKING | {"guest": ""},
        BOOKING | {"reservationId": 123},
    ],
)
async def test_invalid_input_returns_422_and_stores_nothing(client, repository, body):
    assert (await client.post("/bookings", json=body)).status_code == 422
    assert await stored_bookings(repository) == []


async def test_stats_count_bookings_by_outcome_and_attempts(client, repository):
    now = datetime.now(UTC)
    pending_attempts = [0, 0, 1, 2, 30]
    acknowledged_attempts = [1, 1, 2, 2, 3, 4]
    for n, attempts in enumerate(pending_attempts + acknowledged_attempts):
        booking = await repository.create(f"R{n}", "ana@example.com", now)
        booking.attempts = attempts
        if n >= len(pending_attempts):
            booking.acknowledged_at = now
        await repository.save(booking)

    response = await client.get("/operations/stats")

    assert response.status_code == 200
    assert response.json() == {
        "totalBookings": 11,
        "acknowledged": 6,
        "pending": 5,
        "pendingAfterFailure": 3,
        "totalAttempts": 46,
        "additionalAttempts": 37,
        "acknowledgedOnFirstAttempt": 2,
        "acknowledgedAfterRetry": 4,
    }


async def test_stats_are_zero_without_bookings(client):
    response = await client.get("/operations/stats")

    assert response.status_code == 200
    assert set(response.json().values()) == {0}
