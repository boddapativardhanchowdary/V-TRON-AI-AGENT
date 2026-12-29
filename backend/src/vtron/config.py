"""Application settings, secret loading, and boot-time env scrubbing ([PY-02])."""

from __future__ import annotations

import base64
import binascii
import os
import secrets
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from vtron.llm.pricing import ModelPricing, build_pricing_registry, parse_pricing_overrides_json

SECRET_ENV_VARS: tuple[str, ...] = (
    "VTRON_MASTER_KEY",
    "GEMINI_API_KEY",
    "VTRON_ADMIN_TOKEN",
)

LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "::1", "localhost"})


def decode_master_key(raw: str) -> bytes:
    """Decode VTRON_MASTER_KEY (64-char hex or base64/urlsafe-base64) to exact 32 bytes."""
    candidate = raw.strip()
    if not candidate:
        raise ValueError("VTRON_MASTER_KEY cannot be empty.")
    decoded: bytes | None = None
    if len(candidate) == 64:
        try:
            decoded = bytes.fromhex(candidate)
        except ValueError:
            decoded = None
    if decoded is None:
        try:
            padded = candidate + "=" * (-len(candidate) % 4)
            decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
        except (ValueError, binascii.Error, UnicodeEncodeError) as exc:
            raise ValueError(
                "VTRON_MASTER_KEY must be a valid 32-byte base64 or 64-character hex value."
            ) from exc
    if len(decoded) != 32:
        raise ValueError(f"VTRON_MASTER_KEY must decode to exactly 32 bytes (got {len(decoded)}).")
    return decoded


def scrub_process_env() -> None:
    """Remove sensitive secrets from os.environ before spawning Playwright/subprocesses."""
    for var in SECRET_ENV_VARS:
        os.environ.pop(var, None)


_CHILD_ENV_ALLOWLIST: frozenset[str] = frozenset(
    {
        "PATH",
        "PATHEXT",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "TEMP",
        "TMP",
        "USERPROFILE",
        "LOCALAPPDATA",
        "APPDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "PROGRAMDATA",
        "SYSTEMDRIVE",
        "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE",
        "HOME",
        "LANG",
        "LC_ALL",
        "TERM",
        "XDG_RUNTIME_DIR",
        "DISPLAY",
        "DBUS_SESSION_BUS_ADDRESS",
    }
)


