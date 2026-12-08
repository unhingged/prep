# Background agent: Claude at work, visibly and stoppably

**Status:** parked, 4 December 2026. Two pieces of the same discussion were built on their own: a 5-second Undo after Send, and a second check before every Finish.
**Prototype:** [`BACKGROUND_AGENT_PROTOTYPE_2026-12-04.html`](BACKGROUND_AGENT_PROTOTYPE_2026-12-04.html). Open it in a browser and press Send on the rail.

## The problem

When the user sends a document, the window shows little until Claude is done:
- a progress card ticks off parts as `prep.py rework` calls come in, with Claude's one-line reply;
- nothing shows which part Claude is on, what it opened, or whether it's stuck;
- the user's Claude session is busy reworking the whole time, so they can't talk to it;
- several documents sent at once are reworked one after another;
- once sent, nothing can be stopped.

## The idea

1. **One background agent per document per round.** When `ask` returns `rework`, the user's Claude session doesn't rework the document itself. It starts one agent for it (the Agent tool, in the background) with a brief, and stays free. A second document sent at the same time gets its own agent, so documents are reworked in parallel.
2. **The page shows the work live.** Instead of a cover:
   - each part changes in place as soon as it's done, with the change word by word;
   - the part being worked on is outlined ("Claude is on this");
   - the parts still waiting are dimmed.
3. **A side panel lists what happens:**
   - the agent's state and a running clock;
   - how many parts are done and which one is current;
   - each part with the comment it answers, then Claude's reply and how many words changed;
   - a short log: started, files opened, each part done or left as it was.
4. **Stop, at any time:**
   - **Stop, keep what's done:** finished parts stay; the rest go back to waiting, with the user's comments unsent.
   - **Stop and undo the round:** every part changed this round goes back to its original (prep keeps them), and the comments come back unsent, ready to fix and send again.

## How it works

1. **The user sends.** The answer waits 5 seconds in the window with an Undo (built), then goes to the session as today.
2. **The user's session starts an agent** for each document in the result, with a brief. It stays free: the user can keep talking to it.
3. **The agent reworks part by part, in document order,** each part with one `prep.py rework --session <its session> --el ID --reply "…"`. It opens the attachments a comment carries when it needs them.
4. **The window shows each part as it lands.** The host already reads each document's session for progress; it reloads the changed parts in place instead of waiting for the round to end.
5. **The agent finishes; the session checks its work** (the `changed` parts and replies) and runs `prep.py ask` again. The next round opens in the same window.

### The brief the session writes

```
Rework “Q4 status report” (prep session 20261203-q4-…), round 1: 4 comments, from prep.py ask (pasted below).
For: the Northwind team; Hungarian readers; no em dashes.
Earlier in the chat: keep the numbers exactly as written.
Rules: references/page.md. One element in, one out; keep ids and markup.
Report each part with prep.py rework --reply "…", in document order.
If prep refuses with "stopped by the user": stop at once, and say so.
```

The agent knows only its brief, so the session writes into it what matters from the conversation: the document's purpose, voice and house rules, and decisions taken in the chat.

## What changes in prep

| Piece | Change |
|---|---|
| Round state | The page session gets `round_state`: `working`, `stopped`. The host sets it when a send is delivered, and on Stop. |
| Stop | A new window action, `POST /answer {"action": "stop", "doc": key, "mode": "keep" or "undo"}`. **keep:** the requests not done stay open as the user's drafts. **undo:** every part in `changed` with this round's number goes back to `original` (the same code as Restore), and this round's requests become drafts again. |
| Refusal | `prep.py rework` on a session whose round is `stopped` fails with exit 2 and "stopped by the user", so a running agent ends at its next step. |
| Current part | Not stored: the first request not done yet, in document order, since the agent works in that order. |
| Activity | The session keeps a short log of what prep sees: rework done, left as it was (`--none`), attachments read (through a new `prep.py file --session S --id …` that also logs the read), round started or stopped. The host's state hands it to the window. Nothing extra for the agent to narrate. |
| Live parts | The window reloads a changed part in place (or the whole page, keeping scroll and marks) when the session's `changed` grows, instead of waiting for the next round. |

## What changes for Claude (SKILL.md)

- On `answered` with `rework`, start an agent per document with the brief above, in the background, unless the round is small: one short document with a comment or two is quicker to do in the session.
- While agents run, the session stays free. When they're done, it checks their work and asks again.
- If the window reports a stop while an agent runs, stop that agent's task too (it will also stop itself at its next `rework`).
- Never two agents on one document: prep writes each session without locks, and one writer keeps it safe.

## Limits, on purpose

- **Only from the user's session.** prep never starts Claude by itself (no headless `claude -p`): an agent is a task in the user's session, visible in /tasks and stoppable there, and spending tokens the user can see.
- **Context is handed over, not shared.** That's the price of a free session: the brief has to carry it.
- **More tokens** than reworking in the session: each agent reads the document and the rules again.
- **Consistency across documents:** parallel agents can drift apart in style. The brief carries the same rules to each, and the session checks the results.

## Open questions

1. **When to use an agent:** always, or above a size (more than five comments, several documents)?
2. **How many in parallel:** a cap, say three, for a large prep of several documents?
3. **The desktop app:** the MCP path has no Agent tool in the same way. Should it keep reworking in the conversation?
4. **Showing cost:** should the panel show time only, or also how much the agent read?

## A possible order of work

1. The live page and the activity panel, with the session still doing the work. These are useful on their own, without any agent.
2. Stop, with keep and undo, and the refusal in `rework`.
3. The agent: the brief, starting it in the background, checking its work, stopping its task.
4. Parallel agents for a prep of several documents.
