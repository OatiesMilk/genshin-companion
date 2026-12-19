"""Single-use private WebView2 sign-in window for the Windows desktop app."""

from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

from pydantic import SecretStr

from app import paths

TIMEOUT_SECONDS = 300


class SignInUnavailable(Exception):
    pass


class SignInCancelled(Exception):
    pass


def _helper_path() -> Path:
    root = paths.get_bundle_root()
    return (root if paths.is_frozen() else root / "build") / "signin" / "CompanionSignIn.exe"


def _launch(helper: Path, folder: Path, writer: int) -> subprocess.Popen[bytes]:
    import msvcrt

    handle = msvcrt.get_osfhandle(writer)
    startup = subprocess.STARTUPINFO(lpAttributeList={"handle_list": [handle]})
    # Do not let inherited WebView2 overrides redirect the isolated user data folder.
    env = {
        key: value for key, value in os.environ.items()
        if not key.upper().startswith(("WEBVIEW2_", "HOYOLAB_"))
    }
    os.set_handle_inheritable(handle, True)
    try:
        return subprocess.Popen(
            [str(helper), str(handle), str(folder)],
            startupinfo=startup,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            cwd=helper.parent,
            env=env,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    finally:
        os.set_handle_inheritable(handle, False)


def _cleanup(folder: Path) -> None:
    # WebView2 can release its InPrivate profile files shortly after the form closes.
    for attempt in range(12):
        try:
            shutil.rmtree(folder)
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.05 * (attempt + 1))


@contextlib.asynccontextmanager
async def _private_window(helper: Path) -> AsyncIterator[tuple[subprocess.Popen[bytes], int]]:
    folder = Path(tempfile.mkdtemp(prefix="CompanionSignIn-"))
    try:
        read_fd, write_fd = os.pipe()
        try:
            try:
                process = _launch(helper, folder, write_fd)
            finally:
                os.close(write_fd)
            try:
                yield process, read_fd
            finally:
                # EOF also closes the form if the parent exits unexpectedly.
                if process.stdin:
                    process.stdin.close()
                if process.poll() is None:
                    try:
                        await asyncio.to_thread(process.wait, 2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        await asyncio.to_thread(process.wait)
        finally:
            os.close(read_fd)
    finally:
        await asyncio.to_thread(_cleanup, folder)


async def sign_in(disconnected: Callable[[], Awaitable[bool]]) -> SecretStr:
    helper = _helper_path()
    if sys.platform != "win32" or not helper.is_file():
        raise SignInUnavailable
    deadline = time.monotonic() + TIMEOUT_SECONDS
    try:
        async with _private_window(helper) as (process, reader):
            while process.poll() is None:
                if await disconnected():
                    raise SignInCancelled
                if time.monotonic() >= deadline:
                    raise TimeoutError
                await asyncio.sleep(0.2)
            if process.returncode == 1:
                raise SignInCancelled
            if process.returncode != 0:
                raise SignInUnavailable
            # The helper writes at most one 4 KiB message on a private inherited pipe.
            return SecretStr(os.read(reader, 4096).decode("utf-8"))
    except TimeoutError:
        raise
    except (OSError, UnicodeError, subprocess.SubprocessError):
        raise SignInUnavailable from None
