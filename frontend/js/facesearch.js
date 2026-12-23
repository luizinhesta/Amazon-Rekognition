// Conversão pura do `results/{videoId}.facesearch.json` (modo Coleção) para o formato
// do JSON nativo usado por player, overlay, spotlight e galeria. Sem DOM e sem relógio.
// Requisito 14.5.

export const MIN_SIMILARITY = 80;

function validBox(box) {
  return (
    !!box &&
    ['left', 'top', 'width', 'height'].every((k) => Number.isFinite(box[k]))
  );
}

function nameFor(namesById, id) {
  let name;
  if (namesById instanceof Map) name = namesById.get(id);
  else if (namesById && typeof namesById === 'object' && Object.prototype.hasOwnProperty.call(namesById, id)) {
    name = namesById[id];
  }
  return typeof name === 'string' && name ? name : id;
}

/** Melhor correspondência (maior similaridade) ou null. Empate: menor celebrityId. */
function bestMatch(matches) {
  let best = null;
  for (const m of Array.isArray(matches) ? matches : []) {
    if (!m || typeof m.celebrityId !== 'string' || m.celebrityId === '') continue;
    if (!Number.isFinite(m.similarity)) continue;
    if (
      !best ||
      m.similarity > best.similarity ||
      (m.similarity === best.similarity && m.celebrityId < best.celebrityId)
    ) {
      best = m;
    }
  }
  return best;
}

function buildActors(detections) {
  const actors = new Map();
  for (const d of detections) {
    if (d.status !== 'recognized') continue;
    const a = actors.get(d.celebrityId);
    if (!a) {
      actors.set(d.celebrityId, {
        celebrityId: d.celebrityId,
        name: d.name,
        maxConfidence: d.identityConfidence,
        firstMs: d.t,
        lastMs: d.t,
        bestBox: { ...d.box },
        bestT: d.t,
      });
      continue;
    }
    a.firstMs = Math.min(a.firstMs, d.t);
    a.lastMs = Math.max(a.lastMs, d.t);
    if (d.identityConfidence > a.maxConfidence) {
      a.maxConfidence = d.identityConfidence;
      a.bestBox = { ...d.box };
      a.bestT = d.t;
    }
  }
  return [...actors.values()].sort(
    (x, y) => x.firstMs - y.firstMs || (x.celebrityId < y.celebrityId ? -1 : x.celebrityId > y.celebrityId ? 1 : 0)
  );
}

/**
 * Converte o JSON de pesquisa facial em `{detections, actors}` no formato nativo.
 * - Cada detecção válida (t e box finitos) vira uma saída, na mesma ordem.
 * - `recognized` se a melhor correspondência tiver similaridade >= minSimilarity;
 *   caso contrário `unidentified`.
 * - `identityConfidence` recebe a similaridade; `name` vem de `namesById` (ou o próprio id).
 * @param {{detections?: Array}|null|undefined} facesearch
 * @param {{minSimilarity?: number, namesById?: Map<string,string>|Record<string,string>}} [options]
 * @returns {{detections: Array<object>, actors: Array<object>}}
 */
export function convertFaceSearch(facesearch, options = {}) {
  const min = Number.isFinite(options.minSimilarity) ? options.minSimilarity : MIN_SIMILARITY;
  const raw = facesearch && Array.isArray(facesearch.detections) ? facesearch.detections : [];
  const detections = [];
  for (const d of raw) {
    if (!d || !Number.isFinite(d.t) || !validBox(d.box)) continue;
    const box = { left: d.box.left, top: d.box.top, width: d.box.width, height: d.box.height };
    const faceConfidence = Number.isFinite(d.faceConfidence) ? d.faceConfidence : 0;
    const best = bestMatch(d.matches);
    if (best && best.similarity >= min) {
      detections.push({
        t: d.t,
        box,
        status: 'recognized',
        celebrityId: best.celebrityId,
        name: nameFor(options.namesById, best.celebrityId),
        identityConfidence: best.similarity,
        faceConfidence,
      });
    } else {
      detections.push({ t: d.t, box, status: 'unidentified', faceConfidence });
    }
  }
  return { detections, actors: buildActors(detections) };
}
