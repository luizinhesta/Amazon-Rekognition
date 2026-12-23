import { test } from 'node:test';
import assert from 'node:assert/strict';
import fc from 'fast-check';
import { buildIndex, activeAt, smooth } from '../js/timeline.js';

// Feature: amazon-rekognition-video, Property 14: Consulta temporal das Detecções
// **Validates: Requirements 7.2, 7.4, 7.8**

const EPS = 1e-9;

const detArb = fc.record({
  t: fc.integer({ min: 0, max: 100000 }),
  id: fc.integer({ min: 0, max: 1000000 }),
});
const detsArb = fc.array(detArb, { maxLength: 60 });
const tMsArb = fc.integer({ min: -1000, max: 101000 });
const tolArb = fc.integer({ min: 0, max: 5000 });

test('Propriedade 14: activeAt retorna exatamente as detecções com 0 <= tMs - t <= tol', () => {
  fc.assert(
    fc.property(detsArb, tMsArb, tolArb, (dets, tMs, tol) => {
      const index = buildIndex(dets);
      const result = activeAt(index, tMs, tol);
      const expected = index.filter((d) => tMs - d.t >= 0 && tMs - d.t <= tol);
      assert.equal(result.length, expected.length);
      result.forEach((d, i) => assert.strictEqual(d, expected[i]));
      // lista vazia quando nada está ativo (Req. 7.8)
      if (expected.length === 0) assert.deepEqual(result, []);
    }),
    { numRuns: 200 }
  );
});

test('Propriedade 14: resultado independe de consultas anteriores (seek) e da ordem da entrada', () => {
  fc.assert(
    fc.property(
      detsArb,
      fc.array(tMsArb, { maxLength: 20 }),
      tMsArb,
      tolArb,
      (dets, seeks, tMs, tol) => {
        const index = buildIndex(dets);
        const fresh = activeAt(index, tMs, tol);
        // consultas em sequência arbitrária (avanço, retrocesso, saltos)
        for (const s of seeks) activeAt(index, s, tol);
        const after = activeAt(index, tMs, tol);
        assert.equal(after.length, fresh.length);
        after.forEach((d, i) => assert.strictEqual(d, fresh[i]));
        // índice reconstruído a partir da entrada invertida dá o mesmo conjunto de instantes
        const other = activeAt(buildIndex([...dets].reverse()), tMs, tol);
        assert.deepEqual(other.map((d) => d.t).sort((a, b) => a - b), fresh.map((d) => d.t));
      }
    ),
    { numRuns: 200 }
  );
});

test('Propriedade 14: buildIndex ordena por t sem alterar a entrada', () => {
  fc.assert(
    fc.property(detsArb, (dets) => {
      const copy = dets.map((d) => ({ ...d }));
      const index = buildIndex(dets);
      assert.deepEqual(dets, copy);
      assert.equal(index.length, dets.length);
      for (let i = 1; i < index.length; i++) assert.ok(index[i - 1].t <= index[i].t);
    }),
    { numRuns: 100 }
  );
});

const unit = fc.double({ min: 0, max: 1, noNaN: true, noDefaultInfinity: true });
const boxArb = fc.record({ left: unit, top: unit, width: unit, height: unit });

test('Propriedade 14: smooth fica entre as amostras anterior e seguinte', () => {
  fc.assert(
    fc.property(boxArb, boxArb, unit, (prev, next, alpha) => {
      const r = smooth(prev, next, alpha);
      for (const k of ['left', 'top', 'width', 'height']) {
        const lo = Math.min(prev[k], next[k]);
        const hi = Math.max(prev[k], next[k]);
        assert.ok(r[k] >= lo - EPS && r[k] <= hi + EPS, `${k}: ${r[k]} fora de [${lo}, ${hi}]`);
      }
    }),
    { numRuns: 200 }
  );
});

test('Propriedade 14: smooth devolve as extremidades em alpha 0 e 1 e limita alpha fora de [0,1]', () => {
  fc.assert(
    fc.property(boxArb, boxArb, (prev, next) => {
      const start = smooth(prev, next, 0);
      const clamped = smooth(prev, next, -5);
      const end = smooth(prev, next, 1);
      for (const k of ['left', 'top', 'width', 'height']) {
        assert.ok(Math.abs(start[k] - prev[k]) <= EPS);
        assert.ok(Math.abs(clamped[k] - prev[k]) <= EPS);
        assert.ok(Math.abs(end[k] - next[k]) <= EPS);
      }
      assert.deepEqual(smooth(prev, next, 7), end);
    }),
    { numRuns: 100 }
  );
});

test('exemplo: activeAt respeita a tolerância e smooth trata caixa ausente', () => {
  const index = buildIndex([{ t: 300 }, { t: 100 }, { t: 200 }]);
  assert.deepEqual(activeAt(index, 250, 100).map((d) => d.t), [200]);
  assert.deepEqual(activeAt(index, 50, 100), []);
  assert.deepEqual(activeAt(index, 300, 200).map((d) => d.t), [100, 200, 300]);
  const b = { left: 0.1, top: 0.2, width: 0.3, height: 0.4 };
  assert.deepEqual(smooth(null, b, 0.5), b);
  assert.deepEqual(smooth(b, null, 0.5), b);
});
