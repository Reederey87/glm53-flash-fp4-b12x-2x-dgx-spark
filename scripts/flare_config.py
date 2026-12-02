"""Strict declarative registry for Flare serving `.env` overrides.

Adopts the closed-schema pattern: every `FLARE_*` key present in the append-only
`.env` ledger must be registered here with a typed parser, and any unknown
`FLARE_*` key is refused by name instead of being silently ignored.
"""
from dataclasses import dataclass
from pathlib import Path
import re
from typing import Callable

from flare_candidate import DURATION_SPEC_RE, parse_size_bytes, serving_reserve_gib


@dataclass(frozen=True)
class EnvKnob:
    """Declarative specification for one append-only `.env` serving knob."""
    env_key: str
    recipe_key: str
    parse: Callable[[str, dict], object]
    unset_value: str | None = None


def _parse_reserve(value, _recipe):
    return serving_reserve_gib(value)


def _parse_policy(value, _recipe):
    if value not in ("balanced", "throughput", "latency"):
        raise ValueError("FLARE_SCHEDULER_POLICY must be balanced, throughput or latency")
    return value


def _parse_native_arm(value, _recipe):
    if value != "upstream" and (len(value) != 64 or any(c not in "0123456789abcdef" for c in value)):
        raise ValueError("FLARE_NATIVE_ARM must be upstream or a manifest SHA256")
    return value


def _parse_trace(value, _recipe):
    if value != "off" and re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,100}\.jsonl", value) is None:
        raise ValueError("FLARE_SCHEDULER_TRACE must be off or a local JSONL filename")
    return value


def _parse_prefix_disk(value, recipe):
    if value == "off":
        return None
    path = Path(value)
    root = Path(recipe["runtime_root"]).resolve()
    if not path.is_absolute() or ".." in path.parts or not path.resolve().is_relative_to(root):
        raise ValueError("FLARE_PREFIX_CACHE_DISK must be off or an absolute path inside runtime_root")
    return value


def _parse_prefix_disk_limit(value, _recipe):
    if value == "off":
        return None
    if parse_size_bytes(value) <= 0:
        raise ValueError("FLARE_PREFIX_CACHE_DISK_LIMIT must be off or a positive size like 200G")
    return value


def _parse_prefix_memory(value, _recipe):
    if value != "0":
        raise ValueError("FLARE_PREFIX_CACHE_MEMORY must be 0 for multi-host serving")
    return value


def _parse_prefix_max_age(value, _recipe):
    if value == "off":
        return None
    if DURATION_SPEC_RE.fullmatch(value) is None:
        raise ValueError("FLARE_PREFIX_CACHE_MAX_AGE must be off or a duration like 168h")
    return value


def _parse_lossless_kv_compression(value, _recipe):
    if value not in ("off", "cpu", "gpu"):
        raise ValueError("FLARE_LOSSLESS_KV_COMPRESSION must be off, cpu, or gpu")
    return None if value == "off" else value


def _parse_bool_flag(value, _recipe):
    if value in ("1", "true", "on"):
        return True
    if value in ("0", "false", "off"):
        return False
    raise ValueError(f"boolean flag must be 0/1/true/false/on/off, got {value!r}")


def _parse_mixed_prefill_max_tokens(value, recipe):
    if value in ("off", "0"):
        return None
    try:
        tokens = int(value)
    except ValueError as err:
        raise ValueError("FLARE_SCHEDULER_MIXED_PREFILL_MAX_TOKENS must be off or a positive integer") from err
    if tokens <= 0 or tokens > int(recipe["prefill_chunk"]):
        raise ValueError(
            f"FLARE_SCHEDULER_MIXED_PREFILL_MAX_TOKENS must be between 1 and prefill_chunk ({recipe['prefill_chunk']})"
        )
    return tokens


SERVING_ENV_SCHEMA: dict[str, EnvKnob] = {
    knob.env_key: knob
    for knob in (
        EnvKnob("FLARE_SERVE_RESERVE_GIB", "serve_reserve_gib", _parse_reserve),
        EnvKnob("FLARE_SCHEDULER_POLICY", "scheduler_policy", _parse_policy),
        EnvKnob("FLARE_NATIVE_ARM", "native_arm", _parse_native_arm),
        EnvKnob("FLARE_SCHEDULER_TRACE", "scheduler_trace", _parse_trace),
        EnvKnob("FLARE_PREFIX_CACHE_DISK", "prefix_cache_disk", _parse_prefix_disk, unset_value="off"),
        EnvKnob("FLARE_PREFIX_CACHE_DISK_LIMIT", "prefix_cache_disk_limit", _parse_prefix_disk_limit, unset_value="off"),
        EnvKnob("FLARE_PREFIX_CACHE_MEMORY", "prefix_cache_memory", _parse_prefix_memory),
        EnvKnob("FLARE_PREFIX_CACHE_MAX_AGE", "prefix_cache_max_age", _parse_prefix_max_age, unset_value="off"),
        EnvKnob("FLARE_LOSSLESS_KV_COMPRESSION", "lossless_kv_compression", _parse_lossless_kv_compression, unset_value="off"),
        EnvKnob("FLARE_MTP_ADAPTIVE_VERIFICATION", "mtp_adaptive_verification", _parse_bool_flag),
        EnvKnob("FLARE_SCHEDULER_MIXED_PREFILL_MAX_TOKENS", "scheduler_mixed_prefill_max_tokens", _parse_mixed_prefill_max_tokens, unset_value="off"),
    )
}

ALLOWED_ENV_KEYS = set(SERVING_ENV_SCHEMA)
# Historical provenance-only keys present in early append-only cluster .env ledgers.
HISTORICAL_ENV_KEYS = frozenset({"FLARE_REVISION"})


def parse_env_ledger(text: str) -> dict[str, str]:
    """Parse an append-only `.env` ledger (last-wins) and reject unknown `FLARE_*` keys."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        name, sep, value = stripped.partition("=")
        if not sep:
            continue
        key = name.strip()
        if key.startswith("FLARE_") and key not in SERVING_ENV_SCHEMA and key not in HISTORICAL_ENV_KEYS:
            raise ValueError(f"unknown Flare serving config key in .env: {key}")
        if key in SERVING_ENV_SCHEMA:
            values[key] = value.strip()
    return values


def apply_env_ledger(recipe: dict, text: str) -> dict:
    """Apply parsed `.env` serving overrides to a recipe copy."""
    updated = dict(recipe)
    values = parse_env_ledger(text)
    for key, raw in values.items():
        knob = SERVING_ENV_SCHEMA[key]
        parsed = knob.parse(raw, updated)
        if parsed is None:
            updated.pop(knob.recipe_key, None)
        else:
            updated[knob.recipe_key] = parsed
    if updated.get("prefix_cache_disk") is None:
        updated.pop("prefix_cache_disk_limit", None)
        updated.pop("prefix_cache_memory", None)
        updated.pop("prefix_cache_max_age", None)
    return updated
