"""Append each script run to its named log in the repository logs folder."""

from __future__ import annotations

import atexit
import json
import logging
import re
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


def _load_period_config(repo_root: Path) -> dict:
    """Read the same default periods and top-level product overrides as paths.py."""
    default_path = repo_root / "config_default.json"
    user_path = repo_root / "config.json"
    with default_path.open("r", encoding="utf-8") as config_file:
        config = json.load(config_file)
    if not user_path.exists():
        return config

    with user_path.open("r", encoding="utf-8") as config_file:
        user_config = json.load(config_file)
    default_periods = config.get("periods", {})
    user_periods = user_config.get("periods", {})
    config.update(user_config)
    if isinstance(default_periods, dict) and isinstance(user_periods, dict):
        merged_periods = dict(default_periods)
        for product, product_values in user_periods.items():
            if isinstance(merged_periods.get(product), dict) and isinstance(product_values, dict):
                merged_product = dict(merged_periods[product])
                merged_product.update(product_values)
                merged_periods[product] = merged_product
            else:
                merged_periods[product] = product_values
        config["periods"] = merged_periods
    return config


def _configured_period_lines(repo_root: Path) -> list[str]:
    """List configured date and calendar-year values without unrelated settings."""
    try:
        periods = _load_period_config(repo_root).get("periods", {})
    except (OSError, json.JSONDecodeError) as error:
        return [f"Configured date/year values: unavailable ({error})"]

    if not isinstance(periods, dict):
        return ["Configured date/year values: none found"]

    groups: dict[str, list[str]] = {}

    def visit(value: object, path: str) -> None:
        if not isinstance(value, dict):
            return
        fields: list[str] = []
        for key, child in value.items():
            normalized_key = key.lower()
            is_date_or_year = (
                normalized_key == "date"
                or normalized_key.endswith("_date")
                or normalized_key == "year"
                or normalized_key.endswith("_year")
            )
            if is_date_or_year:
                fields.append(f"{key}={child}")
            elif normalized_key == "clip_period":
                fields.append(f"{key}={child}")
            elif isinstance(child, dict):
                visit(child, f"{path}.{key}")
        if fields:
            groups.setdefault(path, []).extend(fields)

    visit(periods, "periods")
    if not groups:
        return ["Configured date/year values: none found"]
    lines = ["Configured date/year values:"]
    lines.extend(f"  {path}: {', '.join(fields)}" for path, fields in groups.items())
    return lines


def _cli_period_lines(arguments: list[str]) -> list[str]:
    """Capture command-line flags that specify dates, years, or periods."""
    lines: list[str] = []
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        if not argument.startswith("-"):
            index += 1
            continue
        option, separator, inline_value = argument.partition("=")
        if re.search(r"date|year|period", option, re.IGNORECASE) is None:
            index += 1
            continue

        values = [inline_value] if separator else []
        next_index = index + 1
        while not separator and next_index < len(arguments) and not arguments[next_index].startswith("-") and len(values) < 2:
            values.append(arguments[next_index])
            next_index += 1
        rendered_value = " ".join(values) if values else "<provided>"
        lines.append(f"  {option}: {rendered_value}")
        index = next_index if not separator and values else index + 1
    return lines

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
    log_file.write("Command-line date/year arguments:" + "\n")
    cli_period_lines = _cli_period_lines(sys.argv[1:])
    if cli_period_lines:
        for line in cli_period_lines:
            log_file.write(line + "\n")
    else:
        log_file.write("  none\n")
    for line in _configured_period_lines(repo_root):
        log_file.write(line + "\n")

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
