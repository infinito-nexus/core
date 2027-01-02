"use strict";

function memoryStore() {
  const values = new Map();
  const pairs = new Map();
  const items = new Map();
  const runs = [];
  const at = (...parts) => JSON.stringify(parts);
  return {
    exclusive: async (sync, work) => ({ held: true, result: await work() }),
    of: (sync) => ({
      get: async (name) => values.get(at(sync, name)) ?? null,
      set: async (name, value) => {
        values.set(at(sync, name), structuredClone(value));
      },
      pairs: async (kind) => [...pairs.values()].filter((pair) => pair.sync === sync && pair.kind === kind),
      savePair: async (kind, pair) => {
        pairs.set(at(sync, kind, pair.left), structuredClone({ ...pair, sync, kind }));
      },
    }),
    items: async (sync) => [...items.values()].filter((item) => item.sync === sync),
    keepItem: async (sync, item) => {
      const earlier = items.get(at(sync, item.key));
      const mailedAt = earlier?.revision === item.revision ? earlier.mailedAt : null;
      items.set(at(sync, item.key), { ...item, sync, mailedAt });
    },
    clearItem: async (sync, key) => {
      items.delete(at(sync, key));
    },
    markMailed: async (sync, named) => {
      for (const { key, revision } of named) {
        const item = items.get(at(sync, key));
        if (item?.revision === revision && item.state === "failed") {
          item.mailedAt = new Date();
        }
      }
    },
    beginRun: async (sync, cause, startedAt) => {
      runs.push({ sync, cause, startedAt, finishedAt: null });
      return runs.at(-1);
    },
    finishRun: async (run, outcome) => {
      Object.assign(run, outcome);
    },
    runs: async (sync, limit) => runs.filter((run) => run.sync === sync).reverse().slice(0, limit),
    lastFinished: async (sync) => runs.filter((run) => run.sync === sync && run.finishedAt).at(-1)?.finishedAt ?? null,
    pruneRuns: async (before) => {
      runs.splice(0, runs.length, ...runs.filter((run) => run.startedAt >= before));
    },
  };
}

module.exports = { memoryStore };
