"""
Centralized path resolver for data directories.

Reads the data root from ``config.json`` (user-local, git-ignored) at the repo
root, falling back to ``config_default.json`` (tracked) when the user file is
absent.  All module scripts should import helpers from this module instead of
hard-coding ``../../data/`` relative paths.

Quick start
-----------
::

    from utils.paths import get_base_dir, get_generated_dir, get_module_generated_dir

    wgen_dir = get_base_dir() / "WGEN" / "Product_A" / "1"
    output   = get_module_generated_dir("mod_hydrology/calsimhydro") / "output"
"""

# Start a timestamped repository-root log when this file is run directly.
if __name__ == "__main__":
    import sys as _calsim_log_sys
    from pathlib import Path as _calsim_log_path
    _calsim_log_root = next(
        parent for parent in _calsim_log_path(__file__).resolve().parents
        if (parent / ".git").exists()
    )
    _calsim_log_sys.path.insert(0, str(_calsim_log_root))
    from utils.run_logging import start_run_logging as _calsim_start_run_logging
    _calsim_start_run_logging(__file__)


import json
import sys
from pathlib import Path

from utils.env_check import require_env

# Fail fast if the running interpreter is missing pipeline dependencies (e.g.
# user ran the script in the wrong shell). Every numbered pipeline script
# imports from utils.paths, so the check fires once per script invocation.
# See utils/env_check.py for the rationale.
require_env()

# ---------------------------------------------------------------------------
# Locate the repo root (parent of the utils/ folder this file lives in)
# ---------------------------------------------------------------------------
_UTILS_DIR = Path(__file__).resolve().parent
REPO_ROOT = _UTILS_DIR.parent


def _long_path(p: Path) -> Path:
    """Add the correct Windows extended-path prefix for local and UNC paths."""
    s = str(p)
    if sys.platform != "win32" or s.startswith("\\\\?\\"):
        return p
    if s.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + s[2:])
    return Path("\\\\?\\" + s)

# ---------------------------------------------------------------------------
# Load user config → fall back to default
# ---------------------------------------------------------------------------
_USER_CFG = REPO_ROOT / "config.json"
_DEFAULT_CFG = REPO_ROOT / "config_default.json"

# Min Max year for error handling. Can be changed at anytime.
_MIN_CONFIG_YEAR = 1915
_MAX_CONFIG_YEAR = 2040


def _invalid_config_value(field_path: str, value, expected: str) -> ValueError:
    return ValueError(
        f"Invalid config value at {field_path}: {value!r}. Expected {expected}."
    )


def _validate_config_date_fields(config: dict) -> None:
    """Reject malformed or out-of-range calendar dates and years in config."""
    from datetime import date
    import re

    def check_date(value, field_path: str) -> date:
        if (
            not isinstance(value, str)
            or re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is None
        ):
            raise _invalid_config_value(
                field_path,
                value,
                f"a real date in YYYY-MM-DD format with a year from "
                f"{_MIN_CONFIG_YEAR} through {_MAX_CONFIG_YEAR}",
            )
        try:
            parsed = date.fromisoformat(value)
        except ValueError as exc:
            raise _invalid_config_value(
                field_path,
                value,
                f"a real date in YYYY-MM-DD format with a year from "
                f"{_MIN_CONFIG_YEAR} through {_MAX_CONFIG_YEAR}",
            ) from exc
        if not _MIN_CONFIG_YEAR <= parsed.year <= _MAX_CONFIG_YEAR:
            raise _invalid_config_value(
                field_path,
                value,
                f"a date with a year from {_MIN_CONFIG_YEAR} through {_MAX_CONFIG_YEAR}",
            )
        return parsed

# function to check years are in the correct range
    def check_year(value, field_path: str) -> None:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _invalid_config_value(
                field_path,
                value,
                f"a four-digit integer year from {_MIN_CONFIG_YEAR} through {_MAX_CONFIG_YEAR}",
            )
        if not _MIN_CONFIG_YEAR <= value <= _MAX_CONFIG_YEAR:
            raise _invalid_config_value(
                field_path,
                value,
                f"a four-digit integer year from {_MIN_CONFIG_YEAR} through {_MAX_CONFIG_YEAR}",
            )

    def visit(value, field_path: str) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                child_path = f"{field_path}.{key}" if field_path else key
                normalized_key = key.lower()
                if normalized_key == "clip_period":
                    # I allow a missing clip window where a module does not use one.
                    if child is None:
                        continue
                    if not isinstance(child, list) or len(child) != 2:
                        raise _invalid_config_value(
                            child_path,
                            child,
                            "null or a two-date list in YYYY-MM-DD format",
                        )
                    check_date(child[0], f"{child_path}[0]")
                    check_date(child[1], f"{child_path}[1]")
                elif normalized_key == "date" or normalized_key.endswith("_date"):
                    check_date(child, child_path)
                elif normalized_key == "year" or normalized_key.endswith("_year"):
                    check_year(child, child_path)
                else:
                    visit(child, child_path)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, f"{field_path}[{index}]")

    # I check date and year fields for both products before a script uses them.
    visit(config, "config")


