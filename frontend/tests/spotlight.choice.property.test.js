import { test } from 'node:test';
import assert from 'node:assert/strict';
import fc from 'fast-check';
import { createSpotlight, DEFAULTS } from '../js/spotlight.js';

// Feature: amazon-rekognition-video, Property 15: Escolha do ator de maior destaque
// **Validates: Requirements 8.2, 8.5**

const MIN = DEFAULTS.minConfidence;

const side = fc.double({ min: 0.01, max: 1, noNaN: true, noDefaultInfinity: true });
const boxArb = fc.record({
  left: fc.double({ min: 0, max: 1, noNaN: true, noDefaultInfinity: true }),
  top: fc.double({ min: 0, max: 1, noNaN: true, noDefaultInfinity: true }),
  width: side,
  height: side,
});
const confidence = fc.double({ min: 0, max: 100, noNaN: true, noDefaultInfinity: true });
// Poucos ids para forçar várias detecções do mesmo ator.
const idArb = fc.constantFrom('a', 'b', 'c', 'd', 'e');

const recognizedArb = fc.record({
  status: fc.constant('recognized'),
  celebrityId: idArb,
  name: fc.string({ maxLength: 8 }),
  identityConfidence: confidence,
  faceConfidence: confidence,
  box: boxArb,
});
const unidentifiedArb = fc.record({
  status: fc.constant('unidentified'),
  faceConfidence: confidence,
  box: boxArb,
});
const detectionsArb = fc.array(fc.oneof(recognizedArb, unidentifiedArb), { maxLength: 12 });
const tArb = fc.integer({ min: 0, max: 600000 });

const area = (b) => b.width * b.height;
const eligibleOf = (dets) =>
  dets.filter((d) => d.status === 'recognized' && d.identityConfidence >= MIN);

test('Propriedade 15: escolhe o elegível de maior área; sem elegíveis retorna nenhum ator', () => {
  fc.assert(
    fc.property(tArb, detectionsArb, (t, dets) => {
      const { actor } = createSpotlight().step(t, dets);
      const eligible = eligibleOf(dets);

      if (eligible.length === 0) {
        assert.equal(actor, null);
        return;
      }

      const maxArea = Math.max(...eligible.map((d) => area(d.box)));
      assert.notEqual(actor, null);

      // O ator escolhido é um dos elegíveis de maior área.
      const winners = eligible.filter((d) => area(d.box) === maxArea);
      assert.ok(winners.some((d) => d.celebrityId === actor.celebrityId));

      // A caixa devolvida é a de maior área daquele ator e vem de uma detecção elegível dele.
      assert.equal(area(actor.box), maxArea);
      assert.ok(eligible.some((d) => d.celebrityId === actor.celebrityId && d.box === actor.box));
      assert.ok(actor.identityConfidence >= MIN);
    }),
    { numRuns: 200 }
  );
});

test('Propriedade 15: não escolhe ator não identificado nem com confiança abaixo do mínimo', () => {
  const lowRecognized = fc.record({
    status: fc.constant('recognized'),
    celebrityId: idArb,
    name: fc.string({ maxLength: 8 }),
    identityConfidence: fc.double({ min: 0, max: MIN - 0.001, noNaN: true, noDefaultInfinity: true }),
    faceConfidence: confidence,
    box: boxArb,
  });
  fc.assert(
    fc.property(
      tArb,
      fc.array(fc.oneof(unidentifiedArb, lowRecognized), { maxLength: 12 }),
      (t, dets) => {
        assert.equal(createSpotlight().step(t, dets).actor, null);
      }
    ),
    { numRuns: 200 }
  );
});

test('Propriedade 15: a ordem das detecções não altera o ator escolhido (seletor novo)', () => {
  fc.assert(
    fc.property(tArb, detectionsArb, (t, dets) => {
      const a = createSpotlight().step(t, dets).actor;
      const b = createSpotlight().step(t, [...dets].reverse()).actor;
      assert.equal(a === null, b === null);
      if (a) assert.equal(a.celebrityId, b.celebrityId);
    }),
    { numRuns: 200 }
  );
});

test('exemplo: entre dois reconhecidos escolhe o de maior área; vazio retorna nenhum', () => {
  const mk = (id, w, h, conf = 99) => ({
    status: 'recognized',
    celebrityId: id,
    name: id,
    identityConfidence: conf,
    box: { left: 0, top: 0, width: w, height: h },
  });
  assert.equal(createSpotlight().step(0, []).actor, null);
  const r = createSpotlight().step(1000, [mk('x', 0.1, 0.1), mk('y', 0.4, 0.4), mk('z', 0.9, 0.9, 50)]);
  assert.equal(r.actor.celebrityId, 'y');
});
