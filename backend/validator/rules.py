"""Regras puras de validação do vídeo enviado (sem acesso à AWS)."""

FILE_TOO_LARGE = "FILE_TOO_LARGE"
NOT_MP4 = "NOT_MP4"
CODEC_NOT_H264 = "CODEC_NOT_H264"
DURATION_EXCEEDED = "DURATION_EXCEEDED"
UPLOADS_DISABLED = "UPLOADS_DISABLED"

REASONS = (
    FILE_TOO_LARGE,
    NOT_MP4,
    CODEC_NOT_H264,
    DURATION_EXCEEDED,
    UPLOADS_DISABLED,
)

H264_CODECS = ("avc1", "avc3")


def _get(info, name):
    """Lê um campo de `info`, que pode ser objeto (Mp4Info) ou dict."""
    if info is None:
        return None
    if isinstance(info, dict):
        return info.get(name)
    return getattr(info, name, None)


def validate(size, info, max_bytes, max_seconds):
    """Decide se o vídeo pode ser analisado.

    Retorna (True, None) quando aprovado, ou (False, motivo) com um dos
    motivos padronizados. Ordem de avaliação: tamanho, formato MP4,
    codec H.264 e duração.
    """
    if size is None or size > max_bytes:
        return False, FILE_TOO_LARGE

    duration_ms = _get(info, "duration_ms")
    if not _get(info, "brand_ok") or duration_ms is None:
        return False, NOT_MP4

    if _get(info, "video_codec") not in H264_CODECS:
        return False, CODEC_NOT_H264

    if duration_ms > max_seconds * 1000:
        return False, DURATION_EXCEEDED

    return True, None
