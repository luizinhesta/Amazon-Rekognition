// Retratos dos atores (Requisitos 8.6 e 8.7).
// 1) Usa o retrato autorizado `portraits/{celebrityId}.jpg`, recebido como URL
//    pré-assinada em `portraitUrls` (rota GET /videos/{videoId}).
// 2) Na ausência, recorta o rosto do quadro do próprio vídeo (bestT/bestBox) via canvas.
// Nenhuma imagem é inventada: se nada estiver disponível, retorna null.
// O recorte exige `crossOrigin="anonymous"` e CORS no Bucket_Processamento.

/** Margem extra (fração do tamanho da caixa) ao redor do rosto no recorte. */
const DEFAULT_MARGIN = 0.25;
/** Tamanho máximo (px) do lado maior do recorte gerado. */
const DEFAULT_MAX_SIDE = 256;
/** Tempo máximo (ms) para carregar metadados e posicionar o vídeo. */
const DEFAULT_TIMEOUT_MS = 15000;

/**
 * Retorna a URL do retrato autorizado do ator, ou null se não existir.
 * @param {Record<string,string>|null|undefined} portraitUrls
 * @param {string} celebrityId
 * @returns {string|null}
 */
export function authorizedPortraitUrl(portraitUrls, celebrityId) {
  if (!portraitUrls || typeof portraitUrls !== 'object') return null;
  if (typeof celebrityId !== 'string' || celebrityId === '') return null;
  if (!Object.prototype.hasOwnProperty.call(portraitUrls, celebrityId)) return null;
  const url = portraitUrls[celebrityId];
  return typeof url === 'string' && url !== '' ? url : null;
}

/**
 * Calcula o retângulo de recorte em pixels do vídeo (função pura).
 * A caixa é normalizada [0,1]; o resultado é ampliado pela margem e limitado ao quadro.
 * @returns {{sx:number, sy:number, sw:number, sh:number}|null}
 */
export function cropRect(box, videoWidth, videoHeight, margin = DEFAULT_MARGIN) {
  if (!box || !(videoWidth > 0) || !(videoHeight > 0)) return null;
  const { left, top, width, height } = box;
  if (![left, top, width, height].every(Number.isFinite) || width <= 0 || height <= 0) {
    return null;
  }
  const x0 = Math.max(0, (left - width * margin) * videoWidth);
  const y0 = Math.max(0, (top - height * margin) * videoHeight);
  const x1 = Math.min(videoWidth, (left + width * (1 + margin)) * videoWidth);
  const y1 = Math.min(videoHeight, (top + height * (1 + margin)) * videoHeight);
  const sw = x1 - x0;
  const sh = y1 - y0;
  if (sw < 1 || sh < 1) return null;
  return { sx: x0, sy: y0, sw, sh };
}

/**
 * Captura o quadro de `bestT` e recorta `bestBox`, devolvendo um data URL JPEG.
 * Usa um elemento <video> próprio e oculto para não interferir no player principal.
 * @returns {Promise<string|null>} null em qualquer falha (CORS, codec, tempo esgotado).
 */
export function captureFrameCrop(videoUrl, actor, options = {}) {
  const doc = options.document || (typeof document !== 'undefined' ? document : null);
  if (!doc || !videoUrl || !actor || !actor.bestBox || !Number.isFinite(actor.bestT)) {
    return Promise.resolve(null);
  }
  const margin = options.margin ?? DEFAULT_MARGIN;
  const maxSide = options.maxSide ?? DEFAULT_MAX_SIDE;
  const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;

  return new Promise((resolve) => {
    const video = doc.createElement('video');
    let finished = false;

    const finish = (value) => {
      if (finished) return;
      finished = true;
      clearTimeout(timer);
      video.removeAttribute('src');
      try {
        video.load();
      } catch (_) {
        /* ignora */
      }
      resolve(value);
    };

    const timer = setTimeout(() => finish(null), timeoutMs);

    video.crossOrigin = 'anonymous';
    video.muted = true;
    video.preload = 'auto';
    video.playsInline = true;

    video.addEventListener('error', () => finish(null));
    video.addEventListener('loadedmetadata', () => {
      const duration = Number.isFinite(video.duration) ? video.duration : Infinity;
      video.currentTime = Math.min(Math.max(0, actor.bestT / 1000), duration);
    });
    video.addEventListener('seeked', () => {
      try {
        const rect = cropRect(actor.bestBox, video.videoWidth, video.videoHeight, margin);
        if (!rect) return finish(null);
        const scale = Math.min(1, maxSide / Math.max(rect.sw, rect.sh));
        const canvas = doc.createElement('canvas');
        canvas.width = Math.max(1, Math.round(rect.sw * scale));
        canvas.height = Math.max(1, Math.round(rect.sh * scale));
        const ctx = canvas.getContext('2d');
        if (!ctx) return finish(null);
        ctx.drawImage(video, rect.sx, rect.sy, rect.sw, rect.sh, 0, 0, canvas.width, canvas.height);
        // Lança SecurityError se o canvas estiver contaminado (sem CORS).
        finish(canvas.toDataURL('image/jpeg', 0.85));
      } catch (_) {
        finish(null);
      }
    });

    video.src = videoUrl;
  });
}

/**
 * Cria o provedor de retratos de um vídeo. Resultados ficam em cache por celebrityId.
 * @param {{portraitUrls?: Record<string,string>, videoUrl?: string, document?: Document}} cfg
 * @returns {{get: (actor: object) => Promise<{src: string, source: 'authorized'|'frame'}|null>, clear: () => void}}
 */
export function createPortraitProvider(cfg = {}) {
  const { portraitUrls, videoUrl } = cfg;
  const cache = new Map();

  async function resolve(actor) {
    const authorized = authorizedPortraitUrl(portraitUrls, actor.celebrityId);
    if (authorized) return { src: authorized, source: 'authorized' };
    const dataUrl = await captureFrameCrop(videoUrl, actor, { document: cfg.document });
    return dataUrl ? { src: dataUrl, source: 'frame' } : null;
  }

  return {
    get(actor) {
      const id = actor && actor.celebrityId;
      if (typeof id !== 'string' || id === '') return Promise.resolve(null);
      if (!cache.has(id)) cache.set(id, resolve(actor));
      return cache.get(id);
    },
    clear() {
      cache.clear();
    },
  };
}
