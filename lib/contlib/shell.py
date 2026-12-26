"""Running a shell command that can always be stopped, with everything it started."""
from __future__ import annotations

import contextlib
import os
import signal
import subprocess
from pathlib import Path
from typing import IO


def run(cmd: str, cwd: Path, timeout: float, output: IO | int = subprocess.DEVNULL) -> int | None:
    """Run `cmd` through /bin/sh and return its exit value, or None if it ran out of time."""
    # No pipes, and a process group of its own: a command that hangs can be killed with
    # everything it started, and never holds up the wait.
    process = subprocess.Popen(
        ["/bin/sh", "-c", cmd],
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=output,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    try:
        return process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        return None
    finally:
        if process.returncode is None:  # timed out or interrupted
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
