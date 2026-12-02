"""Normalize per-run speculative counters without inventing missing measurements."""

import math
import re

COUNTERS = {
    "vllm": {
        "accepted": "vllm:spec_decode_num_accepted_tokens_total",
        "draft_tokens": "vllm:spec_decode_num_draft_tokens_total",
        "drafts": "vllm:spec_decode_num_drafts_total",
    },
    "flare": {
        "accepted": "flare_accepted_draft_tokens_total",
        "draft_tokens": "flare_verification_draft_tokens_total",
        "drafts": "flare_draft_request_rounds_total",
        "rounds": "flare_verification_request_rounds_total",
    },
}
SAMPLE = re.compile(r'^([^\s{]+)(?:\{(?:[^"}]|"(?:\\.|[^"\\])*")*\})?\s+([^\s]+)(?:\s+\S+)?(?:\s+#.*)?$')
DEPTH_SAMPLE = re.compile(
    r'^flare_speculative_drafts_total\{([^}]*)\}\s+([^\s]+)(?:\s+\S+)?(?:\s+#.*)?$'
)
LABEL_PAIR = re.compile(r'([a-zA-Z_][a-zA-Z0-9_]*)="((?:\\.|[^"\\])*)"')


def parse_per_position(text):
    """Parse Flare per-position speculative draft counters by depth and outcome."""
    positions = {}
    for line in text.splitlines():
        match = DEPTH_SAMPLE.fullmatch(line.strip())
        if match is None:
            continue
        labels = dict(LABEL_PAIR.findall(match[1]))
        depth = labels.get("depth")
        outcome = labels.get("outcome")
        if depth is None or outcome not in ("offered", "accepted"):
            continue
        value = float(match[2])
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"invalid per-position counter depth={depth} outcome={outcome}: {value}")
        slot = positions.setdefault(depth, {"offered": 0.0, "accepted": 0.0})
        slot[outcome] += value
    return positions


def per_position_delta(before, after):
    """Return run-local offered/accepted/accept_rate per draft position."""
    result = {}
    for depth in sorted(set(before) | set(after), key=lambda d: (int(d) if d.isdigit() else 999, d)):
        b = before.get(depth, {"offered": 0.0, "accepted": 0.0})
        a = after.get(depth, {"offered": 0.0, "accepted": 0.0})
        offered = a["offered"] - b["offered"]
        accepted = a["accepted"] - b["accepted"]
        if offered < 0 or accepted < 0 or not math.isfinite(offered) or not math.isfinite(accepted):
            raise ValueError(f"per-position counter reset for depth={depth}")
        if accepted > offered:
            raise ValueError(f"per-position accepted exceeds offered for depth={depth}")
        result[depth] = {
            "offered": offered,
            "accepted": accepted,
            "accept_rate": (accepted / offered) if offered > 0 else None,
        }
    return result


def parse_counters(text, engine):
    names = COUNTERS[engine]
    totals = {}
    for line in text.splitlines():
        match = SAMPLE.fullmatch(line.strip())
        if match is None or match[1] not in names.values():
            continue
        value = float(match[2])
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"invalid counter {match[1]}: {value}")
        totals[match[1]] = totals.get(match[1], 0) + value
    missing = set(names.values()) - totals.keys()
    if missing:
        raise ValueError("missing counters: " + ", ".join(sorted(missing)))
    return totals


def counter_delta(before, after, engine):
    values = {key: after[name] - before[name] for key, name in COUNTERS[engine].items()}
    if any(value < 0 or not math.isfinite(value) for value in values.values()):
        raise ValueError("counters reset or became invalid during the measured run")
    if values["drafts"] <= 0 or values["draft_tokens"] <= 0:
        raise ValueError("speculative counters did not advance")
    if values["accepted"] > values["draft_tokens"]:
        raise ValueError("accepted drafts exceed proposed drafts")
    if "rounds" in values:
        if values["rounds"] < values["drafts"]:
            raise ValueError("draft-bearing rounds exceed total request rounds")
        values["zero_draft_rounds"] = values["rounds"] - values["drafts"]
    return values
