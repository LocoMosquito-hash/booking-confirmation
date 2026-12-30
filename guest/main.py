"""Simulated guest devices. Knows nothing about the booking service except the message format."""

import asyncio
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from pydantic.alias_generators import to_camel

from atomic_file import write_atomic


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class Notification(CamelModel):
    reservation_id: Annotated[str, Field(min_length=1)]
    guest: Annotated[str, Field(min_length=1)]
    confirmation_code: Annotated[str, Field(pattern=r"^[a-z0-9]{5}$")]


class Acknowledgement(CamelModel):
    acknowledged: Literal[True] = True
    confirmation_code: str


class Simulation(CamelModel):
    guest: Annotated[str, Field(min_length=1)]
    mode: Literal["online", "offline", "lose_ack_once"]


MESSAGES = TypeAdapter(dict[str, Notification])


class CodeConflict(Exception):
    """The confirmation code already belongs to a different message."""


class Inbox:
    """Messages the guest has seen, keyed by confirmation code and kept across restarts."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = asyncio.Lock()

    async def receive(self, message: Notification) -> None:
        """Add the message, or do nothing if this exact message was already received."""
        async with self._lock:
            messages = await asyncio.to_thread(self._read)
            existing = messages.get(message.confirmation_code)
            if existing == message:
                return
            if existing is not None:
                raise CodeConflict(message.confirmation_code)
            messages[message.confirmation_code] = message
            data = MESSAGES.dump_json(messages, by_alias=True, indent=2)
            await asyncio.to_thread(write_atomic, self._path, data)

    async def messages(self) -> list[Notification]:
        async with self._lock:
            return list((await asyncio.to_thread(self._read)).values())

    def _read(self) -> dict[str, Notification]:
        try:
            return MESSAGES.validate_json(self._path.read_bytes())
        except FileNotFoundError:
            return {}


def create_app(inbox: Inbox) -> FastAPI:
    app = FastAPI(title="Guest Simulator")
    modes: dict[str, str] = {}  # guests are online unless listed here

    @app.post("/notifications")
    async def receive_notification(message: Notification) -> Acknowledgement:
        if modes.get(message.guest) == "offline":
            raise HTTPException(503, "Simulated: guest is offline")
        # Store before acknowledging: an ACK promises the guest has the message.
        try:
            await inbox.receive(message)
        except CodeConflict:
            raise HTTPException(409, "Code already belongs to a different message")
        if modes.get(message.guest) == "lose_ack_once":
            del modes[message.guest]
            raise HTTPException(504, "Simulated: acknowledgement lost")
        return Acknowledgement(confirmation_code=message.confirmation_code)

    @app.get("/inbox")
    async def read_inbox() -> list[Notification]:
        return await inbox.messages()

    @app.put("/simulation")
    async def set_simulation(simulation: Simulation) -> Simulation:
        modes[simulation.guest] = simulation.mode
        return simulation

    return app


app = create_app(Inbox(Path("data/inbox.json")))
