"""Pin and audit the isolated GLM export sources (v0.7.4 and v0.7.5 stacks). No installation or service control."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import tomllib
from pathlib import Path

CHECKPOINT = "76348ddb2be2e35e39ecfc00e75dc07703f4f3d5"
INDEX_SHA256 = "1981941b2fabb9271ae3a3cb76be6ea41927f730b6633471d3c147106703aeea"
INDEX_SIZE = 35_266_806
LOCAL = {
    "hyperflare-recipes": {"editable": "."},
    "ignition": {"editable": "../flare"},
    "flashinfer-python": {"editable": "../flashinfer"},
    "flare-heliopause": {"directory": "../flare/heliopause"},
}
PILLOW = "13.0.0"
KIT = Path(__file__).resolve().parents[1]
# Reviewed export stacks, keyed by Flare revision. "fixes" are upstream commits that must be ancestors
# of the pinned revision (the v0.7.4 stack carries the rest as overlay patches; see flare_provenance).
RELEASES = {
    "1204b6d1e03941487feb877e937a622cb47aea5b": {
        "directory": "stack-074",
        "revisions": {
            "flare": "1204b6d1e03941487feb877e937a622cb47aea5b",
            "hyperflare-recipes": "d14ddc9c90bb98e4367119d809f8cb51c58a265e",
            "flashinfer": "068de258d189fce487505cdfe032e6ab9f052d1c",
        },
        "fixes": {
            "flare": (
                "452c36866041a79bbc949d65dd0a8f29f1cdc5de",
                "0fca993805e7e3ec204d2cf78430946ebf556f76",
                "9cd0cfadd167da2474db809bb49081df054583e0",
            ),
            "hyperflare-recipes": (
                "063508a1949a188ea7872ba13050ba25792a6a87",
                "50080ae34ed9fd279554a2551052ab6af0eb342b",
            ),
            "flashinfer": (
                "314f72d4f262a84d527bd4ceea61fa08c8f4aa3f",
                "9073e670fa824379f1c12691e8e35141582e812e",
            ),
        },
        "lock": KIT / "recipes/flare-074/uv.lock",
        "lock_sha256": "e691a420a3d3f4bb715b0f29d387232cc84ae52aa3334dacace167af7090d42f",
    },
    "a0df39ba0943e6fa75072600f3da433b0c1167f5": {
        "directory": "stack-075",
        "revisions": {
            "flare": "a0df39ba0943e6fa75072600f3da433b0c1167f5",
            "hyperflare-recipes": "ba5776820a0dca643d7e05670f39bd5b9db4b3a6",
            "flashinfer": "2a609f33da9d1704204503b8eb5a30cceb9d9133",
        },
        # The v0.7.4 ancestry plus the export fixes v0.7.4 carried as overlays, now merged upstream:
        # Flare #1127; recipes #336 and #382; FlashInfer #437, #397, #356, #490.
        "fixes": {
            "flare": (
                "452c36866041a79bbc949d65dd0a8f29f1cdc5de",
                "0fca993805e7e3ec204d2cf78430946ebf556f76",
                "9cd0cfadd167da2474db809bb49081df054583e0",
                "f24cfa2610ec4f523774c5563054dfee1d9df0aa",
            ),
            "hyperflare-recipes": (
                "063508a1949a188ea7872ba13050ba25792a6a87",
                "50080ae34ed9fd279554a2551052ab6af0eb342b",
                "d727f9dd6d9e99169214f5f590fcbc569b25cf21",
                "99e4b8ef70f4bf177a40b19033e07f7eb25747bb",
            ),
            "flashinfer": (
                "314f72d4f262a84d527bd4ceea61fa08c8f4aa3f",
                "9073e670fa824379f1c12691e8e35141582e812e",
                "c4bcaf71ee79278c03dd9e4772e930b895340849",
                "06b7344ca0be7b3d26ae242332b274447d9e7eee",
                "86fa5adce1c4a20994cc23249433cc59b785794b",
                "3bff0392a15539a1a06d4e696c18f5a125c85a87",
            ),
        },
        "lock": KIT / "recipes/flare-075/uv.lock",
        "lock_sha256": "e5a35494d1bcedaab1bcd4a39c4552d4aec355cd463b72d2bbe66d9ec2283b29",
    },
}
# The original v0.7.4 names, kept for existing callers.
_V074 = RELEASES["1204b6d1e03941487feb877e937a622cb47aea5b"]
REVISIONS, FIXES, RELEASE_DIR = _V074["revisions"], _V074["fixes"], _V074["directory"]
LOCK, LOCK_SHA256 = _V074["lock"], _V074["lock_sha256"]


def release(flare_revision):
    try:
        return RELEASES[flare_revision]
    except KeyError:
        raise ValueError("no reviewed export stack for this Flare revision") from None


def release_for_directory(base):
    matches = [r for r in RELEASES.values() if r["directory"] == base.name]
    if len(matches) != 1:
        raise ValueError("need a dedicated, non-symlinked reviewed stack directory")
    return matches[0]


def validate_recipe(recipe):
    pins = release(recipe.get("flare_revision"))["revisions"]
    if (
        recipe.get("checkpoint_revision") != CHECKPOINT
        or recipe.get("model") != "nvidia/GLM-5.3-Flash-FP4-Local"
    ):
        raise ValueError("unreviewed GLM checkpoint")
    for name, rev in pins.items():
        if recipe.get(name.replace("-", "_") + "_revision") != rev:
            raise ValueError(f"export requires reviewed {name} pin {rev}")


def verified_weight_map(snapshot):
    """Authenticate the index before parsing. Permit both Hub blob layouts on the Sparks."""
    repo = snapshot.parents[1]
    hub = repo.parent.resolve(strict=True)
    if snapshot.resolve(strict=True) != hub / repo.name / "snapshots" / CHECKPOINT:
        raise ValueError("unexpected checkpoint snapshot path")

    def resolve(name):
        file = (snapshot / name).resolve(strict=True)
        shared = file.parent == hub / "blobs" / file.name[:2] and re.fullmatch(
            "[0-9a-f]{64}", file.name
        )
        if not (
            file.is_relative_to(snapshot.resolve())
            or file.parent == hub / repo.name / "blobs"
            or shared
        ):
            raise ValueError("checkpoint file outside the pinned cache")
        if not file.is_file() or not file.stat().st_size:
            raise ValueError("missing or empty checkpoint file")
        return file

    index = resolve("model.safetensors.index.json")
    if index.stat().st_size != INDEX_SIZE:
        raise ValueError("checkpoint index size differs from the pinned revision")
    with index.open("rb") as f:
        data = f.read(INDEX_SIZE + 1)
    if hashlib.sha256(data).hexdigest() != INDEX_SHA256:
        raise ValueError("checkpoint index digest differs from the pinned revision")
    weights = json.loads(data)["weight_map"]
    for name in set(weights.values()):
        resolve(name)
    return weights


def pin_project(name, text):
    old = 'flashinfer-python = { git = "https://github.com/local-inference-lab/flashinfer.git", branch = "main" }'
    if text.count(old) != 1:
        raise ValueError("unexpected FlashInfer dependency declaration")
    text = text.replace(old, 'flashinfer-python = { path = "../flashinfer", editable = true }')
    if name == "flare":
        # Pin only the Python preparation dependency, identically on both export arms.
        old = '"Pillow==12.3.0",'
        if text.count(old) != 1:
            raise ValueError("unexpected upstream Pillow declaration")
        text = text.replace(old, f'"Pillow=={PILLOW}",')
    if name == "hyperflare-recipes":
        old = 'ignition = { git = "https://github.com/NVIDIA/hyperflare-inference.git", branch = "main" }'
        if text.count(old) != 1:
            raise ValueError("unexpected Ignition dependency declaration")
        text = text.replace(
            old,
            'ignition = { path = "../flare", editable = true }\n'
            'flare-heliopause = { path = "../flare/heliopause" }',
        )
    return text


def check_lock(lock):
    packages = tomllib.loads(lock)["package"]
    if [p.get("version") for p in packages if p["name"] == "pillow"] != [PILLOW]:
        raise ValueError("uv.lock must select the reviewed Pillow version")
    for name, source in LOCAL.items():
        matches = [p["source"] for p in packages if p["name"] == name]
        if matches != [source]:
            raise ValueError(f"uv.lock must select the local {name} exactly once")
    if any("git" in pkg["source"] for pkg in packages):
        raise ValueError("unexpected Git dependency in export lock")


def verified_lock(path, digest=LOCK_SHA256):
    if path.is_symlink() or not path.is_file():
        raise ValueError("missing independent export lock")
    contents = path.read_bytes()
    if hashlib.sha256(contents).hexdigest() != digest:
        raise ValueError("export dependency lock drift")
    check_lock(contents.decode())
    return contents


def verify_environment(project, env):
    """Resolve the actual no-sync console script and module paths before launching either rank."""
    venv = project / ".venv"
    executable = venv / "bin/ignition"
    if venv.is_symlink() or not executable.is_file():
        raise ValueError("missing dedicated Ignition environment")
    probe = """import importlib.util, json, shutil, sys
