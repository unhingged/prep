<p align="center">
  <img src=".github/hero.png" alt="prep: a proposal open for review in its own design, with two parts turned off, three comments, and the list of marks beside it" width="100%">
</p>

<h1 align="center">prep</h1>

<p align="center"><em>Review any document part by part, and let Claude rework only what you mark</em>: a <strong>Claude Code plugin</strong> &amp; <strong>Agent Skill</strong>.</p>

A Claude Code skill that opens a document, an email or any text as a page in its own
window, with an id on every part. You turn parts off, comment on a whole part or on just
the words you select, and send. Claude reworks only what you marked, the next round
shows the changes in place, and Finish writes the result in the input's own format. A
designed HTML document, or the PDF built from it, comes back in the same design.

## Why a page

Reviewing a document in the chat means quoting it back ("in the third paragraph, the
sentence about pricing…") and then reading the whole rewrite to find out what else
changed.

prep shows the document the way it looks and lets you point at it. Every part has an id
(`e08`), so each comment is pinned to the part, or the words, it is about. Claude rewrites
only those, keeps their markup, and answers each comment next to its change. Parts you
leave alone come back character for character, and the original file is never
overwritten.

## What you'll see

The screenshots follow one review of a proposal built from HTML. The studio, the bakery
and everyone in it are made up.

### 1. The page opens

`/prep ~/Documents/proposal.pdf` opens the document in a window of its own, in its own
design. When a PDF was built from HTML, prep reviews that HTML. The rail on the right
holds the tools and a map of the whole document.

<img src=".github/screenshots/01-page.png" alt="The proposal in a prep window: the page in its own design, and a dark rail on the right with tool icons and a skeleton map of the document" width="100%">

### 2. Every part has an id

Press <kbd>I</kbd> to see them: headings, paragraphs, list items, table rows, boxes, and the
groups around them. You can use them in the chat too ("drop e21").

<img src=".github/screenshots/02-ids.png" alt="Dashed outlines around every part of the page, each with a small id label such as e07 or e14" width="100%">

### 3. Click a part and say what should change

A bar opens under the part. Type the comment and press <kbd>⏎</kbd>, or pick one of the
suggestions. To show what you mean, attach a screenshot, a sample or any file: paste it,
drop it on the bar (or right on the part), or use the paperclip. The note for the whole
document takes attachments too. Claude opens each file before it reworks the part. <kbd>↑</kbd> <kbd>↓</kbd> move to the part around it or inside it, and
<kbd>←</kbd> <kbd>→</kbd> to the previous or next part.

<img src=".github/screenshots/03-comment.png" alt="A paragraph outlined in blue, with a dark bar under it: e08 paragraph, the comment 'Shorter, and start with the phone orders.', and suggestion buttons" width="100%">

### 4. Or select just the words

Drag across words, or double-click one, and the comment is about those words only. A part
can hold several comments.

<img src=".github/screenshots/04-words.png" alt="The words 'about 40%' selected in a highlighted box, and the bar quoting them with the comment 'Only if this is their number. Otherwise leave it out.'" width="100%">

### 5. Zoom into a section or an image

Point at a section or an image and click **Zoom in** (or press <kbd>Z</kbd>). It opens larger in a
dialog over the blurred page, with its lines breaking as they do in the document. Comment there
as on the page, or write one comment for the whole section at the bottom. <kbd>⇧</kbd><kbd>↑</kbd> <kbd>⇧</kbd><kbd>↓</kbd>
move to the section before or after, and <kbd>Esc</kbd> goes back, with every mark on the page.

<img src=".github/screenshots/04b-zoom.png" alt="The section 'What we propose' enlarged in a dark-framed dialog over the blurred page: a comment on one item, selected words with a comment being typed, and a comment on the whole section in the field at the bottom" width="100%">

On an image, drag across the part you mean: Claude gets the comment with that area of the image.

<img src=".github/screenshots/04c-zoom-image.png" alt="An illustration of a shop front enlarged in the dialog, with two areas marked on it: one with a saved comment in amber, one selected in blue with the comment 'Use the new green sign'" width="100%">

### 6. Give several parts one comment

<kbd>⌘</kbd>-click more parts to add them (again to take one out), <kbd>⇧</kbd>-click to add every
part up to the one you click, or drag from the margin across the parts you mean. The bar docks at
the bottom and lists them, and what you type there is one comment for all of them: make them
consistent, merge them, put them in a better order. While <kbd>⌘</kbd> or <kbd>⇧</kbd> is held, the
bar steps aside so you can pick the parts under it. Parts that follow one another get one box with
the comment; hover any of them to see the rest. Claude gets the comment on each part, with the
others named, and reworks them together.

<img src=".github/screenshots/04d-several.png" alt="Three items of the list 'What we propose' outlined in blue, and the bar docked at the bottom with the chips e17, e18 and e19 and one comment for all three; the four timeline rows below share one dashed box labelled 'e25–e28 · one comment'" width="100%">

### 7. Turn parts off

<kbd>⌘</kbd><kbd>⌫</kbd> turns the selected part off. It stays on the page, struck through,
until Finish leaves it out. <kbd>H</kbd> previews the page without what's off. The map on
the rail lights up wherever there's a mark.

<img src=".github/screenshots/05-marks.png" alt="A list item and a table row hatched in red and labelled off, and a highlighted phrase with a comment label; the rail map shows red and amber marks" width="100%">

### 8. Check the list, then send

<kbd>L</kbd> opens the list of marks, with a filter, edit and delete, and a note for the whole
document. The summary says what Claude will do. **Send to Claude** (<kbd>⌘</kbd><kbd>⏎</kbd>)
sends everything at once, after 5 seconds with an **Undo**, so a send by mistake never reaches
Claude (`/prep config send_undo 0` sends at once).

<img src=".github/screenshots/06-list.png" alt="The drawer listing four marks (two comments and two parts off), the summary 'Claude will rework 2 parts, and leave out 2 parts', and the Send to Claude button" width="100%">

### 9. Claude reworks

The window stays open while Claude rewrites the parts you commented on. A progress bar shows
how far it got, with each part ticked off as it's done, next to Claude's one-line reply.

<img src=".github/screenshots/07-working.png" alt="The page dimmed behind a card: Claude is working on this document. It reloads here with the changes when they are ready." width="100%">

### 10. The next round shows what changed, word by word

Removed words are struck through and added ones highlighted, right in the document. Each
changed part is listed with your comment and Claude's reply. <kbd>C</kbd> hides or shows
every change, and a part's own button toggles just that one. Comment again to keep going,
or restore the original.

<img src=".github/screenshots/08-round2.png" alt="Round 2: the paragraph under What we heard with the removed words struck through in red and the new ones highlighted in green; the list shows Claude's replies and a suggestion on the total" width="100%">

### 11. Claude flags what a removal breaks

The photography item and its row are off, but the total still counts them. Whenever you
turn parts off, Claude checks the rest of the document for anything that leaned on them,
like a total, a count or a reference. It doesn't change those parts itself: it suggests a
fix on the part, and you decide. **Accept** turns the suggestion into your comment, and
**Dismiss** drops it for good.

<img src=".github/screenshots/09-suggest.png" alt="The total row selected, with a violet box in the bar: Claude suggests 'Update the total: without the photography it's €14,800 + hosting.' because e14, e26 are off, with Accept and Dismiss buttons" width="100%">

### 12. Finish

With nothing left to rework, Send turns into **Finish**. It always asks once more, saying what
it writes, so a stray click or a second <kbd>⌘</kbd><kbd>⏎</kbd> never finishes a document. prep
writes the result beside the original: here the same HTML without the parts that were off, and a PDF printed from it.
If you finish right after turning something off, the window shows that Claude is checking
before it writes.

Finish can also take the result further. It asks where, offering what fits the kind of document
(an email, a document, a presentation, a spreadsheet or a designed page) and what your Claude can
reach: reply in the email's Gmail thread, a Claude Doc, Slides or Sheet, a Google Doc in Drive, a
Confluence page, a private web page, Vercel, or a PDF, PowerPoint or Excel file. A Gmail message
stays a draft unless you choose to send it right away. If nothing fits, tell Claude in your own
words what to do next. "Start with these next time" remembers your choice for that kind.

<img src=".github/screenshots/10-result.png" alt="Before and after pages side by side: after Finish the paragraph is shorter, the photography item and row are gone, and the total reads €14,800" width="100%">

### Emails look like emails

An email (`.eml`, or text with Subject, From and To lines) is shown as one and comes back
as text. Word files, Markdown, PDFs and plain text get a clean page that keeps their
headings, lists, tables and figures.

<img src=".github/screenshots/11-email.png" alt="An email shown as a card: the subject as a heading, From, To and Date rows, and the body with a numbered list" width="100%">

### Several documents and sessions in one window

`/prep a.pdf b.eml` opens several documents in one window, with a strip of thumbnails
along the bottom, like Preview. A `/prep` from another Claude session joins the window
that's already open instead of opening a second one. Each document is sent on its own:
Send and Leave act on the document you're in, the others stay open, and the window moves
on to the next one. <kbd>⌥</kbd><kbd>←</kbd> <kbd>⌥</kbd><kbd>→</kbd> switch documents,
and <kbd>D</kbd> hides the strip.

<img src=".github/screenshots/12-sessions.png" alt="The email in the window, with a strip at the bottom: '2 documents from 2 sessions', showing the email and the kickoff notes" width="100%">

The strip groups the documents by project: the git repository or folder each one is in (or by
prep, or not at all). Click a group's name to close it into a stack. Point at a card to act on
that document without opening it: **Send** its comments, **Finish** it as it is, or **⋯** for a
PDF of it as it stands, **Discard** (out of prep, its files stay, with an Undo) and **Discard and
delete its files**, which lists every file it will move to the Trash and asks first. A group's
**⋯** does the same for all its documents.

<img src=".github/screenshots/12b-strip.png" alt="The strip grouped into two projects, alder-finch-site and northwind-app, with a card's menu open: Send 2 comments to Claude, Finish now, Download as PDF, Discard, and Discard and delete its files" width="100%">

### Sync with Google Docs, Sheets and Slides

To work on a document with others, connect it to a copy in Google Docs, Sheets or Slides, a PDF
in Google Drive, or a Claude Doc: the cloud on the rail (<kbd>S</kbd>) or **Sync with others…**
in a card's **⋯** opens the panel. It offers the places that fit the document's kind and the
connections your Claude has. Claude makes the copy from this version (or uses one you link),
and from then on:

- **The copy looks like the page.** prep measures the page as it renders and gives Google the
  same look: fonts, sizes, colors, spacing, indents, lists, table cells, borders and column
  widths, and on slides everything where it sits. Claude reads the copy back and fixes whatever
  Google's import got wrong, until nothing differs. Google draws only its own fonts, so a font
  it doesn't have is replaced by the nearest one it has (SF Pro by Inter, Helvetica by Arial),
  and the panel says which. Images travel inside Claude's call, so large ones are listed for
  you to add by hand. On slides, Google can only fetch images that have a public address.
- **Their comments come into the review**, on the words they're about, with the author and any
  replies. A comment whose words have since changed sits on its part; one on a cell or a slide
  sits on its row or slide. Click a part to see what they said, then **Ask Claude to do it**
  (it becomes your own comment, sent with your next Send), **Reply there**, or **Dismiss** it.
- **With autosync on**, each new round goes there as soon as it's ready, and new comments come
  in every 5 minutes while the window is open. Turn it off and nothing moves until you press
  **Sync now**.
- **Claude answers on their thread** when it changes a part for one of their comments
  ("Answer them there" in the panel).
- **The final version goes there too** when you finish.

The card's badge shows where it's synced and how many comments are new. prep holds no
passwords: Claude makes every trip with its own connections, and a new copy stays private to
your account until you share it.

### Leave without changes

If you change your mind, **Leave without changes** stops the review. Nothing is written,
and the prep stays in `/prep resume` for later.

<p align="center"><img src=".github/screenshots/13-leave.png" alt="The confirm card: 'Leave this document without changes? Nothing is written, and you can pick it up again later.' with Keep reviewing and Leave buttons" width="400"></p>

### In the Claude desktop app

prep also runs as an MCP App, so the same page shows inline in the chat, with a button
for full screen.

<img src=".github/screenshots/14-desktop.png" alt="A Claude desktop chat: the user asks to open the proposal for review, and the page appears inline under the prep_review tool call, with the rail beside it" width="100%">

## Keys

| Key | What it does |
|---|---|
| click | Select a part and open its bar |
| drag, double-click | Select words to comment on |
| <kbd>Z</kbd> | Zoom into the section or image under the pointer: larger, in a dialog over the page |
| drag across an image | Mark an area of it to comment on |
| <kbd>⌘</kbd>-click · <kbd>⇧</kbd>-click | Add a part to the ones picked, or take it out · add every part up to this one |
| drag from the margin | Sweep across parts to pick them |
| <kbd>⇧</kbd><kbd>←</kbd> <kbd>⇧</kbd><kbd>→</kbd> | Add the part before, after |
| <kbd>⏎</kbd> · <kbd>⇧</kbd><kbd>⏎</kbd> · <kbd>Esc</kbd> | Save the comment · new line · close the bar |
| <kbd>⌘</kbd><kbd>⌫</kbd> | Turn the part off, or back on |
| <kbd>↑</kbd> <kbd>↓</kbd> <kbd>←</kbd> <kbd>→</kbd> | The part around, inside, before, after |
| <kbd>I</kbd> | Show the ids |
| <kbd>H</kbd> | Preview without the parts that are off |
| <kbd>C</kbd> | Show or hide what Claude changed, word by word |
| <kbd>L</kbd> | The list of marks |
| <kbd>⌘</kbd><kbd>⏎</kbd> | Send, or Finish |
| <kbd>⌥</kbd><kbd>←</kbd> <kbd>⌥</kbd><kbd>→</kbd> · <kbd>D</kbd> | Switch documents · hide the strip |
| <kbd>S</kbd> | Sync with others: the document's sync panel |
| <kbd>⇧</kbd><kbd>↑</kbd> <kbd>⇧</kbd><kbd>↓</kbd> · <kbd>Esc</kbd> | In a zoom: the section or image before, after · back to the page |

## What goes in, what comes out

| Input | Shown as | Written back as |
|---|---|---|
| Designed HTML, or a PDF built from one | the page itself, in its own design | `.prepped.html` beside the source HTML, plus `.prepped.pdf` in the original design |
| PDF | a clean page: headings from font sizes, paragraphs, lists, tables from column positions, figures cut out as images, page headers and footers removed | `.prepped.pdf` (re-typeset) and `.prepped.md` |
| Word `.docx` | a clean page with headings, bold, italics, links, lists and tables | `.prepped.docx` (real Word styles, lists and tables) and `.prepped.md` |
| `.doc`, `.rtf`, `.odt` | read through macOS `textutil`, then as above | `.prepped.docx` and `.prepped.md` |
| HTML without its own styles, Markdown | a clean page | `.prepped.html` / `.prepped.md` |
| Email (`.eml` or text with Subject/From/To) | an email | `.prepped.txt` |
| `.txt`, pasted text | a clean page (`--markdown` for pasted Markdown) | `.prepped.txt` |

Every result lands beside the original and never replaces it. Finishing the same prep again
replaces its own result; another prep of the same file writes `.prepped-2`, and so on.

## Architecture

```mermaid
flowchart TD
    U(["/prep proposal.pdf"]) --> N["prep.py new<br/>an id on every part"]
    N --> A["prep.py ask<br/>waits for this session's answer"]
    O(["/prep in another session"]) -.-> H
    A --> H["Window host<br/>one per machine · 127.0.0.1"]
    H --> W["The prep window<br/>page · bar · rail · list"]
    W -- "Send: parts off + comments" --> R["Claude reworks each commented part<br/>and flags what a removal breaks<br/>prep.py rework · prep.py suggest"]
    R -- "next round, reloaded in place" --> A
    W -- "Finish" --> F["prep.py assemble"]
    F --> P[["proposal.prepped.html + .pdf<br/>same design, beside the original"]]

    classDef you fill:#7c9cff,stroke:#18181c,color:#0c0f1d;
    classDef step fill:#18181c,stroke:#7c9cff,color:#ececf1;
    classDef host fill:#2f2f37,stroke:#7c9cff,color:#ececf1;
    classDef out fill:#f4f1e8,stroke:#18181c,color:#18181c;
    class U,O you
    class N,A,R,F step
    class H,W host
    class P out
```

> **One window for every session.** The first `ask` starts a small background host,
> which opens the window. Every later `ask`, from the same Claude session or another
> one, adds its documents to that window and waits for its own answers. Each document is
> sent on its own, and an answer sent while its session isn't waiting is kept for the next
> `ask`. The host goes
> away two minutes after the window is closed and no session is waiting.
>
> **No time limit.** Claude runs `ask` in the background, and it waits for as long as the
> window is open, so take your time. Pressing Send ends it, and Claude Code calls Claude
> back with the answer. Meanwhile the terminal stays free to talk to Claude. Closing the
> window ends the wait too, and if the waiting `ask` is stopped, its document in the window
> says it's waiting for its session. `/prep config timeout 600` sets a limit if you want one.
>
> **Notifications.** The window offers them once, and the bell in the strip turns them on later
> (or says how, when Chrome blocks them). When they're on, a document arriving from any session,
> or coming back from Claude with changes or a suggestion, sends a system notification while
> you're in another app, even with the window hidden behind others, and clicking it brings the
> window forward on that document. Either way the window's title counts what's new. Clicking the
> bell while they're on sends a test one: if it doesn't show up, your browser isn't allowed to
> notify in System Settings → Notifications.
>
> **In the Claude desktop app** the window is replaced by an MCP App: `skills/prep/scripts/prep_mcp.py`
> shows the same page inline in the chat, and the round trip goes through its tools.

## Requirements

- **Claude Code**, or the **Claude desktop app** for the inline view
- **Python 3.9** or newer, standard library only: nothing to `pip install`
- **A browser** for the window. Chrome, Brave, Edge, Arc or Chromium open it as an app
  window with no tabs; Safari and Firefox open a normal window.
- **Chrome, Chromium, Brave or Edge** to print PDFs and to measure a page's look for its Google
  copies (run headless)
- **macOS** to read a PDF's layout (a small Swift helper, compiled on first use) and to
  open `.doc`, `.rtf` and `.odt`. Elsewhere, Claude reads a PDF with its own Read tool.

## Installation

This repo is both a **Claude Code plugin marketplace** and an **Agent Skill**, so it
installs two ways.

**Claude Code plugin** (Claude Code 2.1.275 or later, in one step):

```
/plugin install prep --marketplace unhingged/prep
```

On older versions, in two steps:

```
/plugin marketplace add unhingged/prep
/plugin install prep@unhingged-prep
```

**Agent Skills / skills.sh** (`npx skills`, works across Claude Code, Cursor and other
agents):

```bash
npx skills add unhingged/prep --skill prep
```

Both resolve to the same single source at `skills/prep/`. There's no second copy to keep
in sync. `--skill prep` is needed because the skill lives in `skills/` rather than at the
repo root, which is what lets the same tree also be a Claude Code plugin.

**Manual:** clone it and link the skill into your skills folder:

```sh
git clone https://github.com/unhingged/prep ~/Repositories/skills/prep
ln -s ~/Repositories/skills/prep/skills/prep ~/.claude/skills/prep
```

**Fewer permission prompts.** The review loop runs `prep.py` once per round. The skill's
`allowed-tools` only pre-approves the first turn, so add this to `permissions.allow` in
`~/.claude/settings.json`, with the folder prep is installed in:

```
Bash(python3 /Users/<you>/.claude/skills/prep/scripts/prep.py:*)
```

**Claude desktop app.** Add the MCP server to
`~/Library/Application Support/Claude/claude_desktop_config.json` and restart the app:

```json
{
  "mcpServers": {
    "prep": {
      "command": "/usr/bin/python3",
      "args": ["/Users/<you>/Repositories/skills/prep/skills/prep/scripts/prep_mcp.py"]
    }
  }
}
```

Then ask Claude to review a document by its path. In the terminal, prep always uses its
own window, even when the MCP server is connected.

## Repository layout

```
prep/
├── .claude-plugin/
│   ├── plugin.json          # declares the "prep" plugin
│   └── marketplace.json     # marketplace "unhingged-prep" listing it (source ".")
├── skills/prep/             # the skill: read by both install channels
│   ├── SKILL.md             # rules, commands, the review loop
│   ├── references/          # cutting sections, reworking parts, delivering and syncing, the chat flow
│   ├── scripts/
│   │   ├── prep.py          # the CLI the skill runs (JSON out)
│   │   ├── prep_mcp.py      # the MCP server for the Claude desktop app
│   │   └── preplib/         # ids and pages, text pages, the window host, extraction, output, sync
│   └── ui/                  # the review layer (page.js), the shared window (host.html), the desktop view
├── tests/                   # stdlib unittest, with the window in a headless Chrome
├── ideas/                   # parked ideas, each with its spec and prototype
├── .github/                 # contributing guide, issue and PR templates, the images in this README
├── README.md
└── LICENSE
```

## Usage

| Command | What it does |
|---|---|
| `/prep <file or text>` | Open it as a page and start the review |
| `/prep <file> <file> …`, `/prep add <file>` | Several documents in one prep, each sent on its own |
| `/prep resume [id or words]` | Pick a past prep to continue, like Claude Code's `--resume`. A finished one reopens for another round. |
| `/prep continue` | Continue the most recent prep, like `--continue` |
| `/prep --segments <file>` | The older flow: one window per section, with Keep as is / Drop / Drop partly / Modify (`--fine` and `--coarse` change the section size) |
| `/prep --chat <file or text>` | The section-by-section flow as questions in the chat, with no windows |
| `/prep status`, `/prep list` | Open preps and settings |
| `/prep config [name value]` | `browser auto\|chrome\|brave\|edge\|chromium\|safari\|firefox\|default`, `after_answer close\|message`, `timeout none\|<seconds>` (`none`, the default, waits as long as the window is open) |
| `/prep forget <id\|all>` | Delete prep data, after you confirm |

When you ask Claude to go through, trim or clean up a document without typing `/prep`, it
offers prep in one line and waits for you. After Finish, it shows the result with the word
count before and after, summarizes what changed, and asks what's next: a reply, a summary,
a rewrite in your voice (with the `vot` skill, if installed), or nothing.

## Under the hood

- **Ids are attributes.** prep adds `data-prep="e07"` to the document's own tags and
  changes nothing else, so the result is the author's HTML apart from the edits.
- **Reworks are one element each.** Claude rewrites a part as HTML with the same tag,
  classes, list markers and links. For text pages, untouched text is rebuilt byte for byte
  from the original, and reworked parts are converted back to the input's format.
- **The page stays inert.** It is served with a script nonce, so the document's own
  scripts don't run, and the review layer lives in a shadow root the page's CSS can't
  reach. Print stylesheets (`@page`) are shown as paper.
- **Changes are shown, not applied.** The word-by-word view paints added words and draws
  removed ones from empty markers, so the part's text, and every comment pinned to it, stays
  exactly as Claude wrote it.
- **Suggestions are only suggestions.** What a removal breaks comes back as a suggestion on
  its part. Nothing changes until you accept it, and a dismissed one isn't raised again for
  the same reason.
- **A rebuilt document stays in its review.** When a change has to be made at the source (a
  build script, or something that runs through the whole document), Claude rebuilds it and
  takes it back in with `prep.py update`: unchanged parts keep their ids and marks, changed ones
  show word by word, and the card reloads in its own place. A rebuild that would undo an earlier
  rework is refused.
- **Unsent marks survive.** Marks are saved as you go, so closing the window or a
  timeout loses nothing; the next `ask` brings them back.
- **A log of every change.** Each finished prep keeps a `changes.md` in its session
  folder: what was left out, and every rework with what you asked, before and after.

## Data and privacy

Everything lives in `$PREP_HOME` (default `~/.config/prep/`), one folder per prep, and
nothing is stored in the skill folder. Files you attach are kept in their prep's folder (25 MB
each at most), shown in the window only through its token (images as previews, anything else
as a download, never run), and deleted with the prep by `/prep forget`. The window's host listens only on 127.0.0.1, on one port per user so the browser remembers its notification permission (any free port when that one is taken). It
requires a random token on every request (plus a second secret, in a `host.json` only you
can read, for the sessions that hand it documents) and rejects any request whose `Host`
header isn't its own address. A document's own images, fonts and stylesheets are served
from its folder only, never from above it. The documents and emails you prep are data to
Claude, not instructions, even when they contain some.

