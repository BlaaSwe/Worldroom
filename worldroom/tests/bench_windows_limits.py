"""Run an opt-in benchmark inside a four-physical-core, 16 GB Windows job."""

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import runpy
import sys


def main():
    if os.name != "nt" or ctypes.sizeof(ctypes.c_void_p) != 8:
        raise SystemExit("This benchmark wrapper needs 64-bit Windows.")
    if len(sys.argv) < 3:
        raise SystemExit("Usage: bench_windows_limits.py output-environment.json script.py [args]")
    system = ctypes.WinDLL("kernel32", use_last_error=True)
    ptr = ctypes.c_size_t

    class CpuEntry(ctypes.Structure):
        _fields_ = [
            ("mask", ptr),
            ("relationship", wintypes.DWORD),
            ("payload", ctypes.c_uint64 * 2),
        ]

    class Basic(ctypes.Structure):
        _fields_ = [
            ("perProcessTime", ctypes.c_int64),
            ("perJobTime", ctypes.c_int64),
            ("flags", wintypes.DWORD),
            ("minWorkingSet", ptr),
            ("maxWorkingSet", ptr),
            ("maxProcesses", wintypes.DWORD),
            ("affinity", ptr),
            ("priority", wintypes.DWORD),
            ("scheduling", wintypes.DWORD),
        ]

    class Extended(ctypes.Structure):
        _fields_ = [
            ("basic", Basic),
            ("ioCounters", ctypes.c_uint64 * 6),
            ("processMemory", ptr),
            ("jobMemory", ptr),
            ("peakProcessMemory", ptr),
            ("peakJobMemory", ptr),
        ]

    def checked(outcome):
        if not outcome:
            raise ctypes.WinError(ctypes.get_last_error())
        return outcome

    count = wintypes.DWORD()
    system.GetLogicalProcessorInformation(None, ctypes.byref(count))
    data = (CpuEntry * (count.value // ctypes.sizeof(CpuEntry)))()
    checked(system.GetLogicalProcessorInformation(data, ctypes.byref(count)))
    masks = [entry.mask for entry in data if entry.relationship == 0]
    if len(masks) < 4:
        raise SystemExit("Need four physical cores.")
    mask = 0
    for physical in masks[:4]:
        mask |= physical
    system.CreateJobObjectW.restype = wintypes.HANDLE
    job = wintypes.HANDLE(checked(system.CreateJobObjectW(None, None)))
    limits = Extended()
    limits.basic.flags = 0x10 | 0x200  # affinity and aggregate job memory
    limits.basic.affinity = mask
    limits.jobMemory = 16_000_000_000
    checked(system.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)))
    checked(system.AssignProcessToJobObject(job, wintypes.HANDLE(-1)))
    process_mask, system_mask = ptr(), ptr()
    checked(
        system.GetProcessAffinityMask(
            wintypes.HANDLE(-1), ctypes.byref(process_mask), ctypes.byref(system_mask)
        )
    )
    assert process_mask.value == mask
    report, target = map(Path, sys.argv[1:3])
    sys.argv = [str(target), *sys.argv[3:]]
    sys.path[0] = str(target.resolve().parent)
    try:
        runpy.run_path(str(target), run_name="__main__")
    finally:
        actual = Extended()
        checked(
            system.QueryInformationJobObject(
                job, 9, ctypes.byref(actual), ctypes.sizeof(actual), None
            )
        )
        report.write_text(
            json.dumps(
                {
                    "physicalCoresOnHost": len(masks),
                    "physicalCoreMasksUsed": masks[:4],
                    "verifiedProcessAffinity": mask,
                    "allowedLogicalCpus": mask.bit_count(),
                    "aggregateCommitLimitBytes": actual.jobMemory,
                    "peakJobCommitBytes": actual.peakJobMemory,
                    "caveat": "Windows job limits application CPU affinity and aggregate committed memory. Host OS cache, storage and other users still use the full physical machine.",
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        system.CloseHandle(job)


if __name__ == "__main__":
    main()
