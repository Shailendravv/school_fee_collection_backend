import asyncio
import sys

import pytest


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows defaults to an unusable loop")
async def test_async_tests_run_on_a_loop_psycopg_can_use() -> None:
    assert isinstance(asyncio.get_running_loop(), asyncio.SelectorEventLoop)
