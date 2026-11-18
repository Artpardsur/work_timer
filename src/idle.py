"""Сколько секунд человек не трогал мышь и клавиатуру, и защита от второй копии.

Только стандартная библиотека: ctypes и функции Windows. На других системах
слежения нет — таймер тогда работает по-старому, перерыв кончается по времени.
"""

from __future__ import annotations

import sys
from typing import Callable, Optional

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _LastInputInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.GetTickCount.restype = wintypes.DWORD
    _kernel32.CreateMutexW.restype = wintypes.HANDLE
    _kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]


def _windows_idle_seconds() -> float:
    info = _LastInputInfo()
    info.cbSize = ctypes.sizeof(info)
    if not _user32.GetLastInputInfo(ctypes.byref(info)):
        return 0.0
    # Оба счётчика 32-битные и переполняются раз в 49 дней — вычитать по модулю.
    millis = (_kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF
    return millis / 1000.0


def idle_source() -> Optional[Callable[[], float]]:
    """Функция «секунды без ввода» или None, если система этого не умеет."""
    if sys.platform != "win32":
        return None
    try:
        _windows_idle_seconds()
    except OSError:
        return None
    return _windows_idle_seconds


_mutex = None


def already_running(name: str = "Local\\WorkTimerSingleInstance") -> bool:
    """True, если таймер уже запущен (вторую копию открывать не нужно)."""
    global _mutex
    if sys.platform != "win32":
        return False
    _mutex = _kernel32.CreateMutexW(None, False, name)
    return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS
