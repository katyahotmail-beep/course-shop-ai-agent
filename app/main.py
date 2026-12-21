from __future__ import annotations
import time
import sqlite3
import logging
import uuid
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictBool, field_validator
from .agent import Agent
from .config import Settings
from .provider import QwenClient, Model
from .store import Shop, result
from .telemetry import record_response, write_trace


class Ask(BaseModel):
    email: str | None = Field(default=None, max_length=254)
    text: str = Field(min_length=1, max_length=2000)

    @field_validator("text")
    @classmethod
    def nonblank(cls, v):
        if not v.strip():
            raise ValueError("text must not be blank")
        return v


class Confirm(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    approval_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    confirm: StrictBool


class Response(BaseModel):
    code: str
    answer: str
    data: dict
    request_id: str
    version: str
    version_fingerprint: str
    metrics: dict


def _install_request_tracking(app, configuration, agent, log):
    @app.middleware("http")
    async def request_tracking(request: Request, call_next):
        request.state.rid = uuid.uuid4().hex
        request.state.logged = False
        start = time.monotonic()
        try:
            response = await call_next(request)
        except Exception as exc:
            # Не передаем клиенту текст исключения и данные провайдера.
            log.error(
                "Unexpected service error request_id=%s type=%s",
                request.state.rid,
                type(exc).__name__,
            )
            response = JSONResponse(
                status_code=500,
                content={
                    "code": "internal_error",
                    "answer": "Внутренняя ошибка сервиса.",
                    "data": {},
                    "request_id": request.state.rid,
                    "version": configuration.release_id or configuration.profile,
                    "version_fingerprint": agent.version_fingerprint,
                    "metrics": {"latency_ms": round((time.monotonic() - start) * 1000, 2)},
                },
            )
        response.headers["X-Request-ID"] = request.state.rid
        if not request.state.logged:
            write_trace(
                configuration.trace_file,
                {
                    "route": (
                        request.url.path
                        if request.url.path in {"/ask", "/confirm", "/health", "/version"}
                        else "other"
                    ),
                    "request_id": request.state.rid,
                    "version": configuration.release_id or configuration.profile,
                    "version_fingerprint": agent.version_fingerprint,
                    "status": "http_" + str(response.status_code),
                    "http_status": response.status_code,
                    "latency_ms": round((time.monotonic() - start) * 1000, 2),
                },
            )
        return response


def create_app(settings: Settings | None = None, model: Model | None = None):
    configuration = settings or Settings.from_env()
    initial = configuration.version()
    shop = Shop(configuration.db, configuration.root / "shop" / "shop.sql")
    agent = Agent(configuration, model or QwenClient(configuration), shop)
    if initial != agent.version_snapshot or configuration.version() != initial:
        raise ValueError("Sources changed during service initialization")
    log = logging.getLogger("shop_agent.api")
    app = FastAPI(title="Course Shop Agent", version="3.0")

    _install_request_tracking(app, configuration, agent, log)

    @app.get("/health")
    def health():
        return {"status": "ok", "model_connection": "not_checked"}

    @app.get("/version")
    def version():
        return {
            **agent.version_snapshot,
            "version_fingerprint": agent.version_fingerprint,
        }

    @app.post(
        "/ask",
        response_model=Response,
        responses={
            502: {"model": Response},
            503: {"model": Response},
            504: {"model": Response},
        },
    )
    def ask(body: Ask, request: Request):
        customer = body.email
        response = agent.ask(customer, body.text, request.state.rid)
        status = {
            "provider_timeout": 504,
            "provider_error": 502,
            "generation_limit": 502,
            "tool_unavailable": 503,
            "operation_uncertain": 503,
            "invalid_input": 422,
        }.get(response["code"], 200)
        record_response(configuration.trace_file, response, "/ask", status)
        request.state.logged = True
        response.pop("trace", None)
        if status != 200:
            return JSONResponse(status_code=status, content=response)
        return response

    @app.post("/confirm", response_model=Response)
    def confirm(body: Confirm, request: Request):
        customer = body.email
        start = time.monotonic()
        try:
            operation_result = shop.confirm(customer, body.approval_id, body.confirm)
        except sqlite3.OperationalError:
            operation_result = result(
                "operation_uncertain",
                "Не удалось проверить результат подтверждения. Проверьте состояние заказа; повтор не выполняется автоматически.",
            )
        response = {
            **operation_result,
            "request_id": request.state.rid,
            "version": configuration.release_id or configuration.profile,
            "version_fingerprint": agent.version_fingerprint,
            "metrics": {"latency_ms": round((time.monotonic() - start) * 1000, 2)},
            "trace": [{"type": "confirmation", "status": operation_result["code"]}],
        }
        status = 503 if operation_result["code"] == "operation_uncertain" else 200
        record_response(configuration.trace_file, response, "/confirm", status)
        request.state.logged = True
        response.pop("trace")
        if status != 200:
            return JSONResponse(status_code=status, content=response)
        return response

    return app
