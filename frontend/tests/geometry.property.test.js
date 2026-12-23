import { test } from 'node:test';
import assert from 'node:assert/strict';
import fc from 'fast-check';
import { videoContentRect, boxToPixels } from '../js/geometry.js';

// Feature: amazon-rekognition-video, Property 13: Conversão de coordenadas
// **Validates: Requirements 7.5**

const EPS = 1e-6;

const dim = fc.integer({ min: 1, max: 8000 });
const unit = fc.double({ min: 0, max: 1, noNaN: true, noDefaultInfinity: true });
const boxArb = fc.record({ left: unit, top: unit, width: unit, height: unit });

test('Propriedade 13: área de conteúdo mantém proporção e cabe no contêiner', () => {
  fc.assert(
    fc.property(dim, dim, dim, dim, (cw, ch, vw, vh) => {
      const r = videoContentRect(cw, ch, vw, vh);
      assert.ok(r.width > 0 && r.height > 0);
      assert.ok(r.x >= -EPS && r.y >= -EPS);
      assert.ok(r.x + r.width <= cw + EPS);
      assert.ok(r.y + r.height <= ch + EPS);
      // proporção preservada (erro relativo)
      const expected = vw / vh;
      const actual = r.width / r.height;
      assert.ok(Math.abs(actual - expected) <= expected * 1e-9 + EPS);
    }),
    { numRuns: 200 }
  );
});

test('Propriedade 13: caixa convertida fica contida na área de conteúdo do vídeo', () => {
  fc.assert(
    fc.property(dim, dim, dim, dim, boxArb, (cw, ch, vw, vh, box) => {
      const rect = videoContentRect(cw, ch, vw, vh);
      const p = boxToPixels(box, rect);
      assert.ok(p.width >= 0 && p.height >= 0);
      assert.ok(p.x >= rect.x - EPS);
      assert.ok(p.y >= rect.y - EPS);
      assert.ok(p.x + p.width <= rect.x + rect.width + EPS);
      assert.ok(p.y + p.height <= rect.y + rect.height + EPS);
      // e, por consequência, dentro do contêiner
      assert.ok(p.x + p.width <= cw + EPS);
      assert.ok(p.y + p.height <= ch + EPS);
    }),
    { numRuns: 200 }
  );
});

test('exemplo: vídeo 16:9 em contêiner quadrado gera letterbox centralizado', () => {
  const r = videoContentRect(800, 800, 1920, 1080);
  assert.equal(r.width, 800);
  assert.ok(Math.abs(r.height - 450) < EPS);
  assert.ok(Math.abs(r.y - 175) < EPS);
  assert.equal(r.x, 0);
});
