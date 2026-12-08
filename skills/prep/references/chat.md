# The chat fallback

This is the same loop and the same session as the windows, asked with AskUserQuestion. It's used with `/prep --chat`, when `ask` returns `no-browser`, or when the user picks "Continue in chat". You can switch back to windows at any point with `prep.py ask`.

Run `prep.py next --session S`. It returns the next segment without opening a window. Then act on its `status`.

## `ask`: a new segment

1. **Show it in the chat.**
   - A bold header line: `**3/9 · Pricing**`, with `· part 2/4` for a piece of a split segment.
   - The brief, in italics.
   - The full content in a quote block.
2. **Ask with AskUserQuestion**, one question:
   - question: "What should happen to “Pricing”?"
   - header: "Section 3/9"
   - options: **Keep as is**, **Drop**, **Drop partly**, **Modify**. Each gets a one-line description. Leave out previews; the content is already in the chat.
3. **Record the answer:**

| Answer | Do this |
|---|---|
| Keep as is | `prep.py decide --session S --seg ID --action keep` |
| Drop | `prep.py decide --session S --seg ID --action drop` |
| Modify | Ask in plain chat how it should change. They can quote the exact words to change. Then run `prep.py decide --session S --seg ID --action modify --instruction "…"` and follow `references/modify.md`. |
| Text typed under Other | Treat it as a Modify instruction. |
| Drop partly | Ask a second AskUserQuestion with two options, below. |

**Drop partly** has two options:

- **Split into smaller pieces**: run `prep.py decide … --action split`, then cut the text (`references/segmenting.md`, "Splitting a segment") and run `prep.py split`. The pieces are asked next.
- **I'll say what to drop**: let them say it in chat. Then make a split plan whose cuts fall exactly at the edges of the parts to drop, run `prep.py split`, and decide each piece yourself with `decide --action drop` or `keep`. The kept text stays verbatim.

## `review`: your rewrite

Show your rewrite in a quote block. For a short segment, also show the original. Then ask with AskUserQuestion:

| Answer | Do this |
|---|---|
| Accept | `decide --action accept` |
| Modify again | Ask how, then `decide --action modify --instruction "…"` |
| Keep original | `decide --action original` |
| Drop | `decide --action drop` |

## Other statuses

- `needs-proposal`, `needs-split`: handle them as in SKILL.md.
- `done`: assemble (SKILL.md, step 4).

To go back, use `prep.py decide --seg ID --action reset` on the segment the user wants to answer again. `next` then returns it.
