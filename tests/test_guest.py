import asyncio

import httpx
import pytest

from guest.main import Inbox, create_app

MESSAGE = {
    "reservationId": "R123",
    "guest": "ana@example.com",
    "confirmationCode": "a2b34",
}
ACK = {"acknowledged": True, "confirmationCode": "a2b34"}


def connect(path):
    transport = httpx.ASGITransport(app=create_app(Inbox(path)))
    return httpx.AsyncClient(transport=transport, base_url="http://guest")


@pytest.fixture
def path(tmp_path):
    return tmp_path / "inbox.json"


@pytest.fixture
async def client(path):
    async with connect(path) as client:
        yield client


async def simulate(client, mode):
    body = {"guest": "ana@example.com", "mode": mode}
    assert (await client.put("/simulation", json=body)).status_code == 200


async def test_message_is_stored_and_acknowledged(client):
    response = await client.post("/notifications", json=MESSAGE)

    assert (response.status_code, response.json()) == (200, ACK)
    assert (await client.get("/inbox")).json() == [MESSAGE]


async def test_concurrent_duplicates_are_all_acknowledged_but_stored_once(client):
    responses = await asyncio.gather(
        *(client.post("/notifications", json=MESSAGE) for _ in range(10))
    )

    assert [r.json() for r in responses] == [ACK] * 10
    assert (await client.get("/inbox")).json() == [MESSAGE]


async def test_lost_ack_stores_the_message_and_the_retry_is_acknowledged(client):
    await simulate(client, "lose_ack_once")

    first = await client.post("/notifications", json=MESSAGE)
    inbox_after_first = (await client.get("/inbox")).json()
    retry = await client.post("/notifications", json=MESSAGE)

    assert first.status_code == 504
    assert "acknowledged" not in first.json()
    assert inbox_after_first == [MESSAGE]
    assert (retry.status_code, retry.json()) == (200, ACK)
    assert (await client.get("/inbox")).json() == [MESSAGE]


async def test_offline_guest_receives_nothing_while_others_do(client):
    other = MESSAGE | {"guest": "ben@example.com", "confirmationCode": "bbbbb"}
    await simulate(client, "offline")

    assert (await client.post("/notifications", json=MESSAGE)).status_code == 503
    assert (await client.post("/notifications", json=other)).status_code == 200
    assert (await client.get("/inbox")).json() == [other]

    await simulate(client, "online")
    assert (await client.post("/notifications", json=MESSAGE)).status_code == 200


async def test_duplicate_is_still_recognized_after_a_restart(client, path):
    await client.post("/notifications", json=MESSAGE)

    async with connect(path) as restarted:
        assert (await restarted.post("/notifications", json=MESSAGE)).json() == ACK
        assert (await restarted.get("/inbox")).json() == [MESSAGE]


@pytest.mark.parametrize(
    "difference", [{"reservationId": "R999"}, {"guest": "ben@example.com"}]
)
async def test_reused_code_for_a_different_message_is_not_acknowledged(
    client, difference
):
    await client.post("/notifications", json=MESSAGE)

    response = await client.post("/notifications", json=MESSAGE | difference)

    assert response.status_code == 409
    assert "acknowledged" not in response.json()
    assert (await client.get("/inbox")).json() == [MESSAGE]


async def test_invalid_message_is_rejected_and_not_stored(client):
    invalid = MESSAGE | {"confirmationCode": "too-long"}

    assert (await client.post("/notifications", json=invalid)).status_code == 422
    assert (await client.get("/inbox")).json() == []
