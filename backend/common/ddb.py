"""Helpers do DynamoDB: leitura, escrita condicional e item CONFIG.

Todas as funções recebem o objeto `table` (boto3 `Table`) para permitir stubs
nos testes. O boto3 só é importado quando `get_table` é chamada.
"""
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from common.config import CONFIG_VIDEO_ID

CONDITIONAL_FAILED = "ConditionalCheckFailedException"


def get_table(table_name: str):
    import boto3  # importação tardia: testes não exigem boto3

    return boto3.resource("dynamodb").Table(table_name)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def is_conditional_failure(exc: BaseException) -> bool:
    """True se a exceção é um ConditionalCheckFailedException do DynamoDB."""
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        return response.get("Error", {}).get("Code") == CONDITIONAL_FAILED
    return False


def get_item(table, video_id: str) -> Optional[Dict[str, Any]]:
    return table.get_item(Key={"videoId": video_id}, ConsistentRead=True).get("Item")


def put_if_absent(table, item: Dict[str, Any]) -> bool:
    """Grava `item` com `attribute_not_exists(videoId)`.

    Retorna True se criou e False se o registro já existia.
    """
    try:
        table.put_item(Item=item, ConditionExpression="attribute_not_exists(videoId)")
        return True
    except Exception as exc:  # noqa: BLE001
        if is_conditional_failure(exc):
            return False
        raise


def update_conditional(
    table,
    video_id: str,
    update_expression: str,
    condition_expression: str,
    names: Optional[Dict[str, str]] = None,
    values: Optional[Dict[str, Any]] = None,
) -> bool:
    """Executa update_item condicional. True se aplicado, False se a condição falhou."""
    kwargs: Dict[str, Any] = {
        "Key": {"videoId": video_id},
        "UpdateExpression": update_expression,
        "ConditionExpression": condition_expression,
    }
    if names:
        kwargs["ExpressionAttributeNames"] = names
    if values:
        kwargs["ExpressionAttributeValues"] = values
    try:
        table.update_item(**kwargs)
        return True
    except Exception as exc:  # noqa: BLE001
        if is_conditional_failure(exc):
            return False
        raise


def set_status(
    table,
    video_id: str,
    status: str,
    reason: Optional[str] = None,
    expected_status: Optional[str] = None,
) -> bool:
    """Atualiza `status` (e `reason`), opcionalmente exigindo o status atual."""
    names = {"#s": "status"}
    values: Dict[str, Any] = {":s": status, ":u": now_iso()}
    expr = "SET #s = :s, updatedAt = :u"
    if reason is not None:
        expr += ", reason = :r"
        values[":r"] = reason
    condition = "attribute_exists(videoId)"
    if expected_status is not None:
        condition = "#s = :e"
        values[":e"] = expected_status
    return update_conditional(table, video_id, expr, condition, names, values)


def uploads_enabled(table) -> bool:
    """Lê o item CONFIG. Sem item ou sem o atributo, uploads ficam habilitados."""
    item = get_item(table, CONFIG_VIDEO_ID)
    if not item or "uploadsEnabled" not in item:
        return True
    return bool(item["uploadsEnabled"])
