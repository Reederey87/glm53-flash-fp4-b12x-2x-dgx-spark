"""Collect one pre-launch receipt per stopped rank, before each A/B arm."""

import argparse
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import time

from flare_candidate import GIB, RECIPE, load_recipe
from flare_run import serving_recipe

# First value serialized by helios/src/execution/parallel/wire.rs::layout.
WIRE_LAYOUTS = {
    "571a44712a281dd2b523585ad57a8811405d063d": 6,
    "026d20da3e6e043a0da8268be737b6e416006fba": 6,
    "1204b6d1e03941487feb877e937a622cb47aea5b": 10,
    "395a4a2185b16318098862e7cdcdc34799d68de8": 11,
    "a0df39ba0943e6fa75072600f3da433b0c1167f5": 11,
    "4c89a8c92da7b4f54bf927141b76bcf8487c9c3d": 13,  # v0.7.8
}
# Exported proxy contract, distinct from the highest ABI supported by a binary.
CORE_ABIS = {
    "613673456e58fdcb356ff23a6b6374f2cdefea1acae21f167497427a27973aae": 14,
    # stack-075 exports (Flare a0df39ba, FlashInfer 2a609f33, recipes ba577682), 2026-12-17.
    "24b398228040ee92734f431735c05fe8d871915d56c457192ce64edc31746421": 15,  # text
    "cdcf80016270037c562cb6536db4c45f72633f5c66b38c6b1d581e3b6626c547": 15,  # vision (production)
}


def device_read():
    import torch

    size = 4 * GIB
    data = torch.ones(size // 4, device="cuda", dtype=torch.float32)
    result = data.sum()
    start = torch.cuda.Event(enable_timing=True)
    end = torch.cuda.Event(enable_timing=True)
    samples = []
    for _ in range(7):
        start.record()
        torch.sum(data, dim=0, out=result)
        end.record()
        end.synchronize()
        samples.append(start.elapsed_time(end))
    if result.item() != data.numel():
        raise ValueError("device reduction failed")
    return {
        "bytes": size,
        "method": "torch.sum float32",
        "samples_ms": samples,
        "median_GB_s": size / statistics.median(samples) / 1e6,
    }


def collect(root, rank, arm, starts, buddyinfo, probe):
    native = root / "native" / arm
    raw = (native / "manifest.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != arm:
        raise ValueError("arm manifest changed")
    manifest = json.loads(raw)
    if hashlib.sha256((native / "flare").read_bytes()).hexdigest() != manifest["binary_sha256"]:
        raise ValueError("arm binary changed")
    core = json.loads((root / "local/accepted-core.json").read_text())["core_id"]
    revision = manifest["flare_binary_revision"]
    return {
        "rank": rank,
        "native_arm": arm,
        "binary_revision": revision,
        "core_id": core,
        "wire_schema": WIRE_LAYOUTS[revision],
        "proxy_abi": CORE_ABIS[core],
        "relaunches_since_boot": starts,
        "buddyinfo": buddyinfo,
        "device_read": probe(),
    }


def load_pair(paths):
    rows = [json.loads(Path(path).read_text()) for path in paths]
    if [r["rank"] for r in rows] != [0, 1]:
        raise ValueError("expected head and worker evidence")
    for key in ("native_arm", "binary_revision", "core_id", "wire_schema", "proxy_abi"):
        if rows[0][key] != rows[1][key]:
            raise ValueError(f"rank evidence disagrees on {key}")
    for row in rows:
        if (
            not row["buddyinfo"]
            or row["relaunches_since_boot"] < 0
            or row["device_read"]["bytes"] != 4 * GIB
            or row["device_read"]["median_GB_s"] <= 0
        ):
            raise ValueError("incomplete arm evidence")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rank", type=int, choices=(0, 1), required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    recipe = serving_recipe(load_recipe(RECIPE))
    root = Path(recipe["runtime_root"])
    unit = f"b12x-flare@{args.rank}.service"
    state = subprocess.check_output(
        ["systemctl", "--user", "show", unit, "-p", "ActiveState", "--value"], text=True
    ).strip()
    mem = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
    if (
        state != "inactive"
        or int(mem["MemFree"].split()[0]) * 1024 < 90 * GIB
        or int(mem["MemAvailable"].split()[0]) * 1024 < 100 * GIB
    ):
        raise RuntimeError("probe requires a stopped rank and idle memory")
    # Before launch N+1, N prior starts means this arm is relaunch N.
    journal = subprocess.check_output(
        [
            "journalctl",
            "--user",
            "-b",
            "-u",
            unit,
            "--no-pager",
            "-o",
            "json",
            "MESSAGE_ID=39f53479d3a045ac8e11786248231fbf",
        ],
        text=True,
    )
    starts = sum(json.loads(line).get("USER_UNIT") == unit for line in journal.splitlines())
    row = collect(
        root,
        args.rank,
        recipe["native_arm"],
        starts,
        Path("/proc/buddyinfo").read_text(),
        device_read,
    )
    row.update(
        boot_id=Path("/proc/sys/kernel/random/boot_id").read_text().strip(), sampled_at=time.time()
    )
    with args.out.open("x") as out:
        print(json.dumps(row, indent=2), file=out)


if __name__ == "__main__":
    main()
