// Integração da interface: upload, biblioteca, player, Ficha_Ator, Galeria.
// Todo texto vindo de fora (nomes, mensagens, arquivos) é inserido com textContent.
// Requisitos 8.1, 8.5, 8.7, 9.4, 9.6, 11.1, 11.5.

import { config as defaultConfig } from '../config.js';
import * as api from './api.js';
import { validateFile, uploadFile } from './uploader.js';
import { createLibrary } from './library.js';
import { createPlayer } from './player.js';
import { buildIndex, activeAt } from './timeline.js';
import { createSpotlight } from './spotlight.js';
import { createGallery } from './gallery.js';
import { createPortraitProvider } from './portraits.js';
import { convertFaceSearch } from './facesearch.js';

export const MSG_SEM_ATOR = 'Nenhum ator identificado neste momento';
export const MSG_SEM_GALERIA = 'Nenhum ator identificado ainda.';
export const MSG_ENVIO_OK = 'Vídeo enviado. A análise foi iniciada.';
export const MSG_ENVIO_DESABILITADO = 'Os envios estão temporariamente desabilitados.';
export const MSG_RESULTADOS_FALHA = 'Não foi possível carregar os resultados do vídeo.';
export const MSG_FS_EM_ANDAMENTO = 'A pesquisa facial em coleção ainda está em andamento.';
export const MSG_FS_FALHOU = 'A pesquisa facial em coleção falhou para este vídeo.';
export const MSG_FS_NAO_EXECUTADA = 'A pesquisa facial em coleção ainda não foi executada para este vídeo.';

/** Mensagem em português para o modo Coleção indisponível, conforme `faceSearchStatus`. */
export function faceSearchUnavailableMessage(status) {
  if (status === 'IN_PROGRESS') return MSG_FS_EM_ANDAMENTO;
  if (status === 'FAILED') return MSG_FS_FALHOU;
  return MSG_FS_NAO_EXECUTADA;
}

/** Formata a confiança (0 a 100) como porcentagem com uma casa decimal. */
export function formatConfidence(value) {
  return Number.isFinite(value) ? value.toFixed(1) + '%' : '0%';
}

/** Mescla os limites/parâmetros locais com a resposta de GET /config. */
export function mergeRuntimeConfig(base, remote) {
  const limits = { ...base.limits };
  if (remote && Number.isFinite(remote.maxBytes)) limits.maxBytes = remote.maxBytes;
  if (remote && Number.isFinite(remote.maxDurationSeconds)) {
    limits.maxDurationSeconds = remote.maxDurationSeconds;
  }
  return { limits, params: { ...base.params } };
}

function byId(id) {
  return document.getElementById(id);
}

