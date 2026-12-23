// Consulta temporal pura das Detecções. Sem estado: o resultado depende só de (index, tMs, tol).

/**
 * Cria um índice ordenado por instante (`t`) sem alterar a entrada.
 * A ordenação é estável, então detecções com o mesmo `t` mantêm a ordem original.
 * @param {Array<{t:number}>} detections
 * @returns {Array<{t:number}>}
 */
export function buildIndex(detections) {
  const list = Array.isArray(detections) ? detections.filter((d) => d && Number.isFinite(d.t)) : [];
  return list
    .map((d, i) => [d, i])
    .sort((a, b) => a[0].t - b[0].t || a[1] - b[1])
    .map((p) => p[0]);
}

// Primeiro índice com index[i].t >= value.
function lowerBound(index, value) {
  let lo = 0;
  let hi = index.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (index[mid].t < value) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

/**
 * Detecções ativas em tMs: aquelas com 0 <= tMs - t <= tol.
 * Retorna lista vazia se não houver nenhuma (Req. 7.8).
 * @param {Array<{t:number}>} index resultado de buildIndex
 * @param {number} tMs
 * @param {number} tol tolerância em ms
 * @returns {Array<object>}
 */
export function activeAt(index, tMs, tol) {
  if (!Array.isArray(index) || !Number.isFinite(tMs) || !Number.isFinite(tol) || tol < 0) return [];
  const result = [];
  for (let i = lowerBound(index, tMs - tol); i < index.length && index[i].t <= tMs; i++) {
    result.push(index[i]);
  }
  return result;
}

function lerp(a, b, alpha) {
  return a + (b - a) * alpha;
}

/**
 * Interpola as caixas normalizadas entre a amostra anterior e a seguinte.
 * alpha é limitado a [0, 1], logo o resultado fica entre prev e next.
 * Se uma das caixas faltar, devolve a outra.
 * @param {{left:number,top:number,width:number,height:number}|null} prev
 * @param {{left:number,top:number,width:number,height:number}|null} next
 * @param {number} alpha
 * @returns {{left:number,top:number,width:number,height:number}|null}
 */
export function smooth(prev, next, alpha) {
  if (!prev) return next || null;
  if (!next) return prev;
  const a = Number.isFinite(alpha) ? Math.min(1, Math.max(0, alpha)) : 1;
  return {
    left: lerp(prev.left, next.left, a),
    top: lerp(prev.top, next.top, a),
    width: lerp(prev.width, next.width, a),
    height: lerp(prev.height, next.height, a),
  };
}
