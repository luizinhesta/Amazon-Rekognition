"""Lambda_Resultados: consolida os resultados do Rekognition Video em results/{videoId}.json.

Fluxo por notificação SNS:
  1. Interpreta a mensagem (JobId, Status, JobTag, API, Video.S3ObjectName).
  2. Descobre o `videoId` e o tipo do job (`celebrity`/`face`).
  3. `claim.apply_notification` decide a ação (IGNORE/FAIL/WAIT/PROCESS).
  4. Em PROCESS: coleta (paginado), correlaciona, grava o JSON e marca COMPLETED
     com `durationMs`, `detectionCount`, `actorCount` e `resultsKey`.
  5. Qualquer erro após o claim reverte o status para ANALYZING e relança a exceção
     (o SNS reentrega a mensagem).

Como o videoId é obtido: a Lambda_Validadora usa a chave `uploads/{videoId}.mp4`, então
`Video.S3ObjectName` é a fonte principal. Sem ela, usa o JobTag (`celebrity`/`face`,
opcionalmente `tag` ou `tag:videoId`) e, por fim, procura o JobId na Tabela_Status.
O boto3 só é importado quando um cliente é criado.
"""
import json
import re
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from common import config as cfg_mod
from common import ddb, log

try:  # empacotamento como pacote `results`
    from results import claim, collect, correlate
except ImportError:  # empacotamento plano (módulos na raiz da Lambda)
    import claim  # type: ignore
    import collect  # type: ignore
    import correlate  # type: ignore

UPLOAD_KEY_RE = re.compile(r"^(?:.*/)?uploads/([^/]+)\.mp4$", re.IGNORECASE)
API_TO_TAG = {
    "StartCelebrityRecognition": "celebrity",
    "StartFaceDetection": "face",
}
FACE_SEARCH_TAG = "facesearch"
JOB_ID_ATTR = {"celebrity": "celebJobId", "face": "faceJobId"}


# ---------------------------------------------------------------- interpretação

def parse_message(raw: Any) -> Dict[str, Any]:
    """Converte o corpo de uma mensagem SNS (str JSON ou dict) em dict."""
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8")
    if isinstance(raw, str):
        raw = json.loads(raw)
    if not isinstance(raw, dict):
        raise ValueError("Mensagem SNS inválida")
    return raw


def video_id_from_key(key: Optional[str]) -> Optional[str]:
    match = UPLOAD_KEY_RE.match(key or "")
    return match.group(1) if match else None


def tag_from_message(msg: Dict[str, Any]) -> Optional[str]:
    """Tipo do job a partir do JobTag (ex.: `celebrity` ou `celebrity:<videoId>`) ou da API."""
    job_tag = str(msg.get("JobTag") or "").strip().lower()
    head = job_tag.split(":", 1)[0]
    if head in claim.TAG_TO_FLAG:
        return head
    return API_TO_TAG.get(str(msg.get("API") or ""))


def _find_by_job_id(table, job_id: str) -> Tuple[Optional[str], Optional[str]]:
    """Fallback: procura o JobId nos atributos celebJobId/faceJobId (Scan, volume pequeno)."""
    from boto3.dynamodb.conditions import Attr  # importação tardia

    condition = Attr("celebJobId").eq(job_id) | Attr("faceJobId").eq(job_id)
    kwargs: Dict[str, Any] = {"FilterExpression": condition}
    while True:
        response = table.scan(**kwargs)
        for item in response.get("Items", []):
            tag = "celebrity" if item.get("celebJobId") == job_id else "face"
            return item["videoId"], tag
        last = response.get("LastEvaluatedKey")
        if not last:
            return None, None
        kwargs["ExclusiveStartKey"] = last


