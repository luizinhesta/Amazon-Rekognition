// Player: sincroniza as marcações com o quadro exibido.
// Usa requestVideoFrameCallback quando disponível; senão requestAnimationFrame.

import { buildIndex, activeAt, smooth } from './timeline.js';
import { createOverlay } from './overlay.js';

export const TOLERANCE_MS = 500;
const MAX_INTERP_GAP_MS = 1000; // acima disso não interpola entre amostras
const MATCH_DIST = 0.1; // distância máxima entre centros (normalizada) para ligar amostras

function center(box) {
  return { x: box.left + box.width / 2, y: box.top + box.height / 2 };
}

function dist(a, b) {
  const ca = center(a);
  const cb = center(b);
  return Math.hypot(ca.x - cb.x, ca.y - cb.y);
}

function sameTrack(a, b) {
  if (a.status !== b.status) return false;
  if (a.status === 'recognized') return a.celebrityId === b.celebrityId;
  return dist(a.box, b.box) <= MATCH_DIST;
}

/**
 * Calcula, para o instante tMs, as marcações a desenhar. Sem estado: depende só de
 * (index, tMs, tol). Usa a amostra mais recente de cada trilha (<= tMs) e interpola
 * até a próxima amostra da mesma trilha (> tMs), se estiver a poucos instantes.
 * @returns {Array<{box:object,status:string,name?:string}>}
 */
export function markersAt(index, tMs, tol = TOLERANCE_MS) {
  const active = activeAt(index, tMs, tol);
  // Mais recentes primeiro; mantém uma amostra por trilha.
  const latest = [];
  for (let i = active.length - 1; i >= 0; i--) {
    const d = active[i];
    if (!latest.some((k) => sameTrack(k, d))) latest.push(d);
  }
  return latest.map((d) => {
    const future = activeAt(index, d.t + MAX_INTERP_GAP_MS, MAX_INTERP_GAP_MS)
      .filter((n) => n.t > tMs && sameTrack(d, n));
    const next = future[0];
    let box = d.box;
    if (next && next.t > d.t) {
      box = smooth(d.box, next.box, (tMs - d.t) / (next.t - d.t));
    }
    return { box, status: d.status, name: d.name, celebrityId: d.celebrityId };
  });
}

/**
 * @param {{video:HTMLVideoElement, canvas:HTMLCanvasElement, toleranceMs?:number,
 *          onTick?:(tMs:number, markers:Array)=>void}} opts
 */
export function createPlayer({ video, canvas, toleranceMs = TOLERANCE_MS, onTick }) {
  const overlay = createOverlay(canvas, video);
  let index = [];
  let handle = null;
  let useVfc = typeof video.requestVideoFrameCallback === 'function';
  let running = false;

  function render(tMs) {
    const markers = markersAt(index, tMs, toleranceMs);
    overlay.draw(markers);
    if (onTick) onTick(tMs, markers);
  }

  /** Recalcula para a posição atual (usado em seek, pausa e redimensionamento). */
  function refresh() {
    render(video.currentTime * 1000);
  }

  function schedule() {
    if (!running) return;
    if (useVfc) {
      handle = video.requestVideoFrameCallback((_now, meta) => {
        const t = meta && Number.isFinite(meta.mediaTime) ? meta.mediaTime : video.currentTime;
        render(t * 1000);
        schedule();
      });
    } else {
      handle = requestAnimationFrame(() => {
        render(video.currentTime * 1000);
        schedule();
      });
    }
  }

  function cancel() {
    if (handle == null) return;
    if (useVfc) video.cancelVideoFrameCallback(handle);
    else cancelAnimationFrame(handle);
    handle = null;
  }

  function start() {
    if (running) return;
    running = true;
    schedule();
  }

  function stop() {
    running = false;
    cancel();
  }

  const onPlay = () => start();
  const onPause = () => { stop(); refresh(); };
  const onSeek = () => refresh(); // Req. 7.7
  const onResize = () => refresh();

  video.addEventListener('play', onPlay);
  video.addEventListener('playing', onPlay);
  video.addEventListener('pause', onPause);
  video.addEventListener('ended', onPause);
  video.addEventListener('seeking', onSeek);
  video.addEventListener('seeked', onSeek);
  video.addEventListener('loadedmetadata', onResize);
  video.addEventListener('timeupdate', () => { if (!running) refresh(); });
  window.addEventListener('resize', onResize);

  return {
    /** Define as Detecções do vídeo atual (formato do results JSON). */
    setDetections(detections) {
      index = buildIndex(detections);
      refresh();
    },
    clear() {
      index = [];
      overlay.clear();
    },
    refresh,
    start,
    stop,
    /** Indica se o fallback de requestAnimationFrame está em uso. */
    get usesFrameCallback() { return useVfc; },
    destroy() {
      stop();
      video.removeEventListener('play', onPlay);
      video.removeEventListener('playing', onPlay);
      video.removeEventListener('pause', onPause);
      video.removeEventListener('ended', onPause);
      video.removeEventListener('seeking', onSeek);
      video.removeEventListener('seeked', onSeek);
      video.removeEventListener('loadedmetadata', onResize);
      window.removeEventListener('resize', onResize);
    },
  };
}
