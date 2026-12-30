"""Local readings in MiB and crash-released, process-wide file reservations."""
import ctypes
from contextlib import contextmanager
import os
from pathlib import Path
import shutil

if os.name == "nt":
    import msvcrt
else:
    import fcntl


class Occupied(Exception):
    pass


@contextmanager
def reserve(root, name, owner):
    # Lock byte zero. The adjacent label remains readable by the inspector.
    path = root / (name + ".lock")
    with open(os.open(path, os.O_RDWR | os.O_CREAT, 0o600), "r+b", buffering=0) as f:
        try:
            if os.name == "nt":
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise Occupied(name) from exc
        f.seek(1)
        f.write(owner.encode("ascii"))
        f.truncate()
        try:
            yield
        finally:
            f.truncate(1)
            # Closing the handle also releases the lock on abnormal exit.


def gpu_owner(root):
    try:
        with (root / "gpu.lock").open("rb") as f:
            f.seek(1)
            label = f.read(128).decode("ascii")
    except FileNotFoundError:
        return None
    if label:
        try:
            with reserve(root, "gpu", ""):
                return None  # stale label from a dead process
        except Occupied:
            return label
    return None


def readings(root):
    ram = disk = None
    try:
        if os.name == "nt":
            # MEMORYSTATUSEX: two DWORDs followed by seven DWORDLONGs.
            data = (ctypes.c_uint64 * 8)()
            data[0] = ctypes.sizeof(data)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(data)):
                ram = data[2] // 2**20
        else:
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemAvailable:"):
                    ram = int(line.split()[1]) // 1024
    except (OSError, ValueError):
        pass
    try:
        disk = shutil.disk_usage(root).free // 2**20
    except OSError:
        pass
    return {"ram": ram, "disk": disk, "vram": None}


def shortage(values, limits, gpu):
    for key in ("ram", "disk", "vram"):
        if key == "vram" and not gpu:
            continue
        value = values.get(key)
        if type(value) is not int or value < 0:
            return f"resource_wait: {key.upper()} reading unavailable"
        if value < limits[key]:
            return f"resource_wait: {key.upper()} {value} MiB free, need {limits[key]} MiB"
    return None
