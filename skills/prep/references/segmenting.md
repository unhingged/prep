# Cutting a text into segments

Each segment is one decision for the user. Things they might want to keep or drop independently belong in separate segments. Things they would always decide together belong in one.

## Where to cut

Read the whole source first, then cut by its own structure, in this order of preference:

1. **Headings.** One segment per section. Split a long section further by its paragraph groups.
2. **Email parts.** Header lines (From/To/Subject), the greeting, each topic of the body, the request or call to action, the sign-off with the signature, each quoted earlier message in a thread, and legal disclaimers or footers.
3. **Paragraph groups**, by topic, for plain prose.

How many segments to aim for:

| Flag | Segments |
|---|---|
| default | 5–15 |
| `--coarse` | 3–7 |
| `--fine` | 10–25 |

A very short text can be one or two segments. Avoid one-sentence segments, except for greetings, sign-offs and signatures, which people often drop.

## The plan

The plan is a JSON list in document order. `starts_with` is the segment's first words, copied verbatim. Each segment runs to where the next one starts, so you never copy the text itself.

```json
[
  {"title": "Greeting", "brief": "Opens the email to Anna.", "starts_with": "Hi Anna,"},
  {"title": "Pricing", "brief": "Lists the three tiers and the 20% annual discount.", "starts_with": "Our Basic plan is €12"},
  {"title": "Signature", "brief": "Name, role and phone number.", "starts_with": "Best, Zoltán"}
]
```

Run it with `prep.py segment --session S <<'EOF'` … `EOF`.

**`starts_with`**
- Use 4–10 words: enough to be unique after the previous segment's start.
- Differences in whitespace and line breaks don't matter. Every other character does, so keep punctuation, quotes and accents exactly as they are in the source.
- The first segment must start at the very beginning of the text. Text before it would be lost, so the script refuses.

**`title`**
- 2–5 words, in the user's language.

**`brief`**
- One or two sentences in the user's language, saying what the segment says.
- Be factual, with no judgment and no advice ("Lists the three tiers and the 20% annual discount", not "Important pricing info you may want to keep").
- Mention the names, numbers and dates that matter, so the user can decide from the brief alone.

**If `segment` fails**, the error names the entry that failed: an anchor that isn't in the text, or one that is out of order. Fix that entry and run it again.

**To re-cut a session** that already has decisions, add `--force`, which throws those decisions away. Ask the user first.

## Formatted documents

When the session's `format` is `markdown`, the source is Markdown that mirrors the document's structure: `#` headings, paragraphs, `- ` and `1. ` lists, `| … |` tables, and `![Figure 1](figures/p3-1.png)` lines for figures cut out of a PDF. Cut along that structure so every segment is whole blocks:

- **Start every segment where a block starts:** a heading, a paragraph, a list item, a table or a figure. `starts_with` may include the marker (`## the setup`) or leave it out (`the setup`); prep snaps back to the start of the line. A start in the middle of a line is refused.
- **Start sections at their heading,** so the heading travels with its section.
- **Keep a table whole** in one segment; a cut between its rows is refused. The user can still drop single rows with Drop partly.
- **Keep a figure with its caption** (the paragraph right after it).
- Give a figure segment a brief that says what the figure shows, so the user can decide without opening the image.

## On the page

When the session is a page, the sections are not shown as labels: they group their parts, so a section of two or more blocks can be turned off as a whole or selected with ↑. The same plan format applies, with two differences:
- An email's Subject/From/To lines sit above the sections, so the plan may start after them, at the greeting.
- Sections can be cut again only before the user has marked anything.

## Splitting a segment

This is "Drop partly → Split into smaller pieces", the recursive path. `ask` returns the segment's `text`. Cut that text the same way:

- Use 2–6 pieces, and at least 2.
- The first piece starts at the start of the segment's text.
- The cuts follow the units the user would decide on: clauses, list items, sentences or sentence groups. In a formatted segment, a piece may start mid-paragraph, but never inside a table row.

Run it with `prep.py split --session S --seg ID <<'EOF'` … `EOF`. The pieces get ids like `3.1` and `3.2` and are asked next, each with the same four options. One of them can be split again.
