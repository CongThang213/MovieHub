from fastapi import Request
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import IntegrityError
from starlette.responses import JSONResponse

from config.logging_config import logger

from src.domain.exceptions.app_exception import AppException
from src.utilities.common_utilities import to_exception_response


async def app_exception_handler(
    request: Request, exception: AppException
) -> JSONResponse:
    """
    This function formats the response for exceptions raised in the application.

    Args:
        request (Request): The incoming request object.
        exception (AppException): The exception that was raised.

    Returns:
        JSONResponse: A JSON response containing the error details.
    """
    return to_exception_response(exception)


async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """
    This function formats validation errors to match the AppException structure.

    Args:
        request (Request): The incoming request object.
        exc (RequestValidationError): The validation exception that was raised.

    Returns:
        JSONResponse: A JSON response containing the validation error details.
    """
    errors = []
    for err in exc.errors():
        # Skip 'body' or 'query' in the location path for cleaner field names
        field_path = (
            ".".join(str(loc) for loc in err["loc"][1:])
            if len(err["loc"]) > 1
            else str(err["loc"][0])
        )

        error_detail = {
            "field": field_path,
            "message": err["msg"],
            "input": err.get("input"),
        }

        # Add expected value if available (for enum errors)
        if "ctx" in err and "expected" in err["ctx"]:
            error_detail["expected"] = err["ctx"]["expected"]

        errors.append(error_detail)

    return JSONResponse(
        status_code=422,
        content={
            "status_code": 422,
            "error_code": "VALIDATION_ERROR",
            "message": "Input validation error occurred",
            "details": errors,
        },
    )


async def integrity_error_handler(request: Request, exc: IntegrityError) -> JSONResponse:
    """Turn database constraint violations that reach the API into 4xx, not 500.

    Use cases that expect a specific violation catch it themselves (e.g. seat or showtime
    conflicts); this is the safety net for everything else. SQL details are logged,
    never returned to the client.
    """
    orig = getattr(exc, "orig", None)
    sqlstate = getattr(orig, "sqlstate", None)
    message = str(orig or "")
    logger.warning(f"Integrity error on {request.method} {request.url.path}: {message}")

    if sqlstate == "23503" and "is not present in table" in message:
        status, code, text = 422, "REFERENCED_RESOURCE_NOT_FOUND", "A referenced resource does not exist"
    elif sqlstate == "23503":
        status, code, text = 409, "RESOURCE_IN_USE", "The resource is still referenced by other data"
    elif sqlstate == "23505":
        status, code, text = 409, "ALREADY_EXISTS", "A resource with the same unique value already exists"
    elif sqlstate == "23P01":
        status, code, text = 409, "CONFLICT", "The request conflicts with existing data"
    elif sqlstate in ("23502", "23514"):
        status, code, text = 422, "INVALID_DATA", "The data violates a database rule"
    else:
        status, code, text = 409, "INTEGRITY_ERROR", "The request violates a data integrity rule"
    return JSONResponse(
        status_code=status,
        content={"status_code": status, "error_code": code, "message": text},
    )
