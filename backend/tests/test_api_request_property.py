"""Propriedade 12: validação da solicitação de upload (API_Backend).

Para qualquer corpo `{filename, contentType, sizeBytes}` e qualquer `max_bytes`,
`validate_upload_request` rejeita contentType != video/mp4, nome vazio,
tamanho <= 0 ou tamanho > max_bytes, e aceita todo o resto.

**Validates: Requirements 1.9, 11.4**
"""
from hypothesis import given, settings, strategies as st

from api.handler import CONTENT_TYPE_MP4, validate_upload_request

max_bytes_st = st.integers(min_value=1, max_value=10**12)
valid_name_st = st.text(min_size=1, max_size=100).filter(lambda s: s.strip() != "")
empty_name_st = st.one_of(st.just(""), st.text(alphabet=" \t\r\n", max_size=10))
other_type_st = st.one_of(
    st.text(max_size=30).filter(lambda s: s != CONTENT_TYPE_MP4),
    st.sampled_from(["video/quicktime", "VIDEO/MP4", "video/mp4 ", "application/octet-stream", ""]),
    st.none(),
)


def _body(filename, content_type, size):
    return {"filename": filename, "contentType": content_type, "sizeBytes": size}


@settings(max_examples=200)
@given(name=valid_name_st, max_bytes=max_bytes_st, data=st.data())
def test_aceita_solicitacao_valida(name, max_bytes, data):
    size = data.draw(st.integers(min_value=1, max_value=max_bytes))
    ok, err = validate_upload_request(_body(name, CONTENT_TYPE_MP4, size), max_bytes)
    assert ok is True
    assert err is None


@settings(max_examples=200)
@given(name=valid_name_st, ctype=other_type_st, max_bytes=max_bytes_st, data=st.data())
def test_rejeita_content_type_diferente_de_mp4(name, ctype, max_bytes, data):
    size = data.draw(st.integers(min_value=1, max_value=max_bytes))
    ok, err = validate_upload_request(_body(name, ctype, size), max_bytes)
    assert ok is False
    assert err


@settings(max_examples=200)
@given(name=empty_name_st, max_bytes=max_bytes_st, data=st.data())
def test_rejeita_nome_vazio(name, max_bytes, data):
    size = data.draw(st.integers(min_value=1, max_value=max_bytes))
    ok, err = validate_upload_request(_body(name, CONTENT_TYPE_MP4, size), max_bytes)
    assert ok is False
    assert err


@settings(max_examples=200)
@given(
    name=valid_name_st,
    size=st.integers(min_value=-(10**12), max_value=0),
    max_bytes=max_bytes_st,
)
def test_rejeita_tamanho_nao_positivo(name, size, max_bytes):
    ok, err = validate_upload_request(_body(name, CONTENT_TYPE_MP4, size), max_bytes)
    assert ok is False
    assert err


@settings(max_examples=200)
@given(name=valid_name_st, max_bytes=max_bytes_st, extra=st.integers(min_value=1, max_value=10**12))
def test_rejeita_tamanho_acima_do_maximo(name, max_bytes, extra):
    ok, err = validate_upload_request(_body(name, CONTENT_TYPE_MP4, max_bytes + extra), max_bytes)
    assert ok is False
    assert err


@settings(max_examples=100)
@given(name=valid_name_st, max_bytes=max_bytes_st)
def test_limites_exatos(name, max_bytes):
    assert validate_upload_request(_body(name, CONTENT_TYPE_MP4, 1), max_bytes) == (True, None)
    assert validate_upload_request(_body(name, CONTENT_TYPE_MP4, max_bytes), max_bytes) == (True, None)
    assert validate_upload_request(_body(name, CONTENT_TYPE_MP4, 0), max_bytes)[0] is False
    assert validate_upload_request(_body(name, CONTENT_TYPE_MP4, max_bytes + 1), max_bytes)[0] is False
