"""Adaptador fino a FastAPI del módulo `nucleo`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import anyio
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from . import api as api_module

STATIC_DIR = Path(__file__).resolve().parent / "web"
MAX_BODY_BYTES = 64 * 1024
NO_STORE = {"Cache-Control": "no-store"}


def _respond(status: int, payload: dict) -> JSONResponse:
    return JSONResponse(
        content=payload,
        status_code=status,
        headers=NO_STORE,
    )


def _raw_body(request: Request) -> bytes:
    cached = getattr(request, "_body", None)
    if cached is not None:
        return cached
    return anyio.from_thread.run(_read_limited, request)


async def _read_limited(request: Request) -> bytes:
    """Lee el cuerpo y se para al pasar del límite, aunque no declare su tamaño."""
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > MAX_BODY_BYTES:
            break
    return bytes(raw)


def _handle_post(notifier: Any, request: Request, path: str) -> JSONResponse:
    content_type = request.headers.get("content-type", "")
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type != "application/json":
        return _respond(
            415,
            {"error": "El cuerpo debe ir en JSON (Content-Type: application/json)."},
        )
    length_header = request.headers.get("content-length")
    if length_header is not None:
        try:
            if int(length_header) > MAX_BODY_BYTES:
                return _respond(413, {"error": "El cuerpo supera los 64 KiB."})
        except ValueError:
            pass
    try:
        raw = _raw_body(request)
    except Exception:
        return _respond(422, {"error": "No se pudo leer el cuerpo."})
    if len(raw) > MAX_BODY_BYTES:
        return _respond(413, {"error": "El cuerpo supera los 64 KiB."})
    try:
        if not raw:
            raise ValueError("vacío")
        body = json.loads(raw.decode("utf-8"))
    except Exception:
        return _respond(422, {"error": "El cuerpo no es JSON válido."})
    if not isinstance(body, dict):
        return _respond(422, {"error": "El cuerpo debe ser un objeto JSON."})
    status, payload = api_module.handle(notifier, "POST", path, body)
    return _respond(status, payload)


def _handle_get(notifier: Any, path: str) -> JSONResponse:
    status, payload = api_module.handle(notifier, "GET", path, None)
    return _respond(status, payload)


def _static_file(filename: str, media_type: str) -> Response:
    target = STATIC_DIR / filename
    try:
        content = target.read_bytes()
    except OSError:
        return _respond(404, {"error": "Fichero no encontrado."})
    return Response(
        content=content,
        media_type=media_type,
        headers=NO_STORE,
    )


def create_router(notifier: Any, dependencies: tuple = ()) -> APIRouter:
    router = APIRouter(dependencies=list(dependencies))

    def get_state() -> JSONResponse:
        return _handle_get(notifier, "/state")

    def get_inbox() -> JSONResponse:
        return _handle_get(notifier, "/inbox")

    def post_preferences(request: Request) -> JSONResponse:
        return _handle_post(notifier, request, "/preferences")

    def post_inbox_read(request: Request) -> JSONResponse:
        return _handle_post(notifier, request, "/inbox/read")

    def post_inbox_test(request: Request) -> JSONResponse:
        return _handle_post(notifier, request, "/inbox/test")

    def post_channel(channel_id: str, request: Request) -> JSONResponse:
        return _handle_post(notifier, request, f"/channels/{channel_id}")

    def post_channel_test(channel_id: str, request: Request) -> JSONResponse:
        return _handle_post(
            notifier, request, f"/channels/{channel_id}/test"
        )

    def post_telegram_connect(request: Request) -> JSONResponse:
        return _handle_post(notifier, request, "/channels/telegram/connect")

    def post_telegram_poll(request: Request) -> JSONResponse:
        return _handle_post(notifier, request, "/channels/telegram/poll")

    def get_static_js() -> Response:
        return _static_file("notificaciones.js", "application/javascript")

    def get_static_css() -> Response:
        return _static_file("notificaciones.css", "text/css")

    router.add_api_route("/state", get_state, methods=["GET"])
    router.add_api_route("/inbox", get_inbox, methods=["GET"])
    router.add_api_route("/preferences", post_preferences, methods=["POST"])
    router.add_api_route("/inbox/read", post_inbox_read, methods=["POST"])
    router.add_api_route("/inbox/test", post_inbox_test, methods=["POST"])
    router.add_api_route(
        "/channels/{channel_id}", post_channel, methods=["POST"]
    )
    router.add_api_route(
        "/channels/{channel_id}/test",
        post_channel_test,
        methods=["POST"],
    )
    router.add_api_route(
        "/channels/telegram/connect",
        post_telegram_connect,
        methods=["POST"],
    )
    router.add_api_route(
        "/channels/telegram/poll",
        post_telegram_poll,
        methods=["POST"],
    )
    router.add_api_route(
        "/static/notificaciones.js", get_static_js, methods=["GET"]
    )
    router.add_api_route(
        "/static/notificaciones.css", get_static_css, methods=["GET"]
    )
    return router
