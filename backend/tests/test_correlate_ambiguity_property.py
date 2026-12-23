"""Teste de propriedade da ambiguidade na correlação (Propriedade 9).

Feature: amazon-rekognition-video, Property 9: Ambiguidade vira não identificado

**Validates: Requirements 5.3**
"""
from hypothesis import HealthCheck, assume, given, settings, strategies as st

from results.correlate import AMBIGUITY_DELTA, DEFAULT_MIN_IOU, correlate, iou

FACE_T = 10_000
FACE_BOX = {"left": 0.2, "top": 0.2, "width": 0.4, "height": 0.4}
TOLERANCE_MS = 500

_shift = st.floats(min_value=-0.08, max_value=0.08, allow_nan=False, allow_infinity=False)
_dt = st.integers(min_value=-TOLERANCE_MS, max_value=TOLERANCE_MS)
_confidence = st.floats(min_value=0.0, max_value=100.0, allow_nan=False, allow_infinity=False)


def _celeb(celeb_id, dx, dy, dt, confidence):
    return {
        "t": FACE_T + dt,
        "box": {
            "left": FACE_BOX["left"] + dx,
            "top": FACE_BOX["top"] + dy,
            "width": FACE_BOX["width"],
            "height": FACE_BOX["height"],
        },
        "id": celeb_id,
        "name": "Nome " + celeb_id,
        "confidence": confidence,
    }


@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.filter_too_much])
@given(
    dx1=_shift, dy1=_shift, dt1=_dt, conf1=_confidence,
    dx2=_shift, dy2=_shift, dt2=_dt, conf2=_confidence,
)
def test_rosto_com_duas_celebridades_proximas_vira_unidentified(
    dx1, dy1, dt1, conf1, dx2, dy2, dt2, conf2
):
    celeb_a = _celeb("celeb-a", dx1, dy1, dt1, conf1)
    celeb_b = _celeb("celeb-b", dx2, dy2, dt2, conf2)
    iou_a = iou(FACE_BOX, celeb_a["box"])
    iou_b = iou(FACE_BOX, celeb_b["box"])

    # Pré-condições: ambas são candidatas e a diferença de IoU é menor que 0,1
    # (com folga para evitar erro de ponto flutuante na fronteira).
    assume(iou_a >= DEFAULT_MIN_IOU and iou_b >= DEFAULT_MIN_IOU)
    assume(abs(iou_a - iou_b) < AMBIGUITY_DELTA - 1e-9)

    faces = [{"t": FACE_T, "box": dict(FACE_BOX), "faceConfidence": 99.0}]
    result = correlate([celeb_a, celeb_b], faces, {"toleranceMs": TOLERANCE_MS})

    da_face = [
        d for d in result["detections"]
        if d["t"] == FACE_T and d["box"] == FACE_BOX
    ]
    assert da_face, "o rosto deve gerar uma Detecção"
    assert all(d["status"] == "unidentified" for d in da_face)
    # Candidatos ambíguos ficam indisponíveis: nenhum ator é gerado a partir deles.
    assert result["actors"] == []


def test_exemplo_ambiguo_e_exemplo_nao_ambiguo():
    faces = [{"t": FACE_T, "box": dict(FACE_BOX), "faceConfidence": 99.0}]

    # Duas celebridades com o mesmo IoU: ambíguo.
    ambiguo = correlate(
        [_celeb("a", 0.0, 0.0, 0, 99.0), _celeb("b", 0.0, 0.0, 0, 98.0)], faces
    )
    assert [d["status"] for d in ambiguo["detections"]] == ["unidentified"]

    # Mesma celebridade duas vezes não é ambiguidade: o rosto é reconhecido.
    mesmo_id = correlate(
        [_celeb("a", 0.0, 0.0, 0, 99.0), _celeb("a", 0.01, 0.0, 0, 95.0)], faces
    )
    assert mesmo_id["detections"][0]["status"] == "recognized"
    assert mesmo_id["detections"][0]["celebrityId"] == "a"

    # Celebridade B com IoU baixo (diferença >= 0,1 e abaixo do mínimo): não é ambígua.
    longe = _celeb("b", 0.3, 0.0, 0, 99.0)
    assert iou(FACE_BOX, longe["box"]) < DEFAULT_MIN_IOU
    nao_ambiguo = correlate([_celeb("a", 0.0, 0.0, 0, 99.0), longe], faces)
    rostos = [d for d in nao_ambiguo["detections"] if d["box"] == FACE_BOX]
    assert rostos[0]["status"] == "recognized"
    assert rostos[0]["celebrityId"] == "a"
