from contextlib import asynccontextmanager

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from config.logging_config import logger
from src.containers import AppContainer
from src.domain.exceptions.app_exception import AppException
from sqlalchemy.exc import IntegrityError
from src.interface.endpoints.exception_handler import (
    app_exception_handler,
    integrity_error_handler,
    validation_exception_handler,
)
from src.interface.endpoints.middleware.auth_middleware import AuthMiddleware
from src.interface.endpoints.routes.auth import router as auth_router
from src.interface.endpoints.routes.banner import router as banner_router
from src.interface.endpoints.routes.booking import router as booking_router
from src.interface.endpoints.routes.cinema import router as cinema_router
from src.interface.endpoints.routes.film import router as film_router
from src.interface.endpoints.routes.film_format import router as film_format_router
from src.interface.endpoints.routes.film_promotion import (
    router as film_promotion_router,
)
from src.interface.endpoints.routes.film_review import router as film_review_router
from src.interface.endpoints.routes.genre import router as genre_router
from src.interface.endpoints.routes.hall import router as hall_router
from src.interface.endpoints.routes.image import router as image_router
from src.interface.endpoints.routes.payment import router as payment_router
from src.interface.endpoints.routes.payment_method import (
    router as payment_method_router,
)
from src.interface.endpoints.routes.seat_booking import router as seat_booking_router
from src.interface.endpoints.routes.seat_category import router as seat_category_router
from src.interface.endpoints.routes.service import router as service_router
from src.interface.endpoints.routes.showtime import router as showtime_router
from src.interface.endpoints.routes.user import router as user_router
from src.interface.endpoints.routes.voucher import router as voucher_router
from src.interface.endpoints.routes.websocket import router as websocket_router

# Create and configure the dependency injection container
container = AppContainer()

# Refuse to start in production with a missing/default/short JWT secret
if container.config().env.is_production:
    container.config().auth.validate_for_production()

# Wire container resources with endpoints
container.wire(
    modules=[
        "src.interface.endpoints.routes.auth",
        "src.interface.endpoints.dependencies.rate_limit",
        "src.interface.endpoints.routes.user",
        "src.interface.endpoints.routes.image",
        "src.interface.endpoints.routes.genre",
        "src.interface.endpoints.routes.film_format",
        "src.interface.endpoints.routes.hall",
        "src.interface.endpoints.routes.service",
        "src.interface.endpoints.routes.seat_category",
        "src.interface.endpoints.routes.cinema",
        "src.interface.endpoints.routes.film_promotion",
        "src.interface.endpoints.routes.film_review",
        "src.interface.endpoints.routes.voucher",
        "src.interface.endpoints.dependencies.auth_dependencies",
        "src.interface.endpoints.dependencies.user_dependencies",
        "src.interface.endpoints.dependencies.image_dependencies",
        "src.interface.endpoints.dependencies.genre_dependencies",
        "src.interface.endpoints.dependencies.film_format_dependencies",
        "src.interface.endpoints.dependencies.service_dependencies",
        "src.interface.endpoints.dependencies.hall_dependencies",
        "src.interface.endpoints.dependencies.seat_category_dependencies",
        "src.interface.endpoints.dependencies.cinema_dependencies",
        "src.interface.endpoints.dependencies.cinema_dependencies",
        "src.interface.endpoints.dependencies.film_dependencies",
        "src.interface.endpoints.dependencies.film_promotion_dependencies",
        "src.interface.endpoints.dependencies.voucher_dependencies",
        "src.interface.endpoints.dependencies.film_review_dependencies",
        "src.interface.endpoints.routes.showtime",
        "src.interface.endpoints.dependencies.showtime_dependencies",
        "src.interface.endpoints.routes.booking",
        "src.interface.endpoints.dependencies.booking_dependencies",
        "src.interface.endpoints.routes.payment",
        "src.interface.endpoints.routes.payment_method",
        "src.interface.endpoints.dependencies.payment_method_dependencies",
        "src.interface.endpoints.routes.banner",
        "src.interface.endpoints.dependencies.banner_dependencies",
        "src.interface.endpoints.routes.websocket",
        "src.interface.endpoints.routes.seat_booking",
    ]
)


