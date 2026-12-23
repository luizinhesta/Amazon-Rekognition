import { test } from 'node:test';
import assert from 'node:assert/strict';
import fc from 'fast-check';
import {
  validateFile,
  MSG_EXTENSAO,
  MSG_TIPO,
  MSG_VAZIO,
  MSG_TAMANHO,
} from '../js/uploader.js';

// Feature: amazon-rekognition-video, Property 1: Validação local de arquivo
// **Validates: Requirements 1.2**

// Oráculo independente: aceita se e somente se .mp4 (sem diferenciar maiúsculas),
// video/mp4 e 0 < tamanho <= maxBytes.
function expectedOk(file, limits) {
  return (
    /\.mp4$/i.test(file.name) &&
    file.type === 'video/mp4' &&
    file.size > 0 &&
    file.size <= limits.maxBytes
  );
}

const baseName = fc.string({ maxLength: 20 });
const extension = fc.constantFrom(
  '.mp4', '.MP4', '.Mp4', '.mP4', '.mov', '.avi', '.mp4x', '.mp', '.mp4.txt', 'mp4', ''
);
const nameArb = fc.tuple(baseName, extension).map(([b, e]) => b + e);

const typeArb = fc.oneof(
  { weight: 3, arbitrary: fc.constant('video/mp4') },
  fc.constantFrom('video/quicktime', 'video/MP4', 'application/octet-stream', 'image/png', ''),
  fc.string({ maxLength: 15 })
);

const maxBytesArb = fc.integer({ min: 1, max: 10_000_000 });

// Tamanhos em torno dos limites (0, 1, max-1, max, max+1) e valores gerais.
const fileAndLimits = maxBytesArb.chain((maxBytes) =>
  fc
    .record({
      name: nameArb,
      type: typeArb,
      size: fc.oneof(
        fc.constantFrom(-1, 0, 1, maxBytes - 1, maxBytes, maxBytes + 1),
        fc.integer({ min: -1000, max: maxBytes * 2 + 10 })
      ),
    })
    .map((file) => ({ file, limits: { maxBytes } }))
);

test('Propriedade 1: aceita se e somente se .mp4, video/mp4 e 0 < tamanho <= maxBytes', () => {
  fc.assert(
    fc.property(fileAndLimits, ({ file, limits }) => {
      const r = validateFile(file, limits);
      assert.equal(r.ok, expectedOk(file, limits));
      if (r.ok) {
        assert.equal(r.error, undefined);
      } else {
        assert.ok(
          [MSG_EXTENSAO, MSG_TIPO, MSG_VAZIO, MSG_TAMANHO].includes(r.error)
        );
      }
    }),
    { numRuns: 300 }
  );
});

test('Propriedade 1: arquivo válido é sempre aceito, em qualquer caixa da extensão', () => {
  const validArb = maxBytesArb.chain((maxBytes) =>
    fc.record({
      base: baseName,
      ext: fc.constantFrom('.mp4', '.MP4', '.Mp4', '.mP4'),
      size: fc.integer({ min: 1, max: maxBytes }),
      maxBytes: fc.constant(maxBytes),
    })
  );
  fc.assert(
    fc.property(validArb, ({ base, ext, size, maxBytes }) => {
      const r = validateFile({ name: base + ext, type: 'video/mp4', size }, { maxBytes });
      assert.deepEqual(r, { ok: true });
    }),
    { numRuns: 200 }
  );
});

test('exemplos: limites de tamanho e rejeições por extensão, tipo e vazio', () => {
  const limits = { maxBytes: 100 };
  const f = (over) => ({ name: 'a.mp4', type: 'video/mp4', size: 50, ...over });
  assert.equal(validateFile(f({ size: 100 }), limits).ok, true);
  assert.equal(validateFile(f({ size: 1 }), limits).ok, true);
  assert.deepEqual(validateFile(f({ size: 0 }), limits), { ok: false, error: MSG_VAZIO });
  assert.deepEqual(validateFile(f({ size: 101 }), limits), { ok: false, error: MSG_TAMANHO });
  assert.deepEqual(validateFile(f({ name: 'a.mov' }), limits), { ok: false, error: MSG_EXTENSAO });
  assert.deepEqual(validateFile(f({ type: 'video/quicktime' }), limits), { ok: false, error: MSG_TIPO });
});
