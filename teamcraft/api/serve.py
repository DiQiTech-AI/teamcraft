"""Uvicorn entrypoint for the TeamCraft API."""

from __future__ import annotations

import argparse
import logging
import sys
from threading import Event, Thread
from collections.abc import Sequence
from pathlib import Path

from ..errors import TeamCraftError
from ..fresh_start import DATABASE_FILENAME
from ..query import QueryService
from .app import create_app
from .command import CommandService
from .config import DEFAULT_HOST, DEFAULT_PORT, is_loopback_host, load_api_config
from .security import SessionTokenStore

logger = logging.getLogger("teamcraft.api.serve")

# Bundled console directory (static shell only; no data, no tokens).
WEB_ROOT = Path(__file__).resolve().parent / "web"

# Upper bound (seconds) for joining the teamctl observer thread during shutdown.
OBSERVER_JOIN_TIMEOUT_SECONDS = 10.0


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="teamcraft-api",
        description="Run the local TeamCraft API server (loopback by default).",
    )
    parser.add_argument(
        "--host",
        default=None,
        help=f"bind address (default: {DEFAULT_HOST}; non-loopback needs "
        "--allow-non-loopback)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help=f"bind port (default: {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--allow-non-loopback",
        action="store_true",
        help="acknowledge that binding outside loopback exposes this API to "
        "the network; authentication remains mandatory",
    )
    parser.add_argument(
        "--project-root",
        default=None,
        help="project root owning the .teamcraft runtime directory",
    )
    parser.add_argument(
        "--static-root",
        default=None,
        help="directory served, path-confinement applied, under /static "
        "(default: the bundled M3-05 console in teamcraft/api/web)",
    )
    parser.add_argument(
        "--no-web-ui",
        action="store_true",
        help="do not serve the bundled web console (no static root unless "
        "--static-root is given)",
    )
    parser.add_argument(
        "--origin",
        action="append",
        default=[],
        metavar="ORIGIN",
        help="extra allowed Origin for writes (repeatable, e.g. http://localhost:8765)",
    )
    parser.add_argument(
        "--rotate-token",
        action="store_true",
        help="issue a fresh session token (invalidating the previous one) at startup",
    )
    parser.add_argument(
        "--print-token",
        action="store_true",
        help="print the active session token once to stdout after startup prep",
    )
    parser.add_argument(
        "--access-log",
        action="store_true",
        help="enable uvicorn access logging (headers, and therefore tokens, "
        "are never logged)",
    )
    parser.add_argument("--instance-id", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--observe-teamctl", help=argparse.SUPPRESS)
    parser.add_argument("--observe-interval", type=float, default=5, help=argparse.SUPPRESS)
    parser.add_argument("--dispatch-wakes", action="store_true", help=argparse.SUPPRESS)
    return parser


def make_server(
    argv: Sequence[str] | None = None,
) -> tuple[object, SessionTokenStore, argparse.Namespace]:
    """Parse CLI args into a (uvicorn.Server, token store, args) triple."""

    import uvicorn

    args = build_arg_parser().parse_args(list(argv) if argv is not None else None)
    # The bundled console is the default static root so the local UI is served through the same confined /static route as every other asset.
    static_root = args.static_root
    if static_root is None and not args.no_web_ui and WEB_ROOT.is_dir():
        static_root = str(WEB_ROOT)
    config = load_api_config(
        project_root=args.project_root,
        host=args.host,
        port=args.port,
        allow_non_loopback=args.allow_non_loopback,
        extra_origins=tuple(args.origin),
        static_root=static_root,
    )

    store = SessionTokenStore(config.token_file)
    if args.rotate_token:
        store.rotate()
    else:
        store.ensure()

    # Query surface: the runtime database sits beside the api token directory (<root>/.teamcraft/teamcraft.db).
    query_service: QueryService | None = None
    command_service: CommandService | None = None
    if config.token_file is not None:
        # token_file = <root>/.teamcraft/api/session-token, so two levels up is the runtime directory that owns teamcraft.db.
        runtime_database = config.token_file.parents[1] / DATABASE_FILENAME
        query_service = QueryService(runtime_database)
        command_service = CommandService(runtime_database)

    app = create_app(
        token_store=store,
        config=config,
        static_root=config.static_root,
        query_service=query_service,
        command_service=command_service,
        instance_id=args.instance_id,
    )
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host=config.host,
            port=config.port,
            access_log=bool(args.access_log),
            log_config=None,
            env_file=None,
            timeout_graceful_shutdown=3 if args.instance_id else None,
        )
    )
    return server, store, args


def main(argv: Sequence[str] | None = None) -> int:
    """Console entrypoint; returns a process exit code."""

    try:
        server, store, args = make_server(argv)
    except TeamCraftError as exc:
        # Configuration refusals (e.g. non-loopback bind without opt-in).
        print(f"teamcraft-api: {exc}", file=sys.stderr)
        return 2

    if args.print_token:
        print(store.token())
        sys.stdout.flush()

    logger.info(
        "teamcraft api serving on http://%s:%s (loopback_only=%s)",
        server.config.host,
        server.config.port,
        is_loopback_host(server.config.host),
    )
    if server.config.app.state.api_config.static_root is not None:
        # Entrypoint hint (logged, never printed on the token line, so --print-token output stays a single clean value for tooling).
        logger.info(
            "web console: http://%s:%s/static/index.html (paste the "
            "session token in the page; it is kept in this browser tab only)",
            server.config.host,
            server.config.port,
        )
    stop_observer = Event()
    observer: Thread | None = None
    if args.observe_teamctl:
        from ..config import load_config
        from ..console_worker import loop
        # Project-root is optional, so args.project_root may be None here.
        project_root = load_config(args.project_root).project_root
        observer = Thread(
            target=loop,
            args=(Path(args.observe_teamctl), project_root,
                  args.observe_interval, args.dispatch_wakes, stop_observer,
                  lambda: server.started and not server.should_exit),
            daemon=True,
        )
        observer.start()
    try:
        server.run()
    except KeyboardInterrupt:  # pragma: no cover - interactive
        return 130
    finally:
        stop_observer.set()
        if observer is not None:
            # Signal alone is not enough.
            observer.join(timeout=OBSERVER_JOIN_TIMEOUT_SECONDS)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
