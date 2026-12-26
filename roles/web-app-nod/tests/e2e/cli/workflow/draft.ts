const start = trigger({ type: 'n8n-nodes-base.manualTrigger', version: 1, config: { name: 'Start' } });
const greet = node({
  type: 'n8n-nodes-base.set',
  version: 3.4,
  config: {
    name: 'Greet',
    parameters: {
      mode: 'manual',
      assignments: {
        assignments: [{ id: 'greeting', name: 'greeting', value: expr('Hello {{ $json.name }}'), type: 'string' }],
      },
    },
  },
});

export default workflow('infinito-e2e-nod', 'infinito-e2e-nod').add(start).to(greet);
