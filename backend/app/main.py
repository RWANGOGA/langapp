from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.api import packages, tutors, auth, tutor_application, learner, admin, tutor_dashboard, tutor_sessions, tutor_pages, notifications, payment_tracking, admin_payments, tutor_earnings, contact, admin_messages, testimonials, calls, exams
from app.db.session import init_db


# The interactive docs publish every route and schema; useful locally, a free
# map for an attacker in production.
_docs_enabled = not settings.is_production

app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url=f"{settings.API_V1_STR}/openapi.json" if _docs_enabled else None,
    docs_url=f"{settings.API_V1_STR}/docs" if _docs_enabled else None,
    redoc_url=f"{settings.API_V1_STR}/redoc" if _docs_enabled else None,
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    # Signed-in responses carry personal data; never let a shared cache keep
    # them. Public reads (packages, tutors) stay cacheable.
    signed_in = "authorization" in request.headers or "access_token" in request.cookies
    if signed_in and request.url.path.startswith(settings.API_V1_STR):
        response.headers.setdefault("Cache-Control", "no-store")
    if settings.is_production:
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.BACKEND_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(packages.router, prefix=settings.API_V1_STR, tags=["packages"])
app.include_router(tutors.router, prefix=settings.API_V1_STR, tags=["tutors"])
app.include_router(auth.router, prefix=settings.API_V1_STR, tags=["auth"])
app.include_router(tutor_application.router, prefix=settings.API_V1_STR, tags=["tutor-applications"])
app.include_router(learner.router, prefix=settings.API_V1_STR, tags=["learner"])
app.include_router(admin.router, prefix=f"{settings.API_V1_STR}/admin", tags=["admin"])
app.include_router(tutor_dashboard.router, prefix=settings.API_V1_STR, tags=["tutor-dashboard"])
app.include_router(tutor_earnings.router, prefix=settings.API_V1_STR, tags=["tutor-earnings"])
app.include_router(tutor_sessions.router, prefix=settings.API_V1_STR, tags=["tutor-sessions"])
app.include_router(calls.router, prefix=settings.API_V1_STR, tags=["calls"])
app.include_router(tutor_pages.router, prefix=settings.API_V1_STR, tags=["tutor-pages"])
app.include_router(notifications.router, prefix=settings.API_V1_STR, tags=["notifications"])
app.include_router(payment_tracking.router, prefix=settings.API_V1_STR, tags=["payment-tracking"])
app.include_router(admin_payments.router, prefix=f"{settings.API_V1_STR}/admin/payments", tags=["admin-payments"])
app.include_router(contact.router, prefix=settings.API_V1_STR, tags=["contact"])
app.include_router(admin_messages.router, prefix=f"{settings.API_V1_STR}/admin", tags=["admin-messages"])
app.include_router(testimonials.router, prefix=settings.API_V1_STR, tags=["testimonials"])
app.include_router(exams.router, prefix=settings.API_V1_STR, tags=["exams"])


@app.on_event("startup")
async def on_startup():
    await init_db()


@app.get("/health")
async def health_check():
    return {"status": "ok"}