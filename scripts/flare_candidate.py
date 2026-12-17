#!/usr/bin/env python3
"""Render pinned Flare commands or inspect a Spark; never start/stop services."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tomllib

GIB = 1 << 30
REFRESH_FLARE = "1204b6d1e03941487feb877e937a622cb47aea5b"
RECIPE = Path(__file__).resolve().parents[1] / "recipes/flare-glm53.json"


SIZE_SPEC_RE = re.compile(r"^(?:0|[1-9][0-9]*(?:\.[0-9]+)?[KMGT])$")
DURATION_SPEC_RE = re.compile(r"^[1-9][0-9]*(?:\.[0-9]+)?[smh]$")


def parse_size_bytes(spec):
    """Parse Flare size specs like '0', '200G', '1.5T' into integer bytes."""
    if not isinstance(spec, str) or SIZE_SPEC_RE.fullmatch(spec) is None:
        raise ValueError(f"invalid size specification: {spec!r}")
    if spec == "0":
        return 0
    units = {"K": 1 << 10, "M": 1 << 20, "G": 1 << 30, "T": 1 << 40}
    return int(float(spec[:-1]) * units[spec[-1]])


def serving_reserve_gib(value):
    """Finite decimal GiB, retaining the launcher's existing one-GiB minimum."""
    if isinstance(value, str):
        if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value) is None:
            raise ValueError("serving reserve must be finite decimal GiB, at least 1")
        value = float(value)
    if type(value) not in (int, float) or not math.isfinite(value) or value < 1:
        raise ValueError("serving reserve must be finite decimal GiB, at least 1")
    return int(value) if value == int(value) else value


def image_slots(recipe):
    """Resolve export-only image capacity. Text recipes must omit the knob."""
    vision = recipe.get("vision", False)
    if type(vision) is not bool:
        raise ValueError("vision must be a boolean")
    if not vision:
        if "image_concurrency" in recipe:
            raise ValueError("image_concurrency requires vision")
        return 0
    slots = recipe.get("image_concurrency")
    if type(slots) is not int or not 1 <= slots <= recipe["concurrency"]:
        raise ValueError("vision requires integer image_concurrency from 1 to concurrency")
    if recipe.get("native_dense_activations") is not True:
        raise ValueError("vision requires native_dense_activations")
    return slots


def load_recipe(path):
    recipe = json.loads(Path(path).read_text())
    pin_keys = ["flare_revision", "flashinfer_revision", "checkpoint_revision"]
    if "hyperflare_recipes_revision" in recipe:
        pin_keys.append("hyperflare_recipes_revision")
    for key in pin_keys:
        value = recipe[key]
        if len(value) != 40 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError(f"{key} must be an immutable 40-character commit")
    root = Path(recipe["runtime_root"])
    if not root.is_absolute() or root == Path("/home/nvidia/b12x") or ".." in root.parts:
        raise ValueError("runtime_root must be an absolute isolated candidate directory")
    image_slots(recipe)
    return recipe


CARGO_LOCKS = ("flare-cli/Cargo.lock", "helios/Cargo.lock")


def reviewed_stack(recipe):
    """True for a Flare revision with a reviewed isolated export stack (v0.7.4 or v0.7.5)."""
    from flare_refresh_stack import RELEASES

    return recipe.get("flare_revision") in RELEASES


def stack_directory(recipe):
    upstream = Path(recipe["runtime_root"]) / "upstream"
    if reviewed_stack(recipe):
        from flare_refresh_stack import release, validate_recipe

        validate_recipe(recipe)
        return upstream / release(recipe["flare_revision"])["directory"]
    if "hyperflare_recipes_revision" in recipe and (upstream / "s5-stack/flare").is_dir():
        return upstream / "s5-stack"
    return upstream


def resolved_flashinfer(project, sibling, sibling_head):
    """Bind the actual uv source, including lockless local split checkouts."""
    config = project / "pyproject.toml"
    if not config.is_file():
        return None
    doc = tomllib.loads(config.read_text())
    declared = doc.get("tool", {}).get("uv", {}).get("sources", {}).get("flashinfer-python", {})
    if not isinstance(declared, dict):
        return None
    path = declared.get("path")
    if path:
        if (project / path).resolve() != sibling.resolve():
            return None
        revision = sibling_head
    else:
        revision = declared.get("rev")
        for dep in doc.get("project", {}).get("optional-dependencies", {}).get("prepare", []):
            if dep.startswith("flashinfer-python") and "flashinfer.git@" in dep:
                revision = dep.rsplit("@", 1)[1]
    lock = project / "uv.lock"
    if lock.is_file():
        entries = [p["source"] for p in tomllib.loads(lock.read_text()).get("package", [])
                   if p["name"] == "flashinfer-python"]
        if len(entries) != 1:
            return None
        src = entries[0]
        if path:
            actual = src.get("editable") or src.get("directory")
            if not actual or (project / actual).resolve() != sibling.resolve():
                return None
        else:
            pinned = src.get("git", "").partition("#")[2]
            if revision and pinned != revision:
                return None
            revision = pinned
    return revision if revision and re.fullmatch("[a-f0-9]{40}", revision) else None


