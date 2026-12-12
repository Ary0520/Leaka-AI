---
name: leaka
description: Test the user's running web app in a real browser by using it like a person would, report only bugs that reproduce twice, then fix them and prove the fix. Use for /leaka, "test my app", "find bugs in my app", "QA this", "does this feature actually work", "try to break it", or after building or changing a user-facing feature in a web app. Not for unit tests, API-only services or code review.
---

# Leaka: find, fix, prove

Arguments, if any: a URL, what to focus on, or both.

## 1. Know what to test

- **URL:** use the one given. Otherwise find the running dev server (check the project's dev script and its port). If it
  isn't running, start it in the background and wait until it answers.
- **Only test what the user owns:** localhost, preview or staging. If the URL looks like production, or like someone
  else's site, ask first.
- **Focus:** use the user's words. Otherwise, if there are uncommitted changes or a feature branch, read the diff and
  name the user-facing behaviour it touches, for example "adding and removing items in the cart, and the total". On a
  clean main branch, leave focus out.
- **Login:** if the app needs one, look for a seeded test account in the project's docs or seed files, or ask. Pass it
  through the `LEAKA_LOGIN` environment variable as `user:password`, not on the command line.

## 2. Hunt

Run this in the background. It takes 2 to 10 minutes and prints each step as it goes:

```bash
npx -y github:Ary0520/Leaka-AI "<url>" --focus "<focus>" --out .leaka
```

It uses the user's own Claude Code, in a separate session with nothing but a browser, so it can't read the code and
talk itself into "that's how it's written". Add `.leaka/` to `.gitignore` if it isn't there.

Then read `.leaka/report.json`. `bugs` were reproduced twice. `unsure` were seen once and couldn't be replayed.

## 3. Report

Say how many bugs there are, then one line each: what goes wrong for a user, and how bad it is. Link
`.leaka/report.html`. No bugs is a fine answer: say what was tried. Never present an `unsure` item as a bug.

If the user only asked for testing, stop here and offer to fix them. If they asked for a fix, carry on.

## 4. Fix and prove

For each bug, worst first:

1. Find the cause in the code before changing anything. If the behaviour turns out to be intended, say so and skip it.
2. Make the smallest fix. Add a regression test if the project has tests.
3. Prove it by replaying that bug's own steps:

   ```bash
   npx -y github:Ary0520/Leaka-AI "<url>" --out .leaka/recheck --steps 25 --focus "Only this: <the bug's steps>. Expected: <expected>"
   ```

Call a bug fixed only when the replay shows the expected result. If it still happens, say so.
