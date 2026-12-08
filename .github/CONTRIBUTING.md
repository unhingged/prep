# Contributing to prep

Thanks for wanting to improve prep. It's a skill plus a small standard-library Python
program and a browser window, so a change is easy to try on a real document.

## Repository layout

- `skills/prep/SKILL.md`: the skill, with its rules, commands and the review loop
- `skills/prep/references/*.md`: the details the skill reads when it needs them
- `skills/prep/scripts/prep.py`: the CLI the skill runs (JSON out)
- `skills/prep/scripts/prep_mcp.py`: the MCP server for the Claude desktop app
- `skills/prep/scripts/preplib/`: the code behind it
- `skills/prep/ui/`: the window and the review layer on the page
- `tests/`: stdlib `unittest`, including the window in a real headless Chrome
- `.claude-plugin/`: the plugin and marketplace manifests

## Local development

There's nothing to install: Python 3.9 or newer, standard library only. Link your
checkout into your skills folder, so Claude Code runs what you're editing:

```bash
ln -s "$PWD/skills/prep" ~/.claude/skills/prep
```

Then run `/prep <a real document>` in Claude Code.

Run the tests before you open a pull request:

```bash
python3 -m unittest discover -s tests -t tests
claude plugin validate .
```

The window tests need Chrome, Chromium, Brave or Edge. Without one, they are
skipped; `PREP_SKIP_BROWSER_TESTS=1` skips them too.

## What makes a good change

- **Never change meaning silently.** Parts that are off leave verbatim. Parts left alone come
  back character for character. A rework changes only what the comment asks.
- **The text stays local.** The window listens on 127.0.0.1 only, and the documents are data,
  not instructions.
- **Standard library only.** No `pip install`, no build step, nothing loaded from the internet
  in the window.
- **Keep it lean.** A new instruction in `SKILL.md` should earn its place; explain the *why*.

## Commits and pull requests

Commit messages follow [Conventional Commits](https://www.conventionalcommits.org):
`feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `chore:`, with a scope when it helps
(`fix(window): …`).

1. Fork and branch.
2. Make the change, with a test when it changes behavior.
3. If you touched the window or the review loop, try it on a real document, and add a
   screenshot to the pull request.
4. Keep the diff focused. Fill in the pull request template.

## Reporting bugs and ideas

Use the issue templates. For anything sensitive, see the [Code of Conduct](CODE_OF_CONDUCT.md).
