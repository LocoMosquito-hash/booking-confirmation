import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.delivery import DeliveryService
from app.main import create_app
from app.repository import JsonBookingRepository
from guest.main import Inbox
from guest.main import create_app as create_guest_app

START = datetime(2026, 12, 29, tzinfo=UTC)


class Clock:
    """Time that only moves when a test moves it, so no test waits for a retry delay."""

    def __init__(self):
        self.now = START

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)


class Guest:
    """The real guest simulator, reached in memory, with a count of requests per reservation."""

    def __init__(self, path):
        self.app = create_guest_app(Inbox(path))
        self.requests = []
        self.http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://guest",
            event_hooks={"request": [self._record]},
        )

    async def _record(self, request):
        if request.url.path == "/notifications":
            self.requests.append(request)

    async def simulate(self, guest, mode):
        await self.http.put("/simulation", json={"guest": guest, "mode": mode})

    async def inbox(self):
        return [m["reservationId"] for m in (await self.http.get("/inbox")).json()]


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def path(tmp_path):
    return tmp_path / "bookings.json"


@pytest.fixture
def repository(path):
    return JsonBookingRepository(path)


@pytest.fixture
async def guest(tmp_path):
    guest = Guest(tmp_path / "inbox.json")
    async with guest.http:
        yield guest


async def test_normal_delivery_takes_one_attempt(repository, guest, clock):
    booking = await repository.create("R1", "ana@example.com", START)
    service = DeliveryService(repository, guest.http, clock)

    await service.deliver_due()
    clock.advance(3600)
    await service.deliver_due()

    stored = await repository.get(booking.confirmation_code)
    assert len(guest.requests) == stored.attempts == 1
    assert stored.acknowledged_at == START
    assert await guest.inbox() == ["R1"]


async def test_lost_ack_is_retried_without_a_duplicate_in_the_inbox(
    repository, guest, clock
):
    booking = await repository.create("R1", "ana@example.com", START)
    service = DeliveryService(repository, guest.http, clock)
    await guest.simulate("ana@example.com", "lose_ack_once")

    await service.deliver_due()
    assert await guest.inbox() == ["R1"]
    after_loss = await repository.get(booking.confirmation_code)
    assert after_loss.acknowledged_at is None

    clock.advance(1)
    await service.deliver_due()
    clock.advance(3600)
    await service.deliver_due()

    stored = await repository.get(booking.confirmation_code)
    assert len(guest.requests) == stored.attempts == 2
    assert guest.requests[0].content == guest.requests[1].content
    assert stored.acknowledged_at == START + timedelta(seconds=1)
    assert await guest.inbox() == ["R1"]


async def test_offline_guest_gets_the_message_later_and_others_do_not_wait(
    repository, guest, clock
):
    await repository.create("R1", "ana@example.com", START)
    await repository.create("R2", "ben@example.com", START)
    service = DeliveryService(repository, guest.http, clock)
    await guest.simulate("ana@example.com", "offline")

    await service.deliver_due()
    assert await guest.inbox() == ["R2"]

    await guest.simulate("ana@example.com", "online")
    clock.advance(1)
    await service.deliver_due()
    assert await guest.inbox() == ["R2", "R1"]


async def test_retries_follow_the_backoff_and_never_stop(repository, guest, clock):
    await repository.create("R1", "ana@example.com", START)
    service = DeliveryService(repository, guest.http, clock)
    await guest.simulate("ana@example.com", "offline")

    attempted_at = []
    for second in range(125):
        before = len(guest.requests)
        await service.deliver_due()
        if len(guest.requests) > before:
            attempted_at.append(second)
        clock.advance(1)

    assert attempted_at == [0, 1, 3, 7, 15, 31, 61, 91, 121]


def reply(status, **kwargs):
    return lambda request: httpx.Response(status, **kwargs)


def fail(error):
    def handler(request):
        raise error("simulated")

    return handler


@pytest.mark.parametrize(
    "handler",
    [
        reply(200, json={"acknowledged": True, "confirmationCode": "wrong"}),
        reply(200, json={"acknowledged": False, "confirmationCode": "aaaaa"}),
        reply(200, json={"acknowledged": 1, "confirmationCode": "aaaaa"}),
        reply(200, json={"acknowledged": True}),
        reply(200, text="OK"),
        reply(200),
        reply(500, json={"acknowledged": True, "confirmationCode": "aaaaa"}),
        reply(302, headers={"location": "http://elsewhere.test"}),
        fail(httpx.ConnectError),
        fail(httpx.ReadTimeout),
    ],
)
async def test_anything_but_a_matching_ack_keeps_the_delivery_pending(
    repository, clock, monkeypatch, handler
):
    monkeypatch.setattr("app.repository.generate_code", lambda: "aaaaa")
    await repository.create("R1", "ana@example.com", START)
    transport = httpx.MockTransport(handler)

    async with httpx.AsyncClient(transport=transport, base_url="http://guest") as http:
        await DeliveryService(repository, http, clock).deliver_due()

    stored = await repository.get("aaaaa")
    assert stored.acknowledged_at is None
    assert stored.attempts == 1
    assert stored.next_attempt_at == START + timedelta(seconds=1)


async def test_hanging_connection_times_out_and_stays_pending(repository, clock):
    booking = await repository.create("R1", "ana@example.com", START)
    release = asyncio.Event()

    async def hang(reader, writer):
        await release.wait()
        writer.close()

    server = await asyncio.start_server(hang, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{port}", timeout=0.1, trust_env=False
    ) as http:
        await DeliveryService(repository, http, clock).deliver_due()
    release.set()
    server.close()

    stored = await repository.get(booking.confirmation_code)
    assert (stored.attempts, stored.acknowledged_at) == (1, None)


async def test_crash_after_the_ack_does_not_duplicate_the_message(
    repository, path, guest, clock, monkeypatch
):
    booking = await repository.create("R1", "ana@example.com", START)

    async def crash(booking):
        raise OSError("crashed before saving")

    monkeypatch.setattr(repository, "save", crash)
    await DeliveryService(repository, guest.http, clock).deliver_due()

    restarted = JsonBookingRepository(path)
    assert (await restarted.get(booking.confirmation_code)).acknowledged_at is None
    await DeliveryService(restarted, guest.http, clock).deliver_due()

    assert (await restarted.get(booking.confirmation_code)).acknowledged_at == START
    assert len(guest.requests) == 2
    assert await guest.inbox() == ["R1"]


async def wait_for_inbox(guest, expected):
    async with asyncio.timeout(5):
        while await guest.inbox() != expected:
            await asyncio.sleep(0.01)


async def test_running_app_delivers_old_and_new_bookings_and_survives_errors(
    repository, guest, monkeypatch
):
    monkeypatch.setattr("app.delivery.POLL_SECONDS", 0.01)
    # The running app uses the real clock, so START might not be due yet.
    await repository.create("R1", "ana@example.com", datetime.now(UTC))
    read_due = repository.due
    failures = iter([OSError("disk error")])

    async def fail_once(now):
        for error in failures:
            raise error
        return await read_due(now)

    monkeypatch.setattr(repository, "due", fail_once)
    app = create_app(repository, httpx.ASGITransport(app=guest.app))

    async with app.router.lifespan_context(app):
        await wait_for_inbox(guest, ["R1"])
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as api:
            body = {"reservationId": "R2", "guest": "ben@example.com"}
            assert (await api.post("/bookings", json=body)).status_code == 202
        await wait_for_inbox(guest, ["R1", "R2"])
