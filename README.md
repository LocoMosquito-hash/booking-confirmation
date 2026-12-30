# Booking Confirmation Delivery

Accepts a booking, stores it with a random confirmation code, and delivers the code to a simulated
guest through a separate channel. Delivery is retried until the guest acknowledges it, and the guest
never sees the same confirmation twice, even when an acknowledgement is lost.

- `app/`: the booking service, with its API, JSON storage and background delivery worker
- `guest/`: the guest simulator, a separate service that keeps the guests' inbox

## HOW TO RUN

Requires Python 3.12 or later.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest -q
python -m ruff check .
```

Start the booking service, with a single worker:

```bash
python -m uvicorn app.main:app --port 3000
```

Submit a booking from another terminal:

```bash
curl -i -X POST localhost:3000/bookings \
  -H 'content-type: application/json' \
  -d '{"reservationId": "R123", "guest": "ana@example.com"}'
```

The response leaves the code out on purpose: the guest receives it in their inbox (see below).
Then retrieve the booking with `curl localhost:3000/<code>`.
Interactive API docs are at <http://localhost:3000/docs>.

Start the guest simulator in its own terminal, also with a single worker:

```bash
python -m uvicorn guest.main:app --port 3001
```

- `curl localhost:3001/inbox` shows every message the simulated guests have received.
- `PUT /simulation` sets how one guest behaves: `online` (the default), `offline`, or
  `lose_ack_once`, which stores the next message but loses its acknowledgement.

### Reproduce a lost acknowledgement

With both services running, tell the guest to lose its next acknowledgement, then book:

```bash
curl -X PUT localhost:3001/simulation \
  -H 'content-type: application/json' \
  -d '{"guest": "ana@example.com", "mode": "lose_ack_once"}'
curl -X POST localhost:3000/bookings \
  -H 'content-type: application/json' \
  -d '{"reservationId": "R200", "guest": "ana@example.com"}'
sleep 3
curl localhost:3001/inbox
```

The booking service logs two attempts, and the inbox has a single entry for `R200`:

```text
Delivery of 'R200', attempt 1: failed (HTTP 504), retrying in 1s
Delivery of 'R200', attempt 2: acknowledged
```

## ASSUMPTIONS

- Codes use lowercase letters and digits (36^5, about 60 million combinations).
- A reservation ID identifies one booking. Repeating it with the same guest is accepted
  again without creating anything. Repeating it with a different guest returns 409.
- Both fields are required, nonblank strings. Surrounding spaces are removed. `guest` is a
  simulated address, so its format is not checked. Invalid input returns 422.
- `POST /bookings` returns 202 once the booking is stored, without waiting for the guest.
- `GET /{code}` works before the guest acknowledges, and its `deliveryStatus` field shows
  `pending` or `acknowledged`. Unknown codes return 404.
- Failed deliveries are retried after 1, 2, 4, 8, 16, then every 30 seconds, with no attempt limit.
  Eventual delivery assumes the guest comes back online and its acknowledgement can get through.
- Only a successful response with `acknowledged: true` and the matching code ends the retries.
  Errors, timeouts (2 seconds) and invalid acknowledgements leave the delivery pending.
- Confirmations for different bookings can arrive in any order.
- The delivery channel is a simulated webhook: `POST /notifications` on the guest simulator. The
  acknowledgement is its response, which must repeat the confirmation code.
- A guest has received a confirmation once it is in their inbox. The same confirmation may be sent
  more than once, but the guest stores each code only once and acknowledges every copy.
- The inbox is saved to a file, so duplicates are still recognized after a restart. Deleting that
  file ends this guarantee.
- Each booking and its delivery state are saved together in one JSON file, which is replaced
  atomically. Pending deliveries are therefore still there after a restart.
- One server process owns the file. The lock that prevents lost updates and duplicate codes does
  not work across processes.

## NOT BUILT

- Message broker (Kafka, RabbitMQ): the stored bookings are the queue. A broker would add
  infrastructure, and lost acknowledgements would still need handling at the guest.
- Independent delivery scheduling: due deliveries run in batches, up to 10 at a time. Hanging guests
  can delay new deliveries by a 2-second timeout, or longer if more than 10 hang at once.
- Hiding codes from access logs: `GET /{code}` puts the code in the URL, which the server logs.
- Saved simulation modes: restarting the guest simulator sets every guest back to `online`.
- Authentication: anyone who has a code can read that booking.
- Storage for large volumes: every operation reads the whole file. A database would replace it.
- Automatic repair of a corrupt data file: the service reports an error and leaves the file as is.

## AI LOG

- **ChatGPT**: requirements analysis, design discussion and the project instructions in `CLAUDE.md`.
- **Claude Code**: project setup, domain module, JSON storage, endpoints, guest simulator, delivery
  worker and their tests. Checked with pytest, Ruff and live runs of both services, including a lost
  acknowledgement, a frozen guest service and a killed booking service.

## TIME SPENT

Claude Code's working time comes from the system clock, except where marked as an estimate. Review
time is an estimate of the time spent reading the conversation and the changes.

| Activity | Claude Code | Review | Total |
|---|---|---|---|
| Requirements, architecture and design | | | 40 min (approx.) |
| Step 1: setup and domain | 5 min (estimate) | 10 min | 15 min |
| Step 2: JSON storage | 2 min | 15 min | 17 min |
| Step 3: endpoints | 2 min | 10 min | 12 min |
| Step 4: guest simulator | 2 min | 10 min | 12 min |
| Step 5: delivery and retries | 2 min | 15 min | 17 min |
| **Running total** | | | **113 min** |
