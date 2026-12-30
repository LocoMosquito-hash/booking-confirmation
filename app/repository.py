import asyncio
import os
from datetime import datetime
from pathlib import Path

from pydantic import TypeAdapter

from app.domain import Booking, generate_code

BOOKINGS = TypeAdapter(dict[str, Booking])


class ReservationConflict(Exception):
    """The reservation ID already belongs to a different guest."""


class JsonBookingRepository:
    """Bookings in one JSON file, keyed by confirmation code.

    shortcut: every call reads the whole file, move to a database beyond a few thousand bookings.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        # Held across each read-modify-write so concurrent requests cannot lose updates.
        self._lock = asyncio.Lock()

    async def create(self, reservation_id: str, guest: str, now: datetime) -> Booking:
        """Store a booking due for delivery now, or return the existing one on a replay."""
        async with self._lock:
            bookings = await asyncio.to_thread(self._read)
            for existing in bookings.values():
                if existing.reservation_id == reservation_id:
                    if existing.guest != guest:
                        raise ReservationConflict(reservation_id)
                    return existing

            code = generate_code()
            while code in bookings:
                code = generate_code()

            booking = Booking(
                reservation_id=reservation_id,
                guest=guest,
                confirmation_code=code,
                next_attempt_at=now,
            )
            bookings[code] = booking
            await asyncio.to_thread(self._write, bookings)
            return booking

    async def get(self, code: str) -> Booking | None:
        async with self._lock:
            return (await asyncio.to_thread(self._read)).get(code)

    async def due(self, now: datetime) -> list[Booking]:
        """Return unacknowledged bookings whose next attempt time has arrived."""
        async with self._lock:
            bookings = await asyncio.to_thread(self._read)
        return [
            b
            for b in bookings.values()
            if b.acknowledged_at is None and b.next_attempt_at <= now
        ]

    async def save(self, booking: Booking) -> None:
        """Replace the stored record for this booking's code."""
        async with self._lock:
            bookings = await asyncio.to_thread(self._read)
            bookings[booking.confirmation_code] = booking
            await asyncio.to_thread(self._write, bookings)

    def _read(self) -> dict[str, Booking]:
        try:
            return BOOKINGS.validate_json(self._path.read_bytes())
        except FileNotFoundError:
            return {}

    def _write(self, bookings: dict[str, Booking]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        # Same directory as the target, because os.replace is only atomic within a filesystem.
        temporary = self._path.with_suffix(".tmp")
        with temporary.open("wb") as file:
            file.write(BOOKINGS.dump_json(bookings, by_alias=True, indent=2))
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, self._path)
