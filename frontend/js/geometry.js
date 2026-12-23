// Geometria do overlay: módulo ES puro, sem dependência do DOM.

function clamp01(v) {
  if (!(v > 0)) return 0; // também trata NaN
  return v > 1 ? 1 : v;
}

/**
 * Área ocupada pelo conteúdo do vídeo dentro do contêiner (object-fit: contain),
 * mantendo a proporção do vídeo e centralizada (letterbox/pillarbox).
 * @returns {{x:number,y:number,width:number,height:number}}
 */
export function videoContentRect(containerW, containerH, videoW, videoH) {
  if (!(containerW > 0) || !(containerH > 0) || !(videoW > 0) || !(videoH > 0)) {
    return { x: 0, y: 0, width: 0, height: 0 };
  }
  const scale = Math.min(containerW / videoW, containerH / videoH);
  const width = Math.min(videoW * scale, containerW);
  const height = Math.min(videoH * scale, containerH);
  return {
    x: (containerW - width) / 2,
    y: (containerH - height) / 2,
    width,
    height
  };
}

/**
 * Converte caixa normalizada {left,top,width,height} em pixels do contêiner,
 * relativa à área de conteúdo `rect`. O resultado fica contido em `rect`.
 * @returns {{x:number,y:number,width:number,height:number}}
 */
export function boxToPixels(box, rect) {
  const left = clamp01(box.left);
  const top = clamp01(box.top);
  let right = clamp01(box.left + box.width);
  let bottom = clamp01(box.top + box.height);
  if (right < left) right = left;
  if (bottom < top) bottom = top;
  return {
    x: rect.x + left * rect.width,
    y: rect.y + top * rect.height,
    width: (right - left) * rect.width,
    height: (bottom - top) * rect.height
  };
}
