import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
from pydantic import StrictBool

from app.domain import Booking, CamelModel, retry_delay
from app.repository import JsonBookingRepository

POLL_SECONDS = 0.5
MAX_CONCURRENT_DELIVERIES = 10

logger = logging.getLogger(__name__)


class Acknowledgement(CamelModel):
    acknowledged: StrictBool  # Literal[True] would also accept the number 1
    confirmation_code: str


def utc_now() -> datetime:
    return datetime.now(UTC)


class DeliveryService:
    """Sends pending confirmations until the guest acknowledges them.

    The repository is the queue: a booking is pending until it has an acknowledged_at time.
    """

    def __init__(
        self,
        repository: JsonBookingRepository,
        http: httpx.AsyncClient,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._repository = repository
        self._http = http
        self._clock = clock
        self._slots = asyncio.Semaphore(MAX_CONCURRENT_DELIVERIES)

    async def run(self) -> None:
        """Deliver whatever is due, forever. Cancel the task to stop."""
        while True:
            try:
                await self.deliver_due()
            except Exception:
                # The worker must outlive a storage error, or deliveries would silently stop.
                logger.exception("Could not read pending deliveries")
            await asyncio.sleep(POLL_SECONDS)

    async def deliver_due(self) -> None:
        """Attempt every due delivery once.

        shortcut: waits for the whole batch, so a hanging guest can delay new deliveries by one
        timeout. Track deliveries individually if many guests hang at once.
        """
        due = await self._repository.due(self._clock())
        await asyncio.gather(*(self._attempt(booking) for booking in due))

    async def _attempt(self, booking: Booking) -> None:
        async with self._slots:
            try:
                error = await self._send(booking)
                booking.attempts += 1
                if error is None:
                    booking.acknowledged_at = self._clock()
                    outcome = "acknowledged"
                else:
                    delay = retry_delay(booking.attempts)
                    booking.next_attempt_at = self._clock() + timedelta(seconds=delay)
                    outcome = f"failed ({error}), retrying in {delay}s"
                await self._repository.save(booking)
            except Exception:
                # Still pending on disk, so the next cycle retries it.
                logger.exception(
                    "Could not record delivery of %r", booking.reservation_id
                )
            else:
                logger.info(
                    "Delivery of %r, attempt %d: %s",
                    booking.reservation_id,
                    booking.attempts,
                    outcome,
                )

    async def _send(self, booking: Booking) -> str | None:
        """Return None once acknowledged, otherwise the reason it was not."""
        message = booking.model_dump(
            by_alias=True, include={"reservation_id", "guest", "confirmation_code"}
        )
        try:
            response = await self._http.post("/notifications", json=message)
            response.raise_for_status()
            ack = Acknowledgement.model_validate_json(response.content)
        except httpx.HTTPStatusError as error:
            return f"HTTP {error.response.status_code}"
        except httpx.HTTPError as error:
            return type(error).__name__
        except ValueError:
            return "invalid acknowledgement"
        if not ack.acknowledged:
            return "negative acknowledgement"
        if ack.confirmation_code != booking.confirmation_code:
            return "acknowledgement for another code"
        return None
