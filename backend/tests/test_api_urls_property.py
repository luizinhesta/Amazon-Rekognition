"""Teste de propriedade de `build_urls` (API_Backend).

Propriedade: URLs pré-assinadas só existem para vídeos COMPLETED e a validade
nunca excede 3600 s.

**Validates: Requirements 4.1, 6.5**
"""
from hypothesis import given, settings, strategies as st

from api.handler import COMPLETED, build_urls

VIDEO_IDS = st.uuids().map(lambda u: u.hex)
OTHER_STATUSES = st.one_of(
    st.sampled_from(["UPLOADED", "VALIDATING", "PROCESSING", "FAILED", "REJECTED", "completed", ""]),
    st.text(max_size=20).filter(lambda s: s != COMPLETED),
    st.none(),
)
EXPIRES = st.integers(min_value=-10_000, max_value=10_000_000)


def _recorder():
    calls = []

    def presigner(key, ttl):
        calls.append((key, ttl))
        return f"https://exemplo/{key}?ttl={ttl}"

    return calls, presigner


@settings(max_examples=100, deadline=None)
@given(video_id=VIDEO_IDS, status=OTHER_STATUSES, expires=EXPIRES)
def test_sem_urls_quando_nao_completed(video_id, status, expires):
    calls, presigner = _recorder()
    item = {"videoId": video_id, "status": status}
    assert build_urls(item, presigner, expires) == {}
    assert calls == []


@settings(max_examples=100, deadline=None)
@given(video_id=VIDEO_IDS, expires=EXPIRES)
def test_urls_completed_validade_no_maximo_3600(video_id, expires):
    calls, presigner = _recorder()
    urls = build_urls({"videoId": video_id, "status": COMPLETED}, presigner, expires)
    assert set(urls) == {"videoUrl", "resultsUrl"}
    assert [k for k, _ in calls] == [f"uploads/{video_id}.mp4", f"results/{video_id}.json"]
    for _, ttl in calls:
        assert 1 <= ttl <= 3600


@settings(max_examples=50, deadline=None)
@given(video_id=VIDEO_IDS)
def test_validade_padrao_e_3600(video_id):
    calls, presigner = _recorder()
    build_urls({"videoId": video_id, "status": COMPLETED}, presigner)
    assert all(ttl == 3600 for _, ttl in calls)


def test_item_vazio_ou_none_sem_urls():
    _, presigner = _recorder()
    assert build_urls({}, presigner) == {}
    assert build_urls(None, presigner) == {}
