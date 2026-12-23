// Seletor_Destaque: escolhe o ator em destaque com histerese.
// Módulo puro (sem DOM, sem relógio próprio): depende somente de tMs.
// Requisitos 8.2, 8.3, 8.4 e 8.5.

export const DEFAULTS = Object.freeze({
  holdMs: 1500,
  challengeMs: 800,
  minConfidence: 90,
});

function area(box) {
  if (!box) return 0;
  const w = Number(box.width);
  const h = Number(box.height);
  return w > 0 && h > 0 ? w * h : 0;
}

function toActor(det) {
  return {
    celebrityId: det.celebrityId,
    name: det.name,
    identityConfidence: det.identityConfidence,
    box: det.box,
  };
}

/**
 * Cria um seletor de destaque com estado interno.
 * @param {{holdMs?: number, challengeMs?: number, minConfidence?: number}} [cfg]
 * @returns {{step: (tMs: number, activeDetections: Array) => {actor: object|null}, reset: () => void}}
 */
export function createSpotlight(cfg = {}) {
  const holdMs = cfg.holdMs ?? DEFAULTS.holdMs;
  const challengeMs = cfg.challengeMs ?? DEFAULTS.challengeMs;
  const minConfidence = cfg.minConfidence ?? DEFAULTS.minConfidence;

  let current = null; // último ator em destaque (dados mais recentes)
  let lastSeenMs = 0; // última vez em que o ator em destaque esteve presente
  let challenger = null; // { id, since }
  let lastT = null;

  function reset() {
    current = null;
    lastSeenMs = 0;
    challenger = null;
    lastT = null;
  }

  // Elegíveis: recognized, confiança >= mínima. Um item por celebrityId (maior área).
  function eligibleByActor(dets) {
    const map = new Map();
    for (const d of dets || []) {
      if (!d || d.status !== 'recognized' || d.celebrityId == null) continue;
      if (!(d.identityConfidence >= minConfidence)) continue;
      const a = area(d.box);
      const prev = map.get(d.celebrityId);
      if (!prev || a > prev.a) map.set(d.celebrityId, { det: d, a });
    }
    return map;
  }

  // Maior área; empate resolvido pelo menor celebrityId para ser determinístico.
  function pickBest(map) {
    let best = null;
    for (const [id, v] of map) {
      if (
        !best ||
        v.a > best.a ||
        (v.a === best.a && String(id) < String(best.det.celebrityId))
      ) {
        best = v;
      }
    }
    return best;
  }

  function step(tMs, activeDetections) {
    // Retrocesso no tempo (seek): descarta o estado para não depender do histórico.
    if (lastT !== null && tMs < lastT) reset();
    lastT = tMs;

    const eligible = eligibleByActor(activeDetections);
    const best = pickBest(eligible);

    if (current === null) {
      if (best) {
        current = toActor(best.det);
        lastSeenMs = tMs;
        challenger = null;
      }
      return { actor: current };
    }

    const cur = eligible.get(current.celebrityId);
    if (cur) {
      current = toActor(cur.det);
      lastSeenMs = tMs;

      if (best && best.det.celebrityId !== current.celebrityId) {
        const id = best.det.celebrityId;
        if (!challenger || challenger.id !== id) challenger = { id, since: tMs };
        if (tMs - challenger.since >= challengeMs) {
          current = toActor(best.det);
          lastSeenMs = tMs;
          challenger = null;
        }
      } else {
        challenger = null;
      }
      return { actor: current };
    }

    // Ator em destaque ausente: mantém por até holdMs (8.3).
    challenger = null;
    if (tMs - lastSeenMs > holdMs) {
      current = null;
      if (best) {
        current = toActor(best.det);
        lastSeenMs = tMs;
      }
    }
    return { actor: current };
  }

  return { step, reset };
}
