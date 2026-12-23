"""Inspeção mínima de arquivos MP4 sem dependências externas.

``inspect(read_range, size)`` percorre as caixas (boxes) do arquivo usando
leituras parciais e devolve ``Mp4Info``:

* ``brand_ok``: existe uma caixa ``ftyp`` válida;
* ``duration_ms``: duração de ``moov/mvhd`` em milissegundos (versões 0 e 1);
* ``video_codec``: tipo da primeira entrada de ``stsd`` da faixa de vídeo
  (por exemplo ``avc1`` ou ``avc3``).

``read_range(offset, length) -> bytes`` lê até ``length`` bytes a partir de
``offset``. Em produção é um ``get_object`` com ``Range``; pode devolver menos
bytes perto do fim do arquivo.

Como as caixas de nível superior são percorridas apenas pelos cabeçalhos
(pulando ``mdat``), o ``moov`` é encontrado mesmo quando está no fim do arquivo.
A função nunca lança exceção por conteúdo malformado: devolve o que conseguiu ler.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Callable, Optional

MAX_MOOV_BYTES = 16 * 1024 * 1024  # limite de leitura para o moov (16 MiB)
MAX_TOP_LEVEL_BOXES = 10_000  # proteção contra arquivos malformados

ReadRange = Callable[[int, int], bytes]


@dataclass(frozen=True)
class Mp4Info:
    brand_ok: bool = False
    duration_ms: Optional[int] = None
    video_codec: Optional[str] = None


def _read_header(data_len: int, buf: bytes, pos: int, end: int):
    """Interpreta o cabeçalho de caixa em ``buf[pos:]``.

    Retorna ``(tipo, tamanho_total, tamanho_cabecalho)`` ou ``None`` se inválido.
    ``size == 0`` significa "até o fim do contêiner"; ``size == 1`` usa 64 bits.
    """
    if pos + 8 > data_len:
        return None
    size, btype = struct.unpack_from(">I4s", buf, pos)
    header = 8
    if size == 1:
        if pos + 16 > data_len:
            return None
        (size,) = struct.unpack_from(">Q", buf, pos + 8)
        header = 16
    elif size == 0:
        size = end - pos
    if size < header or pos + size > end:
        return None
    return btype, size, header


def _iter_boxes(buf: bytes, start: int, end: int):
    """Itera caixas em memória dentro de ``buf[start:end]``: (tipo, ini, fim)."""
    pos = start
    n = len(buf)
    while pos < end:
        h = _read_header(n, buf, pos, end)
        if h is None:
            return
        btype, size, header = h
        yield btype, pos + header, pos + size
        pos += size


def _find(buf: bytes, start: int, end: int, wanted: bytes):
    for btype, s, e in _iter_boxes(buf, start, end):
        if btype == wanted:
            return s, e
    return None


def _parse_mvhd(buf: bytes, s: int, e: int) -> Optional[int]:
    if e - s < 4:
        return None
    version = buf[s]
    try:
        if version == 1:
            if e - s < 32:
                return None
            timescale, duration = struct.unpack_from(">IQ", buf, s + 20)
        else:
            if e - s < 20:
                return None
            timescale, duration = struct.unpack_from(">II", buf, s + 12)
    except struct.error:
        return None
    if timescale == 0:
        return None
    return int(round(duration * 1000 / timescale))


def _video_codec_of_trak(buf: bytes, s: int, e: int) -> Optional[str]:
    mdia = _find(buf, s, e, b"mdia")
    if mdia is None:
        return None
    hdlr = _find(buf, mdia[0], mdia[1], b"hdlr")
    if hdlr is not None:
        # versão/flags (4) + pre_defined (4) + handler_type (4)
        if hdlr[1] - hdlr[0] >= 12 and buf[hdlr[0] + 8:hdlr[0] + 12] != b"vide":
            return None
    minf = _find(buf, mdia[0], mdia[1], b"minf")
    if minf is None:
        return None
    stbl = _find(buf, minf[0], minf[1], b"stbl")
    if stbl is None:
        return None
    stsd = _find(buf, stbl[0], stbl[1], b"stsd")
    if stsd is None:
        return None
    # versão/flags (4) + entry_count (4) + primeira entrada: size (4) + type (4)
    if stsd[1] - stsd[0] < 16:
        return None
    (count,) = struct.unpack_from(">I", buf, stsd[0] + 4)
    if count < 1:
        return None
    return buf[stsd[0] + 12:stsd[0] + 16].decode("latin-1")


def _parse_moov(buf: bytes) -> tuple[Optional[int], Optional[str]]:
    """``buf`` contém somente o conteúdo (payload) do moov."""
    duration_ms: Optional[int] = None
    codec: Optional[str] = None
    for btype, s, e in _iter_boxes(buf, 0, len(buf)):
        if btype == b"mvhd" and duration_ms is None:
            duration_ms = _parse_mvhd(buf, s, e)
        elif btype == b"trak" and codec is None:
            codec = _video_codec_of_trak(buf, s, e)
    return duration_ms, codec


def inspect(read_range: ReadRange, size: int) -> Mp4Info:
    """Inspeciona um MP4 de ``size`` bytes lendo apenas o necessário."""
    brand_ok = False
    duration_ms: Optional[int] = None
    codec: Optional[str] = None

    moov_seen = False
    pos = 0
    for _ in range(MAX_TOP_LEVEL_BOXES):
        if pos + 8 > size:
            break
        head = read_range(pos, 16)
        h = _read_header(len(head), head, 0, size - pos)
        if h is None:
            break
        btype, box_size, header = h

        if btype == b"ftyp":
            # ftyp precisa ter ao menos major brand (4) + minor version (4)
            if box_size - header >= 8:
                brand_ok = True
        elif btype == b"moov" and not moov_seen:
            moov_seen = True
            payload = box_size - header
            if payload <= MAX_MOOV_BYTES:
                data = read_range(pos + header, payload)
                if len(data) == payload:
                    duration_ms, codec = _parse_moov(data)
        pos += box_size

        if brand_ok and moov_seen:
            break

    return Mp4Info(brand_ok=brand_ok, duration_ms=duration_ms, video_codec=codec)
