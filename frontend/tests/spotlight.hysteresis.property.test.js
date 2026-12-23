import { test } from 'node:test';
import assert from 'node:assert/strict';
import fc from 'fast-check';
import { createSpotlight } from '../js/spotlight.js';

// Feature: amazon-rekognition-video, Property 16: Histerese do Seletor_Destaque
// **Validates: Requirements 8.3, 8.4**

// Ator pequeno (A) e ator grande (B): B sempre vence por área quando ambos estão presentes.
function det(id, side) {
  return {
    status: 'recognized',
    celebrityId: id,
    name: `Ator ${id}`,
    identityConfidence: 99,
    box: { left: 0, top: 0, width: side, height: side },
  };
}
const A = () => det('A', 0.1);
const B = () => det('B', 0.5);

const holdArb = fc.integer({ min: 100, max: 3000 });
const challengeArb = fc.integer({ min: 100, max: 3000 });

// Lista estritamente crescente de inteiros em [1, max].
const sortedTimes = (max) =>
  fc
    .uniqueArray(fc.integer({ min: 1, max }), { minLength: 1, maxLength: 12 })
    .map((a) => [...a].sort((x, y) => x - y));

test('Propriedade 16: ator em destaque é retido enquanto a ausência não exceder holdMs', () => {
  fc.assert(
    fc.property(
      holdArb.chain((h) => fc.tuple(fc.constant(h), sortedTimes(h))),
      fc.boolean(),
      ([h, times], withOther) => {
        const sp = createSpotlight({ holdMs: h, challengeMs: 800 });
        assert.equal(sp.step(0, [A()]).actor.celebrityId, 'A');
        // A ausente em todos os passos seguintes (até holdMs inclusive); outro ator pode estar presente.
        for (const t of times) {
          const r = sp.step(t, withOther ? [B()] : []);
          assert.ok(r.actor, `deveria reter A em t=${t} (holdMs=${h})`);
          assert.equal(r.actor.celebrityId, 'A');
        }
        // Passado holdMs desde a última presença, o ator é liberado.
        const after = sp.step(h + 1, withOther ? [B()] : []);
        if (withOther) assert.equal(after.actor.celebrityId, 'B');
        else assert.equal(after.actor, null);
      }
    ),
    { numRuns: 200 }
  );
});

test('Propriedade 16: troca só ocorre após challengeMs contínuo do desafiante', () => {
  fc.assert(
    fc.property(
      challengeArb.chain((c) => fc.tuple(fc.constant(c), sortedTimes(c * 3))),
      ([challengeMs, times]) => {
        const sp = createSpotlight({ holdMs: 1500, challengeMs });
        assert.equal(sp.step(0, [A()]).actor.celebrityId, 'A');
        const s = times[0]; // primeiro instante em que B (maior área) aparece junto com A
        for (const t of times) {
          const r = sp.step(t, [A(), B()]);
          const expected = t - s >= challengeMs ? 'B' : 'A';
          assert.equal(r.actor.celebrityId, expected, `t=${t}, s=${s}, challengeMs=${challengeMs}`);
        }
      }
    ),
    { numRuns: 200 }
  );
});

test('Propriedade 16: interrupção do desafiante reinicia a contagem de challengeMs', () => {
  fc.assert(
    fc.property(
      challengeArb,
      fc.integer({ min: 1, max: 700 }),
      fc.integer({ min: 1, max: 700 }),
      (challengeMs, d, e) => {
        const sp = createSpotlight({ holdMs: 1500, challengeMs });
        sp.step(0, [A()]);
        sp.step(1, [A(), B()]); // B começa a desafiar
        sp.step(1 + d, [A()]); // desafio interrompido
        const t0 = 1 + d + e;
        assert.equal(sp.step(t0, [A(), B()]).actor.celebrityId, 'A'); // contagem reinicia
        assert.equal(sp.step(t0 + challengeMs - 1, [A(), B()]).actor.celebrityId, 'A');
        assert.equal(sp.step(t0 + challengeMs, [A(), B()]).actor.celebrityId, 'B');
      }
    ),
    { numRuns: 200 }
  );
});

test('exemplo: com padrões, A é retido por 1500 ms e B assume após 800 ms contínuos', () => {
  const sp = createSpotlight();
  assert.equal(sp.step(0, [A()]).actor.celebrityId, 'A');
  assert.equal(sp.step(1500, []).actor.celebrityId, 'A');
  assert.equal(sp.step(1501, []).actor, null);

  const sp2 = createSpotlight();
  sp2.step(0, [A()]);
  assert.equal(sp2.step(100, [A(), B()]).actor.celebrityId, 'A');
  assert.equal(sp2.step(899, [A(), B()]).actor.celebrityId, 'A');
  assert.equal(sp2.step(900, [A(), B()]).actor.celebrityId, 'B');
});
