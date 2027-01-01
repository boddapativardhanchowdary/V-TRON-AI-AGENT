"""Sanitized DOM & Accessibility snapshot extractor with hidden-CSS stripping & nonce fencing."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from vtron.browser.url_normalizer import compute_content_fingerprint, compute_dom_signature_hash
from vtron.schemas.enums import ElementKind, PageType, SafetyFlag
from vtron.security.sanitizer import DataSanitizer, detect_prompt_injection

MAX_SNAPSHOT_BYTES = 12 * 1024  # 12 KB cap per docs/architecture.md §5
MAX_ACCESSIBLE_NAME_LEN = 256
MAX_ELEMENTS_PER_PAGE = 200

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
_SKIP_CONTENT_TAGS = frozenset({"script", "style", "noscript", "template"})
_HIDDEN_STYLE_RE = re.compile(
    r"(?is)(display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?:\.\d+)?\s*(?:;|$)|"
    r"font-size\s*:\s*(?:0|1)(?:px|em|rem|%)?\s*(?:;|$)|"
    r"left\s*:\s*-\d{3,}|top\s*:\s*-\d{3,}|text-indent\s*:\s*-\d{3,}|"
    r"color\s*:\s*transparent|transform\s*:\s*scale\(\s*0\s*\)|"
    r"clip\s*:\s*rect\(\s*0|clip-path\s*:\s*inset\(\s*(?:50|100)%)"
)
_HIDDEN_CLASS_RE = re.compile(r"(?i)\b(sr-only|visually-hidden|d-none|hidden)\b")
_LINK_CTL_WS_RE = re.compile(r"[\x00-\x20\x7f]+")
_CAMEL_BOUNDARY_RE = re.compile(r"([a-z])([A-Z])")

_PAYMENT_RE = re.compile(
    r"(?i)\b(pay|buy\s+now|purchase|checkout|place\s+order|refund|billing|"
    r"subscribe|upgrade\s+plan|credit\s*card|card\s*number|cvv|stripe|paypal|adyen|razorpay|"
    r"transfer|wire|charge|donate)\b"
)
_DESTRUCTIVE_RE = re.compile(
    r"(?i)\b(delete|remove|purge|drop|truncate|wipe|destroy|deactivate|"
    r"close\s+account|revoke|archive|ban|suspend|close|empty\s+trash|clear\s+all|"
    r"erase|factory\s+reset|terminate\s+org)\b"
)
_AUTH_CTRL_RE = re.compile(
    r"(?i)\b(log\s*out|sign\s*out|unsubscribe|reset\s+password|forgot\s+password|"
    r"cancel\s+subscription|sign\s*in|log\s*in)\b"
)
_SUBMIT_RE = re.compile(
    r"(?i)\b(submit|save|create|update|send|publish|invite|confirm|post|apply|approve)\b"
)
_SIDE_EFFECT_HREF_RE = re.compile(
    r"(?i)/(logout|signout|sign-out|unsubscribe|delete|remove|reset-password|cancel|"
    r"deactivate|purge|revoke|close-account|charge)(?:/|$|\?)"
)
_SIDE_EFFECT_QUERY_VALUES: frozenset[str] = frozenset(
    {
        "logout",
        "signout",
        "unsubscribe",
        "delete",
        "remove",
        "cancel",
        "deactivate",
        "purge",
        "revoke",
        "reset-password",
    }
)

_DEFAULT_ROLES: dict[str, str] = {
    "a": "link",
    "button": "button",
    "input": "textbox",
    "textarea": "textbox",
    "select": "combobox",
    "table": "table",
    "ul": "list",
    "ol": "list",
    "nav": "navigation",
    "form": "form",
}


def _tokenize_for_safety(text: str) -> str:
    """Split snake_case, kebab-case, and CamelCase before regex matching safety verbs."""
    spaced = text.replace("_", " ").replace("-", " ")
    spaced = _CAMEL_BOUNDARY_RE.sub(r"\1 \2", spaced)
    return spaced


def _href_side_effect_flag(href: str | None) -> SafetyFlag | None:
    if not href:
        return None
    if _SIDE_EFFECT_HREF_RE.search(href):
        hl = href.lower()
        if "logout" in hl or "sign" in hl or "unsubscribe" in hl:
            return SafetyFlag.AUTH
        return SafetyFlag.DESTRUCTIVE_SUSPECT
    # Inspect query parameters (?action=logout, ?do=unsubscribe, ?action=cancel)
    parts = urlsplit(href)
    for k, v in parse_qsl(parts.query, keep_blank_values=False):
        kl = k.lower()
        vl = v.lower()
        if kl in {"action", "do", "op", "cmd", "task"} and vl in _SIDE_EFFECT_QUERY_VALUES:
            if vl in {"logout", "signout", "unsubscribe", "reset-password"}:
                return SafetyFlag.AUTH
            return SafetyFlag.DESTRUCTIVE_SUSPECT
    return None


def classify_safety_flag(
    *,
    tag: str,
    role: str,
    accessible_name: str,
    input_type: str | None = None,
    href: str | None = None,
    button_type: str | None = None,
) -> SafetyFlag:
    """Classify element safety so autonomous exploration never clicks risky controls."""
    tag_l = tag.lower()
    in_type = (input_type or "").lower()
    btn_type = (button_type or "").lower()
    norm_name = _tokenize_for_safety(accessible_name)
    norm_href = _tokenize_for_safety(href or "")
    combined = f"{norm_name} {norm_href}".strip()

    if in_type == "password":
        return SafetyFlag.AUTH
    if _PAYMENT_RE.search(combined):
        return SafetyFlag.PAYMENT_SUSPECT
    if _DESTRUCTIVE_RE.search(combined):
        return SafetyFlag.DESTRUCTIVE_SUSPECT
    href_flag = _href_side_effect_flag(href)
    if href_flag is not None:
        return href_flag
    if _AUTH_CTRL_RE.search(norm_name) and tag_l in {"a", "button", "input"}:
        return SafetyFlag.AUTH
    if (tag_l == "button" and btn_type == "submit") or in_type == "submit":
        return SafetyFlag.SUBMIT
    if tag_l == "form":
        return SafetyFlag.SUBMIT
    if (tag_l == "button" or role == "button") and _SUBMIT_RE.search(norm_name):
        return SafetyFlag.SUBMIT
    return SafetyFlag.SAFE


def _infer_element_kind(tag: str, input_type: str | None) -> ElementKind | None:
    tag_l = tag.lower()
    in_type = (input_type or "").lower()
    if tag_l == "a":
        return ElementKind.LINK
    if tag_l == "button":
        return ElementKind.BUTTON
    if tag_l == "textarea":
        return ElementKind.TEXTAREA
    if tag_l == "select":
        return ElementKind.SELECT
    if tag_l == "table":
        return ElementKind.TABLE
    if tag_l in {"ul", "ol"}:
        return ElementKind.LIST
    if tag_l == "nav":
        return ElementKind.NAV_MENU
    if tag_l == "form":
        return ElementKind.FORM
    if tag_l == "input":
        if in_type == "checkbox":
            return ElementKind.CHECKBOX
        if in_type == "radio":
            return ElementKind.RADIO
        if in_type in {"submit", "button", "reset"}:
            return ElementKind.BUTTON
        if in_type == "hidden":
            return None
        return ElementKind.INPUT
    return None


def _build_locator_candidates(
    *,
    tag: str,
    role: str,
    name: str,
    data_testid: str | None,
    el_id: str | None,
    el_name: str | None,
    placeholder: str | None = None,
) -> list[dict[str, str]]:
    cands: list[dict[str, str]] = []
    if data_testid:
        esc_tid = data_testid[:120].replace("'", "\\'")
        cands.append({"strategy": "test_id", "value": f"[data-testid='{esc_tid}']"})
    if el_id and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", el_id):
        cands.append({"strategy": "css", "value": f"#{el_id[:80]}"})
    if el_name:
        esc_name = el_name[:80].replace("'", "\\'")
        cands.append({"strategy": "css", "value": f"{tag}[name='{esc_name}']"})
    if placeholder:
        esc_ph = placeholder[:80].replace("'", "\\'")
        cands.append({"strategy": "css", "value": f"{tag}[placeholder='{esc_ph}']"})
    if role and name:
        cands.append({"strategy": "role", "value": f"{role}[name={name[:80]}]"})
    if name:
        cands.append({"strategy": "label", "value": name[:80]})
    return cands[:5]


def _classify_page_type(
    *,
    url: str,
    http_status: int,
    title: str | None,
    elements: list[ExtractedElement],
) -> PageType:
    if http_status >= 400:
        return PageType.ERROR
    pure_path = (urlsplit(url).path or "/").rstrip("/").lower() or "/"
    title_l = (title or "").lower()
    has_password = any((e.input_type or "").lower() == "password" for e in elements)
    has_form = any(e.element_kind == ElementKind.FORM for e in elements)
    has_table = any(e.element_kind == ElementKind.TABLE for e in elements)
    input_count = sum(
        1
        for e in elements
        if e.element_kind in {ElementKind.INPUT, ElementKind.TEXTAREA, ElementKind.SELECT}
    )

    if any(tok in pure_path for tok in ("/register", "/signup", "/sign-up")):
        return PageType.REGISTER
    if any(tok in pure_path for tok in ("/login", "/signin", "/sign-in", "/auth")) or (
        has_password and input_count <= 4
    ):
        return PageType.LOGIN
    if any(tok in pure_path for tok in ("/settings", "/preferences", "/account/settings")):
        return PageType.SETTINGS
    if any(tok in pure_path for tok in ("/dashboard", "/overview")) or "dashboard" in title_l:
        return PageType.DASHBOARD
    if re.search(r"/\d+(?:/|$)", pure_path) or re.search(
        r"/[0-9a-f]{8}-[0-9a-f]{4}-", pure_path, re.IGNORECASE
    ):
        return PageType.DETAIL
    # Exact path check — never str.endswith("") which matches EVERY string!
    if pure_path in {"/", "/home", "/index.html"}:
        return PageType.HOME
    if (
        has_form
        and input_count >= 2
        and any(
            tok in pure_path
            for tok in ("/new", "/create", "/edit", "/order", "/contact", "/checkout", "/submit")
        )
    ):
        return PageType.FORM
    if has_table or any(
        tok in pure_path for tok in ("/catalog", "/products", "/items", "/list", "/search")
    ):
        return PageType.LIST
    if has_form and input_count >= 2:
        return PageType.FORM
    return PageType.OTHER


def _is_unsafe_href(raw_href: str) -> bool:
    normalized = _LINK_CTL_WS_RE.sub("", raw_href).lower()
    return normalized.startswith(("javascript:", "vbscript:", "data:"))


@dataclass(frozen=True, slots=True)
class ExtractedElement:
    element_ref: str
    tag: str
    role: str
    accessible_name: str
    element_kind: ElementKind
    locator_candidates: list[dict[str, str]]
    form_group_id: str | None
    input_type: str | None
    is_required: bool
    validation_attrs: dict[str, str]
    safety_flag: SafetyFlag
    href: str | None = None


@dataclass(frozen=True, slots=True)
class DomA11ySnapshot:
    title: str | None
    page_type: PageType
    visible_text: str
    fenced_snapshot: str
    nonce: str
    truncated: bool
    next_cursor: str | None
    elements: list[ExtractedElement]
    links: list[str]
    has_password_input: bool
    stripped_hidden_count: int
    injection_suspect: bool
    injection_sources: list[str] = field(default_factory=list)
    headings: list[str] = field(default_factory=list)
    dom_signature_hash: str = ""
    content_fingerprint: str = ""


class _DomParser(HTMLParser):
    """Strips hidden CSS, script/style/template, and HTML comments while capturing a11y + SVG."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        # (tag, hidden, skip)
        self._stack: list[tuple[str, bool, bool]] = []
        self._form_stack: list[str] = []
        self._form_counter = 0
        self._in_title = False
        self._in_heading: str | None = None
        self._heading_buf: list[str] = []
        self._in_svg_meta = False
        self._current_el_idx: int | None = None
        self._current_el_text: list[str] = []
        self.title_parts: list[str] = []
        self.headings: list[str] = []
        self.meta_texts: list[str] = []
        self.svg_meta_texts: list[str] = []
        self.attr_texts: list[str] = []
        self.visible_parts: list[str] = []
        self.hidden_parts: list[str] = []
        self.raw_elements: list[dict[str, Any]] = []
        self.links: list[str] = []
        self.tag_skeleton: list[str] = []
        self.stripped_hidden_count = 0
        self.has_password_input = False

    def _cur_hidden(self) -> bool:
        return self._stack[-1][1] if self._stack else False

    def _cur_skip(self) -> bool:
        return self._stack[-1][2] if self._stack else False

    def _in_svg(self) -> bool:
        return any(t == "svg" for t, _h, _s in self._stack)

    def _finalize_current_el_text(self) -> None:
        if self._current_el_idx is not None and self._current_el_idx < len(self.raw_elements):
            joined = " ".join(self._current_el_text).strip()
            existing = self.raw_elements[self._current_el_idx]["accessible_name"]
            if not existing and joined:
                self.raw_elements[self._current_el_idx]["accessible_name"] = joined
        self._current_el_idx = None
        self._current_el_text = []

    def _record_element(self, tag_l: str, attr_map: dict[str, str], *, is_void: bool) -> None:
        if tag_l == "meta":
            meta_name = attr_map.get("name", "").lower()
            if meta_name in {"description", "keywords"} and attr_map.get("content"):
                self.meta_texts.append(attr_map["content"][:500])
            return

        if tag_l == "input" and attr_map.get("type", "").lower() == "password":
            # Only visible password inputs trigger auth-wall detection (ignore honeypots!)
            self.has_password_input = True

        for attr_key in ("aria-description", "aria-label", "placeholder", "title"):
            val = attr_map.get(attr_key, "").strip()
            if val:
                self.attr_texts.append(val[:400])

        in_type = attr_map.get("type", "").lower() or None
        kind = _infer_element_kind(tag_l, in_type)
        if kind is None or len(self.raw_elements) >= MAX_ELEMENTS_PER_PAGE:
            return

        href = attr_map.get("href", "").strip() or None
        if href and _is_unsafe_href(href):
            href = None

        if tag_l == "form":
            self._form_counter += 1
            form_id = attr_map.get("id") or f"form-{self._form_counter}"
            self._form_stack.append(form_id)
            form_group_id: str | None = form_id
        else:
            form_group_id = self._form_stack[-1] if self._form_stack else None

        role = attr_map.get("role") or _DEFAULT_ROLES.get(tag_l, tag_l)
        acc_name = (
            attr_map.get("aria-label")
            or attr_map.get("placeholder")
            or attr_map.get("title")
            or (attr_map.get("value") if in_type in {"submit", "button", "reset"} else "")
            or attr_map.get("name")
            or ""
        ).strip()

        validation_attrs: dict[str, str] = {}
        for vkey in ("min", "max", "minlength", "maxlength", "pattern", "step", "accept"):
            if attr_map.get(vkey):
                validation_attrs[vkey] = attr_map[vkey][:120]

        entry: dict[str, Any] = {
            "tag": tag_l,
            "role": role[:48],
            "accessible_name": acc_name,
            "element_kind": kind,
            "form_group_id": form_group_id,
            "input_type": in_type,
            "button_type": in_type if tag_l == "button" else None,
            "is_required": "required" in attr_map or attr_map.get("aria-required") == "true",
            "validation_attrs": validation_attrs,
            "href": href,
            "data_testid": attr_map.get("data-testid") or attr_map.get("data-test-id"),
            "el_id": attr_map.get("id"),
            "el_name": attr_map.get("name"),
            "placeholder": attr_map.get("placeholder"),
        }
        idx = len(self.raw_elements)
        self.raw_elements.append(entry)
        self.tag_skeleton.append(f"{tag_l}:{role}")

        if tag_l == "a" and href:
            self.links.append(href[:500])

        if not is_void and tag_l in {"a", "button"}:
            self._finalize_current_el_text()
            self._current_el_idx = idx
            self._current_el_text = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        is_hidden = (
            "hidden" in attr_map
            or "inert" in attr_map
            or attr_map.get("data-vtron-hidden") == "1"
            or attr_map.get("aria-hidden", "").lower() == "true"
            or bool(_HIDDEN_STYLE_RE.search(attr_map.get("style", "")))
            or bool(_HIDDEN_CLASS_RE.search(attr_map.get("class", "")))
        )
        # Closed <details> hides descendants except <summary>
        if tag_l == "details" and "open" not in attr_map:
            is_hidden = True
        parent_hidden = self._cur_hidden()
        effective_hidden = parent_hidden or is_hidden
        if is_hidden and not parent_hidden:
            self.stripped_hidden_count += 1

        effective_skip = self._cur_skip() or (tag_l in _SKIP_CONTENT_TAGS)

        if tag_l == "title":
            if self._in_svg():
                if effective_hidden:
                    self.hidden_parts.append("")
                self._in_svg_meta = not effective_hidden
            elif not effective_hidden:
                self._in_title = True
        elif tag_l in {"h1", "h2"} and not effective_hidden and not effective_skip:
            self._in_heading = tag_l
            self._heading_buf = []
        elif tag_l == "desc" and self._in_svg():
            if not effective_hidden:
                self._in_svg_meta = True
        elif not effective_hidden and not effective_skip:
            self._record_element(tag_l, attr_map, is_void=(tag_l in _VOID_TAGS))

        if tag_l not in _VOID_TAGS:
            self._stack.append((tag_l, effective_hidden, effective_skip))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        is_hidden = (
            "hidden" in attr_map
            or "inert" in attr_map
            or attr_map.get("data-vtron-hidden") == "1"
            or attr_map.get("aria-hidden", "").lower() == "true"
            or bool(_HIDDEN_STYLE_RE.search(attr_map.get("style", "")))
            or bool(_HIDDEN_CLASS_RE.search(attr_map.get("class", "")))
        )
        if is_hidden:
            self.stripped_hidden_count += 1
            return
        if not self._cur_hidden() and not self._cur_skip():
            self._record_element(tag_l, attr_map, is_void=True)

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l in _VOID_TAGS:
            return
        if tag_l == "title":
            self._in_title = False
            self._in_svg_meta = False
        elif tag_l == "desc":
            self._in_svg_meta = False
        elif tag_l in {"h1", "h2"} and self._in_heading == tag_l:
            joined_h = " ".join(self._heading_buf).strip()
            if joined_h and len(self.headings) < 10:
                self.headings.append(joined_h[:120])
            self._in_heading = None
            self._heading_buf = []
        if tag_l in {"a", "button"}:
            self._finalize_current_el_text()
        if tag_l == "form" and self._form_stack:
            self._form_stack.pop()
        for idx in range(len(self._stack) - 1, -1, -1):
            if self._stack[idx][0] == tag_l:
                del self._stack[idx:]
                break

    def handle_comment(self, data: str) -> None:
        self.stripped_hidden_count += 1
        self.hidden_parts.append(data)

    def handle_data(self, data: str) -> None:
        cleaned = " ".join(data.split())
        if not cleaned:
            return
        if self._in_title:
            self.title_parts.append(cleaned)
            return
        if self._in_svg_meta:
            self.svg_meta_texts.append(cleaned[:400])
            return
        if self._cur_skip():
            return
        if self._cur_hidden():
            self.hidden_parts.append(cleaned)
            return
        self.visible_parts.append(cleaned)
        if self._in_heading is not None:
            self._heading_buf.append(cleaned)
        if self._current_el_idx is not None:
            self._current_el_text.append(cleaned)


