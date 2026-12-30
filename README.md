# Booking Confirmation Delivery

Work in progress. So far: project setup, the booking record, code generation and retry timing.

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
- Failed deliveries are retried after 1, 2, 4, 8, 16, then every 30 seconds, with no attempt limit.

## NOT BUILT

To be completed.

## AI LOG

- **ChatGPT**: requirements analysis, design discussion and the project instructions in `CLAUDE.md`.
- **Claude Code**: project setup, domain module and its tests.

## TIME SPENT

| Activity | Time |
|---|---|
| Requirements, architecture and design | 40 min (approx.) |
| Implementation, testing and documentation | To be recorded |
