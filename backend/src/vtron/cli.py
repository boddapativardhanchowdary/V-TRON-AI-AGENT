"""CLI utilities: init-key, export-openapi, serve."""

from __future__ import annotations

import argparse
import base64
import json
import os
import secrets
from pathlib import Path

from vtron.config import load_settings, write_secret_file_atomic


def _cmd_init_key(env_file: Path, force: bool) -> None:
    if env_file.is_file() and not force:
        existing = env_file.read_text(encoding="utf-8")
        if "VTRON_MASTER_KEY=" in existing:
            print(f"Key already present in {env_file} (use --force to replace).")
            return
    key_b64 = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
    lines: list[str] = []
    if env_file.is_file():
        lines = [
            ln
            for ln in env_file.read_text(encoding="utf-8").splitlines()
            if not ln.startswith("VTRON_MASTER_KEY=")
        ]
    lines.append(f"VTRON_MASTER_KEY={key_b64}")
    write_secret_file_atomic(env_file, "\n".join(lines) + "\n")
    # Never print raw secret key value!
    print(f"Initialized VTRON_MASTER_KEY in {env_file}. Protect this file with user-only ACLs.")


def _cmd_export_openapi(output: Path) -> None:
    os.environ["VTRON_EPHEMERAL_DEV_KEY"] = "1"
    from vtron.api.main import create_app

    settings = load_settings(scrub_env=True)
    app = create_app(settings=settings, run_migrations=False)
    schema = app.openapi()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")
    print(f"Exported OpenAPI schema to {output}")


def _cmd_serve() -> None:
    import uvicorn

    from vtron.api.main import create_app

    settings = load_settings(scrub_env=True)
    app = create_app(settings=settings, run_migrations=True)
    uvicorn.run(app, host=settings.host, port=settings.port, log_config=None)


def main() -> None:
    parser = argparse.ArgumentParser(prog="vtron", description="Agent V-TRON CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init-key", help="Generate a 32-byte CSPRNG VTRON_MASTER_KEY.")
    p_init.add_argument(
        "--env-file",
        type=Path,
        default=Path(__file__).resolve().parents[2] / ".env",
    )
    p_init.add_argument("--force", action="store_true")

    p_openapi = sub.add_parser("export-openapi", help="Export FastAPI OpenAPI JSON schema.")
    p_openapi.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[3] / "frontend" / "openapi.json",
    )

    sub.add_parser("serve", help="Start the local 127.0.0.1 Agent V-TRON backend server.")

    args = parser.parse_args()
    if args.command == "init-key":
        _cmd_init_key(args.env_file, args.force)
    elif args.command == "export-openapi":
        _cmd_export_openapi(args.output)
    elif args.command == "serve":
        _cmd_serve()


if __name__ == "__main__":
    main()
