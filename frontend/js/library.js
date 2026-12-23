// Biblioteca de vídeos: listagem, seleção, polling de 5 s e motivos em português.
// Requisitos 10.1 a 10.7. Só usa textContent (nunca innerHTML).

import * as defaultApi from './api.js';

export const POLL_MS = 5000;
export const INTERMEDIATE = ['VALIDATING', 'ANALYZING', 'PROCESSING_RESULTS'];

export const STATUS_LABELS = {
  VALIDATING: 'Validando',
  ANALYZING: 'Analisando',
  PROCESSING_RESULTS: 'Processando resultados',
  COMPLETED: 'Concluído',
  REJECTED: 'Rejeitado',
  FAILED: 'Falhou',
};

export const REASONS = {
  FILE_TOO_LARGE: 'O arquivo excede o tamanho máximo permitido.',
  NOT_MP4: 'O arquivo não é um MP4 válido.',
  CODEC_NOT_H264: 'O vídeo não usa o codec H.264.',
  DURATION_EXCEEDED: 'O vídeo excede a duração máxima permitida.',
  UPLOADS_DISABLED: 'Os envios estão desabilitados no momento.',
};

export const MSG_REASON_DEFAULT = 'Não foi possível processar o vídeo.';
export const MSG_BLOQUEADO = 'Reprodução indisponível até a conclusão do processamento.';
export const MSG_LISTA_VAZIA = 'Nenhum vídeo enviado ainda.';
export const MSG_SEM_CELEBRIDADES = 'Nenhuma celebridade reconhecida.';

/** true para VALIDATING, ANALYZING e PROCESSING_RESULTS. */
export function isIntermediate(status) {
  return INTERMEDIATE.includes(status);
}

export function statusLabel(status) {
  return STATUS_LABELS[status] || String(status || 'Desconhecido');
}

/**
 * Motivo em português para REJECTED/FAILED. Códigos conhecidos são traduzidos;
 * mensagens livres (ex.: StatusMessage do Rekognition) são mantidas.
 * Retorna '' para outros status.
 */
export function reasonText(status, reason) {
  if (status !== 'REJECTED' && status !== 'FAILED') return '';
  if (typeof reason === 'string' && reason) {
    return REASONS[reason] || reason;
  }
  return MSG_REASON_DEFAULT;
}

/** Reprodução liberada somente para COMPLETED. */
export function canPlay(status) {
  return status === 'COMPLETED';
}

export function formatDate(iso) {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? String(iso || '') : d.toLocaleString('pt-BR');
}

function clear(el) {
  while (el.firstChild) el.removeChild(el.firstChild);
}

/**
 * Cria a Biblioteca.
 * @param {{
 *   listEl: HTMLElement, statusEl: HTMLElement, celebritiesEl?: HTMLElement,
 *   document?: Document,
 *   api?: {listVideos:Function, getVideo:Function, fetchResults?:Function},
 *   onSelect?: (info:{video:object, playable:boolean})=>void,
 *   onPlayable?: (video:object)=>void,
 *   onError?: (msg:string)=>void,
 *   setTimeoutFn?: Function, clearTimeoutFn?: Function
 * }} opts
 */
