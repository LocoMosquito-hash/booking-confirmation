# Booking Confirmation Delivery

Build a small Python service that accepts a booking and reliably delivers its
confirmation to a simulated guest. The key demonstration is a lost acknowledgement.
The server retries, the guest sees one inbox entry, and retries stop after a valid ACK.

## Working agreement

- The challenge allows **four hours of actual work** within a 48-hour submission
  window. Count prior planning, coding, testing, review and documentation. Use the
  candidate's actual time record. Never assume four hours remain or invent a total.
- Inspect the repository first. Follow the requested scope and preserve existing
  edits. Work in small, runnable increments. Briefly explain important decisions,
  tests run, failures and remaining limitations so the candidate can defend the code.
- Keep the README current as you work. Reserve time for a clean setup check.
  Skip extras before cutting core behavior, the lost-ACK test or documentation.
- Keep work local. Leave publication, pushing and submission to the candidate
  unless explicitly instructed. Exclude secrets, runtime data, private correspondence,
  the challenge PDF, virtual environments and caches from version control.

## Required behavior

- Accept a booking via `POST /bookings`. Generate a random five-character
  alphanumeric code unique across bookings. Persist the code and booking together.
  Keep the code out of the POST response, including headers.
- Serve `GET /{code}` as JSON containing the corresponding booking details.
- Use asynchronous reads and writes. No databases, including SQLite. The brief
  permits files or memory.
- Deliver separately from the booking request. Simulate the channel and guest
  locally. Never contact a real guest, email provider or external delivery service.
- Retain unacknowledged confirmations and keep retrying until acknowledged.
  Prevent duplicate guest-visible confirmations even when an ACK is lost.

## Project decisions and assumptions

- Use Python 3.12, FastAPI, Pydantic, Uvicorn, asyncio, HTTPX, pytest and
  pytest-asyncio. Declare dependencies in `pyproject.toml`. Prefer typed, small
  functions, snake_case internally and camelCase in JSON. Use Ruff for linting.
- Example input is `{"reservationId":"R123","guest":"ana@example.com"}`.
  Require two nonblank strings. Treat guest as a simulated address. A guest may
  have many reservations. Use a fixed local simulator URL, never a user-supplied URL.
- Return 202 after storing the booking and pending delivery, without waiting for
  the guest. Replaying the same reservation and guest returns 202 without adding
  a delivery. A different guest for that reservation returns 409. Invalid input
  returns 422. GET works before acknowledgement and returns 404 for unknown codes.
- Use `secrets.choice` over lowercase ASCII letters and digits. Check availability
  and insert under the same lock. Regenerate on collision. Keep the same code
  across retries. Never reuse a stored code.
- Keep HTTP routes thin. Separate booking and delivery logic from storage and
  HTTP calls. Inject the repository and delivery client for testing. Keep scheduling
  separate from one delivery attempt. Combine small modules when useful.

## Delivery and recovery

1. Use a single Uvicorn process per app. Prefer a small JSON file per service.
   Store booking and pending state in one atomic update. Serialize read-modify-write
   operations with an asyncio lock. Offload blocking file I/O with `asyncio.to_thread`.
   Write to a temporary file in the same directory and replace atomically.
2. Pending records are the delivery queue. One worker managed by FastAPI lifespan
   finds due records, including on startup. Use UTC timestamps, bounded concurrency,
   a shared HTTPX AsyncClient and finite timeouts. Keep locks out of network calls.
   Avoid overlapping attempts for the same code. Shut down the worker and client cleanly.
3. Send `reservationId`, `guest` and `confirmationCode` to the guest application's
   `POST /notifications`. The apps communicate only over the delivery protocol.
4. Define receipt as insertion into the guest inbox. Atomically insert once per
   confirmation code, then acknowledge every valid attempt, including duplicates.
   Persist the inbox to retain deduplication across restarts. Expose `GET /inbox`
   on the simulator so reviewers can inspect the result.
5. Only a successful HTTP response with `acknowledged: true` and the matching
   `confirmationCode` ends retries. On a timeout, connection error, failed response
   or malformed or mismatched ACK, keep the record pending. Schedule retries after
   1, 2, 4, 8, 16, then 30 seconds repeatedly. Cap the delay, never the attempt count.
6. Document the limits. Eventual delivery assumes service recovery and a working
   return path for ACKs. Duplicate suppression depends on retained inbox state.
   If using memory, document exactly which guarantees end on restart.

## Verification priorities

- First build a working POST, GET and normal delivery. Then exercise failures.
  Run targeted tests as you go and finish with `python -m pytest -q` and
  `python -m ruff check .` when available. Report actual results.
- **Lost ACK** — record the first message in the guest inbox, then suppress its
  ACK once. Retry the same code. Assert two attempts, one inbox entry, a matching
  ACK and no further delivery when the next worker cycle runs.
- Test an offline guest coming back online while another guest receives a message.
  Test mismatched ACKs, code collisions, concurrent requests, duplicate reservations,
  invalid input, unknown codes and absence of the code in POST responses.
- Use temporary storage and controllable time to avoid real backoff sleeps. For
  file storage, recreate services from disk and verify recovery and deduplication.
- Prefer a reproducible local failure demo over optional Docker, CI or UI work.
  Skip Kafka, Redis and external brokers.

## README deliverable

Use these exact headings. Keep claims consistent with the implementation.

- `HOW TO RUN` — setup, start both apps, run tests, submit a sample booking,
  inspect the inbox, retrieve the booking and reproduce a lost ACK.
- `ASSUMPTIONS` — input and replay rules, receipt definition, retry guarantees,
  storage lifetime and single-process scope.
- `NOT BUILT` — actual omissions, trade-offs and known limitations.
- `AI LOG` — credit ChatGPT for planning, design discussion and these instructions.
  Summarize Claude Code's actual contributions and the checks performed. Only claim
  human review or decisions the candidate confirms.
- `TIME SPENT` — record the candidate's actual elapsed working time, including
  prior planning. Flag missing figures for the candidate before submission.
