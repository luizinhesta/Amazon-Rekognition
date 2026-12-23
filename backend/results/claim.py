"""Claim de processamento da Lambda_Resultados.

`apply_notification` aplica uma notificação SNS do Rekognition ao registro do
vídeo usando somente atualizações condicionais. Assim, notificações repetidas
ou fora de ordem nunca fazem mais de uma invocação seguir para o processamento.
"""
from enum import Enum
from typing import Optional

from common import ddb

ANALYZING = "ANALYZING"
VALIDATING = "VALIDATING"
PROCESSING_RESULTS = "PROCESSING_RESULTS"
FAILED = "FAILED"

# JobTag -> atributo booleano de conclusão na Tabela_Status
TAG_TO_FLAG = {"celebrity": "celebDone", "face": "faceDone"}

DEFAULT_FAIL_REASON = "REKOGNITION_JOB_FAILED"


class Action(str, Enum):
    IGNORE = "IGNORE"    # nada a fazer (duplicada, tardia ou registro inexistente)
    FAIL = "FAIL"        # vídeo marcado como FAILED
    WAIT = "WAIT"        # falta o outro job
    PROCESS = "PROCESS"  # esta invocação venceu o claim e deve processar


def apply_notification(
    table,
    video_id: str,
    tag: str,
    status: str,
    message: Optional[str] = None,
) -> Action:
    """Aplica a notificação e retorna a ação que a Lambda deve executar.

    - `FAILED`: grava `FAILED` (somente se o vídeo ainda está em VALIDATING/ANALYZING).
    - `SUCCEEDED`: marca `celebDone`/`faceDone` de forma condicional. Quando os dois
      são verdadeiros e o status é ANALYZING, faz o claim para PROCESSING_RESULTS
      com condição `status = ANALYZING`.
    - Vídeo inexistente, em PROCESSING_RESULTS, COMPLETED, FAILED ou REJECTED: IGNORE.
    """
    item = ddb.get_item(table, video_id)
    if not item or item.get("status") not in (VALIDATING, ANALYZING):
        return Action.IGNORE  # Req. 4.8 (e registro inexistente)

    if status == "FAILED":
        reason = (message or DEFAULT_FAIL_REASON)[:500]
        applied = _fail(table, video_id, reason)
        return Action.FAIL if applied else Action.IGNORE

    if status != "SUCCEEDED":
        return Action.IGNORE

    flag = TAG_TO_FLAG.get(tag)
    if flag is None:
        return Action.IGNORE

    # Req. 4.2: marca o job como concluído (idempotente) enquanto o vídeo está em análise.
    applied = ddb.update_conditional(
        table,
        video_id,
        "SET #f = :t, updatedAt = :u",
        "#s IN (:v, :a)",
        names={"#f": flag, "#s": "status"},
        values={":t": True, ":u": ddb.now_iso(), ":v": VALIDATING, ":a": ANALYZING},
    )
    if not applied:
        return Action.IGNORE

    current = ddb.get_item(table, video_id) or {}
    if not (current.get("celebDone") and current.get("faceDone")):
        return Action.WAIT
    if current.get("status") != ANALYZING:
        return Action.WAIT  # ainda VALIDATING: a transição para ANALYZING ocorrerá depois

    # Req. 4.4: claim único.
    won = ddb.update_conditional(
        table,
        video_id,
        "SET #s = :p, updatedAt = :u",
        "#s = :a AND celebDone = :t AND faceDone = :t",
        names={"#s": "status"},
        values={":p": PROCESSING_RESULTS, ":a": ANALYZING, ":t": True, ":u": ddb.now_iso()},
    )
    return Action.PROCESS if won else Action.IGNORE


def _fail(table, video_id: str, reason: str) -> bool:
    return ddb.update_conditional(
        table,
        video_id,
        "SET #s = :f, reason = :r, updatedAt = :u",
        "#s IN (:v, :a)",
        names={"#s": "status"},
        values={":f": FAILED, ":r": reason, ":u": ddb.now_iso(), ":v": VALIDATING, ":a": ANALYZING},
    )
