---
purpose: Record workflow mistakes and concrete prevention lessons for future agents.
audience: agent
maintained_by: agent
---

# MISTAKES

- **2026-12-16: Prepared patches against guessed context before reading it.**
  Two patches failed their context checks without changing files. Read the
  discovery command's result before constructing the patch; batching a read
  with a guessed edit does not make the edit evidence-based.

- **2026-08-27: Isolated the test cache but not transient downloads.** The
  `tmp_cache` fixture redirected `app.cache` while `app.DOWNLOAD_DIR` still
  pointed into the checkout, so otherwise passing API tests left fixture media
  behind. Stateful workflow fixtures must redirect every write boundary, and
  the final `dirtree` pass must be checked for artifacts before committing.
- **2026-08-27: Used an authenticated endpoint as an unauthenticated readiness
  probe.** `/v1/models` returned HTTP 401 because oMLX was already ready, but
  `curl -f` treated that as unavailable and kept polling. For authenticated
  services, provide the configured credential or use a probe that distinguishes
  transport failure from an expected authentication response.
- **2026-08-24: Assumed BSD `stat` despite a GNU-preferring PATH.** A forensic
  size report used `stat -f %z`, which GNU `stat` interpreted as filesystem
  mode and produced noisy output. Use portable `wc -c` for byte counts when
  the active command provider is not established.
- **2026-08-18: Chained repository state changes in one shell command.** I ran
  `git add ... && git commit ...` despite the instruction to keep commands
  separate. Use one tool invocation per state-changing Git command so each
  result is independently visible and failures cannot hide intermediate state.
- **2026-06-12: Regex block-deletion ate neighboring functions — TWICE in one
  session.** Deleting "from `def X` to the next `def`" consumed the
  `@app.route("/")` decorator of the *following* function (turning / into a
  404 that no API test caught), and later "from route X to the next
  `@app.route`" consumed 8 TTS helper functions that lived between two routes.
  Lessons: (1) delete blocks only up to an EXPLICITLY NAMED next anchor, never
  a generic pattern; (2) after any mechanical sweep, diff the file and read the
  list of deleted defs before running tests; (3) keep a rendering/route-level
  test (`GET /`) — unit suites can stay green while the app is broken.
- **2026-06-10: Vacuous mutation test.** A merge-accumulation mutation
  initially survived because the test data let the buggy path win anyway.
  Mutation checks are only as good as the data's discriminating power — design
  fixtures where the correct algorithm and the plausible-bug diverge.
