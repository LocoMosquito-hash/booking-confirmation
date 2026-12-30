"""Check the main delivery scenarios against both running services, using only their HTTP APIs."""

import sys
import time
from collections.abc import Callable
from uuid import uuid4

import httpx

BOOKING_URL = "http://127.0.0.1:3000"
GUEST_URL = "http://127.0.0.1:3001"
WAIT_SECONDS = 10

http = httpx.Client(timeout=5, trust_env=False)


class ScenarioFailed(Exception):
    pass


def step(text: str) -> None:
    print(f"      {text}", flush=True)


def check(passed: bool, expectation: str) -> None:
    if not passed:
        raise ScenarioFailed(f"expected {expectation}")


def wait_until(condition: Callable[[], bool], expectation: str) -> None:
    deadline = time.monotonic() + WAIT_SECONDS
    while not condition():
        check(time.monotonic() < deadline, f"{expectation} within {WAIT_SECONDS}s")
        time.sleep(0.1)


def get(url: str):
    return http.get(url).raise_for_status().json()


def stat(name: str) -> int:
    return get(f"{BOOKING_URL}/operations/stats")[name]


def new_booking() -> dict[str, str]:
    run = uuid4().hex[:12]
    return {"reservationId": f"DEMO-{run}", "guest": f"{run}@demo.example"}


def submit(booking: dict[str, str]) -> None:
    response = http.post(f"{BOOKING_URL}/bookings", json=booking)
    check(response.status_code == 202, f"202, got {response.status_code}")


def simulate(booking: dict[str, str], mode: str) -> None:
    body = {"guest": booking["guest"], "mode": mode}
    http.put(f"{GUEST_URL}/simulation", json=body).raise_for_status()


def inbox(booking: dict[str, str]) -> list[dict[str, str]]:
    return [m for m in get(f"{GUEST_URL}/inbox") if m["guest"] == booking["guest"]]


def wait_for_failed_attempt(failed_before: int) -> None:
    wait_until(
        lambda: stat("pendingAfterFailure") > failed_before,
        "a pending delivery with a failed attempt",
    )


def wait_for_acknowledgement(booking: dict[str, str]) -> None:
    wait_until(lambda: inbox(booking), "a message in the inbox")
    code = inbox(booking)[0]["confirmationCode"]
    acknowledged = booking | {"deliveryStatus": "acknowledged"}
    wait_until(
        lambda: get(f"{BOOKING_URL}/{code}") == acknowledged,
        "an acknowledged booking with the submitted details",
    )


def check_single_inbox_entry(booking: dict[str, str]) -> None:
    entries = len(inbox(booking))
    step(f"Inbox entries: {entries}")
    check(entries == 1, "1 inbox entry")


def normal_delivery() -> None:
    booking = new_booking()
    submit(booking)
    step("Booking accepted")
    wait_for_acknowledgement(booking)
    step("Confirmation acknowledged")
    check_single_inbox_entry(booking)


def guest_offline() -> None:
    booking = new_booking()
    failed_before = stat("pendingAfterFailure")
    simulate(booking, "offline")
    try:
        submit(booking)
        step("Booking accepted")
        wait_for_failed_attempt(failed_before)
        check(not inbox(booking), "an empty inbox while the guest is offline")
        step("Delivery remains pending")
    finally:
        # Even on failure, or the service would retry this guest forever.
        simulate(booking, "online")
    step("Guest restored")
    wait_for_acknowledgement(booking)
    step("Confirmation acknowledged")


def lost_acknowledgement() -> None:
    booking = new_booking()
    failed_before = stat("pendingAfterFailure")
    simulate(booking, "lose_ack_once")
    submit(booking)
    wait_until(lambda: inbox(booking), "a message in the inbox")
    step("First delivery processed")
    wait_for_failed_attempt(failed_before)
    step("Acknowledgement lost")
    wait_for_acknowledgement(booking)
    step("Delivery retried")
    check_single_inbox_entry(booking)


def duplicate_booking() -> None:
    booking = new_booking()
    total_before = stat("totalBookings")
    submit(booking)
    step("Original booking accepted")
    submit(booking)
    step("Duplicate request accepted")
    created = stat("totalBookings") - total_before
    step(f"Unique bookings created: {created}")
    check(created == 1, "1 new booking")
    wait_for_acknowledgement(booking)
    check_single_inbox_entry(booking)


SCENARIOS = {
    "Normal delivery": normal_delivery,
    "Guest temporarily offline": guest_offline,
    "Lost acknowledgement": lost_acknowledgement,
    "Duplicate booking submission": duplicate_booking,
}


def main() -> int:
    print("Booking Confirmation Delivery — Reliability Demo\n")
    passed = 0
    for number, (title, scenario) in enumerate(SCENARIOS.items(), start=1):
        print(f"[{number}/{len(SCENARIOS)}] {title}")
        try:
            scenario()
        except httpx.ConnectError as error:
            step(f"FAIL: nothing is listening at {error.request.url}")
            print("\nStart both services first, as described in the README.")
            return 1
        except (ScenarioFailed, httpx.HTTPError) as error:
            step(f"FAIL: {error}")
        else:
            step("PASS")
            passed += 1
        print()

    if passed < len(SCENARIOS):
        print(f"{len(SCENARIOS) - passed} of {len(SCENARIOS)} scenarios failed.")
        return 1
    print(f"{passed} scenarios passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