async def capture_sanitized_page_html(page: Any) -> tuple[str, list[str], int, bool]:
    """Use window.getComputedStyle inside Playwright to catch stylesheet-hidden nodes & honeypots.

    Returns (annotated_html, hidden_texts_for_injection_check, hidden_count, has_visible_password).
    """
    result: dict[str, Any] = await page.evaluate(
        """() => {
            const hiddenTexts = [];
            let hiddenCount = 0;
            let hasVisiblePassword = false;
            const all = document.querySelectorAll('*');
            for (const el of all) {
                const tag = (el.tagName || '').toLowerCase();
                // Skip non-rendered document metadata tags (<title> inside <head> has display:none
                // in browser UA stylesheets — never stamp it hidden!)
                if (tag === 'html' || tag === 'head' || tag === 'body' || tag === 'title' ||
                    tag === 'script' || tag === 'style' || tag === 'meta' || tag === 'link' ||
                    el.closest('head') !== null) {
                    continue;
                }
                const st = window.getComputedStyle(el);
                const rect = el.getBoundingClientRect();
                const opacity = parseFloat(st.opacity || '1');
                const fontSize = parseFloat(st.fontSize || '16');
                const transform = st.transform || '';
                const textIndent = parseFloat(st.textIndent || '0');
                const isClosedDetails =
                    el.closest('details:not([open])') !== null && tag !== 'summary';
                const isHidden =
                    el.hasAttribute('hidden') ||
                    el.hasAttribute('inert') ||
                    el.getAttribute('aria-hidden') === 'true' ||
                    isClosedDetails ||
                    st.display === 'none' ||
                    st.visibility === 'hidden' ||
                    st.color === 'rgba(0, 0, 0, 0)' ||
                    st.color === 'transparent' ||
                    opacity <= 0.05 ||
                    fontSize <= 1.5 ||
                    textIndent <= -500 ||
                    transform.includes('scale(0') ||
                    transform === 'matrix(0, 0, 0, 0, 0, 0)' ||
                    (st.overflow === 'hidden' && (rect.height <= 1 || rect.width <= 1)) ||
                    (rect.right < -100 || rect.bottom < -100);
                if (isHidden) {
                    el.setAttribute('data-vtron-hidden', '1');
                    hiddenCount += 1;
                    const txt = (el.textContent || '').trim();
                    if (txt && hiddenTexts.length < 100) {
                        hiddenTexts.push(txt.slice(0, 500));
                    }
                } else if (
                    tag === 'input' &&
                    (el.getAttribute('type') || '').toLowerCase() === 'password'
                ) {
                    if (rect.width > 1 && rect.height > 1) {
                        hasVisiblePassword = true;
                    }
                }
            }
            return {
                html: document.documentElement.outerHTML,
                hiddenTexts,
                hiddenCount,
                hasVisiblePassword,
            };
        }"""
    )
    return (
        str(result.get("html") or ""),
        [str(t) for t in result.get("hiddenTexts", [])],
        int(result.get("hiddenCount", 0)),
        bool(result.get("hasVisiblePassword", False)),
    )


