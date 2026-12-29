"""Bounded PlaywrightEnginePool managing Chromium/Chrome/Edge launches & process-tree kill."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from vtron.browser.process_guard import DEFAULT_PROCESS_GUARD, ProcessGuard
from vtron.config import child_process_env
from vtron.errors import ErrorCode, VtronError
from vtron.logging import get_logger

logger = get_logger(__name__)

CHROMIUM_HARDENING_ARGS: tuple[str, ...] = (
    "--host-resolver-rules=MAP * ~NOTFOUND",
    "--proxy-bypass-list=<-loopback>",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--disable-background-networking",
    "--disable-default-apps",
    "--disable-extensions",
    "--disable-sync",
)

_WINDOWS_CHROME_CANDIDATES: tuple[Path, ...] = (
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
)
_WINDOWS_MSEDGE_CANDIDATES: tuple[Path, ...] = (
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
)


def resolve_browser_channel(pw: Any, *, requested_channel: str | None = None) -> str | None:
    """Resolve browser channel safely: explicit env > bundled Chromium > chrome > msedge.

    Returns `None` to launch Playwright's bundled Chromium, `"chrome"` or `"msedge"` to launch
    the system channel (always headless with a fresh ephemeral Playwright context/profile —
    never touching the operator's personal browser profile).
    """
    req = (requested_channel or "").strip().lower()
    if req in {"chrome", "msedge", "chromium"}:
        return None if req == "chromium" else req
    if req:
        raise VtronError(
            ErrorCode.SCHEMA_VALIDATION_FAILED,
            f"Unsupported VTRON_BROWSER_CHANNEL {req!r}.",
            "Use '', 'chromium', 'chrome', or 'msedge'.",
            retryable=False,
        )

    # Auto mode: prefer Playwright's bundled Chromium if installed locally
    try:
        bundled_path = pw.chromium.executable_path
        if bundled_path and os.path.isfile(str(bundled_path)):
            return None
    except Exception:
        pass

    for candidate in _WINDOWS_CHROME_CANDIDATES:
        if candidate.is_file():
            return "chrome"
    for candidate in _WINDOWS_MSEDGE_CANDIDATES:
        if candidate.is_file():
            return "msedge"

    raise VtronError(
        ErrorCode.ENV_UNREACHABLE,
        "No Chromium binary found (bundled Playwright Chromium, Chrome, or Edge missing). "
        "Run `uv run playwright install chromium` or install Google Chrome/Edge.",
        "Install Chromium via `uv run playwright install chromium` and retry.",
        retryable=False,
    )


def _extract_browser_pid(browser: Any) -> int | None:
    """Best-effort extract driver/browser OS PID from Playwright async Browser object."""
    try:
        impl = getattr(browser, "_impl_obj", None)
        conn = getattr(impl, "_connection", None)
        transport = getattr(conn, "_transport", None)
        proc = getattr(transport, "_proc", None)
        pid = getattr(proc, "pid", None)
        if isinstance(pid, int) and pid > 0:
            return pid
    except Exception:
        pass
    return None


class PlaywrightEnginePool:
    """Bounds concurrent headless Chromium instances and tracks PIDs for clean kill-switch."""

    def __init__(
        self,
        *,
        max_concurrent_browsers: int = 2,
        browser_channel: str | None = None,
        process_guard: ProcessGuard | None = None,
    ) -> None:
        self._max_concurrent = max(1, max_concurrent_browsers)
        self._browser_channel = browser_channel
        self._sem: asyncio.Semaphore | None = None
        self._sem_loop: asyncio.AbstractEventLoop | None = None
        self._process_guard = process_guard if process_guard is not None else DEFAULT_PROCESS_GUARD
        self._active_browsers: set[Any] = set()

    def _get_semaphore(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._sem is None or self._sem_loop is not loop:
            self._sem = asyncio.Semaphore(self._max_concurrent)
            self._sem_loop = loop
        return self._sem

    @asynccontextmanager
    async def acquire_browser(self, *, launch_timeout_s: float = 30.0) -> AsyncIterator[Any]:
        """Acquire a semaphore slot and yield a hardened headless Chromium/Chrome Browser."""
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise VtronError(
                ErrorCode.ENV_UNREACHABLE,
                "Playwright Python package is not installed.",
                "Install Playwright and run `uv run playwright install chromium`.",
                retryable=False,
            ) from exc

        sem = self._get_semaphore()
        scrubbed_env = child_process_env()
        async with sem:
            browser: Any = None
            browser_pid: int | None = None
            async with async_playwright() as pw:
                try:
                    channel = resolve_browser_channel(pw, requested_channel=self._browser_channel)
                    launch_kwargs: dict[str, Any] = {
                        "headless": True,
                        "env": {k: v for k, v in scrubbed_env.items()},
                        "args": list(CHROMIUM_HARDENING_ARGS),
                    }
                    if channel is not None:
                        launch_kwargs["channel"] = channel
                    logger.info("playwright_launching", channel=channel or "bundled-chromium")
                    async with asyncio.timeout(launch_timeout_s):
                        browser = await pw.chromium.launch(**launch_kwargs)
                except VtronError:
                    raise
                except Exception as exc:
                    msg = str(exc)
                    if "Executable doesn't exist" in msg or "playwright install" in msg.lower():
                        raise VtronError(
                            ErrorCode.ENV_UNREACHABLE,
                            "Chromium binary is not installed "
                            "(run `uv run playwright install chromium`).",
                            "Install Chromium via `uv run playwright install chromium` and retry.",
                            retryable=False,
                        ) from exc
                    logger.warning("playwright_launch_failed", error_type=type(exc).__name__)
                    raise VtronError(
                        ErrorCode.ENV_UNREACHABLE,
                        f"Headless Chromium failed to launch ({type(exc).__name__}).",
                        "Check Playwright installation and system memory.",
                        retryable=True,
                    ) from exc

                browser_pid = _extract_browser_pid(browser)
                if browser_pid is not None:
                    self._process_guard.register(browser_pid)
                self._active_browsers.add(browser)
                try:
                    yield browser
                finally:
                    self._active_browsers.discard(browser)
                    try:
                        await browser.close()
                    except Exception:
                        pass
                    if browser_pid is not None:
                        self._process_guard.unregister(browser_pid)

    async def abort_all(self) -> int:
        """Close active browsers best-effort and terminate all tracked process trees."""
        for browser in list(self._active_browsers):
            self._active_browsers.discard(browser)
            try:
                await browser.close()
            except Exception:
                pass
        return self._process_guard.terminate_all()
