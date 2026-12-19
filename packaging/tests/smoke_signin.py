"""Optional Windows smoke test. Loads the public site and sends a synthetic session only."""

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from app.services import hoyolab_signin as signin


async def smoke_test() -> None:
    helper = signin._helper_path().with_name("SignInTests.exe")
    async with signin._private_window(helper) as (process, reader):
        assert await asyncio.to_thread(process.wait, 45) == 0, "WebView2 smoke test failed"
        result = os.read(reader, 4096)
        assert result == b"ltuid_v2=123456; ltoken_v2=synthetic-test-value", "Pipe mismatch"
    print("WebView2 private page, session selection and private pipe checks passed.")


if __name__ == "__main__":
    asyncio.run(smoke_test())
