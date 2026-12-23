"""API_Backend: Lambda atrás do API Gateway HTTP API (payload v2).

Rotas:
  POST /uploads            -> POST pré-assinado para `uploads/{videoId}.mp4`
  GET  /videos             -> lista de vídeos (sem o item CONFIG)
  GET  /videos/{videoId}   -> status e metadados (URLs só se COMPLETED; faceSearchStatus/faceSearchUrl se houver pesquisa facial)
  GET  /config             -> limites públicos
  POST /collection         -> CreateCollection (idempotente; requer FACE_SEARCH_ENABLED)
  POST /collection/index   -> IndexFaces dos retratos `portraits/` (ExternalImageId = celebrityId)
  POST /videos/{videoId}/facesearch -> StartFaceSearch (requer FACE_SEARCH_ENABLED e vídeo COMPLETED)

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
from common.tokens import token_for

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


def get_rekognition():
    if "rekognition" not in _clients:
        import boto3

        region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "us-east-1"
        _clients["rekognition"] = boto3.client("rekognition", region_name=region)
    return _clients["rekognition"]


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


def build_face_search_info(item: Dict[str, Any], presigner: Callable[[str, int], str], expires: int = 3600) -> Dict[str, str]:
    """`faceSearchStatus` (se existir) e, com vídeo e pesquisa COMPLETED, `faceSearchUrl`.

    Função separada de `build_urls` para não alterar o contrato do fluxo principal.
    A validade nunca passa de 3600 s.
    """
    if not item or not item.get("faceSearchStatus"):
        return {}
    info = {"faceSearchStatus": item["faceSearchStatus"]}
    if item.get("status") == COMPLETED and item["faceSearchStatus"] == COMPLETED:
        ttl = max(1, min(int(expires), 3600))
        info["faceSearchUrl"] = presigner(f"results/{item['videoId']}.facesearch.json", ttl)
    return info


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
        body.update(build_face_search_info(item, presigner, cfg.url_expires))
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
            "faceSearchEnabled": face_search_enabled(),
        },
    )


# ------------------------------------------- coleção personalizada (opcional)
DEFAULT_COLLECTION_ID = "amazon-rekognition-video-faces"
MSG_FACE_SEARCH_DISABLED = "O modo de pesquisa facial está desabilitado."
PORTRAIT_KEY_RE = re.compile(r"^portraits/([A-Za-z0-9_-]{1,64})\.(?:jpe?g|png)$", re.IGNORECASE)


def face_search_enabled() -> bool:
    return cfg_mod.face_search_enabled()


def collection_id() -> str:
    return cfg_mod.collection_id()


def _error_code(exc: Exception) -> str:
    return str(getattr(exc, "response", {}).get("Error", {}).get("Code", ""))


def create_collection(rek, coll_id: str) -> bool:
    """Cria a coleção. Idempotente: devolve False se ela já existia."""
    try:
        rek.create_collection(CollectionId=coll_id)
        return True
    except Exception as exc:  # noqa: BLE001
        if _error_code(exc) == "ResourceAlreadyExistsException":
            return False
        raise


def list_portrait_ids(s3, bucket: str) -> List[str]:
    """`celebrityId` de cada imagem em `portraits/` (jpg, jpeg ou png), sem repetição."""
    ids: List[str] = []
    seen = set()
    kwargs: Dict[str, Any] = {"Bucket": bucket, "Prefix": "portraits/"}
    while True:
        page = s3.list_objects_v2(**kwargs)
        for obj in page.get("Contents", []) or []:
            match = PORTRAIT_KEY_RE.match(obj.get("Key", ""))
            if match and match.group(1) not in seen:
                seen.add(match.group(1))
                ids.append(match.group(1))
        token = page.get("NextContinuationToken")
        if not page.get("IsTruncated") or not token:
            return ids[:MAX_PORTRAITS]
        kwargs["ContinuationToken"] = token


def indexed_external_ids(rek, coll_id: str) -> set:
    """`ExternalImageId` já indexados (ListFaces paginado)."""
    found = set()
    kwargs: Dict[str, Any] = {"CollectionId": coll_id}
    while True:
        page = rek.list_faces(**kwargs)
        for face in page.get("Faces", []) or []:
            if face.get("ExternalImageId"):
                found.add(face["ExternalImageId"])
        token = page.get("NextToken")
        if not token:
            return found
        kwargs["NextToken"] = token


def _portrait_key(s3, bucket: str, cid: str) -> Optional[str]:
    for ext in ("jpg", "jpeg", "png"):
        key = f"portraits/{cid}.{ext}"
        if _object_exists(s3, bucket, key):
            return key
    return None


def index_portraits(s3, rek, bucket: str, coll_id: str, celebrity_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    """Indexa os retratos com `ExternalImageId = celebrityId`. Pula os já indexados."""
    if celebrity_ids is None:
        targets = [(cid, None) for cid in list_portrait_ids(s3, bucket)]
    else:
        targets = [(cid, _portrait_key(s3, bucket, cid)) for cid in dict.fromkeys(celebrity_ids)][:MAX_PORTRAITS]
    existing = indexed_external_ids(rek, coll_id)
    result: Dict[str, Any] = {"indexed": [], "skipped": [], "failed": []}
    for cid, key in targets:
        if cid in existing:
            result["skipped"].append(cid)
            continue
        if key is None and celebrity_ids is None:
            key = _portrait_key(s3, bucket, cid)
        if key is None:
            result["failed"].append({"celebrityId": cid, "reason": "PORTRAIT_NOT_FOUND"})
            continue
        try:
            out = rek.index_faces(
                CollectionId=coll_id,
                Image={"S3Object": {"Bucket": bucket, "Name": key}},
                ExternalImageId=cid,
                MaxFaces=1,
                QualityFilter="AUTO",
                DetectionAttributes=[],
            )
        except Exception as exc:  # noqa: BLE001
            result["failed"].append({"celebrityId": cid, "reason": _error_code(exc) or type(exc).__name__})
            continue
        if out.get("FaceRecords"):
            result["indexed"].append(cid)
        else:
            result["failed"].append({"celebrityId": cid, "reason": "NO_FACE_INDEXED"})
    return result


MSG_VIDEO_NOT_COMPLETED = "A pesquisa facial só pode ser iniciada em vídeos concluídos."
FACE_SEARCH_MIN_SIMILARITY = 80  # FaceMatchThreshold usado na pesquisa (padrão do Rekognition)


def start_face_search(rek, cfg, video_id: str, coll_id: str) -> str:
    """Inicia `StartFaceSearch` (idempotente via ClientRequestToken) e devolve o JobId."""
    out = rek.start_face_search(
        Video={"S3Object": {"Bucket": cfg.bucket_proc, "Name": f"uploads/{video_id}.mp4"}},
        ClientRequestToken=token_for(video_id, "facesearch"),
        FaceMatchThreshold=FACE_SEARCH_MIN_SIMILARITY,
        CollectionId=coll_id,
        NotificationChannel={"SNSTopicArn": cfg.sns_topic_arn, "RoleArn": cfg.rekognition_role_arn},
        JobTag="facesearch",
    )
    return out["JobId"]


def route_post_face_search(event, cfg, video_id: str) -> Dict[str, Any]:
    if not face_search_enabled():
        return error_response(cfg, 403, MSG_FACE_SEARCH_DISABLED)
    if not VIDEO_ID_RE.match(video_id or ""):
        return error_response(cfg, 404, MSG_NOT_FOUND)
    table = get_table(cfg)
    item = ddb.get_item(table, video_id)
    if not item:
        return error_response(cfg, 404, MSG_NOT_FOUND)
    if item.get("status") != COMPLETED:
        return error_response(cfg, 409, MSG_VIDEO_NOT_COMPLETED)

    # Já iniciada: não chama o Rekognition de novo (o token garantiria o mesmo JobId).
    if item.get("faceSearchJobId"):
        return response(cfg, 200, {
            "videoId": video_id,
            "jobId": item["faceSearchJobId"],
            "faceSearchStatus": item.get("faceSearchStatus", "IN_PROGRESS"),
        })

    job_id = start_face_search(get_rekognition(), cfg, video_id, collection_id())
    # if_not_exists evita sobrescrever um COMPLETED gravado antes por notificação rápida.
    ddb.update_conditional(
        table,
        video_id,
        "SET faceSearchJobId = :j, faceSearchStatus = if_not_exists(faceSearchStatus, :i), "
        "updatedAt = :u",
        "attribute_exists(videoId)",
        values={":j": job_id, ":i": "IN_PROGRESS", ":u": ddb.now_iso()},
    )
    log.info("face_search_started", video_id, status="IN_PROGRESS", jobId=job_id)
    return response(cfg, 202, {"videoId": video_id, "jobId": job_id, "faceSearchStatus": "IN_PROGRESS"})


def route_post_collection(event, cfg) -> Dict[str, Any]:
    if not face_search_enabled():
        return error_response(cfg, 403, MSG_FACE_SEARCH_DISABLED)
    coll_id = collection_id()
    created = create_collection(get_rekognition(), coll_id)
    log.info("collection_ready", None, status="CREATED" if created else "EXISTS", collectionId=coll_id)
    return response(cfg, 200, {"collectionId": coll_id, "created": created})


def route_post_collection_index(event, cfg) -> Dict[str, Any]:
    if not face_search_enabled():
        return error_response(cfg, 403, MSG_FACE_SEARCH_DISABLED)
    try:
        body = _parse_body(event)
    except (ValueError, UnicodeDecodeError):
        return error_response(cfg, 400, "Corpo da solicitação inválido.")
    ids: Optional[List[str]] = None
    if body is not None:
        raw = body.get("celebrityIds") if isinstance(body, dict) else None
        if raw is not None:
            if not isinstance(raw, list) or not all(isinstance(i, str) and CELEB_ID_RE.match(i) for i in raw):
                return error_response(cfg, 400, "Lista de celebrityIds inválida.")
            ids = raw
    coll_id = collection_id()
    result = index_portraits(get_s3(), get_rekognition(), cfg.bucket_proc, coll_id, ids)
    log.info(
        "collection_indexed", None, status="OK", collectionId=coll_id,
        indexed=len(result["indexed"]), skipped=len(result["skipped"]), failed=len(result["failed"]),
    )
    return response(cfg, 200, {"collectionId": coll_id, **result})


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
        if path in ("/collection", "/collection/index"):
            if method != "POST":
                return error_response(cfg, 405, "Método não permitido.")
            if path == "/collection":
                return route_post_collection(event, cfg)
            return route_post_collection_index(event, cfg)
        fs_match = re.fullmatch(r"/videos/([^/]+)/facesearch", path)
        if fs_match:
            if method != "POST":
                return error_response(cfg, 405, "Método não permitido.")
            video_id = (event.get("pathParameters") or {}).get("videoId") or fs_match.group(1)
            return route_post_face_search(event, cfg, video_id)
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
