// Upload direto ao S3: validação local pura e envio com XMLHttpRequest (progresso).

export const MSG_EXTENSAO = 'Selecione um arquivo com extensão .mp4.';
export const MSG_TIPO = 'O arquivo deve ser um vídeo do tipo video/mp4.';
export const MSG_VAZIO = 'O arquivo está vazio.';
export const MSG_TAMANHO = 'O arquivo excede o tamanho máximo permitido.';
export const MSG_FALHA_ENVIO = 'Não foi possível enviar o vídeo. Tente novamente.';
export const MSG_RECUSADO = 'O envio foi recusado pelo armazenamento. Verifique o arquivo e tente novamente.';
export const MSG_CANCELADO = 'O envio foi cancelado.';

/**
 * Validação local (pura). Aceita se e somente se: extensão .mp4 (sem diferenciar
 * maiúsculas), tipo video/mp4 e 0 < tamanho <= limits.maxBytes.
 * @param {{name:string,type:string,size:number}} file
 * @param {{maxBytes:number}} limits
 * @returns {{ok:boolean, error?:string}}
 */
export function validateFile(file, limits) {
  const name = file && typeof file.name === 'string' ? file.name : '';
  if (!name.toLowerCase().endsWith('.mp4')) return { ok: false, error: MSG_EXTENSAO };
  if (!file || file.type !== 'video/mp4') return { ok: false, error: MSG_TIPO };
  const size = file.size;
  if (!(typeof size === 'number' && size > 0)) return { ok: false, error: MSG_VAZIO };
  const max = limits ? limits.maxBytes : undefined;
  if (!(typeof max === 'number' && size <= max)) return { ok: false, error: MSG_TAMANHO };
  return { ok: true };
}

/**
 * Monta o FormData: campos do POST pré-assinado primeiro e `file` por último
 * (exigência do S3).
 */
export function buildFormData(fields, file) {
  const form = new FormData();
  Object.keys(fields || {}).forEach((k) => form.append(k, fields[k]));
  form.append('file', file);
  return form;
}

/**
 * Envia o arquivo ao S3 via POST pré-assinado.
 * @param {{url:string, fields:Object}} presigned
 * @param {File} file
 * @param {{onProgress?:(percent:number)=>void, signal?:AbortSignal, xhrFactory?:()=>XMLHttpRequest}} [opts]
 * @returns {Promise<void>} rejeita com Error cuja message está em português.
 */
export function uploadFile(presigned, file, opts) {
  const options = opts || {};
  return new Promise((resolve, reject) => {
    const xhr = options.xhrFactory ? options.xhrFactory() : new XMLHttpRequest();
    const fail = (msg) => reject(new Error(msg));

    xhr.open('POST', presigned.url, true);

    xhr.upload.onprogress = (ev) => {
      if (!options.onProgress || !ev.lengthComputable || !(ev.total > 0)) return;
      const pct = Math.round((ev.loaded / ev.total) * 100);
      options.onProgress(Math.max(0, Math.min(100, pct)));
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        if (options.onProgress) options.onProgress(100);
        resolve();
      } else {
        fail(MSG_RECUSADO);
      }
    };
    xhr.onerror = () => fail(MSG_FALHA_ENVIO);
    xhr.ontimeout = () => fail(MSG_FALHA_ENVIO);
    xhr.onabort = () => fail(MSG_CANCELADO);

    if (options.signal) {
      if (options.signal.aborted) {
        fail(MSG_CANCELADO);
        return;
      }
      options.signal.addEventListener('abort', () => xhr.abort(), { once: true });
    }

    xhr.send(buildFormData(presigned.fields, file));
  });
}
