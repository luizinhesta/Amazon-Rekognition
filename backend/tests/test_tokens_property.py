"""Teste de propriedade dos tokens determinísticos (hypothesis).

Feature: amazon-rekognition-video, Property 4: Tokens determinísticos
"""
from hypothesis import given, settings, strategies as st

from common.tokens import MAX_TOKEN_LENGTH, token_for

# Surrogates não são codificáveis em UTF-8; o videoId real é um UUID/texto válido.
video_ids = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",)), min_size=1, max_size=100
)
kinds = st.sampled_from(["celebrity", "face"])


@settings(max_examples=100)
@given(video_id=video_ids, kind=kinds)
def test_token_deterministico_e_dentro_do_limite(video_id, kind):
    """**Validates: Requirements 3.3, 3.4**"""
    primeiro = token_for(video_id, kind)
    assert token_for(video_id, kind) == primeiro
    assert 0 < len(primeiro) <= MAX_TOKEN_LENGTH


@settings(max_examples=100)
@given(video_id=video_ids)
def test_tokens_diferem_entre_celebrity_e_face(video_id):
    """**Validates: Requirements 3.3, 3.4**"""
    assert token_for(video_id, "celebrity") != token_for(video_id, "face")


@settings(max_examples=100)
@given(a=video_ids, b=video_ids, kind=kinds)
def test_tokens_diferem_entre_video_ids_distintos(a, b, kind):
    """**Validates: Requirements 3.3, 3.4**"""
    if a != b:
        assert token_for(a, kind) != token_for(b, kind)
    else:
        assert token_for(a, kind) == token_for(b, kind)
