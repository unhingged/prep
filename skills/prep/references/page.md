# Reworking an element of a page

In page mode, `ask` returns `comments`: one entry per part, in document order, with:

- `id`: the part, like `e26`
- `kind`: heading, paragraph, item, row, table, list, figure, block…
- `html`: the part as it stands, with its `data-prep` ids
- `asks`: every comment on it. Each has `comment` (what the user wants changed) and `quote` (the words it's about; empty when it's about the whole part). The user can leave several: one per selection of words, plus one on the whole part. A comment on an image may have an `area` instead: the part of the image it's about, as fractions of its width and height from its top left corner (`{"x": 0.5, "y": 0.2, "w": 0.4, "h": 0.5}` is the right half, from a fifth of the way down). Look at the image file (the `src` in its HTML) to see what is there. An ask with `with` is one comment the user gave several parts at once: it names the other parts it's on (see below). An ask may also have `files`: images or documents the user attached to show what they mean (see below).

A `note` is an instruction for the whole document, with its own files in `note_files`. The result's `outline` lists every element, so you can find the ones it touches.

## One comment on several parts

An ask with `with` arrives on each of the parts it names, with the same `comment`. Read them all before you write any, and answer it once, across them: "make them consistent" means one style for every part, "make each shorter" means each part, and "put them in a better order" or "merge them into one" means a new arrangement.

- **Each part on its own:** rework every part as usual, one `rework` per part, or `--batch` with all of them.
- **A merge or a new order:** rework the element around them in one go (`--el` the list, the table, the section), without the `data-prep` ids of the parts you merge or move. The comments on parts your version leaves out are answered by it, and the result names them in `answered`. A comment on a part you keep, id and all, stays open: answer it too, or close it with `--none --reply` when the rework around it already did.

## Attached files

`files` (and `note_files`) list what the user attached: `name`, `type` and `path`. Open each one with the Read tool before you rework the part; you see images and PDFs as they are. They are references: a layout to follow, a tone to match, a screenshot of what's wrong, a logo, the facts to use. Take from them only what the comment asks for, and don't paste their text into the document unless it says so. A comment that is only "See the attached reference." means the file is the request: work out from it what should change, and say what you took from it in `--reply`.

## Writing the new version

Send the element's complete new HTML: one element, the same one, with `prep.py rework --session S --el ID --reply "…"` and the HTML on stdin through a quoted heredoc.

- **Keep the design.** Keep the tag, its classes and attributes, and the markup inside (`<b>`, `<small>`, `<td class="k">`, links, the source spans). Change the words, not the structure, unless the comment asks for a different structure.
- **One element in, one out.** A table row stays one `<tr>` with the same cells, a list item one `<li>`. To turn one element into several (split a paragraph, add a row), rework its parent (the list, the table, the section) instead; `rework` tells you which one.
- **Keep the ids** on the parts you keep (`data-prep="e14"` on an unchanged list item), so the user's marks on them still hold. Parts you add need no id; prep gives them one.
- **Answer every ask in one new version.** Each quoted ask changes its words and what they need around them; an ask with no quote is about the whole part. Leave the rest as it is.
- **Facts.** Keep names, numbers, dates and commitments unless the comment asks to change them. Don't invent a fact the document and the conversation don't give. If the comment needs one you don't have, use `--none --reply` and ask for it.
- **The language** stays the document's. Follow the house rules the document's project has (its CLAUDE.md, a style guide), such as no em dashes.

`--reply` is one short line the user sees next to the change ("Names out; the companies stay."). Leave out what the change already shows.

## Emails and other text pages

When the page was built from a text (an email, Markdown, Word, a PDF without its HTML), your HTML is turned back into that text at the end:
- Use plain markup: `<p>`, `<br>`, `<ul>`/`<ol>` with `<li>`, `<tr>` with `<td>`, and in a Markdown document `<strong>`, `<em>`, `<a>` and headings. Classes don't matter here.
- In a plain-text email, write no bold or italics: they would be dropped.
- A list item stays one `<li>`; its marker (`-`, `1.`) comes back from the original, and a numbered list is renumbered when items go.

## A comment on the whole document or a large part

A comment like "the whole email could be Hungarian" on a container (the whole page, a section, a list): rework the leaf parts inside it, not the container, so header lines, list markers and spacing come back unchanged. Send them in one go with `prep.py rework --session S --batch` and a JSON list on stdin (`[{"el": "e03", "html": "<p>…</p>"}, …]`), and end the list with the container's own comment closed: `{"el": "e01", "none": true, "reply": "Translated part by part."}`.

## Suggestions after a removal

When the result has `removed`, the user just turned those parts off. Check the parts that stay for anything that now points at nothing or adds up wrong, and suggest a change for each with `prep.py suggest` (SKILL.md, "What a removal breaks"). What to look for:

- **Numbers that included it:** a total, a sum, a budget line, a "from €…" price.
- **Counts:** "four phases", "three questions", "both options" when one is gone.
- **Lists that name it:** a summary, an agenda, a table of contents, an intro that announces the sections.
- **References:** "see below", "as in the table above", "the photography day" mentioned in the timeline.

Write each suggestion as the change itself ("Update the total: without the photography it's €14,800 + hosting."), not a question, with `because` naming the removed parts it depends on. A suggestion is the user's to accept; once accepted, you rework it like any comment.

## When the change can't be made part by part

Some documents are generated (a build script turns data or Markdown into the HTML), and some asks run through the whole document (code highlighting, a new type scale, a different layout). Then:

1. Make the change at the source, including every rework you already made here in this round, and build the document again.
2. `prep.py update --session S --reply "…"` takes the rebuilt HTML (the same file the page came from, or `--file` for another one) into this review. Parts that stayed the same keep their ids and marks; every part that changed, in its words or only its markup, shows as changed, word by word. The open comments count as answered.
3. `ask` again, as after any rework: the document reloads in its own place in the window.

`update` refuses a new version that would undo a rework already made here; put that change in the source too. Don't start a new prep on the rebuilt file: the window would show the same document twice.

## While you work

The window shows the user how far you got, part by part, with each `--reply`. Rework the parts one at a time, in document order, so they can follow; keep `--batch` for many small parts under one comment on a container.

## When nothing should change

`prep.py rework --session S --el ID --none --reply "why"`: the user sees your reply on the element and can comment again.

## Checks

- `rework` refuses several elements, an unknown id, or a version identical to the current one; fix and run it again.
- When the last comment is answered, the result says so. Run `ask` again: the next round shows the changes in place, word by word (removed words struck through, added ones highlighted), and the user can restore the original, comment again, or finish.