def render(recipe, rank, core=None):
    """Return argv arrays and required files, not shell commands to evaluate."""
    slots = image_slots(recipe)
    native = recipe.get("native_dense_activations", False)
    if type(native) is not bool:
        raise ValueError("native_dense_activations must be a boolean")
    context_parallel = recipe.get("context_parallel", False)
    if type(context_parallel) is not bool:
        raise ValueError("context_parallel must be a boolean")
    row_shard_prefill = recipe.get("row_shard_prefill", False)
    row_shard_attention = recipe.get("row_shard_attention", False)
    if type(row_shard_prefill) is not bool or type(row_shard_attention) is not bool:
        raise ValueError("row_shard_prefill and row_shard_attention must be booleans")
    if row_shard_attention and not row_shard_prefill:
        raise ValueError("row_shard_attention requires row_shard_prefill")
    serving_reserve = serving_reserve_gib(recipe.get("serve_reserve_gib", recipe["reserve_gib"]))
    root = Path(recipe["runtime_root"])
    has_recipes = "hyperflare_recipes_revision" in recipe
    stack = stack_directory(recipe)
    source = stack / ("hyperflare-recipes" if has_recipes else "flare")
    config = root / "config.toml"
    locked = ["--locked"] if (source / "uv.lock").is_file() else []
    extras = ([] if has_recipes else ["--extra", "prepare"]) + ["--extra", "test"]
    uv = ["uv", "run", *locked, *extras]
    ignition = uv + ["ignition"]
    prepare_address = f'{recipe["head_address"]}:{recipe["prepare_port"]}'
    if rank == 0:
        prepare = ignition + [
            "export", "glm-5.3-flash", "--config", str(config),
            "--ranks", "2", "--rendezvous", prepare_address, "--gpus", "0",
            "--max-concurrency", str(recipe["concurrency"]),
            "--prefill-chunk-size", str(recipe["prefill_chunk"]),
            "--mtp-draft-tokens", str(recipe["mtp_drafts"]),
            "--no-mtp-adaptive-verification",
            *([] if context_parallel else ["--no-context-parallel"]),
            *(["--image-concurrency", str(slots)] if slots else ["--language-model-only"]),
            "--compile-workers", str(recipe["compile_workers"]),
        ]
        if native:
            prepare.append("--native-dense-activations")
        if row_shard_prefill:
            prepare.append("--row-shard-prefill")
        if row_shard_attention:
            prepare.append("--row-shard-attention")
    else:
        prepare = ignition + ["join", prepare_address, "--config", str(config),
                              "--rank", "1", "--ranks", "2"]
    binary = (root / "upstream/flare/flare-cli/target/release/flare")
    arm = recipe.get("native_arm", "upstream")
    if arm != "upstream":
        if not isinstance(arm, str) or len(arm) != 64 or any(c not in "0123456789abcdef" for c in arm):
            raise ValueError("native arm must be upstream or a manifest SHA256")
        binary = root / "native" / arm / "flare"
    policy = recipe.get("scheduler_policy", "balanced")
    if policy not in ("balanced", "throughput", "latency"):
        raise ValueError("unsupported scheduler policy")
    if policy == "latency" and arm == "upstream":
        raise ValueError("latency policy requires a verified native arm")
    serving = [str(binary), "run"]
    if rank == 0:
        if core is not None and not Path(core).is_absolute():
            raise ValueError("core must be an absolute path to the exported primary")
        serving += [core or "<EXPORTED_CORE_PRIMARY>"]
    adaptive_mtp = recipe.get("mtp_adaptive_verification", False)
    if type(adaptive_mtp) is not bool:
        raise ValueError("mtp_adaptive_verification must be a boolean")
    serving += [
        "--rank", str(rank), "--rendezvous", f'{recipe["head_address"]}:{recipe["serve_port"]}',
        "--gpus", "0", "--host", "127.0.0.1", "--port", str(recipe["api_port"]),
        "--served-model-name", recipe["model"], "--max-concurrency", str(recipe["concurrency"]),
        "--mtp-draft-tokens", str(recipe["mtp_drafts"]),
        "--mtp-adaptive-verification" if adaptive_mtp else "--no-mtp-adaptive-verification",
        "--memory-limit", f'-{serving_reserve}G', "--kv-cache-limit", "memory",
        "--core-cache", str(root / "cores"), "--publisher-keys", str(root / "development-publisher.json"),
        "--trust-store", str(root / "trust.toml"), "--verify-weights",
    ]
    if "scheduler_policy" in recipe:
        serving += ["--scheduler-policy", policy]
    mixed_cap = recipe.get("scheduler_mixed_prefill_max_tokens")
    if mixed_cap is not None:
        if type(mixed_cap) is not int or not 1 <= mixed_cap <= int(recipe["prefill_chunk"]):
            raise ValueError("scheduler_mixed_prefill_max_tokens must be an integer between 1 and prefill_chunk")
        if arm == "upstream":
            raise ValueError("scheduler_mixed_prefill_max_tokens requires a verified native arm")
        serving += ["--scheduler-mixed-prefill-max-tokens", str(mixed_cap)]
    prefix_disk = recipe.get("prefix_cache_disk", "off")
    if prefix_disk != "off":
        disk_path = Path(prefix_disk)
        if (not isinstance(prefix_disk, str) or not disk_path.is_absolute()
                or ".." in disk_path.parts or not disk_path.resolve().is_relative_to(root.resolve())):
            raise ValueError("prefix_cache_disk must be 'off' or an absolute path inside runtime_root")
        prefix_mem = recipe.get("prefix_cache_memory", "0")
        if prefix_mem != "0":
            raise ValueError("multi-host Flare serving requires prefix_cache_memory=0 (disk-only)")
        serving += ["--prefix-cache-disk", str(disk_path), "--prefix-cache-memory", "0"]
        disk_limit = recipe.get("prefix_cache_disk_limit")
        if disk_limit is not None:
            if parse_size_bytes(disk_limit) <= 0:
                raise ValueError("prefix_cache_disk_limit must be a positive size like 200G")
            serving += ["--prefix-cache-disk-limit", disk_limit]
        max_age = recipe.get("prefix_cache_max_age", "off")
        if max_age != "off":
            if not isinstance(max_age, str) or DURATION_SPEC_RE.fullmatch(max_age) is None:
                raise ValueError("prefix_cache_max_age must be 'off' or a duration like 7d")
            serving += ["--prefix-cache-max-age", max_age]
    kv_comp = recipe.get("lossless_kv_compression", "off")
    if kv_comp not in ("off", "cpu", "gpu"):
        raise ValueError("lossless_kv_compression must be off, cpu, or gpu")
    if kv_comp != "off":
        if prefix_disk == "off":
            raise ValueError("lossless_kv_compression requires prefix_cache_disk to be enabled")
        serving += ["--lossless-kv-compression", kv_comp]
    trace = recipe.get("scheduler_trace", "off")
    if trace != "off":
        if not isinstance(trace, str) or re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,100}\.jsonl", trace) is None:
            raise ValueError("scheduler trace must be a local JSONL filename")
        if arm == "upstream":
            raise ValueError("scheduler trace requires a verified native arm")
        if rank == 0:
            path = root / "local" / trace
            if path.parent.resolve() != (root / "local").resolve() or path.exists() or path.is_symlink():
                raise ValueError("scheduler trace output must not exist")
            serving += ["--scheduler-trace", str(path)]
    # JSON string quoting is valid TOML basic-string quoting for these paths.
    q = json.dumps
    config_text = (
        f'[paths]\nhub_cache = {q(recipe["hub_cache"])}\n'
        f'core_cache = {q(str(root / "cores"))}\nkernel_cache = {q(str(root / "kernels"))}\n'
        f'export_staging = {q(str(root / "staging"))}\n'
        f'[memory]\nreserve = "{recipe["reserve_gib"]}G"\n'
        f'[preparation]\ncompile_workers = {recipe["compile_workers"]}\n'
        f'checkpoint_token_file = {q(str(root / "checkpoint.token"))}\n'
    )
    return {
        "rank": rank, "cwd": str(source), "config_path": str(config), "config_toml": config_text,
        "build_env": {"BUILD_NVEP": "0", "FLASHINFER_BUILD_NO_PIP": "1", "CUTE_DSL_ARCH": "sm_121a"},
        # Work around upstream Flare serve_peer omitting recipe.b12x_environment on join ranks.
        "prepare_env": {"B12X_W4A16_A4_PREFILL": "1"},
        "build": [["uv", "sync", *locked, *extras],
                  ["cargo", "build", "--release", "--locked", "--manifest-path", str(stack / "flare/flare-cli/Cargo.toml")]],
        "prepare": prepare, "serve": serving,
        "requirements": [
            "Both ranks must pass preflight before build/preparation; production must be stopped first.",
            "Create the same private preparation token on both hosts (at least 32 random bytes, mode 0600).",
            "Use the exact pinned source and dependency lockfiles on both hosts.",
            "After export, distribute the public development publisher profile to the peer.",
            "Review and approve the exact local-development signing fingerprint on both ranks before unattended serving.",
            "Serving commands are not a systemd lifecycle implementation; do not use them for a production window yet.",
        ],
    }


