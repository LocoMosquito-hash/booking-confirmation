# Booking Confirmation Delivery

Work in progress. So far: project setup, the booking record, code generation, retry timing and
JSON storage.

## HOW TO RUN

Requires Python 3.12 or later.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest -q
python -m ruff check .
```

## ASSUMPTIONS

- Codes use lowercase letters and digits (36^5, about 60 million combinations).
- A reservation ID identifies one booking. Repeating it with the same guest returns the existing
  booking. Repeating it with a different guest is a conflict.
- Failed deliveries are retried after 1, 2, 4, 8, 16, then every 30 seconds, with no attempt limit.
- Each booking and its delivery state are saved together in one JSON file, which is replaced
  atomically. Pending deliveries are therefore still there after a restart.
- One server process owns the file. The lock that prevents lost updates and duplicate codes does
  not work across processes.

## NOT BUILT

- Storage for large volumes: every operation reads the whole file. A database would replace it.
- Automatic repair of a corrupt data file: the service reports an error and leaves the file as is.

## AI LOG

- **ChatGPT**: requirements analysis, design discussion and the project instructions in `CLAUDE.md`.
- **Claude Code**: project setup, domain module, JSON storage and their tests. Checked with pytest
  and Ruff.

## TIME SPENT

Claude Code's working time comes from the system clock, except where marked as an estimate. Review
time is an estimate of the time spent reading the conversation and the changes.

| Activity | Claude Code | Review | Total |
|---|---|---|---|
| Requirements, architecture and design | | | 40 min (approx.) |
| Step 1: setup and domain | 5 min (estimate) | 10 min | 15 min |
| Step 2: JSON storage | 2 min | 15 min | 17 min |
| **Running total** | | | **72 min** |
