# Booking Confirmation Delivery

Accepts a booking, stores it with a random confirmation code, and delivers the code to a simulated
guest through a separate channel. Delivery is retried until the guest acknowledges it, and the guest
never sees the same confirmation twice, even when an acknowledgement is lost.

- `app/`: the booking service, with its API, JSON storage and background delivery worker
- `guest/`: the guest simulator, a separate service that keeps the guests' inbox

```mermaid
flowchart TD
    C["Booking client"]

    subgraph Booking["Booking service · Port 3000"]
        API["FastAPI endpoints"]
        R["Async JSON repository"]
        W["Background delivery worker"]
        H["HTTPX client"]
    end

    subgraph Guest["Guest simulator · Port 3001"]
        N["Notification endpoint"]
        D["Deduplication"]
        I["Persistent inbox"]
        S["Failure simulation"]
        N --> D
        D --> I
        S --> N
    end

    C -->|"POST /bookings"| API
    C -->|"GET /{code}"| API
    API <--> R
    R -->|"Due deliveries"| W
    W --> H
    H -->|"POST /notifications, retried until acknowledged"| N
    N -->|"Acknowledgement, only after storing"| H
    W -->|"Update delivery state"| R
    R <--> F[("bookings.json")]
    I <--> G[("inbox.json")]
```

### Additional and enhanced features

- **Reliability demo**: one command checks four delivery scenarios against the running services.
- **Docker setup**: one command starts both services, each with its own persistent volume.
- **Delivery statistics**: `GET /operations/stats` counts pending, acknowledged and retried ones.
- **Delivery visibility**: booking lookups include the delivery status, and every attempt is logged.
- **Failure simulation**: any guest can go offline or lose an acknowledgement on demand.
- **Restart recovery**: pending confirmations survive a restart and are retried automatically.
- **Persistent deduplication**: the guest's inbox survives a restart, so it still recognizes
  confirmations it already received.
- **Idempotent booking creation**: repeating a request reuses the original booking. The same
  reservation with a different guest returns 409.
- **Capped retry backoff**: delays grow from 1 to 30 seconds, with no attempt limit.
- **Concurrent delivery**: up to ten deliveries are attempted at the same time.
- **Atomic persistence**: an interrupted write never damages bookings or messages already stored.
- **Automated tests**: they cover normal delivery, concurrent requests, code collisions, lost
  acknowledgements, connection failures, retry timing and recovery after a restart.
- **Continuous integration**: GitHub Actions runs the tests and Ruff on every push.

## HOW TO RUN

Run the services with Docker or directly with Python. Both ways use ports 3000 and 3001, so stop one
before starting the other.

### With Docker

Requires Docker with Compose. This builds and starts both services:

```bash
docker compose up --build -d
docker compose logs -f booking   # delivery attempts, Ctrl+C to stop watching
```

All the `curl` commands below work the same way, including the lost acknowledgement. To see a
delivery wait for a guest that is really down, run `docker compose stop guest`, submit a booking,
then run `docker compose start guest`.

Each service keeps its data in its own named volume. `docker compose down` removes the containers
but keeps the data. `docker compose down -v` also deletes all bookings and inbox messages.

### With Python

Requires Python 3.12 or later.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest -q
python -m ruff check .
```

Each service runs in its own terminal. In every new terminal, run `source .venv/bin/activate`
first.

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

`curl localhost:3000/operations/stats` shows delivery totals: how many bookings are pending or
acknowledged, how many pending ones have already failed, and how many attempts were needed.

Start the guest simulator, also with a single worker:

```bash
python -m uvicorn guest.main:app --port 3001
```

The booking service looks for the simulator at `http://127.0.0.1:3001`. Set the `GUEST_URL`
environment variable to use another address, as `compose.yaml` does.

- `curl localhost:3001/inbox` shows every message the simulated guests have received.
- `PUT /simulation` sets how one guest behaves: `online` (the default), `offline`, or
  `lose_ack_once`, which stores the next message but loses its acknowledgement.

### Reliability demo

With both services running, check four scenarios in a few seconds: normal delivery, an offline
guest, a lost acknowledgement and a duplicate booking.

```bash
python scripts/demo.py
```

It uses only the HTTP endpoints, with new guests and reservations on every run, and exits with a
nonzero status if a scenario fails. Run it without other bookings in progress, because it compares
the totals in `/operations/stats`. Its bookings and messages stay in the stored data. It also works
with the services in Docker, but the script itself needs the Python setup above.

