"""API_Backend: Lambda atrás do API Gateway HTTP API (payload v2).

Rotas:
  POST /uploads            -> POST pré-assinado para `uploads/{videoId}.mp4`
  GET  /videos             -> lista de vídeos (sem o item CONFIG)
  GET  /videos/{videoId}   -> status e metadados (URLs só se COMPLETED)
  GET  /config             -> limites públicos

A função nunca recebe o conteúdo do vídeo, apenas metadados (Requisito 1.9).
O boto3 só é importado quando um cliente é criado, para facilitar os testes.
"""
import base64
import json
import os
import re
import uuid
from decimal import Decimal
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote

from common import config as cfg_mod
from common import ddb, log

CONTENT_TYPE_MP4 = "video/mp4"
COMPLETED = "COMPLETED"
VIDEO_ID_RE = re.compile(r"^[0-9a-f]{32}$")
CELEB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MAX_PORTRAITS = 200
MAX_FILENAME_META = 200

MSG_UPLOADS_DISABLED = "Os envios de vídeo estão temporariamente desabilitados."
MSG_NOT_FOUND = "Recurso não encontrado."
MSG_INTERNAL = "Erro interno. Consulte os logs no CloudWatch."
MSG_RESULTS_MISSING = (
    "O arquivo de resultados do vídeo não foi encontrado. Consulte os logs no CloudWatch."
)

_clients: Dict[str, Any] = {}


# ---------------------------------------------------------------- clientes AWS
def get_s3():
    if "s3" not in _clients:
        import boto3
        from botocore.config import Config as BotoConfig

        region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "us-east-1"
        _clients["s3"] = boto3.client(
            "s3", region_name=region, config=BotoConfig(signature_version="s3v4")
        )
    return _clients["s3"]


def get_table(cfg):
    if "table" not in _clients:
        _clients["table"] = ddb.get_table(cfg.table_name)
    return _clients["table"]


# ------------------------------------------------------------------ utilitários
def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    raise TypeError(f"Tipo não serializável: {type(value).__name__}")


def cors_headers(cfg) -> Dict[str, str]:
    headers = {
        "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type",
        "Access-Control-Max-Age": "600",
        "Vary": "Origin",
    }
    if cfg.cors_origin:  # somente a origem do CloudFront (Requisito 6.6)
        headers["Access-Control-Allow-Origin"] = cfg.cors_origin
    return headers


def response(cfg, status: int, body: Optional[Any] = None) -> Dict[str, Any]:
    headers = cors_headers(cfg)
    if body is None:
        return {"statusCode": status, "headers": headers, "body": ""}
    headers["Content-Type"] = "application/json; charset=utf-8"
    headers["Cache-Control"] = "no-store"
    return {
        "statusCode": status,
        "headers": headers,
        "body": json.dumps(body, ensure_ascii=False, default=_json_default),
    }


def error_response(cfg, status: int, message: str) -> Dict[str, Any]:
    return response(cfg, status, {"message": message})


# ------------------------------------------------------------ funções puras
def validate_upload_request(body: Any, max_bytes: int) -> Tuple[bool, Optional[str]]:
    """Valida `{filename, contentType, sizeBytes}`. Retorna `(ok, erro)` (Requisito 11.4)."""
    if not isinstance(body, dict):
        return False, "Corpo da solicitação inválido."
    filename = body.get("filename")
    if not isinstance(filename, str) or not filename.strip():
        return False, "O nome do arquivo é obrigatório."
    if body.get("contentType") != CONTENT_TYPE_MP4:
        return False, "Tipo de conteúdo inválido. Envie um arquivo video/mp4."
    size = body.get("sizeBytes")
    if isinstance(size, bool) or not isinstance(size, int):
        return False, "O tamanho do arquivo é inválido."
    if size <= 0:
        return False, "O arquivo está vazio."
    if size > max_bytes:
        return False, "O arquivo excede o tamanho máximo permitido."
    return True, None


def build_urls(item: Dict[str, Any], presigner: Callable[[str, int], str], expires: int = 3600) -> Dict[str, str]:
    """URLs GET pré-assinadas do vídeo e do JSON, somente se `status == COMPLETED`.

    `presigner(key, expires_in)` devolve a URL. A validade nunca passa de 3600 s.
    """
    if not item or item.get("status") != COMPLETED:
        return {}
    video_id = item["videoId"]
    ttl = max(1, min(int(expires), 3600))
    return {
        "videoUrl": presigner(f"uploads/{video_id}.mp4", ttl),
        "resultsUrl": presigner(f"results/{video_id}.json", ttl),
    }


