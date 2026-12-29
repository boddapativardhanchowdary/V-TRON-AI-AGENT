"""Local authenticating asyncio HTTP/CONNECT forward egress proxy ([PY-04])."""

from __future__ import annotations

import asyncio
import base64
import hmac
import re
import secrets
from urllib.parse import urlsplit

from vtron.errors import ErrorCode, VtronError
from vtron.security.ssrf_guard import SSRFGuard, canonicalize_host

MAX_HEADER_BYTES = 16 * 1024
HEADER_TIMEOUT_S = 5.0
IDLE_TIMEOUT_S = 30.0
MAX_BODY_BYTES = 2 * 1024 * 1024
CONNECT_TIMEOUT_S = 10.0
TUNNEL_PEEK_TIMEOUT_S = 3.0
MAX_CONCURRENT_CONNECTIONS = 32

_ALLOWED_HTTP_METHODS: frozenset[str] = frozenset(
    {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}
)
_HEADER_NAME_RE = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")
_CTL_RE = re.compile(r"[\x00-\x08\x0a-\x1f\x7f]")
_ASCII_DIGITS_RE = re.compile(r"^[0-9]+$")


def _is_proxy_header(name_lower: str) -> bool:
    return name_lower.startswith("proxy-")


async def _read_headers_block(reader: asyncio.StreamReader) -> bytes:
    """Read HTTP request header block enforcing strict CRLF terminator, 16 KB cap, 5s timeout."""
    buf = bytearray()
    try:
        async with asyncio.timeout(HEADER_TIMEOUT_S):
            while True:
                chunk = await reader.readuntil(b"\n")
                # Reject bare LF without preceding CR
                if not chunk.endswith(b"\r\n"):
                    raise ValueError("Bare LF line ending is forbidden.")
                # Reject bare CR embedded inside line before CRLF
                if b"\r" in chunk[:-2]:
                    raise ValueError("Bare CR inside HTTP header line is forbidden.")
                buf.extend(chunk)
                if len(buf) > MAX_HEADER_BYTES:
                    raise ValueError("Header block exceeds 16 KB limit.")
                if buf.endswith(b"\r\n\r\n"):
                    return bytes(buf)
    except asyncio.IncompleteReadError as exc:
        if exc.partial:
            raise ValueError("Incomplete HTTP header block.") from exc
        return b""
    except asyncio.LimitOverrunError as exc:
        raise ValueError("Header line exceeds buffer limit.") from exc


async def _pipe_stream(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    *,
    idle_timeout_s: float = IDLE_TIMEOUT_S,
    max_bytes: int | None = None,
) -> None:
    """Forward stream chunks with configurable idle timeout and optional total byte cap."""
    transferred = 0
    try:
        while True:
            async with asyncio.timeout(idle_timeout_s):
                data = await reader.read(16384)
            if not data:
                break
            transferred += len(data)
            if max_bytes is not None and transferred > max_bytes:
                break
            writer.write(data)
            await writer.drain()
    except (TimeoutError, ConnectionError, OSError, asyncio.CancelledError):
        pass
    finally:
        try:
            if not writer.is_closing():
                writer.close()
                await writer.wait_closed()
        except Exception:
            pass