### Reproduce a lost acknowledgement

To see that scenario step by step, with both services running, tell the guest to lose its next
acknowledgement, then book:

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

To repeat the demo, use a new `reservationId`: a reservation that already exists is not delivered
again. To start from scratch, stop both services and delete the `data/` folder, or run
`docker compose down -v` with Docker.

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
- If a code arrives with a different reservation or guest, the simulator answers 409 instead of
  acknowledging it. This should only happen if `data/bookings.json` is deleted without the inbox.
  The delivery then stays pending and keeps failing in the log, because its code never changes.
- The inbox is saved to a file, so duplicates are still recognized after a restart. Deleting that
  file ends this guarantee.
- Each booking and its delivery state are saved together in one JSON file, which is replaced
  atomically. Pending deliveries are therefore still there after a restart.
- `GET /operations/stats` is calculated from the stored bookings on each request. It counts saved
  attempts only, so an attempt interrupted by a crash or a failed save is missing from the totals.
  `additionalAttempts` counts every attempt after the first one of each booking.
- One server process owns the file. The lock that prevents lost updates and duplicate codes does
  not work across processes.

## NOT BUILT

- Message broker (Kafka, RabbitMQ): the stored bookings are the queue. A broker would add
  infrastructure, and lost acknowledgements would still need handling at the guest.
- Independent delivery scheduling: due deliveries run in batches, up to 10 at a time. Hanging guests
  can delay new deliveries by a 2-second timeout, or longer if more than 10 hang at once.
- Hiding codes from access logs: `GET /{code}` puts the code in the URL, which the server logs.
- Saved simulation modes: restarting the guest simulator sets every guest back to `online`.
- Authentication: anyone who has a code can read that booking, and anyone who can reach the service
  can read the delivery totals. They contain no codes, reservations or guests.
- Statistics over time: the totals describe the current state only, with no history or rates.
- Locked dependency versions: `pyproject.toml` sets minimum versions, so a later install or image
  build can pick up newer releases.
- Storage for large volumes: every operation reads the whole file. A database would replace it.
- Automatic repair of a corrupt data file: the service reports an error and leaves the file as is.

## AI LOG

- **ChatGPT**: requirements analysis, design discussion and the project instructions in `CLAUDE.md`.
  It also reviewed the finished code and reported five problems: three bugs (a code that could not
  be looked up, and two acknowledgement checks that were too loose) and two unreliable tests.
  It later suggested the list of additional and enhanced features in this README.
- **Claude Code**: project setup, domain module, JSON storage, endpoints, guest simulator, delivery
  worker, delivery statistics and their tests, and the demo script. Checked with pytest, Ruff and
  live runs of both services, including a lost acknowledgement, a frozen guest service and a killed
  booking service. The demo was also run against deliberately broken copies to confirm it fails.
  Wrote the Docker setup with the Docker Skills plugin, and checked in real containers a lost
  acknowledgement, a stopped guest, a restart with a pending delivery and recreated containers.
  Wrote the GitHub Actions workflow and ran its steps locally.
  Also followed this README from a clean clone, and confirmed that the tests fail when bugs are
  added on purpose. Reproduced each problem from the ChatGPT review before fixing it.

## TIME SPENT

The work was completed across several sessions, with breaks in between. The figures below reflect cumulative working time, excluding personal breaks, which explains the longer time span between Git commits.
Claude Code's execution time was measured using the system clock, except where marked as an estimate. My review time includes reading and evaluating generated code, running tests, providing feedback and refining prompts.

| Activity | Claude Code | Review | Total |
|---|---|---|---|
| Requirements, architecture and design | | | 40 min (approx.) |
| Step 1: setup and domain | 5 min (estimate) | 10 min | 15 min |
| Step 2: JSON storage | 2 min | 15 min | 17 min |
| Step 3: endpoints | 2 min | 10 min | 12 min |
| Step 4: guest simulator | 2 min | 10 min | 12 min |
| Step 5: delivery and retries | 2 min | 15 min | 17 min |
| Final check | 3 min | 10 min | 13 min |
| Code review and five fixes | 5 min | 15 min | 20 min |
| Extra: delivery statistics | 2 min | 5 min | 7 min |
| Extra: reliability demo | 4 min | 13 min | 17 min |
| Extra: Docker setup | 3 min | 12 min | 15 min |
| Commits and clean-clone check | 3 min | 2 min | 5 min |
| Extra: CI workflow | 2 min | 3 min | 5 min |
| **Running total** | | | **195 min** |
