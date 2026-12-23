"""Correlacionador entre rostos (Face Detection) e celebridades (Celebrity Recognition).

Função pura: não acessa AWS nem o relógio. Implementa o algoritmo do design.md:

1. Candidatos: pares (rosto, celebridade) com |t_f - t_c| <= toleranceMs e IoU >= minIou.
2. Ambiguidade: rosto com candidatos de celebrityId distintos cujo IoU difere do melhor
   em menos de AMBIGUITY_DELTA vira `unidentified`; seus candidatos ficam indisponíveis.
3. Atribuição gulosa um-para-um por IoU decrescente; pares com confiança < minConfidence
   não são atribuídos.
4. Rostos sem par viram `unidentified`. Celebridades sem rosto (e com confiança >= mínima)
   geram `recognized` com a própria caixa.
5. Saída ordenada por `t`.

Entradas:
    faces:  [{"t", "box", "faceConfidence"}]
    celebs: [{"t", "box", "id", "name", "confidence"}]  (opcional: "faceConfidence")
    box:    {"left", "top", "width", "height"} normalizados.
"""
from typing import Any, Dict, List, Mapping, Optional, Tuple

VERSION = 1
DEFAULT_TOLERANCE_MS = 500
DEFAULT_MIN_CONFIDENCE = 90.0
DEFAULT_MIN_IOU = 0.3
AMBIGUITY_DELTA = 0.1


def iou(a: Mapping[str, float], b: Mapping[str, float]) -> float:
    """Interseção sobre união de duas caixas normalizadas. Retorna 0.0 se não houver área."""
    al, at = float(a["left"]), float(a["top"])
    bl, bt = float(b["left"]), float(b["top"])
    ar, ab = al + float(a["width"]), at + float(a["height"])
    br, bb = bl + float(b["width"]), bt + float(b["height"])
    iw = min(ar, br) - max(al, bl)
    ih = min(ab, bb) - max(at, bt)
    if iw <= 0 or ih <= 0:
        return 0.0
    inter = iw * ih
    area_a = max(float(a["width"]), 0.0) * max(float(a["height"]), 0.0)
    area_b = max(float(b["width"]), 0.0) * max(float(b["height"]), 0.0)
    union = area_a + area_b - inter
    if union <= 0:
        return 0.0
    return inter / union


def _param(cfg: Any, camel: str, snake: str, default: Any) -> Any:
    """Lê um parâmetro de um dict (camelCase ou snake_case) ou de um objeto (ex.: common.config.Config)."""
    if cfg is None:
        return default
    if isinstance(cfg, Mapping):
        if camel in cfg:
            return cfg[camel]
        return cfg.get(snake, default)
    return getattr(cfg, snake, default)


def _box(box: Mapping[str, float]) -> Dict[str, float]:
    return {
        "left": float(box["left"]),
        "top": float(box["top"]),
        "width": float(box["width"]),
        "height": float(box["height"]),
    }


def _candidates(faces, celebs, tolerance_ms: float, min_iou: float) -> Dict[int, List[Tuple[float, int]]]:
    """Mapa índice do rosto -> lista de (iou, índice da celebridade)."""
    result: Dict[int, List[Tuple[float, int]]] = {}
    for fi, face in enumerate(faces):
        for ci, celeb in enumerate(celebs):
            if abs(face["t"] - celeb["t"]) > tolerance_ms:
                continue
            value = iou(face["box"], celeb["box"])
            if value >= min_iou:
                result.setdefault(fi, []).append((value, ci))
    return result


def _is_ambiguous(cands: List[Tuple[float, int]], celebs) -> bool:
    best_iou, best_ci = max(cands, key=lambda c: (c[0], -c[1]))
    best_id = celebs[best_ci]["id"]
    for value, ci in cands:
        if celebs[ci]["id"] != best_id and (best_iou - value) < AMBIGUITY_DELTA:
            return True
    return False


