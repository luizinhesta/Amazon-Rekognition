"""Teste de propriedade da decisão de validação (rules.validate).

Feature: amazon-rekognition-video, Property 3: Decisão de validação

**Validates: Requirements 2.2, 2.4**
"""
from types import SimpleNamespace

from hypothesis import given, settings, strategies as st

from validator import rules

CODECS = st.one_of(
    st.sampled_from(["avc1", "avc3", "hvc1", "hev1", "mp4v", "vp09", "av01"]),
    st.text(min_size=0, max_size=4),
    st.none(),
)
LIMITS_BYTES = st.integers(min_value=1, max_value=10**10)
LIMITS_SECONDS = st.integers(min_value=1, max_value=36000)


@st.composite
def cenarios(draw):
    max_bytes = draw(LIMITS_BYTES)
    max_seconds = draw(LIMITS_SECONDS)
    # Valores próximos dos limites exercitam as fronteiras (<= e >).
    size = draw(
        st.one_of(
            st.integers(min_value=0, max_value=max_bytes * 2),
            st.sampled_from([max_bytes - 1, max_bytes, max_bytes + 1]),
        )
    )
    limit_ms = max_seconds * 1000
    duration_ms = draw(
        st.one_of(
            st.integers(min_value=0, max_value=limit_ms * 2),
            st.sampled_from([limit_ms - 1, limit_ms, limit_ms + 1]),
        )
    )
    codec = draw(CODECS)
    as_dict = draw(st.booleans())
    return size, duration_ms, codec, max_bytes, max_seconds, as_dict


def _info(duration_ms, codec, as_dict):
    campos = {"brand_ok": True, "duration_ms": duration_ms, "video_codec": codec}
    return campos if as_dict else SimpleNamespace(**campos)


@settings(max_examples=200)
@given(cenarios())
def test_validate_aprova_se_e_somente_se_dentro_dos_limites(cenario):
    size, duration_ms, codec, max_bytes, max_seconds, as_dict = cenario
    ok, reason = rules.validate(
        size, _info(duration_ms, codec, as_dict), max_bytes, max_seconds
    )

    esperado = (
        size <= max_bytes
        and duration_ms <= max_seconds * 1000
        and codec in ("avc1", "avc3")
    )
    assert ok is esperado
    if ok:
        assert reason is None
    else:
        assert reason in rules.REASONS


@settings(max_examples=100)
@given(cenarios())
def test_validate_motivo_segue_a_ordem_de_avaliacao(cenario):
    size, duration_ms, codec, max_bytes, max_seconds, as_dict = cenario
    ok, reason = rules.validate(
        size, _info(duration_ms, codec, as_dict), max_bytes, max_seconds
    )

    if size > max_bytes:
        assert (ok, reason) == (False, rules.FILE_TOO_LARGE)
    elif codec not in ("avc1", "avc3"):
        assert (ok, reason) == (False, rules.CODEC_NOT_H264)
    elif duration_ms > max_seconds * 1000:
        assert (ok, reason) == (False, rules.DURATION_EXCEEDED)
    else:
        assert (ok, reason) == (True, None)


def test_validate_rejeita_arquivo_que_nao_e_mp4():
    # Exemplos: sem informações, marca inválida ou duração ausente.
    assert rules.validate(10, None, 100, 60) == (False, rules.NOT_MP4)
    sem_marca = {"brand_ok": False, "duration_ms": 1000, "video_codec": "avc1"}
    assert rules.validate(10, sem_marca, 100, 60) == (False, rules.NOT_MP4)
    sem_duracao = {"brand_ok": True, "duration_ms": None, "video_codec": "avc1"}
    assert rules.validate(10, sem_duracao, 100, 60) == (False, rules.NOT_MP4)
