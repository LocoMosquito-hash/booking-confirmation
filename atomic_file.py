"""The only code both services share. They otherwise communicate over HTTP."""

import os
from pathlib import Path


def write_atomic(path: Path, data: bytes) -> None:
    """Replace the file in one step, so a crash leaves the old or the new content."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # Same directory as the target, because os.replace is only atomic within a filesystem.
    temporary = path.with_suffix(".tmp")
    with temporary.open("wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temporary, path)
