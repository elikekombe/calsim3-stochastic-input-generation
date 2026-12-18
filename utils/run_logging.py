"""Append each script run to its named log in the repository logs folder."""

from __future__ import annotations

import atexit
import logging
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import TextIO


class _Tee:
    """Write terminal output to both the original stream and the run log."""

    def __init__(self, terminal: TextIO, log_file: TextIO) -> None:
        self._terminal = terminal
        self._log_file = log_file
        self._lock = threading.Lock()

    def write(self, text: str) -> int:
        with self._lock:
            self._terminal.write(text)
            self._log_file.write(text)
        return len(text)

    def flush(self) -> None:
        with self._lock:
            self._terminal.flush()
            self._log_file.flush()

    def isatty(self) -> bool:
        return self._terminal.isatty()

    @property
    def encoding(self) -> str | None:
        return self._terminal.encoding

    def __getattr__(self, name: str):
        return getattr(self._terminal, name)


def start_run_logging(script_file: str | Path) -> Path:
    """Append this script run to its named log under the repository logs folder."""
    script_path = Path(script_file).resolve()
    repo_root = next(
        parent for parent in script_path.parents if (parent / ".git").exists()
    )
    logs_dir = repo_root / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    log_path = logs_dir / f"{script_path.stem}.log"
    log_file = log_path.open("a", encoding="utf-8", buffering=1)
    original_stdout = sys.stdout
    original_stderr = sys.stderr

    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    file_handler.setFormatter(formatter)
    root_logger = logging.getLogger()
    if not root_logger.handlers:
        console_handler = logging.StreamHandler(original_stderr)
        console_handler.setFormatter(formatter)
        root_logger.addHandler(console_handler)
        root_logger.setLevel(logging.INFO)
    root_logger.addHandler(file_handler)

    sys.stdout = _Tee(original_stdout, log_file)
    sys.stderr = _Tee(original_stderr, log_file)
    log_file.write(
        f"Started {script_path.relative_to(repo_root)} at "
        f"{datetime.now().astimezone().isoformat()}\n"
    )

    def finish() -> None:
        # Restore terminal streams before closing the log they forward to.
        sys.stdout = original_stdout
        sys.stderr = original_stderr
        log_file.write(f"Run ended at {datetime.now().astimezone().isoformat()}\n")
        log_file.flush()
        root_logger.removeHandler(file_handler)
        file_handler.flush()
        file_handler.close()
        log_file.close()

    atexit.register(finish)
    return log_path
