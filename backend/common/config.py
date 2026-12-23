"""Leitura das variáveis de ambiente com valores padrão.

As variáveis são lidas a cada chamada de `load()`, o que facilita os testes
(basta alterar `os.environ` ou passar um dicionário `env`).
"""
import os
from dataclasses import dataclass
from typing import Mapping, Optional

DEFAULT_MAX_FILE_BYTES = 100 * 1024 * 1024  # 100 MiB
DEFAULT_MAX_DURATION_SECONDS = 120
DEFAULT_TOLERANCE_MS = 500
DEFAULT_MIN_CONFIDENCE = 90.0
DEFAULT_MIN_IOU = 0.3
DEFAULT_URL_EXPIRES = 3600  # validade máxima das URLs GET (1 hora)
UPLOAD_EXPIRES = 900  # validade máxima do POST pré-assinado (15 minutos)
CONFIG_VIDEO_ID = "CONFIG"


DEFAULT_COLLECTION_ID = "amazon-rekognition-video-faces"


def face_search_enabled(env: Optional[Mapping[str, str]] = None) -> bool:
    """True se `FACE_SEARCH_ENABLED` indica o modo opcional de pesquisa facial."""
    env = os.environ if env is None else env
    return str(env.get("FACE_SEARCH_ENABLED", "")).strip().lower() in ("1", "true", "yes", "sim")


def collection_id(env: Optional[Mapping[str, str]] = None) -> str:
    """ID da coleção do Rekognition (`COLLECTION_ID`, com valor padrão)."""
    env = os.environ if env is None else env
    return str(env.get("COLLECTION_ID") or "").strip() or DEFAULT_COLLECTION_ID


@dataclass(frozen=True)
class Config:
    bucket_proc: str
    table_name: str
    sns_topic_arn: str
    rekognition_role_arn: str
    max_file_bytes: int
    max_duration_seconds: int
    cors_origin: str
    tolerance_ms: int
    min_confidence: float
    min_iou: float
    url_expires: int


def _int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return int(str(raw).strip())
    except ValueError:
        return default


def _float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return float(str(raw).strip())
    except ValueError:
        return default


def load(env: Optional[Mapping[str, str]] = None) -> Config:
    """Monta a configuração a partir de `env` (padrão: os.environ)."""
    env = os.environ if env is None else env
    # A validade das URLs GET nunca excede 1 hora (Requisito 6.3).
    url_expires = min(_int(env, "URL_EXPIRES", DEFAULT_URL_EXPIRES), DEFAULT_URL_EXPIRES)
    return Config(
        bucket_proc=env.get("BUCKET_PROC", ""),
        table_name=env.get("TABLE_NAME", ""),
        sns_topic_arn=env.get("SNS_TOPIC_ARN", ""),
        rekognition_role_arn=env.get("REKOGNITION_ROLE_ARN", ""),
        max_file_bytes=_int(env, "MAX_FILE_BYTES", DEFAULT_MAX_FILE_BYTES),
        max_duration_seconds=_int(env, "MAX_DURATION_SECONDS", DEFAULT_MAX_DURATION_SECONDS),
        cors_origin=env.get("CORS_ORIGIN", ""),
        tolerance_ms=_int(env, "TOLERANCE_MS", DEFAULT_TOLERANCE_MS),
        min_confidence=_float(env, "MIN_CONFIDENCE", DEFAULT_MIN_CONFIDENCE),
        min_iou=_float(env, "MIN_IOU", DEFAULT_MIN_IOU),
        url_expires=max(url_expires, 1),
    )