def _load_config() -> dict:
    """Defaults from ``config_default.json``, overridden key by key by ``config.json``."""
    with open(_DEFAULT_CFG, "r") as f:
        cfg = json.load(f)
    if _USER_CFG.exists():
        with open(_USER_CFG, "r") as f:
            user_cfg = json.load(f)
        default_periods = cfg.get("periods", {})
        user_periods = user_cfg.get("periods", {})
        cfg.update(user_cfg)
        if isinstance(default_periods, dict) and isinstance(user_periods, dict):
            merged_periods = dict(default_periods)
            for product, product_values in user_periods.items():
                if (isinstance(merged_periods.get(product), dict)
                        and isinstance(product_values, dict)):
                    merged_product = dict(merged_periods[product])
                    merged_product.update(product_values)
                    merged_periods[product] = merged_product
                else:
                    merged_periods[product] = product_values
            cfg["periods"] = merged_periods
    # I validate the merged defaults and local overrides before any script uses them.
    _validate_config_date_fields(cfg)
    return cfg


_CFG = _load_config()

# Resolve data_dir relative to the repo root (or use absolute if given)
_raw = Path(_CFG["data_dir"])
DATA_DIR: Path = _long_path(_raw if _raw.is_absolute() else (REPO_ROOT / _raw).resolve())


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------

def get_data_dir() -> Path:
    """Return the resolved root data directory."""
    return DATA_DIR


def get_periods(product: str) -> dict:
    """Return configured periods for a product.

    I keep these dates in the config so users can adjust run periods without
    editing dates in multiple pipeline scripts.
    """
    periods = _CFG.get("periods", {})
    if product not in periods:
        raise KeyError(f"No periods are configured for {product!r}.")
    return periods[product]


def get_product_b_chunk_plan() -> dict:
    """Return Product B simulation/chunk lengths and the retained full chunks.

    Product B lengths are configured in years. A trailing remainder that does
    not fill a complete CalSim chunk is excluded from the usable simulation.
    """
    product_b = get_periods("product_b")
    raw_total_years = product_b["wgen_simulation_years"]
    raw_chunk_years = product_b["calsim_chunk_years"]
    if (isinstance(raw_total_years, bool) or not isinstance(raw_total_years, int)
            or isinstance(raw_chunk_years, bool) or not isinstance(raw_chunk_years, int)):
        raise ValueError(
            "Product B simulation and chunk lengths must be configured as whole-number years."
        )
    total_years = raw_total_years
    chunk_years = raw_chunk_years
    if total_years <= 0 or chunk_years <= 0:
        raise ValueError("Product B simulation and chunk lengths must be positive integers.")

    chunk_count = total_years // chunk_years
    if chunk_count < 1:
        raise ValueError(
            "Product B WGEN simulation length must be at least one CalSim chunk "
            f"({total_years} years configured, {chunk_years} years per chunk)."
        )

    usable_years = chunk_count * chunk_years
    discarded_years = total_years - usable_years
    return {
        "wgen_simulation_years": total_years,
        "calsim_chunk_years": chunk_years,
        "chunk_count": chunk_count,
        "usable_years": usable_years,
        "discarded_years": discarded_years,
        "months_per_chunk": chunk_years * 12,
        "discarded_months": discarded_years * 12,
    }


def get_base_dir() -> Path:
    """Return ``<data_dir>/BASE`` — original reference and modeling files."""
    return DATA_DIR / "BASE"


def get_generated_dir() -> Path:
    """Return ``<data_dir>/GENERATED`` — all module input/output."""
    return DATA_DIR / "GENERATED"


def get_module_generated_dir(module: str) -> Path:
    """Return ``<data_dir>/GENERATED/<module>/``.

    Parameters
    ----------
    module : str
        Slash-separated module path, e.g. ``"mod_hydrology/calsimhydro"``
        or ``"mod_climate"``.
    """
    return get_generated_dir() / module


def get_archive_dir() -> Path:
    """Return ``<data_dir>/<archive_dir>``: the read-only v1.0 GENERATED tree.

    Holds the VIC-based release (git tag ``v1.0``).  Read it, never write to it:
    the VIC fluxes for ET (until the new ET method) and comparisons against v1.0.
    """
    return DATA_DIR / _CFG["archive_dir"]


def get_sacsma_repo() -> Path:
    """Return the SAC-SMA repository (``sacsma_repo``, relative to the repo root or absolute)."""
    p = Path(_CFG["sacsma_repo"])
    return p if p.is_absolute() else (REPO_ROOT / p).resolve()


def get_sacsma_env() -> str:
    """Return the conda environment SAC-SMA runs in (``sacsma_env``)."""
    return _CFG["sacsma_env"]


def get_sacsma_commit() -> str:
    """Return the SAC-SMA commit the rim-inflow product is pinned to (``sacsma_commit``)."""
    return _CFG["sacsma_commit"]


def get_inventory_dir() -> Path:
    """Return the repo-level inventory directory."""
    return REPO_ROOT / "inventory"
