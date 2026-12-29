"""URL normalization, dynamic route clustering, secret query stripping, and DOM hash stability."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from urllib.parse import parse_qsl, urlencode, urlsplit

_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[tT]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?[zZ]?)?$")
_COMPACT_DATE_RE = re.compile(r"^\d{8}$")
_NUMERIC_ID_RE = re.compile(r"^\d+$")
_HEX_TOKEN_RE = re.compile(r"^[0-9a-f]{16,}$", re.IGNORECASE)
_MONGO_OID_RE = re.compile(r"^[0-9a-f]{24}$", re.IGNORECASE)
_TOKEN_LIKE_SEG_RE = re.compile(r"^[A-Za-z0-9_-]{28,}$")
_SLASH_DATE_RE = re.compile(r"/\d{4}/\d{1,2}/\d{1,2}(?=/|$)")

_SECRET_QUERY_KEYS: frozenset[str] = frozenset(
    {
        "token",
        "access_token",
        "refresh_token",
        "id_token",
        "api_key",
        "apikey",
        "key",
        "secret",
        "password",
        "passwd",
        "pwd",
        "code",
        "state",
        "nonce",
        "csrf",
        "csrf_token",
        "xsrf",
        "xsrf_token",
        "jwt",
        "session",
        "sessionid",
        "jsessionid",
        "phpsessid",
        "sid",
        "auth",
        "authorization",
        "signature",
        "sig",
        "otp",
        "credential",
        "credentials",
    }
)

_SECRET_QUERY_SUBSTRINGS: tuple[str, ...] = (
    "token",
    "secret",
    "password",
    "passwd",
    "pwd",
    "csrf",
    "xsrf",
    "sess",
    "apikey",
    "api_key",
    "jwt",
    "auth",
    "sig",
    "otp",
    "cred",
)

_REDIRECT_PARAM_KEYS: frozenset[str] = frozenset(
    {"next", "redirect", "redirect_uri", "redirect_url", "return", "return_to", "callback", "url"}
)

_PAGINATION_QUERY_KEYS: frozenset[str] = frozenset(
    {"page", "p", "offset", "limit", "per_page", "cursor", "start", "skip"}
)

_VOLATILE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # ISO-8601 timestamps
    (
        re.compile(
            r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?\b"
        ),
        "<TS>",
    ),
    # Clock times like 14:23:09 or 09:05 AM
    (re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AaPp][Mm])?\b"), "<TIME>"),
    # Relative timestamps
    (
        re.compile(
            r"\b\d+\s+(?:sec|secs|second|seconds|min|mins|minute|minutes|"
            r"hr|hrs|hour|hours|day|days)\s+ago\b",
            re.IGNORECASE,
        ),
        "<REL_TIME>",
    ),
    (re.compile(r"\bjust now\b", re.IGNORECASE), "<REL_TIME>"),
    # UUIDv1-5
    (
        re.compile(
            r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
            re.IGNORECASE,
        ),
        "<UUID>",
    ),
    # CSRF / nonce attribute values or inline assignments
    (
        re.compile(
            r"(?i)\b(csrf[-_]?token|xsrf[-_]?token|authenticity_token|nonce)\s*[:=]\s*['\"]?[A-Za-z0-9._~+/=-]{8,}['\"]?"
        ),
        r"\1=<REDACTED_NONCE>",
    ),
    # Long hex tokens (>= 24 hex chars)
    (re.compile(r"\b[0-9a-f]{24,}\b", re.IGNORECASE), "<HEX_TOKEN>"),
)


def _normalize_path_segment(seg: str) -> str:
    if not seg:
        return seg
    if _UUID_RE.fullmatch(seg):
        return ":uuid"
    if _ISO_DATE_RE.fullmatch(seg) or _COMPACT_DATE_RE.fullmatch(seg):
        return ":date"
    if _NUMERIC_ID_RE.fullmatch(seg):
        return ":id"
    if _MONGO_OID_RE.fullmatch(seg) or _HEX_TOKEN_RE.fullmatch(seg):
        return ":token"
    if _TOKEN_LIKE_SEG_RE.fullmatch(seg) and any(c.isdigit() for c in seg):
        return ":token"
    return seg


def _normalize_path(path: str) -> str:
    raw = path or "/"
    if not raw.startswith("/"):
        raw = "/" + raw
    # Replace /YYYY/MM/DD sequences before per-segment numeric replacement
    with_dates = _SLASH_DATE_RE.sub("/:date", raw)
    parts = with_dates.split("/")
    normalized = [_normalize_path_segment(p) for p in parts]
    result = "/".join(normalized)
    # Collapse trailing slash except for root
    if len(result) > 1 and result.endswith("/"):
        result = result.rstrip("/")
    return result or "/"


def _is_secret_query_key(key: str) -> bool:
    kl = key.lower()
    return kl in _SECRET_QUERY_KEYS or any(bad in kl for bad in _SECRET_QUERY_SUBSTRINGS)


def _normalize_query(query: str, *, include_values_for_safe: bool = False) -> str:
    if not query:
        return ""
    pairs = parse_qsl(query, keep_blank_values=False)
    items: list[str] = []
    seen_keys: set[str] = set()
    for key, val in pairs:
        kl = key.lower()
        if _is_secret_query_key(kl):
            continue
        if kl in _PAGINATION_QUERY_KEYS:
            if kl not in seen_keys:
                items.append(f"{kl}=:num")
                seen_keys.add(kl)
        elif include_values_for_safe and len(val) <= 32 and val.isalnum():
            items.append(f"{kl}={val}")
        else:
            if kl not in seen_keys:
                items.append(f"{kl}=*")
                seen_keys.add(kl)
    items.sort()
    return "&".join(items)


def strip_url_secrets(
    raw_url: str,
    *,
    scrubber: Callable[[str], str] | None = None,
    _depth: int = 0,
) -> str:
    """Strip secret query/fragment/nested-redirect params and re-encode safely."""
    parts = urlsplit(raw_url)
    safe_pairs: list[tuple[str, str]] = []
    for k, v in parse_qsl(parts.query, keep_blank_values=False):
        kl = k.lower()
        if _is_secret_query_key(kl):
            continue
        if kl in _REDIRECT_PARAM_KEYS and _depth < 2 and ("://" in v or "?" in v):
            v = strip_url_secrets(v, scrubber=scrubber, _depth=_depth + 1)
        elif scrubber is not None:
            v = scrubber(v)
        safe_pairs.append((k, v))
    base = (
        f"{parts.scheme}://{parts.netloc}{parts.path or '/'}"
        if parts.netloc
        else (parts.path or "/")
    )
    if safe_pairs:
        base = f"{base}?{urlencode(safe_pairs)}"
    frag = parts.fragment
    if frag.startswith("/"):
        frag_path = frag.split("?", 1)[0]
        base = f"{base}#{frag_path}"
    if scrubber is not None:
        base = scrubber(base)
    return base[:1024]


def normalize_url_template(raw_url: str) -> str:
    """Cluster dynamic URLs (IDs, UUIDs, dates, hex tokens, pagination, hash routes)."""
    parts = urlsplit(raw_url)
    path_tpl = _normalize_path(parts.path)
    query_tpl = _normalize_query(parts.query)
    frag_tpl = ""
    if parts.fragment.startswith("/"):
        frag_path, _, frag_query = parts.fragment.partition("?")
        norm_frag_path = _normalize_path(frag_path)
        norm_frag_q = _normalize_query(frag_query)
        frag_tpl = f"#{norm_frag_path}" + (f"?{norm_frag_q}" if norm_frag_q else "")
    result = path_tpl + (f"?{query_tpl}" if query_tpl else "") + frag_tpl
    return result[:500] or "/"


def extract_api_path_template(raw_url: str) -> str:
    """Return normalized path template (no query secret values) for API endpoint clustering."""
    parts = urlsplit(raw_url)
    return _normalize_path(parts.path)[:500]


def canonical_dedup_key(raw_url: str) -> str:
    """Exact navigation dedup key (normalized path + non-secret query keys + hash route)."""
    parts = urlsplit(raw_url)
    origin = f"{parts.scheme.lower()}://{parts.netloc.lower()}" if parts.netloc else ""
    path_clean = (parts.path or "/").rstrip("/") or "/"
    q_clean = _normalize_query(parts.query, include_values_for_safe=True)
    frag_clean = ""
    if parts.fragment.startswith("/"):
        frag_clean = "#" + (parts.fragment.split("?", 1)[0].rstrip("/") or "/")
    return f"{origin}{path_clean}" + (f"?{q_clean}" if q_clean else "") + frag_clean


def strip_volatile_dom_text(text: str) -> str:
    """Remove clocks, timestamps, UUIDs, nonces, and CSRF tokens before DOM hashing."""
    out = text
    for pattern, repl in _VOLATILE_PATTERNS:
        out = pattern.sub(repl, out)
    out = re.sub(r"\s+", " ", out).strip()
    return out


def compute_dom_signature_hash(
    *,
    tag_skeleton: str,
    element_signatures: list[str],
    visible_text: str,
) -> str:
    """Compute structural DOM hash ignoring volatile clocks, timestamps, CSRF, and nonces."""
    stable_text = strip_volatile_dom_text(visible_text)
    payload = "\n".join(
        [
            strip_volatile_dom_text(tag_skeleton),
            "|".join(sorted(strip_volatile_dom_text(s) for s in element_signatures)),
            stable_text[:4000],
        ]
    )
    return hashlib.sha256(payload.encode("utf-8", errors="replace")).hexdigest()


def compute_content_fingerprint(visible_text: str) -> str:
    """Compute stable text fingerprint after stripping volatile tokens."""
    stable = strip_volatile_dom_text(visible_text)
    return hashlib.sha256(stable.encode("utf-8", errors="replace")).hexdigest()