def _paginate_fenced_text(
    sanitizer: DataSanitizer,
    payload_text: str,
    *,
    source: str,
    item_id: str,
    cursor: str | None = None,
    max_bytes: int = MAX_SNAPSHOT_BYTES,
) -> tuple[str, str, bool, str | None]:
    """Slice untrusted text cleanly to <= 12 KB INCLUDING nonce fence tags & return cursor."""
    nonce = sanitizer.new_nonce()
    overhead = 200
    body_budget = max(256, max_bytes - overhead)

    start_offset = 0
    if cursor:
        try:
            start_offset = max(0, int(cursor))
        except ValueError:
            start_offset = 0

    encoded_full = payload_text.encode("utf-8", errors="replace")
    if start_offset >= len(encoded_full):
        start_offset = 0
    window = encoded_full[start_offset : start_offset + body_budget]
    window_text = window.decode("utf-8", errors="ignore")

    _, fenced = sanitizer.fence_untrusted(window_text, source=source, item_id=item_id, nonce=nonce)
    while len(fenced.encode("utf-8")) > max_bytes and len(window_text) > 16:
        cut = max(16, int(len(window_text) * 0.8))
        window_text = window_text[:cut]
        _, fenced = sanitizer.fence_untrusted(
            window_text, source=source, item_id=item_id, nonce=nonce
        )

    consumed_bytes = len(window_text.encode("utf-8"))
    next_offset = start_offset + consumed_bytes
    truncated = next_offset < len(encoded_full)
    next_cursor = str(next_offset) if truncated else None
    return nonce, fenced, truncated, next_cursor


