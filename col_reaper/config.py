"""
Config file loader for col-reaper.

col-reaper reads settings from (in order, first found wins):
  1. --config flag on the CLI
  2. .col-reaper.yml  in the current directory
  3. col-reaper.yml   in the current directory
  4. ~/.col-reaper.yml

Config file format (YAML):

  warehouse: snowflake
  days: 90
  format: terminal
  min_confidence: medium
  dry_run: false
  fail_on_found: false

  exclude_schemas:
    - STAGING
    - RAW

  exclude_tables:
    - audit_log
    - _tmp_migration

  exclude_columns:
    - _deleted
    - _backup

  # Snowflake connection (prefer env vars in production)
  snowflake:
    account: xy12345.us-east-1
    user: col_reaper_svc
    database: ANALYTICS
    warehouse: COMPUTE_WH
    role: COL_REAPER_ROLE

  # BigQuery connection (prefer env vars in production)
  bigquery:
    project: my-gcp-project
    dataset: analytics
    region: us

This module is intentionally lightweight — it only loads the config and
merges it with CLI options. No runtime dependencies beyond the stdlib yaml
(pyyaml is added as an optional dep).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

_CONFIG_FILENAMES = [
    ".col-reaper.yml",
    ".col-reaper.yaml",
    "col-reaper.yml",
    "col-reaper.yaml",
]


def _find_config(explicit_path: str | None = None) -> Path | None:
    """Find the config file to load."""
    if explicit_path:
        p = Path(explicit_path)
        if p.exists():
            return p
        raise FileNotFoundError(f"Config file not found: {explicit_path}")

    # Search current directory
    cwd = Path.cwd()
    for name in _CONFIG_FILENAMES:
        p = cwd / name
        if p.exists():
            return p

    # Search home directory
    home = Path.home()
    for name in _CONFIG_FILENAMES:
        p = home / name
        if p.exists():
            return p

    return None


def load_config(explicit_path: str | None = None) -> dict[str, Any]:
    """
    Load a col-reaper config file and return its contents as a dict.

    Returns an empty dict if no config file is found.
    Raises ImportError if pyyaml is not installed.
    """
    config_path = _find_config(explicit_path)
    if config_path is None:
        return {}

    try:
        import yaml
    except ImportError as exc:
        raise ImportError(
            "pyyaml is required to use a config file. Install it with: pip install pyyaml"
        ) from exc

    with open(config_path, encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}

    return raw


def merge_config_with_cli(config: dict[str, Any], cli_opts: dict[str, Any]) -> dict[str, Any]:
    """
    Merge config file settings with CLI options.

    CLI options always take precedence over config file settings.
    Lists (exclude_schemas, etc.) are merged: CLI values extend config values.

    Args:
        config:   Values from the config file.
        cli_opts: Values explicitly provided on the CLI.

    Returns:
        Merged dict suitable for passing to scan().
    """
    merged: dict[str, Any] = {}

    # Scalar options: CLI wins if explicitly set (not None / not default)
    scalar_keys = ["warehouse", "days", "format", "min_confidence", "dry_run", "fail_on_found"]
    for key in scalar_keys:
        if cli_opts.get(key) is not None:
            merged[key] = cli_opts[key]
        elif key in config:
            merged[key] = config[key]

    # List options: combine (config base + CLI additions)
    list_keys = ["exclude_schemas", "exclude_tables", "exclude_columns"]
    for key in list_keys:
        base = list(config.get(key, []))
        extra = list(cli_opts.get(key, []))
        # Deduplicate while preserving order
        seen: set[str] = set()
        combined: list[str] = []
        for val in base + extra:
            v = str(val)
            if v not in seen:
                seen.add(v)
                combined.append(v)
        if combined:
            merged[key] = combined

    return merged


def config_path_used() -> str | None:
    """Return the path of the config file that would be loaded (or None)."""
    p = _find_config()
    return str(p) if p else None
