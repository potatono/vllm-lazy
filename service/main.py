from __future__ import annotations

import json
import logging
import logging.handlers
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator, Optional

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from service.config import load_config
from service.manager import ModelManager

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

def _setup_logging(log_level: str, max_bytes: int, backup_count: int) -> None:
    logs_dir = Path(__file__).parent.parent / "logs"
    logs_dir.mkdir(exist_ok=True)

    fmt = logging.Formatter(
        "%(asctime)s %(levelname)-8s %(name)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    root = logging.getLogger()
    root.setLevel(getattr(logging, log_level.upper(), logging.INFO))

    fh = logging.handlers.RotatingFileHandler(
        logs_dir / "service.log",
        maxBytes=max_bytes,
        backupCount=backup_count,
    )
    fh.setFormatter(fmt)
    root.addHandler(fh)

    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    root.addHandler(sh)


# ---------------------------------------------------------------------------
# Bootstrap (module-level so uvicorn workers share the same config)
# ---------------------------------------------------------------------------

_config = load_config()
_setup_logging(
    _config.service.log_level,
    _config.service.log_max_bytes,
    _config.service.log_backup_count,
)

logger = logging.getLogger(__name__)
_manager: Optional[ModelManager] = None


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    global _manager
    _manager = ModelManager(_config)
    await _manager.start()
    logger.info("vLLM proxy ready on port %d", _config.service.port)
    try:
        yield
    finally:
        await _manager.stop()
        logger.info("vLLM proxy shut down")


app = FastAPI(title="vLLM Proxy", lifespan=lifespan)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _is_streaming(body: bytes) -> bool:
    try:
        return bool(json.loads(body).get("stream", False))
    except Exception:
        return False


async def _proxy(port: int, path: str, body: bytes, headers: dict) -> Response:
    url = f"http://127.0.0.1:{port}{path}"

    if _is_streaming(body):
        async def _generate() -> AsyncIterator[bytes]:
            async with httpx.AsyncClient(timeout=httpx.Timeout(None)) as client:
                async with client.stream("POST", url, content=body, headers=headers) as resp:
                    async for chunk in resp.aiter_raw():
                        yield chunk

        return StreamingResponse(
            _generate(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    else:
        async with httpx.AsyncClient(timeout=httpx.Timeout(300.0)) as client:
            resp = await client.post(url, content=body, headers=headers)
        return Response(
            content=resp.content,
            status_code=resp.status_code,
            media_type=resp.headers.get("content-type", "application/json"),
        )


def _proxy_headers(request: Request) -> dict:
    return {
        k: v for k, v in request.headers.items()
        if k.lower() not in ("host", "content-length")
    }


async def _route_request(request: Request, path: str) -> Response:
    body = await request.body()
    try:
        model_name = json.loads(body).get("model")
    except Exception:
        model_name = None

    if not model_name:
        raise HTTPException(status_code=400, detail="'model' field is required")

    try:
        state = await _manager.ensure_loaded(model_name)  # type: ignore[union-attr]
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except (RuntimeError, TimeoutError) as e:
        raise HTTPException(status_code=503, detail=str(e))

    state.last_used = time.monotonic()
    return await _proxy(state.port, path, body, _proxy_headers(request))


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/health")
async def health() -> JSONResponse:
    return JSONResponse({"status": "ok"})


@app.get("/v1/models")
async def list_models() -> JSONResponse:
    return JSONResponse({
        "object": "list",
        "data": _manager.list_models(),  # type: ignore[union-attr]
    })


@app.post("/v1/chat/completions")
async def chat_completions(request: Request) -> Response:
    return await _route_request(request, "/v1/chat/completions")


@app.post("/v1/completions")
async def completions(request: Request) -> Response:
    return await _route_request(request, "/v1/completions")