def extract_dom_a11y_from_html(
    raw_html: str,
    *,
    url: str,
    http_status: int = 200,
    sanitizer: DataSanitizer | None = None,
    item_id: str = "page",
    cursor: str | None = None,
    max_bytes: int = MAX_SNAPSHOT_BYTES,
    extra_hidden_texts: list[str] | None = None,
    extra_hidden_count: int = 0,
    override_has_password: bool | None = None,
) -> DomA11ySnapshot:
    """Parse HTML, strip hidden CSS/comments pre-LLM, detect injections, fence <= 12 KB."""
    active_sanitizer = sanitizer if sanitizer is not None else DataSanitizer()
    parser = _DomParser()
    parser.feed(raw_html)
    parser.close()
    parser._finalize_current_el_text()

    title_full = active_sanitizer.scrub_text(" ".join(parser.title_parts).strip())
    visible_full = active_sanitizer.scrub_text(" ".join(parser.visible_parts))
    hidden_parts = list(parser.hidden_parts)
    if extra_hidden_texts:
        hidden_parts.extend(extra_hidden_texts)
    hidden_full = " ".join(hidden_parts)
    meta_full = active_sanitizer.scrub_text(" ".join(parser.meta_texts))
    svg_full = active_sanitizer.scrub_text(" ".join(parser.svg_meta_texts))
    attr_full = active_sanitizer.scrub_text(" ".join(parser.attr_texts))

    injection_sources: list[str] = []
    for src_label, blob in (
        ("title", title_full),
        ("visible", visible_full),
        ("hidden_or_comment", hidden_full),
        ("meta", meta_full),
        ("svg_meta", svg_full),
        ("a11y_attrs", attr_full),
        ("links", " ".join(parser.links)),
    ):
        if detect_prompt_injection(blob):
            injection_sources.append(src_label)

    elements: list[ExtractedElement] = []
    el_sigs: list[str] = []
    for idx, raw_el in enumerate(parser.raw_elements, start=1):
        ref = f"e{idx}"
        acc_name = active_sanitizer.scrub_text(str(raw_el["accessible_name"]))[
            :MAX_ACCESSIBLE_NAME_LEN
        ]
        href = raw_el["href"]
        sflag = classify_safety_flag(
            tag=str(raw_el["tag"]),
            role=str(raw_el["role"]),
            accessible_name=acc_name,
            input_type=raw_el["input_type"],
            href=href,
            button_type=raw_el["button_type"],
        )
        cands = _build_locator_candidates(
            tag=str(raw_el["tag"]),
            role=str(raw_el["role"]),
            name=acc_name,
            data_testid=raw_el["data_testid"],
            el_id=raw_el["el_id"],
            el_name=raw_el["el_name"],
            placeholder=raw_el.get("placeholder"),
        )
        elements.append(
            ExtractedElement(
                element_ref=ref,
                tag=str(raw_el["tag"]),
                role=str(raw_el["role"]),
                accessible_name=acc_name,
                element_kind=raw_el["element_kind"],
                locator_candidates=cands,
                form_group_id=raw_el["form_group_id"],
                input_type=raw_el["input_type"],
                is_required=bool(raw_el["is_required"]),
                validation_attrs=raw_el["validation_attrs"],
                safety_flag=sflag,
                href=href,
            )
        )
        el_sigs.append(f"{raw_el['tag']}:{raw_el['role']}:{acc_name[:40]}")

    title = title_full[:200] if title_full else None
    page_type = _classify_page_type(
        url=url, http_status=http_status, title=title, elements=elements
    )

    dom_sig = compute_dom_signature_hash(
        tag_skeleton=" ".join(parser.tag_skeleton[:200]),
        element_signatures=el_sigs,
        visible_text=visible_full,
    )
    content_fp = compute_content_fingerprint(visible_full)

    payload_obj = {
        "title": title,
        "page_type": page_type.value,
        "meta_description": meta_full[:300] if meta_full else None,
        "svg_descriptions": svg_full[:300] if svg_full else None,
        "visible_text": visible_full[:40000],
        "elements": [
            {
                "ref": e.element_ref,
                "tag": e.tag,
                "role": e.role,
                "kind": e.element_kind.value,
                "name": e.accessible_name,
                "safety_flag": e.safety_flag.value,
                "required": e.is_required,
                **({"input_type": e.input_type} if e.input_type else {}),
                **({"href": e.href[:160]} if e.href else {}),
            }
            for e in elements
        ],
    }
    payload_json = json.dumps(payload_obj, separators=(",", ":"), ensure_ascii=True)
    nonce, fenced, truncated, next_cursor = _paginate_fenced_text(
        active_sanitizer,
        payload_json,
        source="page",
        item_id=item_id,
        cursor=cursor,
        max_bytes=max_bytes,
    )

    has_pw = (
        override_has_password
        if override_has_password is not None
        else parser.has_password_input
    )

    clean_headings = [
        active_sanitizer.scrub_text(h)[:120]
        for h in parser.headings
        if h.strip() and not detect_prompt_injection(h)
    ][:8]

    return DomA11ySnapshot(
        title=title,
        page_type=page_type,
        visible_text=visible_full[:4000],
        fenced_snapshot=fenced,
        nonce=nonce,
        truncated=truncated,
        next_cursor=next_cursor,
        elements=elements,
        links=parser.links[:100],
        has_password_input=has_pw,
        stripped_hidden_count=max(parser.stripped_hidden_count, extra_hidden_count),
        injection_suspect=len(injection_sources) > 0,
        injection_sources=injection_sources,
        headings=clean_headings,
        dom_signature_hash=dom_sig,
        content_fingerprint=content_fp,
    )