export function init(cfg = defaultConfig) {
  // Coerência com api.js: a base da API vem de config.js (ES module).
  api.setApiBase(cfg.apiBaseUrl);

  const el = {
    fileInput: byId('file-input'),
    uploadButton: byId('upload-button'),
    progressWrap: byId('progress-wrap'),
    progressText: byId('progress-text'),
    progressPercent: byId('progress-percent'),
    progress: byId('upload-progress'),
    message: byId('message'),
    video: byId('video'),
    overlay: byId('overlay'),
    placeholder: byId('player-placeholder'),
    videoStatus: byId('video-status'),
    libraryList: byId('library-list'),
    libraryActors: byId('library-actors'),
    libraryActorsList: byId('library-actors-list'),
    actorCard: byId('actor-card'),
    actorPhoto: byId('actor-photo'),
    actorPhotoCanvas: byId('actor-photo-canvas'),
    actorName: byId('actor-name'),
    actorConfidence: byId('actor-confidence'),
    actorEmpty: byId('actor-empty'),
    galleryCount: byId('gallery-count'),
    galleryList: byId('gallery-list'),
    galleryEmpty: byId('gallery-empty'),
    modeToggle: byId('mode-toggle'),
    modeNative: byId('mode-native'),
    modeCollection: byId('mode-collection'),
  };

  let runtime = mergeRuntimeConfig(cfg, null);
  let uploadsEnabled = true;
  let uploading = false;

  // Estado do vídeo atual
  let loadToken = 0;
  let index = [];
  let actorsById = new Map();
  let provider = null;
  let spotlight = createSpotlight(runtime.params);
  const gallery = createGallery();
  let currentActorId = null;
  const galleryNodes = new Map(); // celebrityId -> <li>

  // Alternador Nativo | Coleção (só com faceSearchEnabled em GET /config)
  let faceSearchEnabled = false;
  let currentVideo = null;
  let nativeData = null; // { detections, actors } do JSON nativo
  let currentMode = 'native';
  let modeSeq = 0;

  // ---------- Mensagens ----------
  function showMessage(text, kind) {
    el.message.textContent = text;
    el.message.className = 'message' + (kind ? ' ' + kind : '');
    el.message.hidden = false;
  }
  function hideMessage() {
    el.message.textContent = '';
    el.message.hidden = true;
  }

  // ---------- Ficha_Ator ----------
  function showActorEmpty() {
    currentActorId = null;
    el.actorCard.hidden = true;
    el.actorEmpty.textContent = MSG_SEM_ATOR;
    el.actorEmpty.hidden = false;
  }

  function setPhoto(imgEl, src) {
    if (src) {
      imgEl.src = src;
      imgEl.hidden = false;
    } else {
      imgEl.removeAttribute('src');
      imgEl.hidden = true;
    }
  }

  function showActor(actor) {
    el.actorName.textContent = actor.name || '';
    el.actorConfidence.textContent = formatConfidence(actor.identityConfidence);
    el.actorEmpty.hidden = true;
    el.actorCard.hidden = false;
    el.actorPhotoCanvas.hidden = true; // o provedor sempre devolve uma URL de imagem

    if (currentActorId === actor.celebrityId) return;
    currentActorId = actor.celebrityId;
    const wanted = actor.celebrityId;
    setPhoto(el.actorPhoto, null);
    if (!provider) return;
    const token = loadToken;
    provider.get(actorsById.get(wanted) || actor).then((p) => {
      if (token !== loadToken || currentActorId !== wanted) return;
      setPhoto(el.actorPhoto, p ? p.src : null);
    });
  }

  // ---------- Galeria ----------
  function renderGalleryCount() {
    el.galleryCount.textContent = String(gallery.count());
    el.galleryEmpty.textContent = MSG_SEM_GALERIA;
    el.galleryEmpty.hidden = gallery.count() > 0;
  }

  function addGalleryNode(item) {
    const li = document.createElement('li');
    li.className = 'gallery-item';
    const img = document.createElement('img');
    img.alt = 'Foto do ator';
    img.hidden = true;
    const name = document.createElement('span');
    name.className = 'gallery-name';
    name.textContent = item.name || '';
    li.append(img, name);
    el.galleryList.appendChild(li);
    galleryNodes.set(item.celebrityId, li);
    if (provider) {
      const token = loadToken;
      provider.get(actorsById.get(item.celebrityId) || item).then((p) => {
        if (token !== loadToken || !p) return;
        img.src = p.src;
        img.hidden = false;
      });
    }
  }

  function observeGallery(detections, featuredId) {
    for (const d of detections) {
      if (!d || d.status !== 'recognized' || !(d.identityConfidence >= runtime.params.minConfidence)) continue;
      const r = gallery.observe({ celebrityId: d.celebrityId, name: d.name });
      if (r.added) addGalleryNode({ celebrityId: d.celebrityId, name: d.name });
    }
    galleryNodes.forEach((li, id) => li.classList.toggle('highlight', id === featuredId));
    renderGalleryCount();
  }

  function resetGallery() {
    gallery.reset();
    galleryNodes.clear();
    while (el.galleryList.firstChild) el.galleryList.removeChild(el.galleryList.firstChild);
    renderGalleryCount();
  }

  // ---------- Player ----------
  const player = createPlayer({
    video: el.video,
    canvas: el.overlay,
    toleranceMs: runtime.params.toleranceMs,
    onTick(tMs) {
      const active = activeAt(index, tMs, runtime.params.toleranceMs);
      const { actor } = spotlight.step(tMs, active);
      observeGallery(active, actor ? actor.celebrityId : null);
      if (actor) showActor(actor);
      else showActorEmpty();
    },
  });

  function updateModeToggle() {
    el.modeToggle.hidden = !(faceSearchEnabled && currentVideo && nativeData);
    const native = currentMode === 'native';
    el.modeNative.classList.toggle('active', native);
    el.modeCollection.classList.toggle('active', !native);
    el.modeNative.setAttribute('aria-pressed', String(native));
    el.modeCollection.setAttribute('aria-pressed', String(!native));
  }

  /** Aplica um conjunto de detecções/atores (nativo ou convertido da coleção). */
  function applyDataset(data) {
    index = buildIndex(data.detections);
    actorsById = new Map(data.actors.map((a) => [a.celebrityId, a]));
    player.setDetections(data.detections);
  }

  function resetView() {
    spotlight.reset();
    resetGallery();
    showActorEmpty();
  }

  async function switchMode(mode) {
    if (!currentVideo || !nativeData || mode === currentMode) return;
    const seq = ++modeSeq;
    if (mode === 'native') {
      currentMode = 'native';
      updateModeToggle();
      resetView();
      applyDataset(nativeData);
      return;
    }
    try {
      // Busca o vídeo de novo: a pesquisa facial pode ter terminado depois da seleção.
      const fresh = await api.getVideo(currentVideo.videoId);
      if (seq !== modeSeq) return;
      if (!fresh.faceSearchUrl) {
        showMessage(faceSearchUnavailableMessage(fresh.faceSearchStatus), 'error');
        return;
      }
      const fs = await api.fetchResults(fresh.faceSearchUrl);
      if (seq !== modeSeq) return;
      const namesById = new Map(nativeData.actors.map((a) => [a.celebrityId, a.name]));
      const data = convertFaceSearch(fs, { namesById });
      hideMessage();
      currentMode = 'collection';
      updateModeToggle();
      resetView();
      applyDataset(data);
    } catch (e) {
      if (seq === modeSeq) showMessage((e && e.message) || MSG_RESULTADOS_FALHA, 'error');
    }
  }

  el.modeNative.addEventListener('click', () => switchMode('native'));
  el.modeCollection.addEventListener('click', () => switchMode('collection'));

  function unloadVideo() {
    loadToken += 1;
    modeSeq += 1;
    currentVideo = null;
    nativeData = null;
    currentMode = 'native';
    updateModeToggle();
    player.clear();
    index = [];
    actorsById = new Map();
    provider = null;
    spotlight.reset();
    el.video.removeAttribute('src');
    try { el.video.load(); } catch (_) { /* ignora */ }
    el.placeholder.hidden = false;
    resetGallery();
    showActorEmpty();
  }

  async function loadVideo(video) {
    unloadVideo();
    const token = loadToken;
    el.videoStatus.hidden = true;
    if (!video.videoUrl || !video.resultsUrl) return;
    try {
      const results = await api.fetchResults(video.resultsUrl);
      if (token !== loadToken) return;
      const detections = Array.isArray(results && results.detections) ? results.detections : [];
      const actors = Array.isArray(results && results.actors) ? results.actors : [];
      currentVideo = video;
      nativeData = { detections, actors };
      currentMode = 'native';
      provider = createPortraitProvider({
        portraitUrls: video.portraitUrls,
        videoUrl: video.videoUrl,
      });
      el.video.src = video.videoUrl;
      el.placeholder.hidden = true;
      applyDataset(nativeData);
      updateModeToggle();
    } catch (e) {
      if (token !== loadToken) return;
      el.videoStatus.textContent = (e && e.message) || MSG_RESULTADOS_FALHA;
      el.videoStatus.className = 'video-status error';
      el.videoStatus.hidden = false;
    }
  }

  // ---------- Biblioteca ----------
  const library = createLibrary({
    listEl: el.libraryList,
    statusEl: el.videoStatus,
    celebritiesEl: el.libraryActorsList,
    api,
    onPlayable(video) {
      el.libraryActors.hidden = false;
      el.videoStatus.className = 'video-status';
      el.videoStatus.hidden = false;
      loadVideo(video);
    },
    onSelect({ playable }) {
      el.videoStatus.className = 'video-status';
      el.videoStatus.hidden = false;
      el.libraryActors.hidden = !playable;
      if (!playable) unloadVideo();
    },
    onError(msg) {
      showMessage(msg, 'error');
    },
  });

  // ---------- Upload ----------
  function setProgress(pct) {
    el.progress.value = pct;
    el.progressPercent.textContent = pct + '%';
  }

  async function handleFile(file) {
    if (uploading) return;
    hideMessage();
    if (!uploadsEnabled) {
      showMessage(MSG_ENVIO_DESABILITADO, 'error');
      return;
    }
    const check = validateFile(file, runtime.limits);
    if (!check.ok) {
      showMessage(check.error, 'error');
      return;
    }
    uploading = true;
    el.uploadButton.disabled = true;
    el.progressText.textContent = 'Enviando…';
    setProgress(0);
    el.progressWrap.hidden = false;
    try {
      const presigned = await api.createUpload({
        filename: file.name,
        contentType: file.type,
        sizeBytes: file.size,
      });
      await uploadFile(presigned, file, { onProgress: setProgress });
      showMessage(MSG_ENVIO_OK, 'success');
      await library.refresh();
      library.select(presigned.videoId);
    } catch (e) {
      showMessage((e && e.message) || 'Falha no envio.', 'error');
    } finally {
      uploading = false;
      el.uploadButton.disabled = !uploadsEnabled;
      el.progressWrap.hidden = true;
      el.fileInput.value = '';
    }
  }

  el.uploadButton.addEventListener('click', () => el.fileInput.click());
  el.fileInput.addEventListener('change', () => {
    const file = el.fileInput.files && el.fileInput.files[0];
    if (file) handleFile(file);
  });

  // ---------- Inicialização ----------
  showActorEmpty();
  renderGalleryCount();

  (async () => {
    try {
      const remote = await api.getConfig();
      runtime = mergeRuntimeConfig(cfg, remote);
      spotlight = createSpotlight(runtime.params);
      faceSearchEnabled = !!(remote && remote.faceSearchEnabled === true);
      updateModeToggle();
      if (remote && remote.uploadsEnabled === false) {
        uploadsEnabled = false;
        el.uploadButton.disabled = true;
        showMessage(MSG_ENVIO_DESABILITADO, 'error');
      }
    } catch (_) {
      // Mantém os valores locais de config.js.
    }
    await library.refresh(); // a própria Biblioteca exibe a mensagem de lista vazia
  })();

  return { library, player, gallery };
}

if (typeof document !== 'undefined' && document.getElementById('file-input')) {
  init();
}