def resolve_video(table, msg: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    """Retorna (videoId, tag) da mensagem, ou (None, None) se não for possível."""
    video_id = video_id_from_key((msg.get("Video") or {}).get("S3ObjectName"))
    tag = tag_from_message(msg)
    job_tag = str(msg.get("JobTag") or "")
    if not video_id and ":" in job_tag:
        video_id = job_tag.split(":", 1)[1] or None
    if (not video_id or not tag) and msg.get("JobId"):
        found_id, found_tag = _find_by_job_id(table, msg["JobId"])
        video_id = video_id or found_id
        tag = tag or found_tag
    return video_id, tag


# ------------------------------------------------------------ conversão de dados

def _box(raw: Optional[Dict[str, Any]]) -> Dict[str, float]:
    raw = raw or {}
    return {
        "left": float(raw.get("Left", 0.0)),
        "top": float(raw.get("Top", 0.0)),
        "width": float(raw.get("Width", 0.0)),
        "height": float(raw.get("Height", 0.0)),
    }


def normalize_faces(raw_faces: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for entry in raw_faces:
        face = entry.get("Face") or {}
        if "BoundingBox" not in face:
            continue
        out.append({
            "t": int(entry.get("Timestamp", 0)),
            "box": _box(face["BoundingBox"]),
            "faceConfidence": float(face.get("Confidence", 0.0)),
        })
    return out


def normalize_celebs(raw_celebs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for entry in raw_celebs:
        celeb = entry.get("Celebrity") or {}
        face = celeb.get("Face") or {}
        box = celeb.get("BoundingBox") or face.get("BoundingBox")
        if not box or not celeb.get("Id"):
            continue
        item = {
            "t": int(entry.get("Timestamp", 0)),
            "box": _box(box),
            "id": celeb["Id"],
            "name": celeb.get("Name", ""),
            "confidence": float(celeb.get("Confidence", 0.0)),
        }
        if face.get("Confidence") is not None:
            item["faceConfidence"] = float(face["Confidence"])
        out.append(item)
    return out


def _duration_ms(item: Dict[str, Any], faces, celebs) -> int:
    stored = item.get("durationMs")
    if stored is not None:
        return int(stored)
    return max([f["t"] for f in faces] + [c["t"] for c in celebs] + [0])


# ---------------------------------------------------------------------- clientes

def _default_clients(cfg):
    import boto3  # importação tardia

    return boto3.client("rekognition"), boto3.client("s3")


# --------------------------------------------------------------------- processo

def process_video(table, rekognition, s3, cfg, video_id: str) -> Dict[str, Any]:
    """Coleta, correlaciona, grava o JSON e marca COMPLETED. Lança exceção em erro."""
    item = ddb.get_item(table, video_id) or {}
    celeb_job = item.get("celebJobId")
    face_job = item.get("faceJobId")
    if not celeb_job or not face_job:
        raise RuntimeError("JobIds ausentes na Tabela_Status")

    raw_celebs = collect.get_celebrities(rekognition, celeb_job)
    raw_faces = collect.get_faces(rekognition, face_job)
    celebs = normalize_celebs(raw_celebs)
    faces = normalize_faces(raw_faces)
    duration_ms = _duration_ms(item, faces, celebs)

    result = correlate.correlate(celebs, faces, cfg, video_id=video_id, duration_ms=duration_ms)

    results_key = f"results/{video_id}.json"
    s3.put_object(
        Bucket=cfg.bucket_proc,
        Key=results_key,
        Body=json.dumps(result, ensure_ascii=False).encode("utf-8"),
        ContentType="application/json",
    )

    applied = ddb.update_conditional(
        table,
        video_id,
        "SET #s = :c, durationMs = :d, detectionCount = :dc, actorCount = :ac, "
        "resultsKey = :k, updatedAt = :u",
        "#s = :p",
        names={"#s": "status"},
        values={
            ":c": "COMPLETED",
            ":p": claim.PROCESSING_RESULTS,
            ":d": Decimal(int(duration_ms)),
            ":dc": len(result["detections"]),
            ":ac": len(result["actors"]),
            ":k": results_key,
            ":u": ddb.now_iso(),
        },
    )
    if not applied:
        raise RuntimeError("Status diferente de PROCESSING_RESULTS ao concluir")
    log.info(
        "results_completed", video_id, status="COMPLETED",
        detectionCount=len(result["detections"]), actorCount=len(result["actors"]),
    )
    return result


def is_face_search(msg: Dict[str, Any]) -> bool:
    """True se a notificação é do job opcional de pesquisa facial."""
    head = str(msg.get("JobTag") or "").strip().lower().split(":", 1)[0]
    return head == FACE_SEARCH_TAG or str(msg.get("API") or "") == "StartFaceSearch"


def normalize_face_search(raw_persons: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Converte `Persons` do GetFaceSearch em detecções com os melhores matches da coleção."""
    out = []
    for entry in raw_persons:
        person = entry.get("Person") or {}
        face = person.get("Face") or {}
        box = face.get("BoundingBox") or person.get("BoundingBox")
        if not box:
            continue
        matches = []
        for match in entry.get("FaceMatches") or []:
            external_id = (match.get("Face") or {}).get("ExternalImageId")
            if not external_id:
                continue
            matches.append({
                "celebrityId": external_id,
                "similarity": float(match.get("Similarity", 0.0)),
            })
        matches.sort(key=lambda m: m["similarity"], reverse=True)
        out.append({
            "t": int(entry.get("Timestamp", 0)),
            "personIndex": int(person.get("Index", 0)),
            "box": _box(box),
            "faceConfidence": float(face.get("Confidence", 0.0)),
            "matches": matches,
        })
    return out


def process_face_search(table, rekognition, s3, cfg, video_id: str, msg: Dict[str, Any]) -> str:
    """Trata o job `facesearch` à parte: não usa o claim nem altera `status`/celebDone/faceDone.

    Grava `results/{videoId}.facesearch.json` e registra `faceSearchStatus`
    (`COMPLETED` ou `FAILED`). Erros são relançados para o SNS reentregar.
    """
    item = ddb.get_item(table, video_id)
    job_id = msg.get("JobId")
    if not item or not job_id:
        return claim.Action.IGNORE.value
    known = item.get("faceSearchJobId")
    if known and known != job_id:
        return claim.Action.IGNORE.value  # notificação de outro job

    status = str(msg.get("Status") or "")
    if status == "FAILED":
        new_status, key = "FAILED", None
    elif status == "SUCCEEDED":
        persons = normalize_face_search(collect.get_face_search(rekognition, job_id))
        duration_ms = max([p["t"] for p in persons] + [int(item.get("durationMs") or 0)])
        key = f"results/{video_id}.facesearch.json"
        body = {
            "videoId": video_id,
            "collectionId": cfg_mod.collection_id(),
            "durationMs": duration_ms,
            "detections": persons,
        }
        s3.put_object(
            Bucket=cfg.bucket_proc,
            Key=key,
            Body=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            ContentType="application/json",
        )
        new_status = "COMPLETED"
    else:
        return claim.Action.IGNORE.value

    expr = "SET faceSearchJobId = :j, faceSearchStatus = :s, updatedAt = :u"
    values: Dict[str, Any] = {":j": job_id, ":s": new_status, ":u": ddb.now_iso()}
    if key:
        expr += ", faceSearchKey = :k"
        values[":k"] = key
    ddb.update_conditional(table, video_id, expr, "attribute_exists(videoId)", values=values)
    log.info("face_search_done", video_id, status=new_status)
    return "FACESEARCH_" + new_status


def handle_face_search_message(table, rekognition, s3, cfg, msg: Dict[str, Any]) -> str:
    video_id = video_id_from_key((msg.get("Video") or {}).get("S3ObjectName"))
    if not video_id:
        log.warning("face_search_unresolved", None, jobId=msg.get("JobId"))
        return claim.Action.IGNORE.value
    try:
        return process_face_search(table, rekognition, s3, cfg, video_id, msg)
    except Exception as exc:
        log.error("face_search_failed", video_id, error=type(exc).__name__)
        raise


def handle_message(table, rekognition, s3, cfg, msg: Dict[str, Any]) -> str:
    """Trata uma notificação do Rekognition e retorna a ação aplicada (texto)."""
    if is_face_search(msg):
        return handle_face_search_message(table, rekognition, s3, cfg, msg)
    video_id, tag = resolve_video(table, msg)
    if not video_id or not tag:
        log.warning("results_unresolved", None, jobId=msg.get("JobId"), jobTag=msg.get("JobTag"))
        return claim.Action.IGNORE.value

    status = str(msg.get("Status") or "")
    action = claim.apply_notification(table, video_id, tag, status, msg.get("StatusMessage"))
    log.info("results_notification", video_id, status=status, tag=tag, action=action.value)

    if action is not claim.Action.PROCESS:
        return action.value

    try:
        process_video(table, rekognition, s3, cfg, video_id)
    except Exception as exc:
        log.error("results_failed", video_id, status="ANALYZING", error=type(exc).__name__)
        try:  # reverte para o SNS poder reentregar e um novo claim vencer
            ddb.set_status(
                table, video_id, claim.ANALYZING, expected_status=claim.PROCESSING_RESULTS
            )
        except Exception as revert_exc:  # noqa: BLE001
            log.error("results_revert_failed", video_id, error=type(revert_exc).__name__)
        raise
    return action.value


def lambda_handler(event, context=None, *, table=None, rekognition=None, s3=None, cfg=None):
    """Ponto de entrada. Os parâmetros nomeados permitem injetar stubs nos testes."""
    cfg = cfg or cfg_mod.load()
    table = table or ddb.get_table(cfg.table_name)
    if rekognition is None or s3 is None:
        default_rek, default_s3 = _default_clients(cfg)
        rekognition = rekognition or default_rek
        s3 = s3 or default_s3

    actions = []
    for record in event.get("Records", []):
        msg = parse_message((record.get("Sns") or {}).get("Message"))
        actions.append(handle_message(table, rekognition, s3, cfg, msg))
    return {"actions": actions}