def new_video_id() -> str:
    return uuid.uuid4().hex


def _filename_meta(filename: str) -> str:
    """Nome codificado (ASCII seguro) para o metadado `x-amz-meta-filename`."""
    return quote(filename.strip()[:MAX_FILENAME_META], safe="")


def create_presigned_post(s3, bucket: str, video_id: str, filename: str, max_bytes: int, expires: int) -> Dict[str, Any]:
    meta = _filename_meta(filename)
    return s3.generate_presigned_post(
        Bucket=bucket,
        Key=f"uploads/{video_id}.mp4",
        Fields={"Content-Type": CONTENT_TYPE_MP4, "x-amz-meta-filename": meta},
        Conditions=[
            ["content-length-range", 1, max_bytes],
            {"Content-Type": CONTENT_TYPE_MP4},
            {"x-amz-meta-filename": meta},
        ],
        ExpiresIn=expires,
    )


def _object_exists(s3, bucket: str, key: str) -> bool:
    try:
        s3.head_object(Bucket=bucket, Key=key)
        return True
    except Exception as exc:  # noqa: BLE001
        code = str(getattr(exc, "response", {}).get("Error", {}).get("Code", ""))
        if code in ("404", "NoSuchKey", "NotFound", "403", "Forbidden"):
            return False
        raise


def read_results(s3, bucket: str, video_id: str) -> Optional[Dict[str, Any]]:
    """Lê `results/{videoId}.json`. Retorna None se o objeto não existe."""
    try:
        obj = s3.get_object(Bucket=bucket, Key=f"results/{video_id}.json")
    except Exception as exc:  # noqa: BLE001
        code = str(getattr(exc, "response", {}).get("Error", {}).get("Code", ""))
        if code in ("NoSuchKey", "404", "NotFound"):
            return None
        raise
    return json.loads(obj["Body"].read().decode("utf-8"))


def portrait_urls(s3, bucket: str, results: Dict[str, Any], presigner: Callable[[str, int], str], expires: int) -> Dict[str, str]:
    """URLs apenas dos retratos `portraits/{celebrityId}.jpg` que existem."""
    urls: Dict[str, str] = {}
    seen = set()
    for actor in (results.get("actors") or [])[:MAX_PORTRAITS]:
        cid = actor.get("celebrityId") if isinstance(actor, dict) else None
        if not isinstance(cid, str) or cid in seen or not CELEB_ID_RE.match(cid):
            continue
        seen.add(cid)
        key = f"portraits/{cid}.jpg"
        if _object_exists(s3, bucket, key):
            urls[cid] = presigner(key, max(1, min(int(expires), 3600)))
    return urls


# ------------------------------------------------------------------- rotas
def _parse_body(event: Dict[str, Any]) -> Any:
    raw = event.get("body")
    if raw is None or raw == "":
        return None
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    return json.loads(raw)


def route_post_uploads(event, cfg) -> Dict[str, Any]:
    try:
        body = _parse_body(event)
    except (ValueError, UnicodeDecodeError):
        return error_response(cfg, 400, "Corpo da solicitação inválido.")
    ok, err = validate_upload_request(body, cfg.max_file_bytes)
    if not ok:
        log.info("upload_rejected", None, status=400, reason=err)
        return error_response(cfg, 400, err or "Solicitação inválida.")

    if not ddb.uploads_enabled(get_table(cfg)):
        log.info("upload_disabled", None, status=503)
        return error_response(cfg, 503, MSG_UPLOADS_DISABLED)

    video_id = new_video_id()
    expires = cfg_mod.UPLOAD_EXPIRES
    post = create_presigned_post(get_s3(), cfg.bucket_proc, video_id, body["filename"], cfg.max_file_bytes, expires)
    log.info("upload_authorized", video_id, status="AUTHORIZED", sizeBytes=body["sizeBytes"])
    return response(
        cfg,
        200,
        {
            "videoId": video_id,
            "url": post["url"],
            "fields": post["fields"],
            "maxBytes": cfg.max_file_bytes,
            "expiresIn": expires,
        },
    )


