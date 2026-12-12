# Benchmark: what does an AI tester miss?

Twelve small web pages. Each makes one promise ("however many times you tap Pay, you are charged once") and comes in
two copies: one keeps the promise, one quietly breaks it.

Leaka tests both copies, at random addresses that don't say which is which, with the same instructions. It beats a
page only if it **finds the bug in the broken copy and passes the working one**. A tester that shouts "bug" every time
scores zero.

## Latest result: 10 of 12

Model `openai/gpt-5.6-luna`, 12 December 2026, one attempt per copy, about ₹2 ($0.02) a run. Every verdict, in the
agent's own words, is in [`results.json`](results.json).

| Page | Result |
|---|---|
| Pay once | **Missed the bug.** Tapping Pay again while it's processing charges twice. Leaka only tried fast taps after the first payment had finished |
| Autosave | **False alarm.** Found the real bug in the broken copy, then failed the working copy over a nitpick |
| The other ten | Right on both copies |

Split the bill was replayed once and Autosave twice, because the pages themselves were flawed.

## Run it

```bash
python3 bench.py check            # validate the pages (CI runs this)
python3 bench.py serve            # look at them: http://localhost:8099
python3 bench.py run              # send Leaka at all of them (needs Leaka running)
python3 bench.py run 011          # just one
```

## Add a page

Copy a folder in `levels/` to the next free number. `level.html` is a fragment with one `<script>`; write `__BUG__`
where the copies differ (it becomes `true` or `false`). `level.json` holds the promise (`rule`), what is wrong (`bug`),
the `kind`, and your GitHub username. Bugs that bit you in real life are the best ones. Pages are self-contained: no
network, storage, dialogs or comments, 6 KB at most.
