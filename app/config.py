"""Configuration system — DB-backed per-user config with YAML defaults.

Replaces the old file-only config. On first request for a user, seeds their
config from config.yaml defaults. Subsequent reads come from the database.
"""

import copy
import time
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import UserConfig

# ── System defaults (loaded once from config.yaml) ──────────────────
DEFAULTS_PATH = Path(__file__).parent.parent / "config.yaml"

_defaults_cache: dict[str, Any] | None = None


def load_defaults() -> dict[str, Any]:
    """Load system-wide defaults from config.yaml (cached in memory)."""
    global _defaults_cache
    if _defaults_cache is not None:
        return copy.deepcopy(_defaults_cache)

    if DEFAULTS_PATH.exists():
        with open(DEFAULTS_PATH, "r", encoding="utf-8") as f:
            _defaults_cache = yaml.safe_load(f) or {}
    else:
        _defaults_cache = {}

    return copy.deepcopy(_defaults_cache)


def get_defaults() -> dict[str, Any]:
    """Get system defaults (alias for load_defaults)."""
    return load_defaults()


# ── Backward-compatible file-based config (for render pipeline) ─────

_config_cache: dict[str, Any] | None = None
_config_cache_time: float = 0.0
_CONFIG_CACHE_TTL: float = 5.0


def load_config(path: Path | None = None) -> dict[str, Any]:
    """Load configuration from YAML file (always reads from disk)."""
    path = path or DEFAULTS_PATH
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def save_config(config: dict[str, Any], path: Path | None = None) -> None:
    """Save configuration to YAML file and update in-memory cache."""
    global _config_cache, _config_cache_time
    path = path or DEFAULTS_PATH
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(config, f, default_flow_style=False, allow_unicode=True)
    _config_cache = dict(config)
    _config_cache_time = time.time()


def get_config() -> dict[str, Any]:
    """Get current config from in-memory cache (backward-compatible).

    Used by the render pipeline modules that don't have DB access.
    For per-user config in API endpoints, use get_user_config() instead.
    """
    global _config_cache, _config_cache_time
    now = time.time()
    if _config_cache is not None and (now - _config_cache_time) < _CONFIG_CACHE_TTL:
        return _config_cache
    _config_cache = load_config()
    _config_cache_time = now
    return _config_cache


def invalidate_config_cache() -> None:
    """Force the next get_config() call to reload from disk."""
    global _config_cache, _config_cache_time
    _config_cache = None
    _config_cache_time = 0.0


# ── Per-user config ────────────────────────────────────────────────

async def get_user_config(user_id: int, db: AsyncSession) -> dict[str, Any]:
    """Get a user's config, seeding from defaults if not yet created."""
    result = await db.execute(
        select(UserConfig).where(UserConfig.user_id == user_id)
    )
    row = result.scalar_one_or_none()

    if row is None:
        # Seed from system defaults
        defaults = load_defaults()
        row = UserConfig(user_id=user_id, config_json=defaults)
        db.add(row)
        await db.commit()
        await db.refresh(row)

    # Deep merge defaults under user overrides so newly-added keys appear
    config = load_defaults()
    if row.config_json:
        _deep_merge(config, row.config_json)
    return config


async def save_user_config(
    user_id: int, config: dict[str, Any], db: AsyncSession
) -> None:
    """Save or update a user's configuration."""
    result = await db.execute(
        select(UserConfig).where(UserConfig.user_id == user_id)
    )
    row = result.scalar_one_or_none()

    if row is None:
        row = UserConfig(user_id=user_id, config_json=config)
        db.add(row)
    else:
        row.config_json = config

    await db.commit()


async def reset_user_config(user_id: int, db: AsyncSession) -> dict[str, Any]:
    """Reset a user's config to system defaults."""
    defaults = load_defaults()
    await save_user_config(user_id, defaults, db)
    return defaults


# ── Helpers ────────────────────────────────────────────────────────

def _deep_merge(base: dict, override: dict) -> None:
    """Recursively merge override into base (mutates base)."""
    for key, value in override.items():
        if key in base and isinstance(base[key], dict) and isinstance(value, dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
