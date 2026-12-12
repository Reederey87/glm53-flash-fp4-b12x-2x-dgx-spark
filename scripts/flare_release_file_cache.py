"""Release completed core and prefix file pages before the unchanged memory gate.

Linux POSIX_FADV_DONTNEED is advisory and does not delete file data. Flush first;
the following preflight still decides whether enough physical memory is free.
"""
import fcntl
import json
import os
import pwd
import stat
import subprocess
from pathlib import Path


def release_prefix_payloads(directory):
    """Keep the front of each record hot for Selene's metadata scan.

    The 64 KiB window covers typical startup reads on this deployment. Larger
    packed directories can be read back from disk. Never parse or rewrite data.
    """
    page = os.sysconf('SC_PAGESIZE')
    offset = ((64 * 1024 + page - 1) // page) * page
    report = {'offset': offset, 'files': 0, 'bytes_advised': 0, 'errors': 0}

    def failed(_error):
        report['errors'] += 1

    if not directory.exists():
        return report
    for _, _, names, parent in os.fwalk(directory, follow_symlinks=False, onerror=failed):
        for name in names:
            if not name.endswith('.ckpt'):
                continue
            try:
                info = os.stat(name, dir_fd=parent, follow_symlinks=False)
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                        or info.st_uid != os.getuid() or info.st_size <= offset):
                    continue
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
                try:
                    before = os.fstat(fd)
                    if not os.path.samestat(info, before) or before.st_nlink != 1:
                        raise RuntimeError('prefix file replaced before cache release')
                    os.fdatasync(fd)
                    os.posix_fadvise(fd, offset, 0, os.POSIX_FADV_DONTNEED)
                    after = os.stat(name, dir_fd=parent, follow_symlinks=False)
                    if (not os.path.samestat(before, after) or before.st_size != after.st_size
                            or before.st_ctime_ns != after.st_ctime_ns
                            or before.st_mtime_ns != after.st_mtime_ns):
                        raise RuntimeError('prefix file changed during cache release')
                    report['files'] += 1
                    report['bytes_advised'] += before.st_size - offset
                finally:
                    os.close(fd)
            except OSError as error:
                # File advice is optional. The two-rank memory gate remains mandatory.
                failed(error)
    return report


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
        cores = root / 'cores'
        files, total = 0, 0
        for path in cores.rglob('*'):
            if path.is_symlink() or not path.is_file():
                continue
            if not path.resolve().is_relative_to(cores):
                raise RuntimeError(f'path escaped candidate cores: {path}')
            with path.open('rb') as file:
                before = os.fstat(file.fileno())
                os.fsync(file.fileno())
                os.posix_fadvise(file.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
                after = os.fstat(file.fileno())
                for field in ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns'):
                    if getattr(before, field) != getattr(after, field):
                        raise RuntimeError(f'core changed during cache release: {path}')
                files += 1
                total += before.st_size
        prefix = release_prefix_payloads(root / 'prefix-cache')
        print(json.dumps({'files': files, 'file_bytes_advised': total, 'data_deleted': False,
                          'prefix_cache': prefix,
                          'memory_gate_still_required': True}))


if __name__ == '__main__':
    main()
