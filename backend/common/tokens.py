"""Tokens determinísticos para ClientRequestToken do Rekognition."""
import hashlib

MAX_TOKEN_LENGTH = 64  # limite do ClientRequestToken


def token_for(video_id: str, kind: str) -> str:
    """Retorna sha256(f"{video_id}:{kind}") em hexadecimal, até 64 caracteres.

    Mesmo `video_id` e `kind` sempre geram o mesmo token; entradas diferentes
    geram tokens diferentes.
    """
    digest = hashlib.sha256(f"{video_id}:{kind}".encode("utf-8")).hexdigest()
    return digest[:MAX_TOKEN_LENGTH]
