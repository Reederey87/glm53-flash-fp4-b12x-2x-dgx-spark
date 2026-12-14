"""Pin and audit the isolated GLM v0.7.4 export sources. No installation or service control."""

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
REVISIONS = {
    "flare": "1204b6d1e03941487feb877e937a622cb47aea5b",
    "hyperflare-recipes": "d14ddc9c90bb98e4367119d809f8cb51c58a265e",
    "flashinfer": "068de258d189fce487505cdfe032e6ab9f052d1c",
}
FIXES = {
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
}
LOCAL = {
    "hyperflare-recipes": {"editable": "."},
    "ignition": {"editable": "../flare"},
    "flashinfer-python": {"editable": "../flashinfer"},
    "flare-heliopause": {"directory": "../flare/heliopause"},
}
RELEASE_DIR = "stack-074"
PILLOW = "13.0.0"
LOCK = Path(__file__).resolve().parents[1] / "recipes/flare-074/uv.lock"
LOCK_SHA256 = "e691a420a3d3f4bb715b0f29d387232cc84ae52aa3334dacace167af7090d42f"


def validate_recipe(recipe):
    if (
        recipe.get("checkpoint_revision") != CHECKPOINT
        or recipe.get("model") != "nvidia/GLM-5.3-Flash-FP4-Local"
    ):
        raise ValueError("unreviewed GLM checkpoint")
    for name, rev in REVISIONS.items():
        if recipe.get(name.replace("-", "_") + "_revision") != rev:
            raise ValueError(f"v0.7.4 export requires reviewed {name} pin {rev}")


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


def verified_lock(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("missing independent v0.7.4 lock")
    contents = path.read_bytes()
    if hashlib.sha256(contents).hexdigest() != LOCK_SHA256:
        raise ValueError("v0.7.4 dependency lock drift")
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
    if base.name != RELEASE_DIR or base.resolve() != base.absolute():
        raise ValueError("need a dedicated, non-symlinked stack-074 directory")
    updates = {}
    for name, revision in REVISIONS.items():
        repo = base / name
        if repo.is_symlink() or not (repo / ".git").is_dir():
            raise ValueError(f"expected independent clone for {name}")
        if git(repo, "rev-parse", "HEAD").strip() != revision:
            raise ValueError(f"unexpected {name} revision")
        for fix in FIXES[name]:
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
        contents = verified_lock(LOCK)
        if lock.exists() or lock.is_symlink() or (lock.parent / ".venv").exists():
            raise ValueError("refusing to repin an existing environment")
        for path, text in updates.items():
            with path.with_suffix(".tmp").open("x") as out:
                out.write(text)
            path.with_suffix(".tmp").replace(path)
        with lock.open("xb") as out:
            out.write(contents)
    else:
        verified_lock(lock)
    files = [*updates, lock]
    return {
        "revisions": REVISIONS,
        "ancestors": FIXES,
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
