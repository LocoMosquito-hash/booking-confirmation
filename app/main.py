import asyncio
import logging
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import StringConstraints

from app.delivery import DeliveryService
from app.domain import CamelModel, DeliveryStats, delivery_stats
from app.repository import JsonBookingRepository, ReservationConflict

GUEST_URL = os.getenv("GUEST_URL", "http://127.0.0.1:3001")
GUEST_TIMEOUT_SECONDS = 2

NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class BookingRequest(CamelModel):
    reservation_id: NonBlank
    guest: NonBlank


class BookingAccepted(CamelModel):
    """Has no confirmation code: the guest only gets it through the delivery channel."""

    reservation_id: str
    status: Literal["accepted"] = "accepted"


class BookingDetails(CamelModel):
    reservation_id: str
    guest: str
    delivery_status: Literal["pending", "acknowledged"]


def create_app(
    repository: JsonBookingRepository,
    guest_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    """Build the service. Tests pass a transport to reach a guest without a network."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # trust_env=False: never route guest messages through a proxy from the environment.
        async with httpx.AsyncClient(
            base_url=GUEST_URL,
            timeout=GUEST_TIMEOUT_SECONDS,
            transport=guest_transport,
            trust_env=False,
        ) as http:
            worker = asyncio.create_task(DeliveryService(repository, http).run())
            yield
            # Safe mid-delivery: anything not saved as acknowledged is retried on startup.
            worker.cancel()
            await asyncio.wait([worker])

    app = FastAPI(
        title="Booking Confirmation Delivery",
        lifespan=lifespan,
        redoc_url=None,  # "/redoc" would hide the booking whose code is "redoc"
    )

    @app.post("/bookings", status_code=202)
    async def create_booking(request: BookingRequest) -> BookingAccepted:
        try:
            await repository.create(
                request.reservation_id, request.guest, datetime.now(UTC)
            )
        except ReservationConflict:
            raise HTTPException(409, "Reservation already belongs to another guest")
        return BookingAccepted(reservation_id=request.reservation_id)

    @app.get("/operations/stats")
    async def get_stats() -> DeliveryStats:
        return delivery_stats(await repository.all())

    @app.get("/{code}")
    async def get_booking(code: str) -> BookingDetails:
        booking = await repository.get(code)
        if booking is None:
            raise HTTPException(404, "Unknown confirmation code")
        return BookingDetails(
            reservation_id=booking.reservation_id,
            guest=booking.guest,
            delivery_status="acknowledged" if booking.acknowledged_at else "pending",
        )

    return app


logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)

app = create_app(JsonBookingRepository(Path("data/bookings.json")))
