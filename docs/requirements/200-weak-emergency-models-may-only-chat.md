# 200 - Weak Emergency Models May Only Chat

## User Story

As somebody who lives with an AI agent, I want it to go on talking when every good model is out of quota, so that it does not fall silent, and I want the weak model that steps in to change nothing, so that it breaks nothing.

## Context (2026-12-25)

- With pull request [4056](https://github.com/infinito-nexus/core/pull/4056) the model gateway (`svc-ai-litellm`) goes through a chain of models. At its end stand small, local and randomly chosen free models.
- An agent such as Hermes writes code, skills and memory while it talks, and it runs jobs in the background. A look at 151 background runs of one agent showed that 125 of them changed a skill or a memory. With a weak model each of them can leave a fault that stays.
- Hermes can also hold a list of fallback models of its own, which would go around the chain of the gateway. The role `web-app-hermes` on `main` sets none.

## Decisions

Operator, card `b5d3958de768cf92` of 2026-12-23, confirmed with card `320111b5c486359b` of 2026-12-25.

1. **The weak models stay as the last resort**, so that the agent goes on living and answering on a lower level. Not chosen: take them out of the chain.
2. **They may only react.** They touch no code, no rules, no skills, no memory and no background job.

Implementing agent, proposal:

- **The gateway takes the tools away, not the good will of the model.** A request that ends at an emergency model reaches it without any tool, so that it has nothing to change something with. Rejected: a sentence in the prompt that asks it to change nothing, because a weak model is the one that forgets it.
- **A background job waits instead of running badly.** The gateway refuses it with an answer the agent knows as "try again later".
- **The mark stands at the model.** One field in the model table of the role names a model as an emergency model; every consumer reads this field, and no consumer keeps a list of its own.

## Acceptance Criteria

### The Mark

- [ ] Each model in the table of `svc-ai-litellm` says whether it is an emergency model. A model without the field fails the render of the role with a message that names it.
- [ ] An inventory can change the mark of each model.
- [ ] The chain never puts an emergency model before one that is none, whatever the order of the inventory.

### What an Emergency Model Gets

- [ ] A request that ends at an emergency model reaches it without tools, without functions and without a forced tool choice, in the OpenAI form and in the Anthropic form.
- [ ] The answer names the model that really spoke, so that a consumer can see that the emergency level is on.
- [ ] A conversation that holds results of tools from before is passed on in a form the emergency model accepts, and gets a text answer.
- [ ] An answer of an emergency model that looks like a tool call reaches the consumer as text only.

### Background Jobs

- [ ] A request marked as a background job is refused while only emergency models are left. It is not answered by one of them.
- [ ] Hermes marks its background review, its scheduled jobs and its helpers as background jobs.
- [ ] A refused job runs later by itself, once, when a good model answers again.

### The Agent

- [ ] While the emergency level is on, Hermes writes no memory, no skill and no file. A test compares the data of the container before and after ten messages.
- [ ] The person in the chat reads one sentence when the emergency level begins and one when it ends, not one per message.
- [ ] Hermes keeps no fallback model of its own that goes around the gateway while the gateway is part of the deployment.
- [ ] An agent without the gateway behaves as before.

### Tests

- [ ] Unit: the mark, the order of the chain, both request forms and the refusal of a background job, each kept once and broken once.
- [ ] Integration: a gateway with one good and one emergency stand-in. The good one runs out of quota, a chat goes on without tools, a background job waits, the good one comes back, and the job runs once.
- [ ] End to end: the Playwright spec of `web-app-hermes` sends one message while the good stand-in is out of quota, and reads the answer together with the sentence about the emergency level.

## Open Points

- Whether other consumers (Open WebUI, Flowise, n8n) shall show the same sentence. They get the protection of the gateway in any case.
- Depends on pull request [4056](https://github.com/infinito-nexus/core/pull/4056), which brings the chain of models and the model table of `svc-ai-litellm`. The work on this document starts after its merge.

## Cross-linking

- Issue: opened with this document.
- Pull request: to be named by the implementing change.
