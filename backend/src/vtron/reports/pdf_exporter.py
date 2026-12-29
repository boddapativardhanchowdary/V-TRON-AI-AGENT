"""Hardened Chromium page.pdf() exporter using synthetic route() + strict HTTP CSP header."""

from __future__ import annotations

import asyncio
import re
from typing import Any

from vtron.browser.engine_pool import PlaywrightEnginePool
from vtron.errors import ErrorCode, VtronError

SYNTHETIC_REPORT_URL = "https://vtron-report.invalid/report.html"
REPORT_PDF_CSP = "default-src 'none'; sandbox; style-src 'unsafe-inline'; img-src data:;"
MAX_PDF_BYTES = 10 * 1024 * 1024  # 10 MB cap
PDF_RENDER_TIMEOUT_S = 30.0


async def render_html_to_pdf_bytes(
    html_content: str,
    *,
    engine_pool: PlaywrightEnginePool,
    timeout_s: float = PDF_RENDER_TIMEOUT_S,
    max_pdf_bytes: int = MAX_PDF_BYTES,
) -> bytes:
    """Render static escaped HTML to PDF with zero network, JS disabled, and real HTTP CSP."""
    async with asyncio.timeout(timeout_s):
        async with engine_pool.acquire_browser() as browser:
            context = await browser.new_context(
                offline=True,
                service_workers="block",
                accept_downloads=False,
                java_script_enabled=False,
            )
            try:
                async def _handle_route(route: Any) -> None:
                    url = str(route.request.url)
                    if url == SYNTHETIC_REPORT_URL:
                        await route.fulfill(
                            status=200,
                            content_type="text/html; charset=utf-8",
                            headers={
                                "Content-Security-Policy": REPORT_PDF_CSP,
                                "X-Content-Type-Options": "nosniff",
                            },
                            body=html_content.encode("utf-8"),
                        )
                    else:
                        await route.abort("blockedbyclient")

                await context.route(re.compile(".*"), _handle_route)
                page = await context.new_page()
                await page.goto(SYNTHETIC_REPORT_URL, wait_until="domcontentloaded", timeout=15_000)
                pdf_bytes = bytes(
                    await page.pdf(
                        format="A4",
                        print_background=True,
                        margin={
                            "top": "12mm",
                            "bottom": "12mm",
                            "left": "12mm",
                            "right": "12mm",
                        },
                    )
                )
            finally:
                await context.close()

    if len(pdf_bytes) > max_pdf_bytes:
        raise VtronError(
            ErrorCode.RESPONSE_TOO_LARGE,
            f"Generated PDF exceeded {max_pdf_bytes} byte limit.",
            retryable=False,
        )
    if not pdf_bytes.startswith(b"%PDF-"):
        raise VtronError(
            ErrorCode.SCHEMA_VALIDATION_FAILED,
            "PDF renderer did not produce valid %PDF- bytes.",
            retryable=False,
        )
    return pdf_bytes
