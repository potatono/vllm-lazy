from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

logger = logging.getLogger(__name__)

_CONFIG_PATH = Path(__file__).parent.parent / "conf" / "config.yaml"


class ModelConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    model: str
    quantization: Optional[str] = None
    dtype: str = "auto"
    max_model_len: int = 4096
    tensor_parallel_size: int = 1
    gpu_memory_utilization: float = 0.90
    trust_remote_code: bool = False
    inactivity_timeout: int = 900

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("name must not be empty")
        return v

    @field_validator("quantization")
    @classmethod
    def validate_quantization(cls, v: Optional[str]) -> Optional[str]:
        allowed = {None, "awq", "gptq", "bitsandbytes", "compressed-tensors"}
        if v not in allowed:
            raise ValueError(f"quantization must be one of {allowed}, got {v!r}")
        return v


class ServiceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = "0.0.0.0"
    port: int = 8556
    internal_port_base: int = 8557
    log_level: str = "INFO"
    log_max_bytes: int = 10 * 1024 * 1024
    log_backup_count: int = 5


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service: ServiceConfig = Field(default_factory=ServiceConfig)
    models: list[ModelConfig]

    @field_validator("models")
    @classmethod
    def validate_unique_names(cls, v: list[ModelConfig]) -> list[ModelConfig]:
        names = [m.name for m in v]
        if len(names) != len(set(names)):
            raise ValueError("Model names must be unique")
        return v


def load_config(path: Path = _CONFIG_PATH) -> AppConfig:
    """Load and validate config.yaml. Raises on validation error."""
    logger.debug("Loading config from %s", path)
    with open(path) as f:
        raw = yaml.safe_load(f)
    return AppConfig.model_validate(raw)