def command_output(argv):
    try:
        result = subprocess.run(argv, text=True, capture_output=True, timeout=15)
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def incumbent_serving_state(rank, query_fn=command_output, *, include_flare_owner=True):
    units = ("b12x-flare-production.service", f"b12x-flare@{rank}.service", "vllm-b12x.service") if include_flare_owner else ("vllm-b12x.service",)
    states = [query_fn(["systemctl", "--user", "is-active", unit]) for unit in units]
    if "active" in states:
        return "active"
    return states[-1] or "inactive"


def inspect_host(recipe, rank, *, include_flare_owner=True):
    """Read host facts without running GPU work, installing dependencies or changing services."""
    memory = {}
    if Path("/proc/meminfo").exists():
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, value = line.split(":", 1)
            if key in ("MemFree", "MemAvailable"):
                memory[key] = int(value.split()[0]) * 1024
    root = Path(recipe["runtime_root"])
    disk_path = root
    while not disk_path.exists():
        disk_path = disk_path.parent
    disk = shutil.disk_usage(disk_path)
    has_recipes = "hyperflare_recipes_revision" in recipe
    stack_root = stack_directory(recipe)
    source = stack_root / "flare"
    snapshot = Path(recipe["hub_cache"]) / "models--nvidia--GLM-5.3-Flash-FP4-Local/snapshots" / recipe["checkpoint_revision"]
    required_files = ["model.safetensors.index.json", "config.json", "tokenizer.json", "chat_template.jinja"]
    missing = [str(snapshot / name) for name in required_files if not (snapshot / name).is_file()]
    inspection_errors = []
    index = snapshot / "model.safetensors.index.json"
    if index.is_file():
        if reviewed_stack(recipe):
            from flare_refresh_stack import verified_weight_map

            try:
                weight_map = verified_weight_map(snapshot)
            except (ValueError, OSError) as error:
                inspection_errors.append(f"checkpoint verification failed: {error}")
                weight_map = {}
        else:
            weight_map = json.loads(index.read_text()).get("weight_map", {})
        if not weight_map:
            missing.append("checkpoint weight_map is empty")
        for name in sorted(set(weight_map.values())):
            if not (snapshot / name).is_file():
                missing.append(str(snapshot / name))
    tools = {name: shutil.which(name) for name in ("uv", "cargo", "cmake", "ninja", "pkg-config", "protoc", "cc")}
    tools["nvcc"] = shutil.which("nvcc") or ("/usr/local/cuda/bin/nvcc" if Path("/usr/local/cuda/bin/nvcc").is_file() else None)
    python = Path("/home/nvidia/.local/share/uv/python/cpython-3.12.14-linux-aarch64-gnu/bin/python3")
    tools["python31214"] = str(python) if python.is_file() else None
    native_packages = {name: command_output(["pkg-config", "--modversion", name]) for name in ("openssl", "liburing", "libibverbs", "python-3.12")}
    source_exists = source.is_dir()
    source_head = command_output(["git", "-C", str(source), "rev-parse", "HEAD"]) if source_exists else None
    source_dirty = command_output(["git", "-C", str(source), "status", "--porcelain"]) if source_exists else None
    if has_recipes:
        recipes_dir = stack_root / "hyperflare-recipes"
        flashinfer_dir = stack_root / "flashinfer"
        recipes_head = command_output(["git", "-C", str(recipes_dir), "rev-parse", "HEAD"]) if recipes_dir.is_dir() else None
        recipes_dirty = command_output(["git", "-C", str(recipes_dir), "status", "--porcelain"]) if recipes_dir.is_dir() else None
        flashinfer_head = command_output(["git", "-C", str(flashinfer_dir), "rev-parse", "HEAD"]) if flashinfer_dir.is_dir() else None
        flashinfer_dirty = command_output(["git", "-C", str(flashinfer_dir), "status", "--porcelain"]) if flashinfer_dir.is_dir() else None
        # Local offline split checkouts only modify pyproject.toml/uv.lock to point at local sibling repos.
        def _only_local_pin_edits(porcelain):
            if porcelain is None:
                return False
            files = {line.split()[-1] for line in porcelain.splitlines() if line.strip()}
            return files <= {"pyproject.toml", "uv.lock"}
        if _only_local_pin_edits(source_dirty):
            source_dirty = ""
        checkout_ok = (recipes_head == recipe["hyperflare_recipes_revision"]
                       and _only_local_pin_edits(recipes_dirty)
                       and flashinfer_head == recipe["flashinfer_revision"]
                       and flashinfer_dirty == "")
    else:
        recipes_dir = source
        flashinfer_dir, flashinfer_head = stack_root / "flashinfer", None
        checkout_ok = True
    revision = resolved_flashinfer(recipes_dir, flashinfer_dir, flashinfer_head)
    dependency_pin = checkout_ok and revision == recipe["flashinfer_revision"]
    if reviewed_stack(recipe):
        from flare_refresh_stack import audit

        try:
            audit(stack_root)
        except (ValueError, OSError, subprocess.CalledProcessError) as error:
            inspection_errors.append(f"export stack verification failed: {error}")
    locks = {name: source / name for name in CARGO_LOCKS}
    locks["uv.lock"] = recipes_dir / "uv.lock"
    lock_hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest()
                   for name, path in locks.items() if path.is_file()}
    return {
        "hostname": platform.node(), "architecture": platform.machine(), "kernel": platform.release(),
        "rank": rank, "disk_path": str(disk_path), "disk_free_bytes": disk.free, "memory_bytes": memory,
        "tools": tools, "native_packages": native_packages,
        "cuda_compiler": command_output([tools["nvcc"], "--version"]) if tools["nvcc"] else None,
        "gpu_driver": command_output(["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"]),
        "incumbent_state": incumbent_serving_state(rank, include_flare_owner=include_flare_owner),
        "inspection_errors": inspection_errors,
        "checkpoint_missing": missing, "source_head": source_head, "source_dirty": source_dirty,
        "resolved_flashinfer_revision": revision,
        "lock_sha256": lock_hashes, "flashinfer_pin_matches": dependency_pin,
    }


