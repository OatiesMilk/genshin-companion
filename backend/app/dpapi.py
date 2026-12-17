"""Windows DPAPI (CryptProtectData / CryptUnprotectData) helpers for persisted secrets."""

from __future__ import annotations

import base64
import binascii
import ctypes
import sys
from typing import Any

DPAPI_PREFIX = "dpapi:"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01


def is_dpapi_value(value: str | None) -> bool:
    """Return True if value carries the encrypted DPAPI storage prefix."""
    return isinstance(value, str) and value.startswith(DPAPI_PREFIX)


if sys.platform == "win32":
    from ctypes import wintypes

    class _DataBlob(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
        ]

    def _get_win32_crypto_funcs() -> tuple[Any, Any]:
        crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        crypt32.CryptProtectData.argtypes = [
            ctypes.POINTER(_DataBlob),
            wintypes.LPCWSTR,
            ctypes.POINTER(_DataBlob),
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(_DataBlob),
        ]
        crypt32.CryptProtectData.restype = wintypes.BOOL

        crypt32.CryptUnprotectData.argtypes = [
            ctypes.POINTER(_DataBlob),
            ctypes.POINTER(wintypes.LPWSTR),
            ctypes.POINTER(_DataBlob),
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(_DataBlob),
        ]
        crypt32.CryptUnprotectData.restype = wintypes.BOOL

        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        return crypt32, kernel32


def protect_secret(plaintext: str) -> str:
    """Encrypt plaintext under the current Windows user's DPAPI key."""
    if sys.platform != "win32":
        return plaintext

    raw_bytes = plaintext.encode("utf-8")
    buf = ctypes.create_string_buffer(raw_bytes, len(raw_bytes))
    in_blob = _DataBlob(
        cbData=len(raw_bytes),
        pbData=ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)),
    )
    out_blob = _DataBlob()
    crypt32, kernel32 = _get_win32_crypto_funcs()
    if not crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "GenshinCompanionCookie",
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        encrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))
    return f"{DPAPI_PREFIX}{base64.b64encode(encrypted).decode('ascii')}"


def unprotect_secret(stored: str) -> str | None:
    """Decrypt a dpapi:-prefixed secret, or pass through legacy plaintext values."""
    if not isinstance(stored, str):
        return None
    if not stored.startswith(DPAPI_PREFIX):
        return stored
    if sys.platform != "win32":
        return None

    encoded = stored[len(DPAPI_PREFIX) :].strip()
    if not encoded:
        return None
    try:
        cipher_bytes = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        return None

    buf = ctypes.create_string_buffer(cipher_bytes, len(cipher_bytes))
    in_blob = _DataBlob(
        cbData=len(cipher_bytes),
        pbData=ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)),
    )
    out_blob = _DataBlob()
    crypt32, kernel32 = _get_win32_crypto_funcs()
    if not crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    ):
        return None
    try:
        decrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))
    try:
        return decrypted.decode("utf-8")
    except UnicodeDecodeError:
        return None
