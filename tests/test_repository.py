import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.repository import JsonBookingRepository, ReservationConflict

NOW = datetime(2026, 12, 29, tzinfo=UTC)


@pytest.fixture
def path(tmp_path):
    return tmp_path / "data" / "bookings.json"


@pytest.fixture
def repository(path):
    return JsonBookingRepository(path)


async def test_booking_is_found_by_code_after_a_restart(repository, path):
    booking = await repository.create("R123", "ana@example.com", NOW)

    restarted = JsonBookingRepository(path)

    assert await restarted.get(booking.confirmation_code) == booking
    assert await restarted.due(NOW) == [booking]


async def test_unknown_code_returns_none(repository):
    assert await repository.get("zzzzz") is None


async def test_code_collision_generates_another_code(repository, monkeypatch):
    codes = iter(["aaaaa", "aaaaa", "bbbbb"])
    monkeypatch.setattr("app.repository.generate_code", lambda: next(codes))

    first = await repository.create("R1", "ana@example.com", NOW)
    second = await repository.create("R2", "ben@example.com", NOW)

    assert (first.confirmation_code, second.confirmation_code) == ("aaaaa", "bbbbb")
    assert await repository.get("aaaaa") == first


async def test_concurrent_creates_lose_nothing_and_never_share_a_code(
    repository, monkeypatch
):
    # Every code is offered twice, so each pair of requests competes for the same one.
    codes = iter([f"{n // 2:05d}" for n in range(100)])
    monkeypatch.setattr("app.repository.generate_code", lambda: next(codes))

    created = await asyncio.gather(
        *(repository.create(f"R{n}", "ana@example.com", NOW) for n in range(50))
    )

    assert len({b.confirmation_code for b in created}) == 50
    assert len(await repository.due(NOW)) == 50


async def test_concurrent_replays_create_one_booking(repository):
    replays = await asyncio.gather(
        *(repository.create("R123", "ana@example.com", NOW) for _ in range(10))
    )

    assert len({b.confirmation_code for b in replays}) == 1
    assert len(await repository.due(NOW)) == 1


async def test_same_reservation_with_another_guest_is_a_conflict(repository):
    original = await repository.create("R123", "ana@example.com", NOW)

    with pytest.raises(ReservationConflict):
        await repository.create("R123", "ben@example.com", NOW)

    assert await repository.get(original.confirmation_code) == original


async def test_due_skips_future_and_acknowledged_bookings(repository):
    due = await repository.create("R1", "ana@example.com", NOW)
    later = await repository.create("R2", "ana@example.com", NOW)
    done = await repository.create("R3", "ana@example.com", NOW)
    later.next_attempt_at = NOW + timedelta(seconds=1)
    done.acknowledged_at = NOW
    await repository.save(later)
    await repository.save(done)

    assert await repository.due(NOW) == [due]
    assert await repository.due(NOW + timedelta(seconds=1)) == [due, later]


async def test_failed_write_keeps_the_previous_data(repository, monkeypatch):
    original = await repository.create("R1", "ana@example.com", NOW)

    def fail(*args):
        raise OSError("disk error")

    with monkeypatch.context() as patch:
        patch.setattr("app.repository.os.replace", fail)
        with pytest.raises(OSError):
            await repository.create("R2", "ben@example.com", NOW)

    assert await repository.due(NOW) == [original]


async def test_corrupt_file_is_reported_and_not_overwritten(repository, path):
    path.parent.mkdir()
    path.write_text("{broken")

    with pytest.raises(ValidationError):
        await repository.create("R1", "ana@example.com", NOW)

    assert path.read_text() == "{broken"
