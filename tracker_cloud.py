"""Whether a sync program has uploaded a file: Windows' own cloud file state, for Check now. Windows only.

It only asks for the directory entry of a file (FindFirstFileW): the file is never opened, so a cloud-only one is not
downloaded. Anything that is not a clear answer (a plain file, another sync program, any error) is "cannot tell".
"""
import os

PLACEHOLDER = 0x1      # CF_PLACEHOLDER_STATE_PLACEHOLDER: the sync program knows the file as a cloud file
IN_SYNC = 0x8          # CF_PLACEHOLDER_STATE_IN_SYNC: what is here is in the cloud
INVALID = 0xffffffff
EXPOSE = 2             # PHCM_EXPOSE_PLACEHOLDERS: without it every file looks like a plain one


def _state(path):
    """The cloud state of one file, None when Windows does not give one."""
    import ctypes
    from ctypes import wintypes

    class FindData(ctypes.Structure):
        _fields_ = [("attr", wintypes.DWORD), ("created", wintypes.FILETIME), ("accessed", wintypes.FILETIME),
                    ("written", wintypes.FILETIME), ("high", wintypes.DWORD), ("low", wintypes.DWORD),
                    ("tag", wintypes.DWORD), ("reserved", wintypes.DWORD), ("name", wintypes.WCHAR * 260),
                    ("short", wintypes.WCHAR * 14)]
    kernel, cloud = ctypes.WinDLL("kernel32"), ctypes.WinDLL("cldapi")
    kernel.FindFirstFileW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(FindData)]
    kernel.FindFirstFileW.restype = wintypes.HANDLE
    kernel.FindClose.argtypes = [wintypes.HANDLE]
    cloud.CfGetPlaceholderStateFromFindData.argtypes = [ctypes.POINTER(FindData)]
    cloud.CfGetPlaceholderStateFromFindData.restype = wintypes.DWORD
    data = FindData()
    handle = kernel.FindFirstFileW(path, ctypes.byref(data))
    if handle in (None, wintypes.HANDLE(-1).value):
        return None
    kernel.FindClose(handle)
    state = cloud.CfGetPlaceholderStateFromFindData(ctypes.byref(data))
    return None if state == INVALID else state


def _expose():
    """Show placeholders to this thread only; returns what undoes it."""
    import ctypes
    mode = ctypes.WinDLL("ntdll").RtlSetThreadPlaceholderCompatibilityMode
    mode.argtypes, mode.restype = [ctypes.c_byte], ctypes.c_byte
    old = mode(EXPOSE)
    return lambda: mode(old) if old >= 0 else None


# FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS and FILE_ATTRIBUTE_OFFLINE: the content is not on this disk
_CLOUD_ONLY = 0x400000 | 0x1000


def cloud_only(path):
    """True when the file is only in the cloud: its size is the full one, reading it would download it. Asked from the
    attributes, so nothing is opened; False where there are none, or the file cannot be looked at."""
    try:
        return bool(getattr(os.stat(path), "st_file_attributes", 0) & _CLOUD_ONLY)
    except OSError:
        return False


def uploaded(paths):
    """True when every one of these files is uploaded, False when one of them is still on its way, None when it cannot
    be told. Never raises."""
    if os.name != "nt" or not paths:
        return None
    try:
        undo = _expose()
        try:
            states = [_state(p) for p in paths]
        finally:
            undo()
    except Exception:
        return None
    if any(s is None or not s & PLACEHOLDER for s in states):
        return None
    return all(s & IN_SYNC for s in states)