def _build_actors(detections: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    actors: Dict[str, Dict[str, Any]] = {}
    for det in detections:  # já ordenadas por t
        if det["status"] != "recognized":
            continue
        cid = det["celebrityId"]
        conf = det["identityConfidence"]
        actor = actors.get(cid)
        if actor is None:
            actors[cid] = {
                "celebrityId": cid,
                "name": det["name"],
                "maxConfidence": conf,
                "firstMs": det["t"],
                "lastMs": det["t"],
                "bestBox": dict(det["box"]),
                "bestT": det["t"],
            }
            continue
        actor["firstMs"] = min(actor["firstMs"], det["t"])
        actor["lastMs"] = max(actor["lastMs"], det["t"])
        if conf > actor["maxConfidence"]:
            actor["maxConfidence"] = conf
            actor["name"] = det["name"]
            actor["bestBox"] = dict(det["box"])
            actor["bestT"] = det["t"]
    return sorted(actors.values(), key=lambda a: (a["firstMs"], a["celebrityId"]))


def correlate(
    celebs: List[Mapping[str, Any]],
    faces: List[Mapping[str, Any]],
    cfg: Any = None,
    video_id: str = "",
    duration_ms: int = 0,
) -> Dict[str, Any]:
    """Correlaciona rostos e celebridades e devolve o dicionário de `results/{videoId}.json`."""
    tolerance_ms = _param(cfg, "toleranceMs", "tolerance_ms", DEFAULT_TOLERANCE_MS)
    min_confidence = float(_param(cfg, "minConfidence", "min_confidence", DEFAULT_MIN_CONFIDENCE))
    min_iou = float(_param(cfg, "minIou", "min_iou", DEFAULT_MIN_IOU))

    candidates = _candidates(faces, celebs, tolerance_ms, min_iou)

    # Passo 2: ambiguidade. Os candidatos do rosto ambíguo ficam indisponíveis.
    ambiguous_faces = set()
    unavailable_celebs = set()
    for fi, cands in candidates.items():
        if _is_ambiguous(cands, celebs):
            ambiguous_faces.add(fi)
            unavailable_celebs.update(ci for _, ci in cands)

    # Passo 3: atribuição gulosa por IoU decrescente (desempate determinístico por índices).
    pairs = [
        (value, fi, ci)
        for fi, cands in candidates.items()
        if fi not in ambiguous_faces
        for value, ci in cands
        if ci not in unavailable_celebs and float(celebs[ci]["confidence"]) >= min_confidence
    ]
    pairs.sort(key=lambda p: (-p[0], p[1], p[2]))
    face_to_celeb: Dict[int, int] = {}
    used_celebs = set()
    for _, fi, ci in pairs:
        if fi in face_to_celeb or ci in used_celebs:
            continue
        face_to_celeb[fi] = ci
        used_celebs.add(ci)

    detections: List[Dict[str, Any]] = []

    # Passo 4a: um item por rosto.
    for fi, face in enumerate(faces):
        ci = face_to_celeb.get(fi)
        if ci is None:
            detections.append({
                "t": face["t"],
                "box": _box(face["box"]),
                "status": "unidentified",
                "faceConfidence": float(face["faceConfidence"]),
            })
        else:
            celeb = celebs[ci]
            detections.append({
                "t": face["t"],
                "box": _box(face["box"]),
                "status": "recognized",
                "celebrityId": celeb["id"],
                "name": celeb["name"],
                "identityConfidence": float(celeb["confidence"]),
                "faceConfidence": float(face["faceConfidence"]),
            })

    # Passo 4b: celebridades sem rosto correspondente, com confiança suficiente.
    # Registros indisponíveis por ambiguidade não geram detecção própria.
    for ci, celeb in enumerate(celebs):
        if ci in used_celebs or ci in unavailable_celebs:
            continue
        if float(celeb["confidence"]) < min_confidence:
            continue
        det = {
            "t": celeb["t"],
            "box": _box(celeb["box"]),
            "status": "recognized",
            "celebrityId": celeb["id"],
            "name": celeb["name"],
            "identityConfidence": float(celeb["confidence"]),
        }
        if celeb.get("faceConfidence") is not None:
            det["faceConfidence"] = float(celeb["faceConfidence"])
        detections.append(det)

    # Passo 5: ordenação estável por instante.
    detections.sort(key=lambda d: d["t"])

    return {
        "version": VERSION,
        "videoId": video_id,
        "durationMs": duration_ms,
        "params": {
            "toleranceMs": tolerance_ms,
            "minConfidence": min_confidence,
            "minIou": min_iou,
        },
        "detections": detections,
        "actors": _build_actors(detections),
    }