export function createLibrary(opts) {
  const doc = opts.document || document;
  const api = opts.api || defaultApi;
  const setT = opts.setTimeoutFn || ((fn, ms) => setTimeout(fn, ms));
  const clearT = opts.clearTimeoutFn || ((id) => clearTimeout(id));
  const { listEl, statusEl, celebritiesEl } = opts;

  let timer = null;
  let selectedId = null;
  let selectedStatus = null;
  let generation = 0; // invalida respostas de seleções antigas

  function stopPolling() {
    if (timer !== null) {
      clearT(timer);
      timer = null;
    }
  }

  function showError(err) {
    const msg = err && err.message ? err.message : MSG_REASON_DEFAULT;
    if (opts.onError) opts.onError(msg);
  }

  function renderStatus(video) {
    const parts = [statusLabel(video.status)];
    if (!canPlay(video.status)) {
      const reason = reasonText(video.status, video.reason);
      if (reason) parts.push(reason);
      parts.push(MSG_BLOQUEADO);
    }
    statusEl.textContent = parts.join(' · ');
    statusEl.dataset.status = video.status;
    statusEl.dataset.playable = canPlay(video.status) ? 'true' : 'false';
  }

  function renderCelebrities(names) {
    if (!celebritiesEl) return;
    clear(celebritiesEl);
    if (!names || names.length === 0) {
      const li = doc.createElement('li');
      li.textContent = MSG_SEM_CELEBRIDADES;
      celebritiesEl.appendChild(li);
      return;
    }
    names.forEach((n) => {
      const li = doc.createElement('li');
      li.textContent = n;
      celebritiesEl.appendChild(li);
    });
  }

  async function loadCelebrities(video, gen) {
    if (!celebritiesEl) return;
    clear(celebritiesEl);
    if (!video.resultsUrl || !api.fetchResults) return;
    try {
      const results = await api.fetchResults(video.resultsUrl);
      if (gen !== generation) return;
      const actors = Array.isArray(results && results.actors) ? results.actors : [];
      renderCelebrities(actors.map((a) => a.name).filter((n) => typeof n === 'string' && n));
    } catch (e) {
      if (gen === generation) showError(e);
    }
  }

  function applyVideo(video, gen) {
    const prev = selectedStatus;
    selectedStatus = video.status;
    renderStatus(video);

    if (canPlay(video.status)) {
      stopPolling();
      loadCelebrities(video, gen);
      if (prev !== 'COMPLETED' && opts.onPlayable) opts.onPlayable(video);
    } else if (isIntermediate(video.status)) {
      schedulePoll(gen);
    } else {
      stopPolling();
      if (celebritiesEl) clear(celebritiesEl);
    }
    refreshListItem(video);
  }

  function schedulePoll(gen) {
    stopPolling();
    timer = setT(async () => {
      timer = null;
      if (gen !== generation || !selectedId) return;
      try {
        const video = await api.getVideo(selectedId);
        if (gen !== generation) return;
        applyVideo(video, gen);
      } catch (e) {
        if (gen !== generation) return;
        showError(e);
        schedulePoll(gen); // falha transitória: tenta de novo em 5 s
      }
    }, POLL_MS);
  }

  function refreshListItem(video) {
    const btn = listEl.querySelector('[data-video-id="' + cssEscape(video.videoId) + '"]');
    if (!btn) return;
    const st = btn.querySelector('.video-status');
    if (st) st.textContent = statusLabel(video.status);
  }

  function cssEscape(v) {
    return String(v).replace(/["\\]/g, '\\$&');
  }

  function renderList(items) {
    clear(listEl);
    if (!items.length) {
      const li = doc.createElement('li');
      li.textContent = MSG_LISTA_VAZIA;
      listEl.appendChild(li);
      return;
    }
    items.forEach((item) => {
      const li = doc.createElement('li');
      const btn = doc.createElement('button');
      btn.type = 'button';
      btn.dataset.videoId = item.videoId;
      const name = doc.createElement('span');
      name.className = 'video-name';
      name.textContent = item.filename || item.videoId;
      const date = doc.createElement('span');
      date.className = 'video-date';
      date.textContent = formatDate(item.createdAt);
      const st = doc.createElement('span');
      st.className = 'video-status';
      st.textContent = statusLabel(item.status);
      btn.append(name, ' ', date, ' ', st);
      btn.addEventListener('click', () => select(item.videoId));
      li.appendChild(btn);
      listEl.appendChild(li);
    });
  }

  /** Carrega a lista (GET /videos). */
  async function refresh() {
    try {
      const items = await api.listVideos();
      renderList(items);
      return items;
    } catch (e) {
      showError(e);
      return [];
    }
  }

  /** Seleciona um vídeo: busca o status, bloqueia/libera reprodução e inicia polling se preciso. */
  async function select(videoId) {
    stopPolling();
    generation += 1;
    const gen = generation;
    selectedId = videoId;
    selectedStatus = null;
    if (celebritiesEl) clear(celebritiesEl);
    try {
      const video = await api.getVideo(videoId);
      if (gen !== generation) return;
      if (!video.videoId) video.videoId = videoId;
      applyVideo(video, gen);
      if (opts.onSelect) opts.onSelect({ video, playable: canPlay(video.status) });
    } catch (e) {
      if (gen === generation) showError(e);
    }
  }

  /** Para o polling e descarta seleção (ex.: ao sair da tela). */
  function dispose() {
    generation += 1;
    stopPolling();
    selectedId = null;
  }

  return { refresh, select, dispose, stopPolling, getSelectedId: () => selectedId };
}
