"""Property 2: Round trip do parser MP4.

Gera MP4s sintéticos (ftyp, moov/mvhd v0 e v1, moov no início ou no fim,
mdat de 32 ou 64 bits, stsd avc1/avc3) e verifica que ``inspect`` recupera
brand, duração e codec.

**Validates: Requirements 2.3, 2.4**
"""

from __future__ import annotations

import struct

from hypothesis import given, settings, strategies as st

from validator.mp4 import inspect


# ---------------------------------------------------------------- construtores

def box(btype: bytes, payload: bytes, large: bool = False) -> bytes:
    if large:
        return struct.pack(">I4sQ", 1, btype, 16 + len(payload)) + payload
    return struct.pack(">I4s", 8 + len(payload), btype) + payload


def ftyp_box(brand: bytes) -> bytes:
    return box(b"ftyp", brand + struct.pack(">I", 0) + b"isom" + b"avc1")


def mvhd_box(version: int, timescale: int, duration: int) -> bytes:
    if version == 1:
        head = struct.pack(">B3xQQIQ", 1, 0, 0, timescale, duration)
    else:
        head = struct.pack(">B3xIIII", 0, 0, 0, timescale, duration)
    # rate, volume, reservados, matriz, pre_defined, next_track_id
    return box(b"mvhd", head + b"\x00" * 80)


def hdlr_box(handler: bytes) -> bytes:
    return box(b"hdlr", struct.pack(">B3xI4s", 0, 0, handler) + b"\x00" * 12 + b"h\x00")


def stsd_box(codec: bytes) -> bytes:
    entry = box(codec, b"\x00" * 78)
    return box(b"stsd", struct.pack(">B3xI", 0, 1) + entry)


def trak_box(handler: bytes, codec: bytes) -> bytes:
    stbl = box(b"stbl", stsd_box(codec))
    minf = box(b"minf", stbl)
    mdhd = box(b"mdhd", b"\x00" * 24)
    mdia = box(b"mdia", mdhd + hdlr_box(handler) + minf)
    tkhd = box(b"tkhd", b"\x00" * 84)
    return box(b"trak", tkhd + mdia)


def build_mp4(
    *,
    brand: bytes,
    version: int,
    timescale: int,
    duration: int,
    codec: bytes,
    moov_at_end: bool,
    large_mdat: bool,
    audio_first: bool,
    mdat_payload: bytes,
) -> bytes:
    traks = trak_box(b"vide", codec)
    if audio_first:
        traks = trak_box(b"soun", b"mp4a") + traks
    moov = box(b"moov", mvhd_box(version, timescale, duration) + traks)
    mdat = box(b"mdat", mdat_payload, large=large_mdat)
    ftyp = ftyp_box(brand)
    return ftyp + (mdat + moov if moov_at_end else moov + mdat)


def reader(data: bytes):
    return lambda offset, length: data[offset:offset + length]


# ------------------------------------------------------------------ estratégias

@st.composite
def mp4_specs(draw):
    version = draw(st.sampled_from([0, 1]))
    max_duration = (2**32 - 1) if version == 0 else (2**40)
    return dict(
        brand=draw(st.sampled_from([b"isom", b"mp42", b"M4V ", b"qt  "])),
        version=version,
        timescale=draw(st.integers(min_value=1, max_value=2**31)),
        duration=draw(st.integers(min_value=0, max_value=max_duration)),
        codec=draw(st.sampled_from([b"avc1", b"avc3"])),
        moov_at_end=draw(st.booleans()),
        large_mdat=draw(st.booleans()),
        audio_first=draw(st.booleans()),
        mdat_payload=draw(st.binary(max_size=512)),
    )


# ------------------------------------------------------------------------ testes

@settings(max_examples=200, deadline=None)
@given(spec=mp4_specs())
def test_round_trip_mp4(spec):
    data = build_mp4(**spec)
    info = inspect(reader(data), len(data))

    expected_ms = spec["duration"] * 1000 / spec["timescale"]
    assert info.brand_ok is True
    assert info.video_codec == spec["codec"].decode("ascii")
    assert info.duration_ms is not None
    assert abs(info.duration_ms - expected_ms) <= 1


@settings(max_examples=100, deadline=None)
@given(spec=mp4_specs(), cut=st.integers(min_value=0, max_value=10_000))
def test_arquivo_truncado_nao_lanca_excecao(spec, cut):
    data = build_mp4(**spec)
    data = data[: cut % (len(data) + 1)]
    info = inspect(reader(data), len(data))
    assert info.brand_ok in (True, False)


def test_sem_ftyp_nao_tem_brand():
    data = box(b"moov", mvhd_box(0, 1000, 5000) + trak_box(b"vide", b"avc1"))
    info = inspect(reader(data), len(data))
    assert info.brand_ok is False
