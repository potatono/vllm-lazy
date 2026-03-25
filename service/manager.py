from __future__ import annotations

import asyncio
import logging
import os
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import httpx

from service.config import AppConfig, ModelConfig

logger = logging.getLogger(__name__)

_READY_POLL_INTERVAL = 2.0   # seconds between /health polls during startup
_STARTUP_TIMEOUT = 300.0     # max seconds to wait for model to become ready
_INACTIVITY_CHECK_INTERVAL = 60  # seconds between inactivity sweeps


@dataclass
class ModelState:
    config: ModelConfig
    port: int
    process: Optional[subprocess.Popen] = None
    last_used: float = 0.0
    loading: bool = False
    loaded: bool = False
    load_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class ModelManager:
    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._states: dict[str, ModelState] = {}
        self._http: Optional[httpx.AsyncClient] = None
        self._inactivity_task: Optional[asyncio.Task] = None

        for idx, model_cfg in enumerate(config.models):
            port = config.service.internal_port_base + idx
            self._states[model_cfg.name] = ModelState(config=model_cfg, port=port)
            logger.info("Registered model %r on internal port %d", model_cfg.name, port)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(None))
        self._inactivity_task = asyncio.create_task(
            self._inactivity_loop(), name="inactivity-monitor"
        )
        logger.info("ModelManager started")

    async def stop(self) -> None:
        if self._inactivity_task:
            self._inactivity_task.cancel()
            try:
                await self._inactivity_task
            except asyncio.CancelledError:
                pass

        for name, state in self._states.items():
            if state.process is not None:
                logger.info("Shutdown: killing model %r (pid %d)", name, state.process.pid)
                await self._kill_process(state)

        if self._http:
            await self._http.aclose()
        logger.info("ModelManager stopped")

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def list_models(self) -> list[dict]:
        now = int(time.time())
        return [
            {
                "id": state.config.name,
                "object": "model",
                "created": now,
                "owned_by": "local",
                "loaded": state.loaded,
            }
            for state in self._states.values()
        ]

    async def ensure_loaded(self, model_name: str) -> ModelState:
        """
        Return the ModelState for model_name, loading it if necessary.

        Concurrent requests for the same unloaded model all wait on the same
        load operation via per-model asyncio.Lock. The second caller acquires
        the lock after the first finishes loading, re-checks, and returns the
        already-running state.
        """
        state = self._states.get(model_name)
        if state is None:
            raise ValueError(f"Unknown model: {model_name!r}")

        # Fast path: already running
        if state.process is not None and state.process.poll() is None:
            state.last_used = time.monotonic()
            return state

        async with state.load_lock:
            # Re-check under lock — may have been loaded while we waited
            if state.process is not None and state.process.poll() is None:
                state.last_used = time.monotonic()
                return state

            # Log unexpected crash of a previously-loaded process
            if state.process is not None and state.process.poll() is not None:
                logger.warning(
                    "Model %r process (pid %d) exited with code %d; reloading",
                    model_name,
                    state.process.pid,
                    state.process.returncode,
                )
                state.process = None

            state.loading = True
            try:
                await self._launch_model(state)
                await self._wait_for_ready(state)
                state.last_used = time.monotonic()
                state.loaded = True
            except Exception:
                state.process = None
                state.loaded = False
                raise
            finally:
                state.loading = False

        return state

    # ------------------------------------------------------------------
    # Process management
    # ------------------------------------------------------------------

    async def _launch_model(self, state: ModelState) -> None:
        cfg = state.config
        cmd = [
            ".venv/bin/python", "-m", "vllm.entrypoints.openai.api_server",
            "--host", "127.0.0.1",
            "--port", str(state.port),
            "--model", cfg.model,
            "--served-model-name", cfg.name,
            "--dtype", cfg.dtype,
            "--max-model-len", str(cfg.max_model_len),
            "--tensor-parallel-size", str(cfg.tensor_parallel_size),
            "--no-enable-log-requests",
            "--enforce-eager"
        ]
        if cfg.quantization:
            cmd += ["--quantization", cfg.quantization]
        if cfg.trust_remote_code:
            cmd += ["--trust-remote-code"]

        log_path = _project_root() / "log" / f"vllm-{cfg.name}.log"
        log_path.parent.mkdir(exist_ok=True)

        logger.info("Launching model %r: %s", cfg.name, " ".join(cmd))
        with open(log_path, "a") as log_fh:
            proc = subprocess.Popen(
                cmd,
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                preexec_fn=os.setsid,  # new process group for clean kill
            )
        state.process = proc
        logger.info("Model %r started as pid %d on port %d", cfg.name, proc.pid, state.port)

    async def _wait_for_ready(self, state: ModelState) -> None:
        url = f"http://127.0.0.1:{state.port}/health"
        deadline = time.monotonic() + _STARTUP_TIMEOUT
        last_log = time.monotonic()

        while time.monotonic() < deadline:
            if state.process.poll() is not None:
                raise RuntimeError(
                    f"vLLM process for {state.config.name!r} exited during startup "
                    f"(exit code {state.process.returncode}). "
                    f"Check logs/vllm-{state.config.name}.log"
                )
            try:
                resp = await self._http.get(url)
                if resp.status_code == 200:
                    logger.info("Model %r is ready", state.config.name)
                    return
            except httpx.ConnectError:
                pass

            now = time.monotonic()
            if now - last_log >= 30:
                elapsed = int(now - (deadline - _STARTUP_TIMEOUT))
                logger.info(
                    "Waiting for model %r to load (%ds elapsed)...",
                    state.config.name, elapsed,
                )
                last_log = now

            await asyncio.sleep(_READY_POLL_INTERVAL)

        raise TimeoutError(
            f"Model {state.config.name!r} did not become ready within {_STARTUP_TIMEOUT}s"
        )

    async def _kill_process(self, state: ModelState) -> None:
        proc = state.process
        if proc is None:
            return
        try:
            pgid = os.getpgid(proc.pid)
            os.killpg(pgid, signal.SIGTERM)
            for _ in range(10):
                await asyncio.sleep(0.5)
                if proc.poll() is not None:
                    break
            else:
                logger.warning(
                    "Model %r did not exit on SIGTERM; sending SIGKILL",
                    state.config.name,
                )
                os.killpg(pgid, signal.SIGKILL)
                proc.wait()
        except ProcessLookupError:
            pass  # already dead
        state.process = None
        state.loaded = False
        logger.info("Model %r unloaded", state.config.name)

    # ------------------------------------------------------------------
    # Inactivity monitor
    # ------------------------------------------------------------------

    async def _inactivity_loop(self) -> None:
        logger.info(
            "Inactivity monitor started (check interval: %ds)", _INACTIVITY_CHECK_INTERVAL
        )
        while True:
            try:
                await asyncio.sleep(_INACTIVITY_CHECK_INTERVAL)
                now = time.monotonic()
                for name, state in list(self._states.items()):
                    if state.process is None or state.loading:
                        continue
                    if state.process.poll() is not None:
                        logger.warning(
                            "Model %r process died unexpectedly (code %d); cleaning up",
                            name, state.process.returncode,
                        )
                        state.process = None
                        continue
                    idle = now - state.last_used
                    if idle >= state.config.inactivity_timeout:
                        logger.info(
                            "Model %r idle for %.0fs (timeout %ds); unloading",
                            name, idle, state.config.inactivity_timeout,
                        )
                        await self._kill_process(state)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Error in inactivity monitor")


def _project_root() -> Path:
    return Path(__file__).parent.parent