def blockers(recipe, facts):
    failures = list(facts.get("inspection_errors", ()))
    if facts["architecture"] != "aarch64":
        failures.append("native build requires Linux aarch64 on the Spark")
    minimum = recipe["head_disk_min_gib" if facts["rank"] == 0 else "worker_disk_min_gib"] * GIB
    if facts["disk_free_bytes"] < minimum:
        failures.append(f"free disk below conservative {minimum // GIB} GiB preparation budget")
    for key, minimum in (("MemFree", recipe["min_free_gib"]), ("MemAvailable", recipe["min_available_gib"])):
        if facts["memory_bytes"].get(key, 0) < minimum * GIB:
            failures.append(f"{key} below {minimum} GiB: build/preparation must wait")
    if facts["incumbent_state"] == "active":
        failures.append("incumbent service is active")
    for key, value in facts["tools"].items():
        if value is None:
            failures.append(f"missing build tool: {key}")
    for key, value in facts["native_packages"].items():
        if value is None:
            failures.append(f"missing pkg-config development package: {key}")
    if facts["source_head"] != recipe["flare_revision"] or facts["source_dirty"] != "":
        failures.append("candidate source is absent, dirty or not at the pinned Flare revision")
    if not set(CARGO_LOCKS).issubset(facts["lock_sha256"]):
        failures.append("candidate dependency lockfiles are incomplete")
    if (not facts["flashinfer_pin_matches"]
            or facts["resolved_flashinfer_revision"] != recipe["flashinfer_revision"]):
        failures.append("FlashInfer dependency declaration/lock do not match the candidate pin")
    if facts["checkpoint_missing"]:
        failures.append("checkpoint assets/shards are incomplete")
    if not facts["gpu_driver"] or "GB10" not in facts["gpu_driver"]:
        failures.append("GB10 driver identity unavailable")
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("render", "inspect", "preflight"))
    parser.add_argument("--recipe", type=Path, default=RECIPE)
    parser.add_argument("--rank", type=int, choices=(0, 1), required=True)
    parser.add_argument("--core")
    args = parser.parse_args()
    recipe = load_recipe(args.recipe)
    if args.action == "render":
        result = render(recipe, args.rank, args.core)
    else:
        result = inspect_host(recipe, args.rank)
        result["blockers"] = blockers(recipe, result)
    print(json.dumps(result, indent=2))
    return int(args.action == "preflight" and bool(result["blockers"]))


if __name__ == "__main__":
    sys.exit(main())
