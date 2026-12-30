# Booking Confirmation Delivery

Work in progress. So far: project setup, the booking record, code generation, retry timing,
JSON storage and the booking endpoints. Confirmations are not delivered yet.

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

The response leaves the code out on purpose. Until delivery is built, read it from
`data/bookings.json`, then retrieve the booking with `curl localhost:3000/<code>`.
Interactive API docs are at <http://localhost:3000/docs>.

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
- Each booking and its delivery state are saved together in one JSON file, which is replaced
  atomically. Pending deliveries are therefore still there after a restart.
- One server process owns the file. The lock that prevents lost updates and duplicate codes does
  not work across processes.

## NOT BUILT

- Authentication: anyone who has a code can read that booking.
- Storage for large volumes: every operation reads the whole file. A database would replace it.
- Automatic repair of a corrupt data file: the service reports an error and leaves the file as is.

## AI LOG

- **ChatGPT**: requirements analysis, design discussion and the project instructions in `CLAUDE.md`.
- **Claude Code**: project setup, domain module, JSON storage, endpoints and their tests. Checked
  with pytest, Ruff and requests to a running server.

## TIME SPENT

Claude Code's working time comes from the system clock, except where marked as an estimate. Review
time is an estimate of the time spent reading the conversation and the changes.

| Activity | Claude Code | Review | Total |
|---|---|---|---|
| Requirements, architecture and design | | | 40 min (approx.) |
| Step 1: setup and domain | 5 min (estimate) | 10 min | 15 min |
| Step 2: JSON storage | 2 min | 15 min | 17 min |
| Step 3: endpoints | 2 min | 10 min | 12 min |
| **Running total** | | | **84 min** |
