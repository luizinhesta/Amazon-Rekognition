import { test } from 'node:test';
import assert from 'node:assert/strict';
import fc from 'fast-check';
import { convertFaceSearch, MIN_SIMILARITY } from '../js/facesearch.js';

// Feature: amazon-rekognition-video, Evolução 14.5: conversão do modo Coleção
// **Validates: Requirements 14.5**

const idArb = fc.constantFrom('a', 'b', 'c', 'd');
const boxArb = fc.record({
  left: fc.double({ min: 0, max: 1, noNaN: true }),
  top: fc.double({ min: 0, max: 1, noNaN: true }),
  width: fc.double({ min: 0, max: 1, noNaN: true }),
  height: fc.double({ min: 0, max: 1, noNaN: true }),
});
const matchArb = fc.record({
  celebrityId: idArb,
  similarity: fc.double({ min: 0, max: 100, noNaN: true }),
});
const detArb = fc.record({
  t: fc.integer({ min: 0, max: 600000 }),
  personIndex: fc.nat(5),
  box: boxArb,
  faceConfidence: fc.double({ min: 0, max: 100, noNaN: true }),
  matches: fc.array(matchArb, { maxLength: 4 }),
});
const inputArb = fc.record({ detections: fc.array(detArb, { maxLength: 40 }) });

function best(matches) {
  return matches.reduce(
    (b, m) =>
      !b || m.similarity > b.similarity || (m.similarity === b.similarity && m.celebrityId < b.celebrityId) ? m : b,
    null
  );
}

test('conversão: uma saída por entrada, recognized sse melhor similaridade >= 80', () => {
  fc.assert(
    fc.property(inputArb, (input) => {
      const snapshot = JSON.stringify(input);
      const { detections, actors } = convertFaceSearch(input);
      assert.equal(JSON.stringify(input), snapshot); // não altera a entrada
      assert.equal(detections.length, input.detections.length);

      detections.forEach((out, i) => {
        const src = input.detections[i];
        assert.equal(out.t, src.t);
        assert.deepEqual(out.box, src.box);
        const b = best(src.matches);
        if (b && b.similarity >= MIN_SIMILARITY) {
          assert.equal(out.status, 'recognized');
          assert.equal(out.celebrityId, b.celebrityId);
          assert.equal(out.identityConfidence, b.similarity);
          assert.equal(out.name, b.celebrityId);
        } else {
          assert.equal(out.status, 'unidentified');
          assert.equal('celebrityId' in out, false);
        }
      });

      const recognized = new Set(detections.filter((d) => d.status === 'recognized').map((d) => d.celebrityId));
      assert.deepEqual(new Set(actors.map((a) => a.celebrityId)), recognized);
      assert.equal(actors.length, recognized.size);
    }),
    { numRuns: 200 }
  );
});

test('conversão: usa namesById e tolera entradas inválidas', () => {
  const out = convertFaceSearch(
    {
      detections: [
        { t: 100, box: { left: 0.1, top: 0.1, width: 0.2, height: 0.2 }, matches: [{ celebrityId: 'x', similarity: 80 }] },
        { t: 'ruim', box: null, matches: [] },
        null,
      ],
    },
    { namesById: { x: 'Fulano' } }
  );
  assert.equal(out.detections.length, 1);
  assert.equal(out.detections[0].name, 'Fulano');
  assert.deepEqual(convertFaceSearch(null), { detections: [], actors: [] });
});
