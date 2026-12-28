"""Worker processes for the heavy steps: how many fit in the memory that is free, and the memory this process has used.

Used by terrain_tex.py and vineyards.py. Imports nothing of the map.
"""
from __future__ import annotations

import os

SPARE_GB = 1.0            # left free for the rest of the PC


def free_gb():
    """Memory that can still be used, in GB: the RAM or what Windows can still promise (RAM + page file), the smaller one.
    None if it is not known."""
    if os.name != "nt":
        return None
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (k, ctypes.c_ulonglong) for k in ("ram", "ram_free", "commit", "commit_free", "virt", "virt_free", "ext")]
    st = Status(length=ctypes.sizeof(Status))
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
        return None
    return min(st.ram_free, st.commit_free) / 2 ** 30


def workers(free, process_gb, most):
    """Worker processes of process_gb that fit in the free memory (GB, None = not known): 1 to most."""
    if free is None:
        return most
    return max(1, min(most, int((free - SPARE_GB) / process_gb)))


def pool_size(process_gb, most):
    """workers() with the memory that is free now, said in the log. For a ProcessPoolExecutor that is created right after: its
    processes do no linear algebra, and OpenBLAS reserves about 60 MB in each one for every core of the PC."""
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    free = free_gb()
    n = workers(free, process_gb, most)
    print(f"{n} processes" + (f" ({free:.1f} GB of memory free)" if free is not None else ""), flush=True)
    return n


def peak_gb():
    """Most memory this process has used so far, in GB (None if it is not known)."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
            (k, ctypes.c_size_t) for k in ("peak_ram", "ram", "a", "b", "c", "d", "commit", "peak_commit")]
    c = Counters(size=ctypes.sizeof(Counters))
    k32 = ctypes.WinDLL("kernel32")
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    if not k32.K32GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.size):
        return None
    return c.peak_commit / 2 ** 30
