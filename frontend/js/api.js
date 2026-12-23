// Cliente da API (fetch). Rotas: POST /uploads, GET /videos, GET /videos/{id}, GET /config.
// A base da API é definida por app.js via setApiBase(config.apiBaseUrl) (frontend/config.js é um
// ES module). window.APP_CONFIG permanece apenas como alternativa defensiva.

export const MSG_SEM_BASE = 'A URL da API não está configurada. Verifique o arquivo config.js.';
export const MSG_REDE = 'Não foi possível conectar à API. Verifique sua conexão e tente novamente.';
export const MSG_RESPOSTA_INVALIDA = 'A API devolveu uma resposta inválida.';
export const MSG_NAO_ENCONTRADO = 'Vídeo não encontrado.';
export const MSG_DESABILITADO = 'Os envios estão temporariamente desabilitados.';
export const MSG_SOLICITACAO_INVALIDA = 'Solicitação inválida. Verifique o arquivo e tente novamente.';
export const MSG_ERRO_SERVIDOR = 'Erro no servidor. Tente novamente mais tarde ou consulte o CloudWatch.';

let baseOverride = null;

/** Define a base da API manualmente (útil em testes). Use null para voltar ao padrão. */
export function setApiBase(url) {
  baseOverride = typeof url === 'string' ? url : null;
}

/** Lê a base da API sem barra final. Retorna '' se não houver configuração. */
export function getApiBase() {
  let raw = baseOverride;
  if (raw === null) {
    const cfg = typeof window !== 'undefined' && window ? window.APP_CONFIG : undefined;
    raw = cfg && (cfg.apiBaseUrl || cfg.apiBase || cfg.apiUrl || cfg.API_BASE_URL);
  }
  return typeof raw === 'string' ? raw.replace(/\/+$/, '') : '';
}

/** Erro da API com mensagem em português e status HTTP (0 para falha de rede). */
export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

function mensagemPorStatus(status, corpo) {
  if (corpo && typeof corpo.message === 'string' && corpo.message && status !== 500) {
    return corpo.message;
  }
  if (status === 400) return MSG_SOLICITACAO_INVALIDA;
  if (status === 404) return MSG_NAO_ENCONTRADO;
  if (status === 503) return MSG_DESABILITADO;
  return MSG_ERRO_SERVIDOR;
}

async function request(method, path, body, fetchImpl) {
  const base = getApiBase();
  if (!base) throw new ApiError(MSG_SEM_BASE, 0);
  const doFetch = fetchImpl || (typeof fetch === 'function' ? fetch.bind(globalThis) : null);
  if (!doFetch) throw new ApiError(MSG_REDE, 0);

  const init = { method, headers: { Accept: 'application/json' } };
  if (body !== undefined) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(body);
  }

  let resp;
  try {
    resp = await doFetch(base + path, init);
  } catch (_e) {
    throw new ApiError(MSG_REDE, 0);
  }

  let data = null;
  try {
    data = await resp.json();
  } catch (_e) {
    data = null;
  }

  if (!resp.ok) throw new ApiError(mensagemPorStatus(resp.status, data), resp.status);
  if (data === null || typeof data !== 'object') throw new ApiError(MSG_RESPOSTA_INVALIDA, resp.status);
  return data;
}

/** POST /uploads -> {videoId, url, fields, maxBytes, expiresIn} */
export function createUpload({ filename, contentType, sizeBytes }, fetchImpl) {
  return request('POST', '/uploads', { filename, contentType, sizeBytes }, fetchImpl);
}

/** GET /videos -> lista de itens (array). */
export async function listVideos(fetchImpl) {
  const data = await request('GET', '/videos', undefined, fetchImpl);
  if (!Array.isArray(data.items)) throw new ApiError(MSG_RESPOSTA_INVALIDA, 200);
  return data.items;
}

/** GET /videos/{id} -> status e metadados (com videoUrl/resultsUrl se COMPLETED). */
export function getVideo(videoId, fetchImpl) {
  return request('GET', '/videos/' + encodeURIComponent(videoId), undefined, fetchImpl);
}

/** GET /config -> {maxBytes, maxDurationSeconds, uploadsEnabled} */
export function getConfig(fetchImpl) {
  return request('GET', '/config', undefined, fetchImpl);
}

/** Baixa o JSON de resultados por URL pré-assinada. */
export async function fetchResults(resultsUrl, fetchImpl) {
  const doFetch = fetchImpl || (typeof fetch === 'function' ? fetch.bind(globalThis) : null);
  if (!doFetch) throw new ApiError(MSG_REDE, 0);
  let resp;
  try {
    resp = await doFetch(resultsUrl);
  } catch (_e) {
    throw new ApiError(MSG_REDE, 0);
  }
  if (!resp.ok) throw new ApiError(MSG_ERRO_SERVIDOR, resp.status);
  try {
    return await resp.json();
  } catch (_e) {
    throw new ApiError(MSG_RESPOSTA_INVALIDA, resp.status);
  }
}
