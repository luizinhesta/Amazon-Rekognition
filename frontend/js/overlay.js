// Overlay: canvas sobreposto ao vídeo. Desenha retângulos e rótulos.
// Verde (#39ff14) com o nome para "recognized"; vermelho (#e53935) com "Não identificado".

import { videoContentRect, boxToPixels } from './geometry.js';

export const COLOR_RECOGNIZED = '#39ff14';
export const COLOR_UNIDENTIFIED = '#e53935';
export const LABEL_UNIDENTIFIED = 'Não identificado';

/** Cor e rótulo de uma Detecção. */
export function styleFor(detection) {
  if (detection && detection.status === 'recognized') {
    return { color: COLOR_RECOGNIZED, label: String(detection.name || '') };
  }
  return { color: COLOR_UNIDENTIFIED, label: LABEL_UNIDENTIFIED };
}

/**
 * @param {HTMLCanvasElement} canvas canvas posicionado sobre o vídeo
 * @param {HTMLVideoElement} video
 */
export function createOverlay(canvas, video) {
  const ctx = canvas.getContext('2d');

  /** Ajusta o canvas ao tamanho exibido do vídeo (com devicePixelRatio). */
  function resize() {
    const dpr = (typeof window !== 'undefined' && window.devicePixelRatio) || 1;
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    const pw = Math.max(1, Math.round(w * dpr));
    const ph = Math.max(1, Math.round(h * dpr));
    if (canvas.width !== pw || canvas.height !== ph) {
      canvas.width = pw;
      canvas.height = ph;
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  function clear() {
    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.restore();
  }

  /**
   * Desenha as marcações. Cada item: {box:{left,top,width,height}, status, name?}.
   * A caixa é convertida considerando a área real do vídeo (letterbox).
   */
  function draw(items) {
    resize();
    clear();
    const cw = canvas.clientWidth;
    const ch = canvas.clientHeight;
    const rect = videoContentRect(cw, ch, video.videoWidth, video.videoHeight);
    if (!(rect.width > 0) || !Array.isArray(items)) return;

    ctx.lineWidth = 3;
    ctx.font = '600 14px system-ui, -apple-system, "Segoe UI", sans-serif';
    ctx.textBaseline = 'middle';

    for (const item of items) {
      if (!item || !item.box) continue;
      const { color, label } = styleFor(item);
      const r = boxToPixels(item.box, rect);
      ctx.strokeStyle = color;
      ctx.strokeRect(r.x, r.y, r.width, r.height);

      if (label) {
        const padX = 6;
        const barH = 22;
        const textW = ctx.measureText(label).width;
        const barW = textW + padX * 2;
        // Rótulo acima da caixa; se não couber, dentro dela.
        let by = r.y - barH;
        if (by < rect.y) by = r.y;
        let bx = r.x;
        if (bx + barW > rect.x + rect.width) bx = Math.max(rect.x, rect.x + rect.width - barW);
        ctx.fillStyle = color;
        ctx.fillRect(bx, by, barW, barH);
        ctx.fillStyle = '#000';
        ctx.fillText(label, bx + padX, by + barH / 2);
      }
    }
  }

  return { draw, clear, resize };
}
