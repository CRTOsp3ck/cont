"""Running a shell command that can always be stopped, with everything it started."""
from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import threading
from pathlib import Path
from typing import IO, Iterator


@contextlib.contextmanager
def _stop_signals_raise() -> Iterator[None]:
    """Turn SIGTERM and SIGHUP into SystemExit, so that cleanup runs before the process ends.

    Their default action would end this process at once and leave the command, which
    has a process group of its own, running. A signal that is ignored stays ignored.
    """
    previous: dict = {}

    def stop(signum: int, frame: object) -> None:
        for number in previous:  # a second signal must not cut the cleanup short
            signal.signal(number, signal.SIG_IGN)
        raise SystemExit(128 + signum)

    if threading.current_thread() is threading.main_thread():  # only it may set handlers
        for number in (signal.SIGTERM, signal.SIGHUP):
            if signal.getsignal(number) == signal.SIG_DFL:
                previous[number] = signal.signal(number, stop)
    try:
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


def run(cmd: str, cwd: Path, timeout: float, output: IO | int = subprocess.DEVNULL) -> int | None:
    """Run `cmd` through /bin/sh and return its exit value, or None if it ran out of time."""
    with _stop_signals_raise():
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
