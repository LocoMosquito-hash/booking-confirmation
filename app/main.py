from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints
from pydantic.alias_generators import to_camel

from app.repository import JsonBookingRepository, ReservationConflict

NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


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


def create_app(repository: JsonBookingRepository) -> FastAPI:
    app = FastAPI(title="Booking Confirmation Delivery")

    @app.post("/bookings", status_code=202)
    async def create_booking(request: BookingRequest) -> BookingAccepted:
        try:
            await repository.create(
                request.reservation_id, request.guest, datetime.now(UTC)
            )
        except ReservationConflict:
            raise HTTPException(409, "Reservation already belongs to another guest")
        return BookingAccepted(reservation_id=request.reservation_id)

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


app = create_app(JsonBookingRepository(Path("data/bookings.json")))