def child_process_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Return a minimal allowlisted env dict stripping all secrets, cloud creds, and proxies."""
    source = base_env if base_env is not None else dict(os.environ)
    out: dict[str, str] = {}
    for k, v in source.items():
        ku = k.upper()
        if ku not in _CHILD_ENV_ALLOWLIST:
            continue
        if ku.startswith(("VTRON_", "GEMINI_", "GOOGLE_", "AWS_")):
            continue
        if ku in {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"}:
            continue
        out[k] = v
    return out


def write_secret_file_atomic(target_path: Path, content: str) -> None:
    """Create a secret file atomically via random O_EXCL 0o600 temp file + os.replace."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.parent / f".{target_path.name}.{secrets.token_hex(8)}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    fd = os.open(str(tmp_path), flags, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _read_dotenv_file(path: Path) -> dict[str, str]:
    """Read key=value entries from a .env file without mutating os.environ."""
    if not path.is_file():
        return {}
    entries: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, val = stripped.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in {'"', "'"}:
            val = val[1:-1]
        entries[key] = val
    return entries


def _load_or_create_admin_token(data_dir: Path, provided: str | None) -> tuple[str, Path | None]:
    if provided and provided.strip():
        return provided.strip(), None
    token_path = data_dir / ".admin_token"
    data_dir.mkdir(parents=True, exist_ok=True)
    if token_path.is_file():
        existing = token_path.read_text(encoding="utf-8").strip()
        if len(existing) >= 24:
            return existing, token_path
    generated = secrets.token_urlsafe(32)
    write_secret_file_atomic(token_path, generated)
    return generated, token_path


def _default_workspace_root() -> Path:
    # backend/src/vtron/config.py -> repo root is parents[3]
    return Path(__file__).resolve().parents[3]


class Settings(BaseModel):
    """Immutable runtime settings loaded once at process startup."""

    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    log_level: str = "INFO"

    workspace_root: Path
    data_dir: Path
    db_path: Path
    artifacts_dir: Path
    sessions_dir: Path
    backups_dir: Path
    prompts_dir: Path
    cassettes_dir: Path

    master_key: SecretStr
    admin_token: SecretStr
    admin_token_file: Path | None = None
    gemini_api_key: SecretStr | None = None

    llm_mode: Literal["gemini", "mock_replay"] = "gemini"
    model_reasoning: str = "gemini-helium"
    model_fast: str = "gemini-helium"
    model_vision: str = "gemini-helium"
    model_pricing_overrides: dict[str, tuple[float, float]] = Field(default_factory=dict)

    max_run_cost_usd: float = Field(default=2.0, gt=0.0, le=50.0)
    max_daily_cost_usd: float = Field(default=20.0, gt=0.0, le=500.0)
    max_project_disk_bytes: int = Field(default=2 * 1024 * 1024 * 1024, gt=0)
    max_pending_jobs: int = Field(default=20, ge=1, le=200)
    max_concurrent_browsers: int = Field(default=2, ge=1, le=8)
    browser_channel: str | None = None

    probe_http_timeout_s: float = Field(default=15.0, gt=0.0, le=60.0)
    probe_browser_timeout_s: float = Field(default=25.0, gt=0.0, le=90.0)
    probe_max_bytes: int = Field(default=256 * 1024, ge=1024, le=5 * 1024 * 1024)
    cookie_secure: bool = False
    expose_api_docs: bool = False

    # Injected strictly in unit/API tests (never set in production/local serve)
    extra_allowed_hosts: tuple[str, ...] = ()

    @property
    def pricing_registry(self) -> dict[str, ModelPricing]:
        overrides = {
            k: ModelPricing(input_per_1m_usd=v[0], output_per_1m_usd=v[1])
            for k, v in self.model_pricing_overrides.items()
        }
        return build_pricing_registry(overrides)

    @property
    def sqlite_url(self) -> str:
        return f"sqlite:///{self.db_path.as_posix()}"

    @property
    def allowed_hosts(self) -> frozenset[str]:
        hosts = {
            f"127.0.0.1:{self.port}",
            f"localhost:{self.port}",
        }
        if self.port == 80:
            hosts.update({"127.0.0.1", "localhost"})
        hosts.update(h.lower() for h in self.extra_allowed_hosts)
        return frozenset(hosts)

    @property
    def allowed_origins(self) -> frozenset[str]:
        return frozenset(
            {
                f"http://127.0.0.1:{self.port}",
                f"http://localhost:{self.port}",
                "http://127.0.0.1:5173",
                "http://localhost:5173",
            }
        )


def load_settings(
    *,
    env_file: Path | None = None,
    scrub_env: bool = True,
    overrides: dict[str, object] | None = None,
) -> Settings:
    """Load immutable Settings from env + optional .env file; scrubs secret env vars by default."""
    repo_root = _default_workspace_root()
    backend_root = repo_root / "backend"
    file_env: dict[str, str] = {}
    if env_file is not None:
        file_env = _read_dotenv_file(env_file)
    else:
        for candidate in (backend_root / ".env", repo_root / ".env"):
            if candidate.is_file():
                file_env.update(_read_dotenv_file(candidate))

    def _get(key: str, default: str | None = None) -> str | None:
        if key in os.environ:
            return os.environ[key]
        if key in file_env:
            return file_env[key]
        return default

    raw_data_dir = _get("VTRON_DATA_DIR")
    data_dir = Path(raw_data_dir).resolve() if raw_data_dir else (repo_root / "data").resolve()
    raw_db_path = _get("VTRON_DB_PATH")
    db_path = Path(raw_db_path).resolve() if raw_db_path else (data_dir / "vtron.db")

    raw_master_key = _get("VTRON_MASTER_KEY")
    ephemeral_ok = _get("VTRON_EPHEMERAL_DEV_KEY", "0") == "1"
    if raw_master_key and raw_master_key.strip():
        master_bytes = decode_master_key(raw_master_key)
        master_b64 = base64.urlsafe_b64encode(master_bytes).decode("ascii")
    elif ephemeral_ok:
        master_b64 = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
    else:
        raise RuntimeError(
            "VTRON_MASTER_KEY is required (32-byte base64 or 64-char hex). "
            "Run `uv run python -m vtron.cli init-key` to initialize a local key, "
            "or set VTRON_EPHEMERAL_DEV_KEY=1 strictly for ephemeral tests."
        )

    admin_token_raw, admin_token_file = _load_or_create_admin_token(
        data_dir, _get("VTRON_ADMIN_TOKEN")
    )
    gemini_raw = _get("GEMINI_API_KEY")
    gemini_secret = SecretStr(gemini_raw.strip()) if gemini_raw and gemini_raw.strip() else None

    llm_mode_raw = (_get("VTRON_LLM_MODE", "gemini") or "gemini").strip().lower()
    if llm_mode_raw not in {"gemini", "mock_replay"}:
        raise ValueError(f"Invalid VTRON_LLM_MODE: {llm_mode_raw!r}")

    pricing_raw = _get("VTRON_MODEL_PRICING_JSON")
    pricing_overrides: dict[str, tuple[float, float]] = {}
    if pricing_raw and pricing_raw.strip():
        parsed_overrides = parse_pricing_overrides_json(pricing_raw)
        pricing_overrides = {
            k: (v.input_per_1m_usd, v.output_per_1m_usd) for k, v in parsed_overrides.items()
        }

    host = (_get("VTRON_HOST", "127.0.0.1") or "127.0.0.1").strip().lower()
    cookie_secure = (_get("VTRON_COOKIE_SECURE", "0") or "0").strip() == "1"
    expose_api_docs = (_get("VTRON_EXPOSE_API_DOCS", "0") or "0").strip() == "1"
    port = int(_get("VTRON_PORT", "8000") or "8000")

    data: dict[str, object] = {
        "host": host,
        "port": port,
        "log_level": _get("VTRON_LOG_LEVEL", "INFO") or "INFO",
        "workspace_root": repo_root,
        "data_dir": data_dir,
        "db_path": db_path,
        "artifacts_dir": data_dir / "artifacts",
        "sessions_dir": data_dir / "sessions",
        "backups_dir": data_dir / "backups",
        "prompts_dir": backend_root / "prompts" / "v1",
        "cassettes_dir": repo_root / "evals" / "cassettes",
        "master_key": SecretStr(master_b64),
        "admin_token": SecretStr(admin_token_raw),
        "admin_token_file": admin_token_file,
        "gemini_api_key": gemini_secret,
        "llm_mode": llm_mode_raw,
        "model_reasoning": _get("VTRON_MODEL_REASONING", "gemini-helium") or "gemini-helium",
        "model_fast": _get("VTRON_MODEL_FAST", "gemini-helium") or "gemini-helium",
        "model_vision": _get("VTRON_MODEL_VISION", "gemini-helium") or "gemini-helium",
        "model_pricing_overrides": pricing_overrides,
        "max_run_cost_usd": float(_get("VTRON_MAX_RUN_COST_USD", "2.0") or "2.0"),
        "max_daily_cost_usd": float(_get("VTRON_MAX_DAILY_COST_USD", "20.0") or "20.0"),
        "max_project_disk_bytes": int(
            _get("VTRON_MAX_PROJECT_DISK_BYTES", str(2 * 1024 * 1024 * 1024))
            or str(2 * 1024 * 1024 * 1024)
        ),
        "max_pending_jobs": int(_get("VTRON_MAX_PENDING_JOBS", "20") or "20"),
        "max_concurrent_browsers": int(_get("VTRON_MAX_CONCURRENT_BROWSERS", "2") or "2"),
        "browser_channel": (_get("VTRON_BROWSER_CHANNEL", "") or "").strip().lower() or None,
        "cookie_secure": cookie_secure,
        "expose_api_docs": expose_api_docs,
    }
    if overrides:
        data.update(overrides)

    settings = Settings.model_validate(data)
    if settings.host.lower() not in LOOPBACK_HOSTS and not settings.cookie_secure:
        raise ValueError(
            f"Refusing to bind non-loopback host {settings.host!r} without VTRON_COOKIE_SECURE=1 "
            "and TLS termination."
        )

    if scrub_env:
        scrub_process_env()
    return settings