# noinspection PyShadowingNames
@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        logger.info("Starting application...")

        # Startup: Initialize Cloudinary SDK
        logger.info("Initializing Cloudinary SDK")
        container.cloudinary.cloudinary_app()

        # Startup: Initialize Redis connection
        logger.info("Initializing Redis connection")
        redis_service = container.redis.redis_service()
        await redis_service.connect()

        # Background sweep: cancel unpaid bookings whose seat hold has expired
        expire_use_case = container.use_cases.expire_stale_bookings_use_case()

        async def _sweep_expired_holds():
            try:
                await expire_use_case.execute()
            except Exception as e:  # keep the scheduler alive
                logger.error(f"Hold expiry sweep failed: {e}")

        scheduler = AsyncIOScheduler()
        scheduler.add_job(
            _sweep_expired_holds,
            "interval",
            seconds=container.config().booking.expiry_sweep_seconds,
            id="expire_stale_bookings",
        )
        scheduler.start()

        # Store container in app instance for access in routes
        app.container = container

        logger.success("Application startup complete!")
        yield

        # Shutdown
        logger.info("Shutting down application...")
        scheduler.shutdown(wait=False)

        # Disconnect Redis
        redis_service = container.redis.redis_service()
        await redis_service.disconnect()

        engine = container.database_settings.engine()  # Dispose engine connections
        await engine.dispose()

        logger.info("Application shutdown complete")

    except Exception as e:
        logger.error(f"Error during application lifecycle: {e}")
        raise


API_DESCRIPTION = """
Movie ticket booking backend: catalogue, showtimes, seat maps, bookings and payments.

**Authentication.** `POST /auth/register`, then `POST /auth/login` returns a 15-minute
access token and a single-use 7-day refresh token. Send `Authorization: Bearer <access token>`;
renew with `POST /auth/refresh`, end the session with `POST /auth/logout`.

**Booking.** `POST /bookings/` holds the chosen seats for `BOOKING_HOLD_MINUTES`
(default 15) until payment; a seat can have only one active hold per showtime
(`409 SEAT_ALREADY_RESERVED` otherwise). Unpaid bookings expire automatically.
"""

app = FastAPI(
    lifespan=lifespan,
    title=container.config().project.name,
    version=container.config().project.version,
    description=API_DESCRIPTION,
)

# Add the authentication middleware BEFORE registering routes
# This ensures all requests go through authentication first
app.add_middleware(
    AuthMiddleware,
    authenticator_provider=lambda: container.auth.authenticator(),
)

app.add_exception_handler(AppException, app_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(IntegrityError, integrity_error_handler)

# Register routers
app.include_router(auth_router)
app.include_router(banner_router)
app.include_router(user_router)
app.include_router(image_router)
app.include_router(service_router)
app.include_router(genre_router)
app.include_router(hall_router)
app.include_router(seat_category_router)
app.include_router(film_format_router)
app.include_router(cinema_router)
app.include_router(film_router)
app.include_router(film_promotion_router)
app.include_router(showtime_router)
app.include_router(websocket_router)
app.include_router(seat_booking_router)
app.include_router(film_review_router)
app.include_router(voucher_router)
app.include_router(booking_router)
app.include_router(payment_router)
app.include_router(payment_method_router)


@app.get("/")
async def root():
    return {"message": "Welcome to the SeatSync API. See /docs for API documentation."}


def _custom_openapi():
    """Document the Bearer requirement on every non-public operation.

    Only a few routes declare an auth dependency in code (authentication itself is done by
    AuthMiddleware), so by default Swagger UI would not send the token for the others and
    they would answer 401 even after "Authorize". The rule is the same one the middleware
    uses (rbac_config.is_public_route), so docs and behaviour cannot drift apart.
    """
    if app.openapi_schema:
        return app.openapi_schema
    from fastapi.openapi.utils import get_openapi

    from src.interface.endpoints.middleware.rbac_config import is_public_route

    schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
    )
    schema.setdefault("components", {}).setdefault("securitySchemes", {})["HTTPBearer"] = {
        "type": "http",
        "scheme": "bearer",
        "bearerFormat": "JWT",
    }
    for path, operations in schema["paths"].items():
        for method, operation in operations.items():
            if method not in ("get", "post", "put", "patch", "delete"):
                continue
            if is_public_route(path, method):
                operation.pop("security", None)
            else:
                operation["security"] = [{"HTTPBearer": []}]
    app.openapi_schema = schema
    return schema


app.openapi = _custom_openapi
