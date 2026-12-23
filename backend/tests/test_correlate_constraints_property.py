"""Feature: amazon-rekognition-video, Property 8: Restrições da associação

**Validates: Requirements 5.1, 5.2, 5.4, 5.5**

Convenções para rastrear cada detecção até a entrada:
- cada rosto tem `faceConfidence` = seu índice na lista (único);
- cada registro de celebridade tem `name` = "n<índice>" (único) e NÃO tem `faceConfidence`.
Assim, detecções com `faceConfidence` vêm de um rosto (reconhecidas ou não) e
detecções reconhecidas sem `faceConfidence` vêm apenas de um registro de celebridade.
"""
from hypothesis import given, settings, strategies as st

from results.correlate import AMBIGUITY_DELTA, correlate, iou

DEFAULT_MIN_IOU = 0.3
DEFAULT_MIN_CONFIDENCE = 90.0
DEFAULT_TOLERANCE_MS = 500


@st.composite
def boxes(draw):
    # Grade pequena para gerar sobreposições frequentes entre rostos e celebridades.
    return {
        "left": draw(st.integers(0, 10)) / 20,
        "top": draw(st.integers(0, 10)) / 20,
        "width": draw(st.integers(2, 10)) / 20,
        "height": draw(st.integers(2, 10)) / 20,
    }


times = st.integers(0, 2000).map(lambda v: v * 1)


@st.composite
def scenarios(draw):
    n_faces = draw(st.integers(0, 6))
    n_celebs = draw(st.integers(0, 6))
    faces = [
        {"t": draw(times), "box": draw(boxes()), "faceConfidence": float(i)}
        for i in range(n_faces)
    ]
    celebs = [
        {
            "t": draw(times),
            "box": draw(boxes()),
            "id": draw(st.sampled_from(["a", "b", "c"])),
            "name": f"n{i}",
            "confidence": float(draw(st.integers(0, 100))),
        }
        for i in range(n_celebs)
    ]
    use_default = draw(st.booleans())
    if use_default:
        cfg = None
        tol, min_conf, min_iou = DEFAULT_TOLERANCE_MS, DEFAULT_MIN_CONFIDENCE, DEFAULT_MIN_IOU
    else:
        tol = draw(st.integers(0, 1000))
        min_conf = float(draw(st.integers(0, 100)))
        min_iou = draw(st.sampled_from([0.3, 0.4, 0.5]))
        cfg = {"toleranceMs": tol, "minConfidence": min_conf, "minIou": min_iou}
    return faces, celebs, cfg, tol, min_conf, min_iou


def _candidates(face, celebs, tol, min_iou):
    """Índices de celebridades com tempo e IoU válidos para o rosto (sem filtro de confiança)."""
    out = []
    for ci, celeb in enumerate(celebs):
        if abs(face["t"] - celeb["t"]) <= tol:
            value = iou(face["box"], celeb["box"])
            if value >= min_iou:
                out.append((value, ci))
    return out


def _is_ambiguous(cands, celebs):
    if not cands:
        return False
    best = max(v for v, _ in cands)
    near_ids = {celebs[ci]["id"] for v, ci in cands if best - v < AMBIGUITY_DELTA}
    return len(near_ids) > 1


@settings(max_examples=200, deadline=None)
@given(scenarios())
def test_restricoes_da_associacao(scenario):
    faces, celebs, cfg, tol, min_conf, min_iou = scenario
    result = correlate(celebs, faces, cfg)
    detections = result["detections"]

    face_derived = [d for d in detections if "faceConfidence" in d]
    celeb_only = [d for d in detections if "faceConfidence" not in d]

    # Cada rosto aparece em exatamente uma detecção.
    face_idx = sorted(int(d["faceConfidence"]) for d in face_derived)
    assert face_idx == list(range(len(faces)))

    # Detecções só de celebridade são sempre reconhecidas.
    assert all(d["status"] == "recognized" for d in celeb_only)

    # Cada registro de celebridade aparece em no máximo uma detecção.
    names = [d["name"] for d in detections if d["status"] == "recognized"]
    assert len(names) == len(set(names))

    used_celebs = set()
    for d in face_derived:
        face = faces[int(d["faceConfidence"])]
        assert d["t"] == face["t"]
        assert d["box"] == face["box"]
        if d["status"] == "unidentified":
            assert "identityConfidence" not in d
            continue
        # Reconhecida por associação: tempo, IoU e confiança respeitam as restrições.
        ci = int(d["name"][1:])
        celeb = celebs[ci]
        used_celebs.add(ci)
        assert d["celebrityId"] == celeb["id"]
        assert abs(face["t"] - celeb["t"]) <= tol
        assert iou(face["box"], celeb["box"]) >= min_iou
        assert celeb["confidence"] >= min_conf
        assert d["identityConfidence"] == celeb["confidence"]

    # Registros só de celebridade não reutilizam celebridades já associadas a um rosto.
    for d in celeb_only:
        ci = int(d["name"][1:])
        assert ci not in used_celebs
        assert celebs[ci]["confidence"] >= min_conf

    # Rosto sem associação válida disponível aparece como unidentified:
    # se o rosto não é ambíguo e tem candidato elegível que ninguém usou, a atribuição gulosa
    # o teria associado, a menos que o candidato esteja indisponível por ambiguidade de outro rosto.
    unavailable = set()
    for face in faces:
        cands = _candidates(face, celebs, tol, min_iou)
        if _is_ambiguous(cands, celebs):
            unavailable.update(ci for _, ci in cands)

    status_by_face = {int(d["faceConfidence"]): d["status"] for d in face_derived}
    for fi, face in enumerate(faces):
        cands = _candidates(face, celebs, tol, min_iou)
        if status_by_face[fi] == "recognized":
            continue
        if _is_ambiguous(cands, celebs):
            continue
        for _, ci in cands:
            if celebs[ci]["confidence"] >= min_conf and ci not in unavailable:
                # Só pode estar livre se já foi usado por outro rosto.
                assert ci in used_celebs