import PIL
modules = ("hyperflare_recipes", "ignition", "flashinfer", "flare_heliopause")
print(json.dumps([PIL.__version__, PIL.__file__, sys.prefix, shutil.which("ignition"),
                  *(importlib.util.find_spec(m).origin for m in modules)]))
"""
    paths = json.loads(
        subprocess.check_output(
            ["uv", "run", "--offline", "--no-sync", "python", "-P", "-c", probe],
            cwd=project,
            env=env,
            text=True,
        )
    )
    if paths[0] != PILLOW:
        raise ValueError("installed Pillow differs from the reviewed export lock")
    pil, prefix, cli, recipes, ignition, flashinfer, bridge = (Path(s).resolve() for s in paths[1:])
    base = project.parent
    if (
        prefix != venv
        or not pil.is_relative_to(venv)
        or cli != executable
        or recipes.parent != project / "hyperflare_recipes"
        or ignition.parent != base / "flare/ignition"
        or flashinfer.parent != base / "flashinfer/flashinfer"
        or not bridge.is_relative_to(venv)
    ):
        raise ValueError("export imports escaped the reviewed stack")


def git(path, *args):
    return subprocess.check_output(["git", "-C", path, *args], text=True)


def audit(base, *, pin=False):
    """Allow only the reviewed local sources, preparation dependency and lock."""
    if base.resolve() != base.absolute():
        raise ValueError("need a dedicated, non-symlinked reviewed stack directory")
    stack = release_for_directory(base)
    updates = {}
    for name, revision in stack["revisions"].items():
        repo = base / name
        if repo.is_symlink() or not (repo / ".git").is_dir():
            raise ValueError(f"expected independent clone for {name}")
        if git(repo, "rev-parse", "HEAD").strip() != revision:
            raise ValueError(f"unexpected {name} revision")
        for fix in stack["fixes"][name]:
            git(repo, "merge-base", "--is-ancestor", fix, revision)
        dirty = set(
            git(repo, "status", "--porcelain", "-z", "--untracked-files=all").split("\0")
        ) - {""}
        allowed = set()
        if not pin and name != "flashinfer":
            allowed.add(" M pyproject.toml")
            if name == "hyperflare-recipes":
                allowed.add("?? uv.lock")
        if dirty - allowed:
            raise ValueError(f"unexpected changes in {name}")
        if name != "flashinfer":
            path = repo / "pyproject.toml"
            expected = pin_project(name, git(repo, "show", "HEAD:pyproject.toml"))
            if path.is_symlink() or (not pin and path.read_text() != expected):
                raise ValueError(f"{name} dependency metadata drift")
            updates[path] = expected
    lock = base / "hyperflare-recipes/uv.lock"
    if pin:
        contents = verified_lock(stack["lock"], stack["lock_sha256"])
        if lock.exists() or lock.is_symlink() or (lock.parent / ".venv").exists():
            raise ValueError("refusing to repin an existing environment")
        for path, text in updates.items():
            with path.with_suffix(".tmp").open("x") as out:
                out.write(text)
            path.with_suffix(".tmp").replace(path)
        with lock.open("xb") as out:
            out.write(contents)
    else:
        verified_lock(lock, stack["lock_sha256"])
    files = [*updates, lock]
    return {
        "revisions": stack["revisions"],
        "ancestors": stack["fixes"],
        "sha256": {
            str(p.relative_to(base)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("pin", "verify", "verify-sources"))
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    base = args.directory.absolute()
    report = audit(base, pin=args.action == "pin")
    if args.action == "verify":
        verify_environment(base / "hyperflare-recipes", os.environ.copy())
        report["environment_verified"] = True
    print(json.dumps(report, indent=2))
