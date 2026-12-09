"""Flask app: auth routes, CSRF, and per-user library REST API."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from flask import Flask, Response, g, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

from .auth.accounts import AccountService
from .auth.csrf import CsrfStore
from .auth.rate_limit import RateLimiter
from .auth.sessions import SessionStore
from .config import API_VERSION, AppConfig
from .db import Database
from .errors import ApiError, authentication_required, csrf_failed
from .service import DatabaseService
from .store import SqliteStore, etag

STATIC_DIR = Path(__file__).resolve().parents[1] / "static"
ASSIGN07_ROOT = Path(__file__).resolve().parents[3] / "07" / "MySolution"
JSON_CHARSETS = {"utf-8", "utf8"}
UNSAFE = frozenset({"POST", "PUT", "PATCH", "DELETE"})
HTTP_ERROR_MESSAGES = {
    404: ("record_not_found", "route not found"),
    405: ("invalid_request", "method not allowed"),
    413: ("invalid_request", "request body too large"),
    415: ("invalid_request", "unsupported media type"),
}


def _mount_embedded_lambda_rpc(app: Flask) -> None:
    """Serve Assign07 JSON-RPC at POST /rpc inside this Flask process.

    Uses an in-process runner instead of multiprocessing. On PythonAnywhere's
    free single-worker host, spawning worker processes can stall the response
    and freeze the whole site.
    """
    import sys

    root = str(ASSIGN07_ROOT.resolve())
    if root not in sys.path:
        sys.path.insert(0, root)
    from lambda_rpc import lambda3_bridge  # type: ignore
    from lambda_rpc.config import Limits as LambdaLimits  # type: ignore
    from lambda_rpc.jsonrpc import Dispatcher  # type: ignore
    from lambda_rpc.service import LambdaService  # type: ignore
    from lambda_rpc.worker import execute  # type: ignore

    class InProcessRunner:
        def __init__(self, limits):
            self.limits = limits
            self._lambda3 = None

        def run(self, job):
            if self._lambda3 is None:
                self._lambda3 = lambda3_bridge.load()
            sys.set_int_max_str_digits(0)
            sys.setrecursionlimit(self.limits.recursion_limit)
            return execute(self._lambda3, job, self.limits)

    limits = LambdaLimits()
    service = LambdaService(runner=InProcessRunner(limits), limits=limits)
    dispatcher = Dispatcher(service.methods(), service.limits)
    app.extensions["studio.lambda_dispatcher"] = dispatcher

    @app.post("/rpc")
    def embedded_lambda_rpc():
        charset = request.mimetype_params.get("charset", "utf-8").lower()
        if request.mimetype != "application/json" or charset not in JSON_CHARSETS:
            return Response(
                "POST /rpc requires Content-Type: application/json\n",
                status=415,
                mimetype="text/plain",
            )
        answer = dispatcher.handle_body(request.get_data(cache=False))
        if answer is None:
            return Response(status=204)
        return Response(json.dumps(answer), status=200, mimetype="application/json")


def create_app(config: AppConfig | None = None, database: Database | None = None) -> Flask:
    config = config or AppConfig.from_environ()
    config.data_dir.mkdir(parents=True, exist_ok=True)
    config.backup_dir.mkdir(parents=True, exist_ok=True)
    db = database or Database(config.database_path)
    store = SqliteStore(db, config.limits)
    library = DatabaseService(store, config.limits)
    sessions = SessionStore(db, config)
    csrf = CsrfStore(db, config)
    limiter = RateLimiter(db, config)
    accounts = AccountService(db, config, sessions, csrf, limiter)

    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = config.limits.max_body_bytes
    app.config["studio.config"] = config
    app.extensions["studio.db"] = db
    app.extensions["studio.library"] = library
    app.extensions["studio.accounts"] = accounts
    app.extensions["studio.sessions"] = sessions
    app.extensions["studio.csrf"] = csrf

    # --- pages ------------------------------------------------------------

    @app.get("/")
    def root():
        return send_from_directory(STATIC_DIR, "index.html")

    @app.get("/signin")
    def signin_page():
        return send_from_directory(STATIC_DIR, "signin.html")

    @app.get("/register")
    def register_page():
        return send_from_directory(STATIC_DIR, "register.html")

    @app.get("/studio")
    @app.get("/studio/")
    def studio_page():
        return send_from_directory(STATIC_DIR, "studio.html")

    @app.get("/static/<path:name>")
    def static_file(name: str):
        return send_from_directory(STATIC_DIR, name)

    # Same-origin /rpc for public deploys:
    # - STUDIO_EMBED_LAMBDA=1 mounts Assign07's JSON-RPC in this process (PythonAnywhere).
    # - STUDIO_LAMBDA_UPSTREAM=… proxies to a separate serve_lambda.py (local tunnel).
    # Local dual-port still uses serve_lambda.py on :8000 when neither is set.
    embed_lambda = os.environ.get("STUDIO_EMBED_LAMBDA", "").strip() in {"1", "true", "yes"}
    lambda_upstream = (os.environ.get("STUDIO_LAMBDA_UPSTREAM") or "").strip()
    has_same_origin_rpc = embed_lambda or bool(lambda_upstream)

    if embed_lambda:
        _mount_embedded_lambda_rpc(app)
    elif lambda_upstream:

        @app.route("/rpc", methods=["POST", "OPTIONS"])
        def proxy_lambda_rpc():
            if request.method == "OPTIONS":
                return Response(status=204)
            body = request.get_data()
            upstream_req = urllib.request.Request(
                lambda_upstream,
                data=body,
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            try:
                with urllib.request.urlopen(upstream_req, timeout=60) as upstream:
                    payload = upstream.read()
                    content_type = upstream.headers.get("Content-Type", "application/json")
                    return Response(payload, status=upstream.status, content_type=content_type)
            except urllib.error.HTTPError as exc:
                payload = exc.read()
                content_type = exc.headers.get("Content-Type", "application/json")
                return Response(payload, status=exc.code, content_type=content_type)
            except urllib.error.URLError as exc:
                raise ApiError(
                    502,
                    "internal_error",
                    "LAMBDA3 upstream unreachable",
                ) from exc

    # --- public API -------------------------------------------------------

    @app.get("/api/v1/health")
    def health():
        return jsonify({"status": "ok", "version": API_VERSION})

    @app.get("/api/v1/client-config")
    def client_config():
        """Public, non-secret UI hints (e.g. default LAMBDA RPC URL)."""
        default_rpc = "/rpc" if has_same_origin_rpc else "http://127.0.0.1:8000/rpc"
        return jsonify(
            {
                "lambda_rpc_url": default_rpc,
                "secure_cookies": bool(config.secure_cookies),
                "app_origin": config.app_origin,
            }
        )

    @app.get("/api/v1/auth/csrf")
    def auth_csrf():
        _require_origin()
        # With a valid session cookie: a token bound to that session (studio
        # page load). Without one: an anonymous token for register/login.
        session = _optional_session()
        if session is None:
            token = csrf.issue()
        else:
            token = csrf.issue(account_id=session.account_id, session_token=session.token)
        return _json({"csrf_token": token, "bound_to_session": session is not None})

    @app.post("/api/v1/auth/register")
    def auth_register():
        _require_origin()
        _require_csrf(None)
        body = _json_body()
        if not isinstance(body, dict):
            raise ApiError(400, "invalid_request", "JSON body must be an object")
        result = accounts.register(
            body.get("username"), body.get("password"), _client_key()
        )
        return jsonify(result)

    @app.post("/api/v1/auth/login")
    def auth_login():
        _require_origin()
        _require_csrf(None)
        body = _json_body()
        if not isinstance(body, dict):
            raise ApiError(400, "invalid_request", "JSON body must be an object")
        used_csrf = request.headers.get("X-CSRF-Token")
        previous = request.cookies.get(config.session_cookie_name)
        session, token = accounts.login(
            body.get("username"), body.get("password"), _client_key()
        )
        if previous:
            sessions.revoke(previous)
            csrf.invalidate_session(previous)
        csrf.invalidate_anonymous_matching(used_csrf)
        response = _json({"user": {"id": session.account_id, "username": session.username},
                          "csrf_token": token})
        _set_session_cookie(response, session.token)
        return response

    @app.post("/api/v1/auth/logout")
    def auth_logout():
        session = _require_session()
        _require_origin()
        _require_csrf(session)
        accounts.logout(session.token)
        response = _json({"status": "ok"})
        _clear_session_cookie(response)
        return response

    @app.get("/api/v1/auth/me")
    def auth_me():
        session = _require_session()
        return jsonify(accounts.me(session))

    @app.put("/api/v1/auth/password")
    def auth_password():
        session = _require_session()
        _require_origin()
        _require_csrf(session)
        body = _json_body()
        if not isinstance(body, dict):
            raise ApiError(400, "invalid_request", "JSON body must be an object")
        new_session, token = accounts.change_password(
            session, body.get("current_password"), body.get("new_password"), _client_key()
        )
        response = _json({"status": "ok", "csrf_token": token})
        _set_session_cookie(response, new_session.token)
        return response

    # --- library API (authenticated) --------------------------------------

    def owner() -> str:
        return _require_session().account_id

    @app.post("/api/v1/programs")
    def create_program():
        session = _require_session()
        _require_mutation(session)
        program = library.create_program(session.account_id, _json_body)
        return _json({"program": program}, 201, revision=program["revision"])

    @app.get("/api/v1/programs")
    def list_programs():
        items, next_cursor = library.list_programs(owner(), request.args)
        return _json({"items": items, "next_cursor": next_cursor})

    @app.get("/api/v1/programs/<program_id>")
    def get_program(program_id: str):
        program = library.get_program(owner(), program_id)
        return _json({"program": program}, revision=program["revision"])

    @app.put("/api/v1/programs/<program_id>")
    def update_program(program_id: str):
        session = _require_session()
        _require_mutation(session)
        program = library.update_program(
            session.account_id, program_id, _json_body, request.headers.get("If-Match")
        )
        return _json({"program": program}, revision=program["revision"])

    @app.delete("/api/v1/programs/<program_id>")
    def delete_program(program_id: str):
        session = _require_session()
        _require_mutation(session)
        library.delete_program(session.account_id, program_id, request.headers.get("If-Match"))
        return Response(status=204)

    @app.post("/api/v1/collections")
    def create_collection():
        session = _require_session()
        _require_mutation(session)
        collection = library.create_collection(session.account_id, _json_body)
        return _json({"collection": collection}, 201, revision=collection["revision"])

    @app.get("/api/v1/collections")
    def list_collections():
        items, next_cursor = library.list_collections(owner(), request.args)
        return _json({"items": items, "next_cursor": next_cursor})

    @app.get("/api/v1/collections/<collection_id>")
    def get_collection(collection_id: str):
        collection = library.get_collection(owner(), collection_id)
        return _json({"collection": collection}, revision=collection["revision"])

    @app.put("/api/v1/collections/<collection_id>")
    def update_collection(collection_id: str):
        session = _require_session()
        _require_mutation(session)
        collection = library.update_collection(
            session.account_id, collection_id, _json_body, request.headers.get("If-Match")
        )
        return _json({"collection": collection}, revision=collection["revision"])

    @app.delete("/api/v1/collections/<collection_id>")
    def delete_collection(collection_id: str):
        session = _require_session()
        _require_mutation(session)
        library.delete_collection(
            session.account_id, collection_id, request.headers.get("If-Match")
        )
        return Response(status=204)

    @app.post("/api/v1/collections/<collection_id>/cases")
    def add_case(collection_id: str):
        session = _require_session()
        _require_mutation(session)
        collection = library.add_case(
            session.account_id, collection_id, _json_body, request.headers.get("If-Match")
        )
        return _json({"collection": collection}, 201, revision=collection["revision"])

    @app.put("/api/v1/collections/<collection_id>/cases/<case_id>")
    def update_case(collection_id: str, case_id: str):
        session = _require_session()
        _require_mutation(session)
        collection = library.update_case(
            session.account_id, collection_id, case_id, _json_body,
            request.headers.get("If-Match"),
        )
        return _json({"collection": collection}, revision=collection["revision"])

    @app.delete("/api/v1/collections/<collection_id>/cases/<case_id>")
    def delete_case(collection_id: str, case_id: str):
        session = _require_session()
        _require_mutation(session)
        collection = library.delete_case(
            session.account_id, collection_id, case_id, request.headers.get("If-Match")
        )
        return _json({"collection": collection}, revision=collection["revision"])

    @app.after_request
    def security_headers(response: Response) -> Response:
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        if request.path.startswith("/api/"):
            # Responses can carry CSRF tokens and private library data.
            response.headers["Cache-Control"] = "no-store"
        if config.secure_cookies:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return response

    # --- errors -----------------------------------------------------------

    @app.errorhandler(ApiError)
    def api_error(error: ApiError):
        response = _json(error.to_body(), error.status)
        if error.status == 429 and "retry_after" in error.extra:
            response.headers["Retry-After"] = str(error.extra["retry_after"])
        return response

    @app.errorhandler(HTTPException)
    def http_error(error: HTTPException):
        status = error.code or 500
        code, message = HTTP_ERROR_MESSAGES.get(status, ("invalid_request", error.name))
        response = _json({"error": {"code": code, "message": message}}, status)
        if status == 405:
            allow = error.get_response().headers.get("Allow")
            if allow:
                response.headers["Allow"] = allow
        return response

    @app.errorhandler(Exception)
    def unexpected(error: Exception):
        app.logger.exception("internal error")
        return _json({"error": {"code": "internal_error", "message": "internal server error"}}, 500)

    # --- helpers (closures over config/sessions/csrf) ---------------------

    def _client_key() -> str:
        # Proxy headers are client-controlled unless a trusted proxy sets them,
        # so they are honored only when the deployment says so (Cloudflare
        # Tunnel overwrites CF-Connecting-IP with the real client address).
        if config.trust_proxy_headers:
            forwarded = (
                request.headers.get("CF-Connecting-IP", "").strip()
                or request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            )
            if forwarded:
                return f"ip:{forwarded}"
        return f"ip:{request.remote_addr or 'unknown'}"

    def _origin_allowed(origin: str) -> bool:
        cleaned = origin.rstrip("/")
        if cleaned in config.allowed_origins or cleaned == config.app_origin:
            return True
        # Phones sometimes load http:// while production config is https:// (same host).
        parsed = urlparse(cleaned)
        app = urlparse(config.app_origin)
        return (
            parsed.scheme in {"http", "https"}
            and parsed.netloc == app.netloc
            and not parsed.username
            and not parsed.password
        )

    def _require_origin() -> None:
        origin = request.headers.get("Origin")
        # Same-origin navigations may omit Origin; require it for credentialed API mutations.
        if origin is None:
            # Allow missing Origin only for safe same-site fetches from our pages when
            # Sec-Fetch-Site is same-origin or the Host matches the configured app.
            site = request.headers.get("Sec-Fetch-Site", "")
            if site in {"same-origin", "same-site", ""}:
                host = request.host_url.rstrip("/")
                if _origin_allowed(host):
                    return
                # Behind a reverse proxy Flask may see http:// while the browser uses https://.
                app_host = urlparse(config.app_origin).netloc
                if request.host == app_host:
                    return
            raise csrf_failed("Origin missing or not allowed.")
        if not _origin_allowed(origin):
            raise csrf_failed("Origin not allowed.")

    def _require_csrf(session) -> None:
        raw = request.headers.get("X-CSRF-Token")
        if session is not None:
            csrf.validate(raw, session)
            return
        # Register/login: an anonymous token, or one bound to the caller's own
        # live session (the page fetched it while already signed in).
        try:
            csrf.validate(raw, None)
            return
        except ApiError:
            current = _optional_session()
            if current is None:
                raise
        csrf.validate(raw, current)

    def _optional_session():
        try:
            return sessions.resolve(request.cookies.get(config.session_cookie_name))
        except ApiError:
            return None

    def _require_mutation(session) -> None:
        _require_origin()
        _require_csrf(session)

    def _require_session():
        token = request.cookies.get(config.session_cookie_name)
        session = sessions.resolve(token)
        g.session = session
        return session

    def _set_session_cookie(response: Response, raw_token: str) -> None:
        response.set_cookie(
            config.session_cookie_name,
            raw_token,
            httponly=True,
            samesite="Lax",
            path="/",
            secure=config.secure_cookies,
            max_age=config.session_absolute_seconds,
        )

    def _clear_session_cookie(response: Response) -> None:
        response.set_cookie(
            config.session_cookie_name,
            "",
            httponly=True,
            samesite="Lax",
            path="/",
            secure=config.secure_cookies,
            max_age=0,
            expires=0,
        )

    return app


def _json_body():
    charset = request.mimetype_params.get("charset", "utf-8").lower()
    if request.mimetype != "application/json" or charset not in JSON_CHARSETS:
        raise ApiError(415, "invalid_request", "Content-Type must be application/json")
    raw = request.get_data(cache=False)
    if not raw:
        raise ApiError(400, "invalid_request", "JSON body is required")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise ApiError(400, "invalid_request", "malformed JSON") from error


def _json(payload: dict, status: int = 200, revision: int | None = None) -> Response:
    response = Response(json.dumps(payload), status=status, mimetype="application/json")
    if revision is not None:
        response.headers["ETag"] = etag(revision)
    return response
