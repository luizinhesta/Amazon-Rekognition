"""Feature: amazon-rekognition-video, Property 10: Estrutura do JSON de resultados.

**Validates: Requirements 5.6, 5.7**
"""
import json

from hypothesis import given, settings, strategies as st

from results.correlate import correlate

# Grade pequena de valores para provocar sobreposição (IoU alto) e empates entre caixas.
_COORDS = st.sampled_from([0.0, 0.1, 0.2, 0.3])
_SIZES = st.sampled_from([0.2, 0.3, 0.4])
_BOX = st.fixed_dictionaries(
    {"left": _COORDS, "top": _COORDS, "width": _SIZES, "height": _SIZES}
)
_TIME = st.integers(min_value=0, max_value=10).map(lambda n: n * 100)
_CONF = st.floats(min_value=0.0, max_value=100.0, allow_nan=False, allow_infinity=False)
_IDS = st.sampled_from(["a1", "b2", "c3", "d4"])

_FACE = st.fixed_dictionaries(
    {"t": _TIME, "box": _BOX, "faceConfidence": _CONF}
)
_CELEB = st.fixed_dictionaries(
    {"t": _TIME, "box": _BOX, "id": _IDS, "confidence": _CONF},
    optional={"faceConfidence": _CONF},
).map(lambda c: {**c, "name": "Nome " + c["id"]})

_CFG = st.one_of(
    st.none(),
    st.fixed_dictionaries(
        {
            "toleranceMs": st.integers(min_value=0, max_value=1000),
            "minConfidence": st.floats(min_value=0.0, max_value=100.0, allow_nan=False),
            "minIou": st.floats(min_value=0.0, max_value=1.0, allow_nan=False),
        }
    ),
)


@settings(max_examples=100, deadline=None)
@given(
    celebs=st.lists(_CELEB, max_size=8),
    faces=st.lists(_FACE, max_size=8),
    cfg=_CFG,
    duration_ms=st.integers(min_value=0, max_value=10**7),
)
def test_estrutura_do_json_de_resultados(celebs, faces, cfg, duration_ms):
    result = correlate(celebs, faces, cfg, video_id="vid-1", duration_ms=duration_ms)

    # Campos de topo.
    assert result["version"] == 1
    assert result["videoId"] == "vid-1"
    assert result["durationMs"] == duration_ms
    assert set(result["params"]) == {"toleranceMs", "minConfidence", "minIou"}

    detections = result["detections"]
    actors = result["actors"]

    # Detecções ordenadas por t (não decrescente).
    times = [d["t"] for d in detections]
    assert times == sorted(times)

    celeb_confs = {}
    for c in celebs:
        celeb_confs.setdefault(c["id"], set()).add(float(c["confidence"]))
    face_confs = {float(f["faceConfidence"]) for f in faces}
    celeb_face_confs = {float(c["faceConfidence"]) for c in celebs if "faceConfidence" in c}

    for d in detections:
        assert {"t", "box", "status", } <= set(d)
        assert set(d["box"]) == {"left", "top", "width", "height"}
        assert d["status"] in ("recognized", "unidentified")
        if d["status"] == "recognized":
            assert {"celebrityId", "name", "identityConfidence"} <= set(d)
            assert d["celebrityId"] in celeb_confs
            # identityConfidence é a confiança da celebridade, não a do rosto.
            assert d["identityConfidence"] in celeb_confs[d["celebrityId"]]
            if "faceConfidence" in d:
                assert d["faceConfidence"] in face_confs | celeb_face_confs
        else:
            assert "identityConfidence" not in d
            assert "celebrityId" not in d
            assert d["faceConfidence"] in face_confs

    # Atores: ids únicos e iguais ao conjunto de ids reconhecidos.
    recognized = [d for d in detections if d["status"] == "recognized"]
    actor_ids = [a["celebrityId"] for a in actors]
    assert len(actor_ids) == len(set(actor_ids))
    assert set(actor_ids) == {d["celebrityId"] for d in recognized}

    for a in actors:
        assert {"celebrityId", "name", "maxConfidence", "firstMs", "lastMs", "bestBox", "bestT"} <= set(a)
        own = [d for d in recognized if d["celebrityId"] == a["celebrityId"]]
        assert a["maxConfidence"] == max(d["identityConfidence"] for d in own)
        assert a["firstMs"] == min(d["t"] for d in own)
        assert a["lastMs"] == max(d["t"] for d in own)
        assert a["firstMs"] <= a["lastMs"]
        assert any(
            d["t"] == a["bestT"]
            and d["box"] == a["bestBox"]
            and d["identityConfidence"] == a["maxConfidence"]
            for d in own
        )

    # Serializável em JSON sem perda.
    assert json.loads(json.dumps(result)) == result