class AuthenticatingEgressProxy:
    """Loopback HTTP/CONNECT proxy enforcing per-run Basic auth and single-DNS IP pinning."""

    def __init__(
        self,
        ssrf_guard: SSRFGuard,
        *,
        idle_timeout_s: float = IDLE_TIMEOUT_S,
        max_tunnel_bytes: int = MAX_BODY_BYTES,
        max_connections: int = MAX_CONCURRENT_CONNECTIONS,
        require_registered_origin: bool = True,
    ) -> None:
        self._base_guard = ssrf_guard
        self._guard = ssrf_guard
        self._require_registered_origin = require_registered_origin
        self._username = f"vtron-{secrets.token_hex(8)}"
        self._password = secrets.token_urlsafe(24)
        expected_raw = f"{self._username}:{self._password}".encode()
        self._expected_auth_header = (
            f"Basic {base64.b64encode(expected_raw).decode('ascii')}".encode("ascii")
        )
        self._server: asyncio.AbstractServer | None = None
        self._port: int = 0
        self._idle_timeout_s = idle_timeout_s
        self._max_tunnel_bytes = max_tunnel_bytes
        self._conn_sem = asyncio.Semaphore(max_connections)
        self._active_tasks: set[asyncio.Task[None]] = set()

    @property
    def port(self) -> int:
        return self._port

    @property
    def username(self) -> str:
        return self._username

    @property
    def password(self) -> str:
        return self._password

    @property
    def server_url(self) -> str:
        return f"http://127.0.0.1:{self._port}"

    async def start(self) -> None:
        if self._server is not None:
            return
        self._server = await asyncio.start_server(
            self._handle_client,
            host="127.0.0.1",
            port=0,
            limit=MAX_HEADER_BYTES,
        )
        sock = self._server.sockets[0]
        self._port = int(sock.getsockname()[1])
        # Block self-SSRF to the proxy's own ephemeral port too!
        self._guard = self._base_guard.with_blocked_port(self._port)

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        for task in list(self._active_tasks):
            task.cancel()
        if self._active_tasks:
            await asyncio.gather(*self._active_tasks, return_exceptions=True)
        self._active_tasks.clear()

    async def __aenter__(self) -> AuthenticatingEgressProxy:
        await self.start()
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.stop()

    def _verify_auth(self, headers: list[tuple[str, str]]) -> bool:
        matches = [v for k, v in headers if k.lower() == "proxy-authorization"]
        if len(matches) != 1:
            return False
        return hmac.compare_digest(
            matches[0].strip().encode("ascii", errors="replace"),
            self._expected_auth_header,
        )

    @staticmethod
    async def _send_error(writer: asyncio.StreamWriter, status: int, reason: str) -> None:
        extra = ""
        if status == 407:
            extra = 'Proxy-Authenticate: Basic realm="vtron-egress"\r\n'
        body = f"{status} {reason}\n".encode("ascii", errors="replace")
        resp = (
            f"HTTP/1.1 {status} {reason}\r\n"
            f"{extra}"
            f"Content-Type: text/plain\r\n"
            f"Content-Length: {len(body)}\r\n"
            f"Connection: close\r\n\r\n"
        ).encode("ascii") + body
        try:
            writer.write(resp)
            await writer.drain()
        except OSError:
            pass
        finally:
            if not writer.is_closing():
                writer.close()
                try:
                    await writer.wait_closed()
                except OSError:
                    pass

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        if self._conn_sem.locked():
            await self._send_error(writer, 503, "Too Many Connections")
            return
        task = asyncio.current_task()
        if task is not None:
            self._active_tasks.add(task)
        try:
            async with self._conn_sem:
                await self._process_request(reader, writer)
        finally:
            if task is not None:
                self._active_tasks.discard(task)
            if not writer.is_closing():
                writer.close()
                try:
                    await writer.wait_closed()
                except OSError:
                    pass

    async def _process_request(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        try:
            raw_block = await _read_headers_block(reader)
        except (TimeoutError, ValueError):
            await self._send_error(writer, 400, "Bad Request")
            return
        if not raw_block:
            return

        # Strict CRLF split (strip trailing empty terminator pair)
        lines = raw_block[:-4].decode("latin-1").split("\r\n")
        if not lines or not lines[0]:
            await self._send_error(writer, 400, "Bad Request")
            return

        req_parts = lines[0].split(" ")
        if len(req_parts) != 3:
            await self._send_error(writer, 400, "Bad Request")
            return
        method, target, version = req_parts
        if version not in {"HTTP/1.0", "HTTP/1.1"}:
            await self._send_error(writer, 400, "Unsupported HTTP Version")
            return

        headers: list[tuple[str, str]] = []
        cl_values: list[str] = []
        for line in lines[1:]:
            if ":" not in line:
                await self._send_error(writer, 400, "Malformed Header")
                return
            name, value = line.split(":", 1)
            if not _HEADER_NAME_RE.match(name):
                await self._send_error(writer, 400, "Invalid Header Name")
                return
            clean_val = value.strip()
            if _CTL_RE.search(clean_val):
                await self._send_error(writer, 400, "Invalid Header Value")
                return
            nl = name.lower()
            if nl == "transfer-encoding":
                await self._send_error(writer, 400, "Transfer-Encoding Not Allowed")
                return
            if nl == "content-length":
                cl_values.append(clean_val)
            headers.append((name, clean_val))

        if len(cl_values) > 1:
            await self._send_error(writer, 400, "Duplicate Content-Length")
            return
        if len(cl_values) == 1 and not _ASCII_DIGITS_RE.fullmatch(cl_values[0]):
            await self._send_error(writer, 400, "Invalid Content-Length")
            return

        if not self._verify_auth(headers):
            await self._send_error(writer, 407, "Proxy Authentication Required")
            return

        if method.upper() == "CONNECT":
            await self._handle_connect(target, reader, writer)
        else:
            parsed_cl = int(cl_values[0]) if cl_values else 0
            await self._handle_http_forward(method, target, headers, parsed_cl, reader, writer)

    async def _handle_connect(
        self,
        authority: str,
        client_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter,
    ) -> None:
        # Parse host:port strictly (supports [::1]:443)
        if authority.startswith("["):
            end_bracket = authority.find("]")
            if end_bracket == -1 or not authority[end_bracket + 1 :].startswith(":"):
                await self._send_error(client_writer, 400, "Invalid CONNECT Authority")
                return
            raw_host = authority[1:end_bracket]
            port_str = authority[end_bracket + 2 :]
        else:
            if ":" not in authority:
                await self._send_error(client_writer, 400, "Invalid CONNECT Authority")
                return
            raw_host, port_str = authority.rsplit(":", 1)

        if not _ASCII_DIGITS_RE.fullmatch(port_str):
            await self._send_error(client_writer, 400, "Invalid CONNECT Port")
            return
        port = int(port_str)
        if not (1 <= port <= 65535):
            await self._send_error(client_writer, 400, "Invalid CONNECT Port")
            return

        try:
            canon_host = canonicalize_host(raw_host)
        except VtronError:
            await self._send_error(client_writer, 403, ErrorCode.SSRF_BLOCKED.value)
            return

        # Restrict CONNECT strictly to registered origins when require_registered_origin or
        # !allow_unregistered_public, and restrict unregistered CONNECT ports to 443.
        is_reg = self._guard.is_registered_host_port(canon_host, port)
        if not is_reg and (
            self._require_registered_origin
            or not self._guard.allow_unregistered_public
            or port != 443
        ):
            await self._send_error(client_writer, 403, ErrorCode.SSRF_BLOCKED.value)
            return

        connect_scheme = self._guard.registered_connect_scheme(canon_host, port)
        try:
            pinned_ip = await self._guard.resolve_host_and_pin(
                canon_host, port, scheme=connect_scheme
            )
        except VtronError as exc:
            status = 403 if exc.error_code == ErrorCode.SSRF_BLOCKED else 502
            await self._send_error(client_writer, status, exc.error_code.value)
            return

        try:
            async with asyncio.timeout(CONNECT_TIMEOUT_S):
                up_reader, up_writer = await asyncio.open_connection(pinned_ip, port)
        except (TimeoutError, OSError):
            await self._send_error(client_writer, 502, "Upstream Connect Failed")
            return

        client_writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        await client_writer.drain()

        # Peek initial client bytes to prevent raw plaintext HTTP smuggling over CONNECT tunnels
        try:
            async with asyncio.timeout(TUNNEL_PEEK_TIMEOUT_S):
                first_chunk = await client_reader.read(4096)
        except (TimeoutError, OSError):
            up_writer.close()
            return
        if not first_chunk:
            up_writer.close()
            return

        if connect_scheme == "http":
            # Plain HTTP CONNECT is only reachable for explicitly registered http:// origins
            # (used by Playwright route.fetch() and WebSocket upgrades). Enforce valid HTTP/1.x
            # request line, allowed verb, single canonical Host matching (canon_host, port),
            # OR valid WebSocket upgrade — blocking nested CONNECT/TRACE/Host smuggling!
            head_raw = first_chunk.split(b"\r\n\r\n", 1)[0]
            try:
                head_lines = head_raw.decode("latin-1").split("\r\n")
                req_parts = head_lines[0].split(" ") if head_lines else []
            except Exception:
                req_parts = []
            valid_http = (
                len(req_parts) == 3
                and req_parts[0].upper() in _ALLOWED_HTTP_METHODS
                and req_parts[1].startswith("/")
                and req_parts[2] in {"HTTP/1.0", "HTTP/1.1"}
            )
            host_vals: list[str] = []
            for hline in head_lines[1:]:
                if ":" in hline:
                    hn, hv = hline.split(":", 1)
                    if hn.strip().lower() == "host":
                        host_vals.append(hv.strip().lower())
            expected_host_bare = f"[{canon_host}]" if ":" in canon_host else canon_host.lower()
            allowed_hosts = {f"{expected_host_bare}:{port}"}
            if port == 80:
                allowed_hosts.add(expected_host_bare)
            host_ok = len(host_vals) == 1 and host_vals[0] in allowed_hosts
            if not (valid_http and host_ok):
                up_writer.close()
                await self._send_error(client_writer, 403, "Plaintext HTTP Tunnel Denied")
                return
        else:
            # HTTPS/WSS CONNECT tunnel MUST start with TLS ClientHello (0x16 0x03)
            if len(first_chunk) < 2 or first_chunk[0] != 0x16 or first_chunk[1] != 0x03:
                up_writer.close()
                await self._send_error(client_writer, 403, "Non-TLS CONNECT Tunnel Denied")
                return

        try:
            up_writer.write(first_chunk)
            await up_writer.drain()
        except OSError:
            up_writer.close()
            return

        t1 = asyncio.create_task(
            _pipe_stream(
                client_reader,
                up_writer,
                idle_timeout_s=self._idle_timeout_s,
                max_bytes=max(0, self._max_tunnel_bytes - len(first_chunk)),
            )
        )
        t2 = asyncio.create_task(
            _pipe_stream(
                up_reader,
                client_writer,
                idle_timeout_s=self._idle_timeout_s,
                max_bytes=self._max_tunnel_bytes,
            )
        )
        done, pending = await asyncio.wait({t1, t2}, return_when=asyncio.FIRST_COMPLETED)
        for p in pending:
            p.cancel()
        await asyncio.gather(*done, *pending, return_exceptions=True)

    async def _handle_http_forward(
        self,
        method: str,
        target_url: str,
        headers: list[tuple[str, str]],
        content_length: int,
        client_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter,
    ) -> None:
        method_up = method.upper()
        if method_up not in _ALLOWED_HTTP_METHODS:
            await self._send_error(client_writer, 400, "Method Not Allowed")
            return

        host_headers = [v for k, v in headers if k.lower() == "host"]
        if len(host_headers) > 1:
            await self._send_error(client_writer, 400, "Duplicate Host Header")
            return

        try:
            validated, pinned_ip = await self._guard.resolve_and_pin(
                target_url,
                require_registered_origin=self._require_registered_origin,
            )
        except VtronError as exc:
            status = 403 if exc.error_code == ErrorCode.SSRF_BLOCKED else 502
            await self._send_error(client_writer, status, exc.error_code.value)
            return

        if validated.scheme != "http":
            await self._send_error(client_writer, 400, "Use CONNECT For HTTPS")
            return

        try:
            async with asyncio.timeout(CONNECT_TIMEOUT_S):
                up_reader, up_writer = await asyncio.open_connection(pinned_ip, validated.port)
        except (TimeoutError, OSError):
            await self._send_error(client_writer, 502, "Upstream Connect Failed")
            return

        # Strip ALL Proxy-* and client Host headers; overwrite Host with canonical validated tuple!
        out_headers: list[str] = [f"{method_up} {validated.path_and_query} HTTP/1.1"]
        for name, value in headers:
            nl = name.lower()
            if _is_proxy_header(nl) or nl in {"connection", "host"}:
                continue
            out_headers.append(f"{name}: {value}")

        host_fmt = f"[{validated.host}]" if ":" in validated.host else validated.host
        host_val = host_fmt if validated.port == 80 else f"{host_fmt}:{validated.port}"
        out_headers.append(f"Host: {host_val}")
        out_headers.append("Connection: close")

        raw_req = ("\r\n".join(out_headers) + "\r\n\r\n").encode("latin-1")
        try:
            up_writer.write(raw_req)
            if content_length > 0:
                if content_length > MAX_BODY_BYTES:
                    up_writer.close()
                    await self._send_error(client_writer, 413, "Request Body Too Large")
                    return
                async with asyncio.timeout(self._idle_timeout_s):
                    body = await client_reader.readexactly(content_length)
                up_writer.write(body)
            await up_writer.drain()
            await _pipe_stream(
                up_reader,
                client_writer,
                idle_timeout_s=self._idle_timeout_s,
                max_bytes=MAX_BODY_BYTES,
            )
        except (TimeoutError, OSError, asyncio.IncompleteReadError):
            pass
        finally:
            if not up_writer.is_closing():
                up_writer.close()
                try:
                    await up_writer.wait_closed()
                except OSError:
                    pass


def extract_origin_host_port(url: str) -> tuple[str, int]:
    """Helper for proxy callers needing canonical host:port."""
    parts = urlsplit(url)
    port = parts.port or (443 if parts.scheme.lower() == "https" else 80)
    return (parts.hostname or ""), port
