"""Lambda_Validadora: valida o MP4 enviado e inicia as análises do Rekognition.

Ordem: Interruptor_Uploads, tamanho (head_object), inspect por Range, regras,
put_item condicional, StartCelebrityRecognition e StartFaceDetection (com
ClientRequestToken determinístico), gravação dos JobIds e status ANALYZING.

Os clientes boto3 são criados de forma preguiçosa (`get_s3`, `get_rekognition`,
`get_table_resource`) e podem ser substituídos nos testes com `set_clients`.
"""
import re
from urllib.parse import unquote, unquote_plus

from common import config as config_mod
from common import ddb, log
from common.tokens import token_for
from validator import mp4, rules

KEY_RE = re.compile(r"^uploads/([A-Za-z0-9-]+)\.mp4$", re.IGNORECASE)

_clients = {"s3": None, "rekognition": None, "table": None}


def set_clients(s3=None, rekognition=None, table=None):
    """Injeta clientes (stubs) nos testes. Valores None não alteram o atual."""
    if s3 is not None:
        _clients["s3"] = s3
    if rekognition is not None:
        _clients["rekognition"] = rekognition
    if table is not None:
        _clients["table"] = table


def reset_clients():
    for k in _clients:
        _clients[k] = None


def get_s3():
    if _clients["s3"] is None:
        import boto3

        _clients["s3"] = boto3.client("s3")
    return _clients["s3"]


def get_rekognition():
    if _clients["rekognition"] is None:
        import boto3

        _clients["rekognition"] = boto3.client("rekognition")
    return _clients["rekognition"]


def get_table_resource(cfg):
    if _clients["table"] is None:
        _clients["table"] = ddb.get_table(cfg.table_name)
    return _clients["table"]


def _error_code(exc):
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        return str(response.get("Error", {}).get("Code", ""))
    return ""


def _message(exc):
    return f"{type(exc).__name__}: {exc}"[:500]


def _make_reader(s3, bucket, key, size):
    def read_range(offset, length):
        if length <= 0 or offset >= size:
            return b""
        end = min(offset + length, size) - 1
        resp = s3.get_object(Bucket=bucket, Key=key, Range=f"bytes={offset}-{end}")
        return resp["Body"].read()

    return read_range


def _new_item(video_id, filename, size, status, reason=None):
    now = ddb.now_iso()
    item = {
        "videoId": video_id,
        "filename": filename,
        "sizeBytes": size,
        "status": status,
        "createdAt": now,
        "updatedAt": now,
    }
    if reason is not None:
        item["reason"] = reason
    return item


def _reject(s3, table, bucket, key, video_id, filename, size, reason):
    """Registra REJECTED (Req. 2.5/2.6) e remove o objeto. Sem chamar o Rekognition."""
    created = ddb.put_if_absent(table, _new_item(video_id, filename, size, "REJECTED", reason))
    if not created:
        log.info("duplicate_event", video_id, status="ignored")
        return "duplicate"
    log.info("rejected", video_id, status="REJECTED", reason=reason)
    try:
        s3.delete_object(Bucket=bucket, Key=key)
    except Exception as exc:  # noqa: BLE001
        log.error("delete_failed", video_id, error=_message(exc))
    return "rejected"


def _start_jobs(rek, cfg, bucket, key, video_id):
    video = {"S3Object": {"Bucket": bucket, "Name": key}}
    channel = {"SNSTopicArn": cfg.sns_topic_arn, "RoleArn": cfg.rekognition_role_arn}
    celeb = rek.start_celebrity_recognition(
        Video=video,
        ClientRequestToken=token_for(video_id, "celebrity"),
        NotificationChannel=channel,
        JobTag="celebrity",
    )
    celeb_id = celeb["JobId"]
    face = rek.start_face_detection(
        Video=video,
        ClientRequestToken=token_for(video_id, "face"),
        NotificationChannel=channel,
        JobTag="face",
    )
    return celeb_id, face["JobId"]


def process_object(bucket, key, cfg=None):
    """Processa um objeto `uploads/{videoId}.mp4`. Retorna o resultado como texto."""
    cfg = cfg or config_mod.load()
    m = KEY_RE.match(key)
    if not m:
        log.warning("key_ignored", None, key=key)
        return "ignored"
    video_id = m.group(1)

    s3 = get_s3()
    table = get_table_resource(cfg)

    # Tamanho real e nome original (x-amz-meta-filename, URL-encoded).
    try:
        head = s3.head_object(Bucket=bucket, Key=key)
    except Exception as exc:  # noqa: BLE001
        if _error_code(exc) in ("404", "NoSuchKey", "NotFound"):
            log.info("object_missing", video_id)
            return "missing"
        raise
    size = int(head.get("ContentLength", 0))
    raw_name = (head.get("Metadata") or {}).get("filename")
    filename = unquote(raw_name) if raw_name else f"{video_id}.mp4"

    # Interruptor_Uploads (Req. 2.6)
    if not ddb.uploads_enabled(table):
        return _reject(s3, table, bucket, key, video_id, filename, size, rules.UPLOADS_DISABLED)

    # Inspeção por leituras parciais e regras (Req. 2.2 a 2.5)
    try:
        info = mp4.inspect(_make_reader(s3, bucket, key, size), size)
    except Exception as exc:  # noqa: BLE001
        log.warning("inspect_failed", video_id, error=_message(exc))
        info = mp4.Mp4Info()
    ok, reason = rules.validate(size, info, cfg.max_file_bytes, cfg.max_duration_seconds)
    if not ok:
        return _reject(s3, table, bucket, key, video_id, filename, size, reason)

    # Escrita condicional (Req. 3.1 e 3.2)
    if not ddb.put_if_absent(table, _new_item(video_id, filename, size, "VALIDATING")):
        log.info("duplicate_event", video_id, status="ignored")
        return "duplicate"

    # Início das análises (Req. 3.3 a 3.6)
    try:
        celeb_id, face_id = _start_jobs(get_rekognition(), cfg, bucket, key, video_id)
    except Exception as exc:  # noqa: BLE001
        msg = _message(exc)
        log.error("start_failed", video_id, status="FAILED", error=msg)
        ddb.set_status(table, video_id, "FAILED", reason=msg)
        return "failed"

    ddb.update_conditional(
        table,
        video_id,
        "SET #s = :s, celebJobId = :c, faceJobId = :f, updatedAt = :u",
        "#s = :e",
        {"#s": "status"},
        {
            ":s": "ANALYZING",
            ":e": "VALIDATING",
            ":c": celeb_id,
            ":f": face_id,
            ":u": ddb.now_iso(),
        },
    )
    log.info("analyzing", video_id, status="ANALYZING", celebJobId=celeb_id, faceJobId=face_id)
    return "analyzing"


def lambda_handler(event, context=None):
    cfg = config_mod.load()
    results = []
    for record in (event or {}).get("Records", []):
        s3_info = record.get("s3", {})
        bucket = s3_info.get("bucket", {}).get("name") or cfg.bucket_proc
        key = unquote_plus(s3_info.get("object", {}).get("key", ""))
        results.append(process_object(bucket, key, cfg))
    return {"results": results}
