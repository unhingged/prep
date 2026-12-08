# Modifying a segment

A `modify` answer carries a `request`:

- `on`: `original` (the first rewrite) or `proposal` (the user chose "Modify again" on your previous rewrite)
- `text`: the text the request is about. Selections are offsets into this text.
- `instruction`: the user's words for the whole segment, or null
- `edits`: the selected parts, each `{start, end, text, instruction}`

## How to rewrite

**Only selections (`edits`, no `instruction`)**
- Change only the selected parts, each one as its own instruction says. Copy everything else exactly, character for character.
- "Remove this" means delete the selection and tidy the spacing and punctuation right around it.
- If a change needs a small fix just outside the selection to stay correct (an article, a capital letter, agreement), make that fix and nothing more.

**Only an instruction**
- Rewrite the segment as asked.
- Keep the facts, names, numbers, dates and commitments unless the instruction asks to change them.
- Keep the language, register and any Markdown structure (headings, lists) unless asked otherwise.

**Both**
- Apply each selection's instruction to its part, and the overall instruction to the whole segment.

**Formatted segments** (Markdown): keep the markup. Headings stay headings, list items keep their `- ` or `1. `, a table row stays one line with the same number of `|` cells, `**bold**` and links stay as they are, and figure lines (`![…](figures/…)`) are never edited. Change the formatting only when the instruction asks for it.

Write the **complete new segment**, not just the changed parts, and send it with `prep.py propose --session S --seg ID <<'EOF'` … `EOF`.

## Warnings from `propose`

- **"text outside the selected parts changed"**: compare your text with `request.text` outside the selections and restore what you changed by accident. If the change was a necessary fix next to a selection, keep it.
- **"identical"**: you changed nothing. Read the instruction again and rewrite.

Then run `ask` again. The user sees your rewrite as a word diff and can Accept, Modify again, Keep the original or Drop. Don't describe the change in chat; the window shows it.

## Writing as the user

If the result is text the user will send as themselves (their email, their message), and the vot skill is installed and set up (`/vot status` shows it initialized, with `apply_mode` chained or auto), finish the rewrite with vot's voice pass before proposing. Leave vot out for documents they only read or forward.
