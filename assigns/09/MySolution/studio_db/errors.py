"""HTTP-facing API errors with stable machine-readable codes."""


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, **extra):
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra
        super().__init__(message)

    def to_body(self) -> dict:
        error = {"code": self.code, "message": self.message}
        error.update(self.extra)
        return {"error": error}


def invalid_request(message: str) -> ApiError:
    return ApiError(400, "invalid_request", message)


def not_found(message: str = "record not found") -> ApiError:
    return ApiError(404, "record_not_found", message)


def duplicate_name(message: str) -> ApiError:
    return ApiError(409, "duplicate_name", message)


def revision_conflict(current_revision: int) -> ApiError:
    return ApiError(
        409,
        "revision_conflict",
        "If-Match does not match the current revision",
        current_revision=current_revision,
    )


def capacity_limit(message: str) -> ApiError:
    return ApiError(409, "capacity_limit", message)


def precondition_required(message: str = "If-Match is required") -> ApiError:
    return ApiError(428, "invalid_request", message)
