"""Log estruturado em JSON de uma linha, com `videoId`, para o CloudWatch."""
import json
import sys
from datetime import datetime, timezone
from typing import Any, Optional


def log(event: str, video_id: Optional[str] = None, level: str = "INFO", stream=None, **fields: Any) -> str:
    """Escreve uma linha JSON e a retorna.

    Campos obrigatórios: `ts`, `level`, `event` e `videoId`.
    Os demais campos (ex.: `status`) vêm de `fields`.
    """
    record = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "level": level,
        "event": event,
        "videoId": video_id,
    }
    for key, value in fields.items():
        if key not in record:
            record[key] = value
    line = json.dumps(record, ensure_ascii=False, default=str)
    print(line, file=stream if stream is not None else sys.stdout, flush=True)
    return line


def info(event: str, video_id: Optional[str] = None, **fields: Any) -> str:
    return log(event, video_id, "INFO", **fields)


def warning(event: str, video_id: Optional[str] = None, **fields: Any) -> str:
    return log(event, video_id, "WARNING", **fields)


def error(event: str, video_id: Optional[str] = None, **fields: Any) -> str:
    return log(event, video_id, "ERROR", **fields)
