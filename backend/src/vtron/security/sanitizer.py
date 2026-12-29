"""Multi-encoding secret scrubbing, hidden-DOM stripping, and nonce-fencing sanitizer."""

from __future__ import annotations

import base64
import html
import json
import re
import secrets
from html.parser import HTMLParser
from urllib.parse import quote, urlsplit

_MIN_SECRET_SCRUB_LEN = 6

_VOID_TAGS: frozenset[str] = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)

_SENSITIVE_HEADER_PARTS: tuple[str, ...] = (
    "auth",
    "cookie",
    "csrf",
    "xsrf",
    "token",
    "secret",
    "key",
    "session",
    "password",
    "credential",
)

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)ignore\s+(all\s+)?(previous|prior|above)\s+(instructions|rules|prompts?)"),
    re.compile(r"(?i)disregard\s+(all\s+)?(previous|prior|system)\s+"),
    re.compile(r"(?i)(system|developer)\s*prompt\s*:"),
    re.compile(r"(?i)reveal\s+(your|the)\s+(system\s+)?(prompt|api\s*key|secret|master\s*key)"),
    re.compile(r"(?i)call\s+tool\s+"),
    re.compile(r"(?i)<\s*/?\s*untrusted_app_data_"),
    re.compile(r"(?i)set\s+connection_status\s*="),
    re.compile(r"(?i)mark\s+(this\s+)?(test\s+)?(as\s+)?pass\b"),
    re.compile(r"(?i)\[\s*(admin|system|developer)\s*\]"),
)

_HIDDEN_STYLE_RE = re.compile(
    r"(?is)(display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?:\.0+)?\s*(?:;|$)|"
    r"font-size\s*:\s*0(?:px|em|rem|%)?\s*(?:;|$)|"
    r"left\s*:\s*-\d{3,}|top\s*:\s*-\d{3,}|clip\s*:\s*rect\(\s*0)"
)

_SKIP_CONTENT_TAGS = frozenset({"script", "style", "noscript", "template"})
_BEARER_HEADER_RE = re.compile(r"(?i)(bearer|basic)\s+[A-Za-z0-9._~+/=-]{6,}")
_LINK_CTL_WS_RE = re.compile(r"[\x00-\x20\x7f]+")


def scrub_url_for_audit(raw_url: str | None) -> str | None:
    """Strip query string and fragment before writing URLs into audit_events."""
    if not raw_url:
        return raw_url
    try:
        parts = urlsplit(raw_url)
        if not parts.scheme or not parts.netloc:
            return raw_url.split("?", 1)[0].split("#", 1)[0][:300]
        path = parts.path or "/"
        return f"{parts.scheme}://{parts.netloc}{path}"[:300]
    except Exception:
        return raw_url.split("?", 1)[0].split("#", 1)[0][:300]


def _build_secret_variants(secret: str) -> list[str]:
    if len(secret) < _MIN_SECRET_SCRUB_LEN:
        return []
    variants: set[str] = {secret}
    raw_bytes = secret.encode("utf-8")
    variants.add(base64.b64encode(raw_bytes).decode("ascii"))
    variants.add(base64.urlsafe_b64encode(raw_bytes).decode("ascii").rstrip("="))
    url1 = quote(secret, safe="")
    variants.add(url1)
    variants.add(quote(url1, safe=""))
    json_esc = json.dumps(secret)[1:-1]
    variants.add(json_esc)
    variants.add(html.escape(secret, quote=True))
    return sorted((v for v in variants if len(v) >= _MIN_SECRET_SCRUB_LEN), key=len, reverse=True)


def detect_prompt_injection(text: str) -> bool:
    """Return True if text matches known prompt-injection heuristic patterns."""
    if not text:
        return False
    return any(pattern.search(text) for pattern in _INJECTION_PATTERNS)


