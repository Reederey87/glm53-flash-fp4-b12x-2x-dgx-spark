"""Release completed core and prefix-cache file pages before the unchanged memory gate.

Linux POSIX_FADV_DONTNEED is advisory and does not delete file data. Flush first;
the following preflight still decides whether enough physical memory is free.
"""
import fcntl
import json
import os
from pathlib import Path
import pwd
import stat
import subprocess


def advise_files(directory, pattern):
    """Advise stable regular files without following symlinks or reading contents."""
    if directory.resolve() != directory.absolute():
        raise RuntimeError(f'unexpected symlink in cache directory: {directory}')
    files = total = 0
    for path in directory.rglob(pattern):
        if path.is_symlink() or not path.is_file():
            continue
        if not path.resolve().is_relative_to(directory):
            raise RuntimeError(f'path escaped cache directory: {path}')
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode):
                raise RuntimeError(f'not a regular cache file: {path}')
            os.fsync(fd)
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
            after = path.stat(follow_symlinks=False)
            for field in ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns'):
                if getattr(before, field) != getattr(after, field):
                    raise RuntimeError(f'file changed during cache release: {path}')
            files += 1
            total += before.st_size
        finally:
            os.close(fd)
    return {'files': files, 'file_bytes_advised': total}


def release(root, recipe):
    cores = advise_files(root / 'cores', '*')
    disk = recipe.get('prefix_cache_disk')
    prefix = {'files': 0, 'file_bytes_advised': 0}
    if disk and disk != 'off':
        directory = Path(disk)
        if directory == root or not directory.resolve().is_relative_to(root):
            raise RuntimeError('prefix cache must be inside the runtime root')
        prefix = advise_files(directory, '*.ckpt')
    return {**cores, 'prefix_cache': prefix, 'data_deleted': False,
            'memory_gate_still_required': True}


def main():
    root = Path('/home/nvidia/b12x-flare')
    if pwd.getpwuid(os.getuid()).pw_name != 'nvidia':
        raise RuntimeError('run as the candidate owner nvidia')
    with (root / 'local/gpu-operation.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for rank in (0, 1):
            for phase in ('qualify', 'build', 'prepare', 'serve'):
                unit = f'b12x-flare{"" if phase == "serve" else "-" + phase}@{rank}.service'
                result = subprocess.run(['systemctl', '--user', 'show', unit, '-p', 'ActiveState', '--value'],
                                        check=True, capture_output=True, text=True)
                if result.stdout.strip() not in ('inactive', 'failed'):
                    raise RuntimeError(f'{unit} is not stopped')
        from flare_candidate import RECIPE, load_recipe
        from flare_run import serving_recipe
        recipe = serving_recipe(load_recipe(RECIPE))
        if Path(recipe['runtime_root']) != root:
            raise RuntimeError('runtime root differs from recipe')
        print(json.dumps(release(root, recipe)))


if __name__ == '__main__':
    main()
