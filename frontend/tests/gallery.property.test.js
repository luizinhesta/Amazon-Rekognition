import { test } from 'node:test';
import assert from 'node:assert/strict';
import fc from 'fast-check';
import { createGallery } from '../js/gallery.js';

// Feature: amazon-rekognition-video, Property 17: Galeria sem duplicidade
// **Validates: Requirements 9.2, 9.3, 9.4**

// IDs de um alfabeto pequeno para forçar repetições.
const idArb = fc.constantFrom('a', 'b', 'c', 'd', 'e');
const actorArb = fc.record({ celebrityId: idArb, name: fc.string() });
const seqArb = fc.array(actorArb, { maxLength: 60 });

test('Propriedade 17: galeria contém exatamente os IDs distintos, sem duplicidade', () => {
  fc.assert(
    fc.property(seqArb, (seq) => {
      const g = createGallery();
      for (const a of seq) g.observe(a);

      const ids = g.items().map((i) => i.celebrityId);
      const distinct = [...new Set(seq.map((a) => a.celebrityId))];

      assert.equal(new Set(ids).size, ids.length);
      assert.equal(g.count(), distinct.length);
      // ordem da primeira aparição
      assert.deepEqual(ids, distinct);
    }),
    { numRuns: 200 }
  );
});

test('Propriedade 17: ator repetido não é adicionado e é destacado', () => {
  fc.assert(
    fc.property(seqArb, (seq) => {
      const g = createGallery();
      const seen = new Set();
      for (const a of seq) {
        const before = g.count();
        const r = g.observe(a);
        if (seen.has(a.celebrityId)) {
          assert.deepEqual(r, { added: false, highlighted: true });
          assert.equal(g.count(), before);
        } else {
          assert.deepEqual(r, { added: true, highlighted: false });
          assert.equal(g.count(), before + 1);
        }
        seen.add(a.celebrityId);
      }
    }),
    { numRuns: 200 }
  );
});

test('exemplo: reset esvazia a galeria e entrada sem celebrityId é ignorada', () => {
  const g = createGallery();
  g.observe({ celebrityId: 'x' });
  assert.deepEqual(g.observe({}), { added: false, highlighted: false });
  assert.equal(g.count(), 1);
  g.reset();
  assert.equal(g.count(), 0);
  assert.deepEqual(g.items(), []);
});