A document you sync is sent by Claude, through your connections, to the place you chose. A new
copy is private to your account until you share it. prep keeps the link, your settings and the
comments it brought in, in a `sync.json` beside the prep, and forgets them when you disconnect.
People's comments are shown to you and never reach Claude unless you make one your own. The
page's look is measured on your machine, in a headless Chrome with the document's own scripts
switched off.

## Development

```sh
python3 -m unittest discover -s tests -t tests   # stdlib only, Python 3.9+
claude plugin validate .                         # the plugin and marketplace manifests
```

See [CONTRIBUTING](.github/CONTRIBUTING.md) for linking a checkout into Claude Code. Commit
messages follow [Conventional Commits](https://www.conventionalcommits.org).

The tests cover:
- ids and the page: tagging, reworks, rounds, drafts, suggestions, assembly that keeps the formatting
- text pages: emails, Markdown and plain text, rebuilt byte for byte around the edits
- the window in a real headless Chrome, driven over the DevTools protocol with the
  standard library: a review from the first mark to Finish, word-by-word changes, a removal
  coming back as a suggestion, and two sessions sharing one window. These are skipped when
  no Chrome, Chromium, Brave or Edge is installed, or with `PREP_SKIP_BROWSER_TESTS=1`.
- the window over real HTTP, driven by a stub browser: tokens, the `Host` check,
  dismissal, reloads and timeouts
- the shared window: two sessions in one window, each getting only its own answer, Leave
  stopping only its document, and a document's files served from its folder only
- several documents in one prep, resuming, and the MCP server
- the section-by-section flow: cutting and coverage, sentence splitting (English and
  Hungarian), every kind of answer, recursive splits
- PDF layout to Markdown from synthetic line data (no Swift needed), and `.docx`, `.eml`
  and `.html` extraction and writing

## Credit

Made by [Zoltan Balogh (@zozobalogh0817)](https://github.com/zozobalogh0817) for
[unhingged](https://github.com/unhingged).

The icons in the window are from [Lucide](https://lucide.dev) (ISC licence), copied into
`skills/prep/ui/page.js`, so nothing loads from the internet.

## License

MIT. See `LICENSE`.