def _scan_all(table) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    kwargs: Dict[str, Any] = {}
    while True:
        page = table.scan(**kwargs)
        items.extend(page.get("Items", []))
        last = page.get("LastEvaluatedKey")
        if not last:
            return items
        kwargs["ExclusiveStartKey"] = last


def route_get_videos(event, cfg) -> Dict[str, Any]:
    items = [i for i in _scan_all(get_table(cfg)) if i.get("videoId") != cfg_mod.CONFIG_VIDEO_ID]
    items.sort(key=lambda i: str(i.get("createdAt", "")), reverse=True)
    out = []
    for i in items:
        entry = {
            "videoId": i.get("videoId"),
            "filename": i.get("filename"),
            "status": i.get("status"),
            "createdAt": i.get("createdAt"),
        }
        if i.get("reason"):
            entry["reason"] = i["reason"]
        out.append(entry)
    return response(cfg, 200, {"items": out})


def route_get_video(event, cfg, video_id: str) -> Dict[str, Any]:
    if not VIDEO_ID_RE.match(video_id or ""):
        return error_response(cfg, 404, MSG_NOT_FOUND)
    item = ddb.get_item(get_table(cfg), video_id)
    if not item:
        return error_response(cfg, 404, MSG_NOT_FOUND)

    keys = ("videoId", "filename", "status", "createdAt", "updatedAt", "reason", "sizeBytes",
            "durationMs", "detectionCount", "actorCount")
    body: Dict[str, Any] = {k: item[k] for k in keys if k in item}

    if item.get("status") == COMPLETED:
        s3 = get_s3()

        def presigner(key: str, ttl: int) -> str:
            return s3.generate_presigned_url(
                "get_object", Params={"Bucket": cfg.bucket_proc, "Key": key}, ExpiresIn=ttl
            )

        results = read_results(s3, cfg.bucket_proc, video_id)
        if results is None:
            log.error("results_missing", video_id, status=COMPLETED)
            return error_response(cfg, 500, MSG_RESULTS_MISSING)
        body.update(build_urls(item, presigner, cfg.url_expires))
        body["portraitUrls"] = portrait_urls(s3, cfg.bucket_proc, results, presigner, cfg.url_expires)
    return response(cfg, 200, body)


def route_get_config(event, cfg) -> Dict[str, Any]:
    return response(
        cfg,
        200,
        {
            "maxBytes": cfg.max_file_bytes,
            "maxDurationSeconds": cfg.max_duration_seconds,
            "uploadsEnabled": ddb.uploads_enabled(get_table(cfg)),
        },
    )


# ------------------------------------------------------------------ entrada
def _method_and_path(event: Dict[str, Any]) -> Tuple[str, str]:
    http = (event.get("requestContext") or {}).get("http") or {}
    method = (http.get("method") or event.get("httpMethod") or "").upper()
    path = http.get("path") or event.get("rawPath") or event.get("path") or ""
    stage = (event.get("requestContext") or {}).get("stage")
    if stage and stage != "$default" and path.startswith(f"/{stage}/"):
        path = path[len(stage) + 1:]
    if len(path) > 1:
        path = path.rstrip("/")
    return method, path


def lambda_handler(event, context=None):
    cfg = cfg_mod.load()
    video_id = None
    try:
        method, path = _method_and_path(event)
        if method == "OPTIONS":
            return response(cfg, 204)
        if path == "/uploads":
            return route_post_uploads(event, cfg) if method == "POST" else error_response(cfg, 405, "Método não permitido.")
        if method == "GET":
            if path == "/config":
                return route_get_config(event, cfg)
            if path == "/videos":
                return route_get_videos(event, cfg)
            match = re.fullmatch(r"/videos/([^/]+)", path)
            if match:
                video_id = (event.get("pathParameters") or {}).get("videoId") or match.group(1)
                return route_get_video(event, cfg, video_id)
        return error_response(cfg, 404, MSG_NOT_FOUND)
    except Exception as exc:  # noqa: BLE001
        log.error("unhandled_error", video_id, status="ERROR", error=type(exc).__name__, detail=str(exc))
        return error_response(cfg, 500, MSG_INTERNAL)
