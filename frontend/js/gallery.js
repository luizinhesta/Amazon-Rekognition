// Galeria de atores identificados (módulo puro, sem acesso ao DOM).
// Requisitos 9.1 a 9.6.

/**
 * Cria uma galeria vazia de atores distintos.
 * @returns {{
 *   observe: (actor: {celebrityId: string}) => {added: boolean, highlighted: boolean},
 *   items: () => object[],
 *   count: () => number,
 *   reset: () => void
 * }}
 */
export function createGallery() {
  // Map preserva a ordem de inserção (ordem da primeira aparição).
  const store = new Map();

  return {
    /**
     * Registra um ator observado em cena.
     * - Ator novo: é adicionado (added=true, highlighted=false).
     * - Ator já presente: nada é duplicado e o item é destacado (added=false, highlighted=true).
     * - Entrada sem celebrityId válido é ignorada.
     */
    observe(actor) {
      const id = actor && actor.celebrityId;
      if (typeof id !== 'string' || id === '') {
        return { added: false, highlighted: false };
      }
      if (store.has(id)) {
        return { added: false, highlighted: true };
      }
      store.set(id, { ...actor });
      return { added: true, highlighted: false };
    },

    /** Itens na ordem da primeira aparição (cópia, sem expor o estado interno). */
    items() {
      return Array.from(store.values(), (item) => ({ ...item }));
    },

    /** Total de celebridades distintas identificadas. */
    count() {
      return store.size;
    },

    /** Esvazia a galeria (troca de vídeo). */
    reset() {
      store.clear();
    },
  };
}
