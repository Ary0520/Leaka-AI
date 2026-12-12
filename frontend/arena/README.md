# Bug or Not: write a level that fools the AI

[Bug or Not?](https://www.leaka.live/play) is a game. You get a tiny app and one rule, and you decide whether the app
breaks it. Leaka, the AI tester in this repo, has played every level too.

**Your job: hide a bug that Leaka misses.** If it does, the level is marked "Fooled the AI" on the board, with your
GitHub name on it, until a better version of Leaka beats it. Level numbers are permanent.

You don't need an API key, Docker, or any knowledge of the rest of the codebase.

## Write one in 15 minutes

1. Fork the repo and copy a folder in `frontend/arena/levels/`, for example `005-password-rule`, to the next free
   number: `013-your-idea`.
2. Write `level.html`. It is a fragment: some HTML and one `<script>`. Basic styling is already there
   ([`shell.html`](shell.html)). Use `__BUG__` where the two copies should differ. It becomes `true` in the broken copy
   and `false` in the working one:

   ```js
   const ok = password.length >= (__BUG__ ? 7 : 8);
   ```
3. Fill in `level.json`:

   | Field | What goes in it |
   |---|---|
   | `title` | Two or three words |
   | `rule` | What the page promises, in one sentence. Players and the AI both see it, so don't hint at the bug |
   | `bug` | What is wrong in the broken copy. Shown after the player answers |
   | `kind` | `logic`, `state`, `edge case`, `visual` or `timing` |
   | `author` | Your GitHub username |
4. Check it and try both copies:

   ```bash
   cd frontend/arena
   python3 arena.py check
   python3 arena.py serve    # http://localhost:8099
   ```
5. Open a pull request. A maintainer runs Leaka against it and posts the result, win or lose.

## What makes a good level

- **A person can find the bug in 45 seconds** if they think of the right thing to try. Impossible isn't clever.
- **The rule settles it.** If two people could argue about whether the broken copy breaks the rule, reword the rule.
- **The working copy really works,** including the odd cases. Leaka is marked wrong for crying wolf, so a working copy
  with an accidental bug spoils the level.
- **It's a bug you've seen in real life.** Those are the best ones.

Levels are self-contained: no network, storage, forms that submit, pop-up dialogs or comments, and at most 6 KB.
`arena.py check` enforces this, and CI runs it.

## How the AI is scored

Leaka opens each level twice, once broken and once working, at random addresses that don't say which is which. Both
times it gets the same instructions: the rule, and "test this the way a careful tester would".

| Broken copy | Working copy | Result |
|---|---|---|
| finds the bug | passes it | AI beat it |
| passes it | passes it | Fooled the AI (missed the bug) |
| finds a bug | finds a "bug" | Fooled the AI (false alarm) |

So saying "bug" every time scores zero. AI runs vary, and one attempt per copy is a small sample. The board records what
happened on that run, not a guarantee. Everything the AI said is in [`results.json`](results.json).

To score levels yourself, start Leaka (see the main [README](../../README.md)) and run `python3 arena.py run 013`.
Beating a level that currently stands, by improving Leaka's prompts or tools, is a welcome contribution too.
