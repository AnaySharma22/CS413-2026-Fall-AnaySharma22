"""Start the Assign07 LAMBDA3 JSON-RPC service for the studio: python MySolution/serve_lambda.py (from assigns/09).

The studio page is served from the database origin (port 8001) and calls
LAMBDA3 on port 8000, so the browser needs CORS headers on /rpc. Assign07 is
imported unchanged; this module only adds the preflight answer and the
Access-Control-Allow-Origin header for the studio origins.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

ASSIGN07 = Path(__file__).resolve().parents[2] / "07" / "MySolution"
if str(ASSIGN07) not in sys.path:
    sys.path.insert(0, str(ASSIGN07))

from flask import Flask, Response, request  # noqa: E402

DEFAULT_ORIGINS = frozenset({"http://127.0.0.1:8001", "http://localhost:8001"})


def studio_origins_from_environ(environ: dict | None = None) -> frozenset[str]:
    """Exact studio origins allowed to call /rpc (no wildcards)."""
    env = environ or os.environ
    origins = set(DEFAULT_ORIGINS)
    primary = env.get("STUDIO_APP_ORIGIN", "").strip().rstrip("/")
    if primary:
        origins.add(primary)
    extras = env.get("STUDIO_ALLOWED_ORIGINS", "")
    for part in extras.split(","):
        part = part.strip().rstrip("/")
        if part:
            origins.add(part)
    return frozenset(origins)


def create_lambda_app(
    time_limit: float | None = None,
    origins: frozenset[str] | None = None,
) -> Flask:
    from lambda_rpc import Limits, create_app

    allowed = origins if origins is not None else studio_origins_from_environ()
    limits = Limits() if time_limit is None else Limits(time_limit_seconds=time_limit)
    app = create_app(limits=limits)
    app.config["studio.cors_origins"] = allowed

    def allow(response: Response) -> Response:
        origin = request.headers.get("Origin")
        if origin in allowed:
            response.headers["Access-Control-Allow-Origin"] = origin
        response.headers.add("Vary", "Origin")
        return response

    @app.before_request
    def preflight():
        if request.method == "OPTIONS" and request.path == "/rpc":
            response = Response(status=204)
            response.headers["Access-Control-Allow-Methods"] = "POST"
            response.headers["Access-Control-Allow-Headers"] = "Content-Type"
            response.headers["Access-Control-Max-Age"] = "600"
            return allow(response)
        return None

    app.after_request(allow)
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--time-limit", type=float, default=None,
                        help="seconds allowed for each source call (Assign07 default 5)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    origins = studio_origins_from_environ()
    app = create_lambda_app(args.time_limit, origins=origins)
    print(f"LAMBDA3 JSON-RPC service on http://{args.host}:{args.port}/rpc")
    print(f"CORS allowed for: {', '.join(sorted(origins))}")
    app.run(host=args.host, port=args.port, threaded=True, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
