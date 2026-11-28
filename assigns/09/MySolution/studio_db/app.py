"""Flask REST transport for the studio database API."""

from __future__ import annotations

import json
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

from .config import API_VERSION, Limits
from .errors import ApiError
from .service import DatabaseService
from .store import etag

STATIC_DIR = Path(__file__).resolve().parents[1] / "static"
JSON_CHARSETS = {"utf-8", "utf8"}
HTTP_ERROR_MESSAGES = {
    404: ("record_not_found", "route not found"),
    405: ("invalid_request", "method not allowed"),
    413: ("invalid_request", "request body too large"),
    415: ("invalid_request", "unsupported media type"),
}


def create_app(service: DatabaseService | None = None, limits: Limits | None = None) -> Flask:
    limits = limits or Limits()
    service = service or DatabaseService(limits=limits)
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = limits.max_body_bytes
    app.extensions["studio_db.service"] = service

    @app.get("/")
    def index():
        return send_from_directory(STATIC_DIR, "index.html")

    @app.get("/static/<path:name>")
    def static_file(name: str):
        return send_from_directory(STATIC_DIR, name)

    @app.get("/api/v1/health")
    def health():
        return jsonify({"status": "ok", "version": API_VERSION})

    @app.post("/api/v1/programs")
    def create_program():
        program = service.create_program(_json_body)
        return _json({"program": program}, 201, revision=program["revision"])

    @app.get("/api/v1/programs")
    def list_programs():
        items, next_cursor = service.list_programs(request.args)
        return _json({"items": items, "next_cursor": next_cursor})

    @app.get("/api/v1/programs/<program_id>")
    def get_program(program_id: str):
        program = service.get_program(program_id)
        return _json({"program": program}, revision=program["revision"])

    @app.put("/api/v1/programs/<program_id>")
    def update_program(program_id: str):
        program = service.update_program(program_id, _json_body, request.headers.get("If-Match"))
        return _json({"program": program}, revision=program["revision"])

    @app.delete("/api/v1/programs/<program_id>")
    def delete_program(program_id: str):
        service.delete_program(program_id, request.headers.get("If-Match"))
        return Response(status=204)

    @app.post("/api/v1/collections")
    def create_collection():
        collection = service.create_collection(_json_body)
        return _json({"collection": collection}, 201, revision=collection["revision"])

    @app.get("/api/v1/collections")
    def list_collections():
        items, next_cursor = service.list_collections(request.args)
        return _json({"items": items, "next_cursor": next_cursor})

    @app.get("/api/v1/collections/<collection_id>")
    def get_collection(collection_id: str):
        collection = service.get_collection(collection_id)
        return _json({"collection": collection}, revision=collection["revision"])

    @app.put("/api/v1/collections/<collection_id>")
    def update_collection(collection_id: str):
        collection = service.update_collection(
            collection_id, _json_body, request.headers.get("If-Match")
        )
        return _json({"collection": collection}, revision=collection["revision"])

    @app.delete("/api/v1/collections/<collection_id>")
    def delete_collection(collection_id: str):
        service.delete_collection(collection_id, request.headers.get("If-Match"))
        return Response(status=204)

    @app.post("/api/v1/collections/<collection_id>/cases")
    def add_case(collection_id: str):
        collection = service.add_case(
            collection_id, _json_body, request.headers.get("If-Match")
        )
        return _json({"collection": collection}, 201, revision=collection["revision"])

    @app.put("/api/v1/collections/<collection_id>/cases/<case_id>")
    def update_case(collection_id: str, case_id: str):
        collection = service.update_case(
            collection_id, case_id, _json_body, request.headers.get("If-Match")
        )
        return _json({"collection": collection}, revision=collection["revision"])

    @app.delete("/api/v1/collections/<collection_id>/cases/<case_id>")
    def delete_case(collection_id: str, case_id: str):
        collection = service.delete_case(
            collection_id, case_id, request.headers.get("If-Match")
        )
        return _json({"collection": collection}, revision=collection["revision"])

    @app.errorhandler(ApiError)
    def api_error(error: ApiError):
        return _json(error.to_body(), error.status)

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