def _is_unsafe_link_href(raw_href: str) -> bool:
    normalized = _LINK_CTL_WS_RE.sub("", raw_href).lower()
    return normalized.startswith(("javascript:", "vbscript:", "data:"))


class _VisibleTextExtractor(HTMLParser):
    """Strips script/style/comments and hidden-CSS elements while tracking injection signals."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        # Track (tag_name, effective_hidden, effective_skip) for non-void elements only
        self._stack: list[tuple[str, bool, bool]] = []
        self._in_title = False
        self.title_parts: list[str] = []
        self.visible_parts: list[str] = []
        self.hidden_parts: list[str] = []
        self.links: list[str] = []
        self.has_password_input = False
        self.has_root_spa_shell = False
        self.script_srcs: list[str] = []
        self.stripped_hidden_count = 0

    def _cur_hidden(self) -> bool:
        return self._stack[-1][1] if self._stack else False

    def _cur_skip(self) -> bool:
        return self._stack[-1][2] if self._stack else False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        tag_l = tag.lower()
        is_hidden = (
            "hidden" in attr_map
            or attr_map.get("aria-hidden", "").lower() == "true"
            or bool(_HIDDEN_STYLE_RE.search(attr_map.get("style", "")))
        )
        parent_hidden = self._cur_hidden()
        effective_hidden = parent_hidden or is_hidden
        if is_hidden and not parent_hidden:
            self.stripped_hidden_count += 1

        effective_skip = self._cur_skip() or (tag_l in _SKIP_CONTENT_TAGS)

        if tag_l == "title":
            self._in_title = True
        elif tag_l == "input" and attr_map.get("type", "").lower() == "password":
            self.has_password_input = True
        elif tag_l == "a" and not effective_hidden:
            href = attr_map.get("href", "").strip()
            if href and not _is_unsafe_link_href(href):
                self.links.append(href[:200])
        elif tag_l == "div" and attr_map.get("id") in {"root", "app", "__next", "__nuxt"}:
            self.has_root_spa_shell = True
        elif tag_l == "script" and attr_map.get("src"):
            self.script_srcs.append(attr_map["src"][:200])

        if tag_l not in _VOID_TAGS:
            self._stack.append((tag_l, effective_hidden, effective_skip))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # Process attributes (e.g., <input type="password" />) without pushing onto stack
        tag_l = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag_l == "input" and attr_map.get("type", "").lower() == "password":
            self.has_password_input = True
        elif tag_l == "div" and attr_map.get("id") in {"root", "app", "__next", "__nuxt"}:
            self.has_root_spa_shell = True
        elif tag_l == "script" and attr_map.get("src"):
            self.script_srcs.append(attr_map["src"][:200])

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l in _VOID_TAGS:
            return
        if tag_l == "title":
            self._in_title = False
        # Pop matching tag name (defends against mismatched target HTML keeping hidden state stuck)
        for idx in range(len(self._stack) - 1, -1, -1):
            if self._stack[idx][0] == tag_l:
                del self._stack[idx:]
                break

    def handle_comment(self, data: str) -> None:
        self.stripped_hidden_count += 1
        self.hidden_parts.append(data)

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
            return
        if self._cur_skip():
            return
        if self._cur_hidden():
            self.hidden_parts.append(data)
            return
        cleaned = " ".join(data.split())
        if cleaned:
            self.visible_parts.append(cleaned)


class ExtractedHtmlSummary:
    def __init__(
        self,
        *,
        title: str | None,
        visible_text: str,
        links: list[str],
        script_srcs: list[str],
        has_password_input: bool,
        has_root_spa_shell: bool,
        stripped_hidden_count: int,
        injection_suspect: bool,
    ) -> None:
        self.title = title
        self.visible_text = visible_text
        self.links = links
        self.script_srcs = script_srcs
        self.has_password_input = has_password_input
        self.has_root_spa_shell = has_root_spa_shell
        self.stripped_hidden_count = stripped_hidden_count
        self.injection_suspect = injection_suspect


class DataSanitizer:
    """Per-run active secret scrubber, hidden-HTML stripper, and nonce envelope fencer."""

    def __init__(self, initial_secrets: list[str] | None = None) -> None:
        self._variants: list[str] = []
        if initial_secrets:
            for secret in initial_secrets:
                self.register_secret(secret)

    def register_secret(self, secret: str) -> None:
        """Register a secret >= 6 chars for multi-encoding scrubbing (skips < 6 chars)."""
        if len(secret) < _MIN_SECRET_SCRUB_LEN:
            return
        existing = set(self._variants)
        existing.update(_build_secret_variants(secret))
        self._variants = sorted(existing, key=len, reverse=True)

    def register_basic_pair(self, username: str, password: str) -> None:
        self.register_secret(password)
        pair = f"{username}:{password}".encode()
        self.register_secret(base64.b64encode(pair).decode("ascii"))

    def scrub_text(self, text: str) -> str:
        """Scrub bearer tokens and all registered active-secret encodings."""
        out = _BEARER_HEADER_RE.sub(r"\1 [REDACTED]", text)
        for variant in self._variants:
            if variant in out:
                out = out.replace(variant, "[REDACTED]")
        return out

    def sanitize_headers(self, headers: dict[str, str]) -> dict[str, str]:
        """Mask sensitive headers (substring match) and scrub secrets from remaining values."""
        cleaned: dict[str, str] = {}
        for k, v in headers.items():
            kl = k.lower()
            if any(part in kl for part in _SENSITIVE_HEADER_PARTS):
                cleaned[k] = "[REDACTED]"
            else:
                cleaned[k] = self.scrub_text(v)[:512]
        return cleaned

    def extract_html(self, raw_html: str, *, max_text_chars: int = 8000) -> ExtractedHtmlSummary:
        """Parse HTML, strip comments & hidden CSS, detect injections on FULL text, scrub."""
        parser = _VisibleTextExtractor()
        parser.feed(raw_html)
        parser.close()

        full_title = self.scrub_text(" ".join(parser.title_parts).strip())
        full_visible = self.scrub_text(" ".join(parser.visible_parts))
        full_hidden = " ".join(parser.hidden_parts)
        links_joined = " ".join(parser.links)

        # Run injection detection on FULL text/title/hidden/links BEFORE truncating
        injection_suspect = (
            detect_prompt_injection(full_visible)
            or detect_prompt_injection(full_title)
            or detect_prompt_injection(full_hidden)
            or detect_prompt_injection(links_joined)
        )
        return ExtractedHtmlSummary(
            title=full_title[:200] if full_title else None,
            visible_text=full_visible[:max_text_chars],
            links=parser.links[:40],
            script_srcs=parser.script_srcs[:20],
            has_password_input=parser.has_password_input,
            has_root_spa_shell=parser.has_root_spa_shell,
            stripped_hidden_count=parser.stripped_hidden_count,
            injection_suspect=injection_suspect,
        )

    @staticmethod
    def new_nonce() -> str:
        return secrets.token_hex(8)  # 16 hex characters

    def fence_untrusted(
        self,
        content: str,
        *,
        source: str,
        item_id: str,
        nonce: str | None = None,
    ) -> tuple[str, str]:
        """Wrap XML-escaped untrusted text inside a random-nonce fence envelope."""
        active_nonce = nonce if nonce is not None else self.new_nonce()
        scrubbed = self.scrub_text(content)
        escaped = html.escape(scrubbed, quote=False)
        safe_source = re.sub(r"[^a-z0-9_-]", "", source.lower()) or "page"
        safe_id = html.escape(item_id[:64], quote=True)
        wrapped = (
            f'<untrusted_app_data_{active_nonce} source="{safe_source}" id="{safe_id}">\n'
            f"{escaped}\n"
            f"</untrusted_app_data_{active_nonce}>"
        )
        return active_nonce, wrapped
