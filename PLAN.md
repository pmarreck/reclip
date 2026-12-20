---
purpose: Track active and recently completed ReClip work with dated verification.
audience: agent
maintained_by: agent
---

# PLAN

## Active: Preserve media without automatic re-encoding (2026-12-16)
- [x] Serve native cached audio/video with accurate filenames and format
      labels; preserve WebM, Opus, Ogg, AAC, MP3, and other source codecs.
      Curiosity poke: legacy MP3 derivatives must never outrank a preserved
      source, and cached WebM must still work after a page reload.
      Completed 2026-12-16 22:15 EST: native cache formats and dynamic labels.
- [x] Remove lossy extraction fallbacks, forced MP4 containers, and automatic
      MP3 compatibility copies. Keep generated speech as WAV.
      Completed 2026-12-16 22:15 EST: stream copy or clear error; no lossy fallback.
- [x] Replace oversized STT AAC re-encoding with lossless audio chunks and
      merge their transcript/word timestamps back onto the original timeline.
      Curiosity poke: variable bitrate chunks may exceed the upload limit;
      never silently encode a smaller file or drop transcript segments.
      Completed 2026-12-16 22:15 EST: size-validated chunks and absolute timestamps.
- [x] Prove encoded audio packet hashes survive extraction, verify native
      download/cache/UI paths, run the full suite and builds, then deploy.
      Completed 2026-12-16 22:18 EST: 552 tests, package and sandboxed Nix
      checks pass. AAC/Opus/Vorbis/MP3 extraction retains every packet; AAC
      and Opus chunking retain every packet and restore timestamps. Live
      M4A HTTP download SHA-256 equals its original cached file. Service
      restarted and healthy; native cache formats and rendered JS verified.
      Browser automation is unavailable, so visual layout remains unverified.
- [x] Commit and push with exact-commit Nix test evidence. Completed
      2026-12-16 22:19 EST: `b35bc4f` pushed to origin/main after the
      required `checks.aarch64-darwin.test` evidence check passed.

## Completed: YouTube format fallback and concurrent requests (2026-12-16)
- [x] Reproduce Android-client format unavailability with a persistent test;
      share the default-client retry between audio downloads and text actions.
      Curiosity poke: storyboard-only results must not become cached audio.
      Completed 2026-12-16 16:53 EST: unavailable formats and metadata-probe
      timeouts retry the default client; the supplied video's audio was
      downloaded successfully and validated with ffprobe.
- [x] Coordinate same-video work and publish cache files/metadata atomically.
      Curiosity poke: different videos must still proceed concurrently, and
      nested transcription/diarization calls must not deadlock.
      Completed 2026-12-16 16:53 EST: deterministic thread tests cover shared
      acquisition, independent videos, atomic publication, and responsive HTTP
      requests while two background actions remain busy.
- [x] Replace per-job browser streams with tested short status polling.
      Curiosity poke: asynchronous TTS completion must stop polling too, and
      temporary network failures must not abandon a running background job.
      Completed 2026-12-16 16:53 EST: Node tests exercise ten jobs, retries,
      async completion, and cancellation. Full suite: 521 passed; package and
      sandboxed Nix test check passed; rendered JavaScript parses cleanly.
- [x] Run the complete suite and builds, verify the supplied video through
      the live workflows, and restart the service. Completed 2026-12-16
      17:00 EST: live 192 kbps MP3 and a 2,767-character summary succeeded;
      ten status monitors completed and the API stayed responsive. Restored
      oMLX's ffmpeg PATH for this instance. Browser automation unavailable;
      JavaScript behavior, rendered syntax, and live HTTP requests verified.

## Completed: Refresh media dependencies (2026-12-07)
- [x] Record the pinned tool versions and run the baseline suite: 504 passed.
- [x] Refresh flake inputs: yt-dlp 2026.08.19 -> 2026.11.23, gallery-dl
      1.32.8 -> 1.32.19, FFmpeg 9.0 -> 9.0.2, Python 3.12.13 -> 3.12.16.
      Completed 2026-12-07 18:13 EST.
      Curiosity poke: the running service uses `.service-runtime`, so a
      lockfile update alone does not activate the new decoder/extractor tools.
- [x] Run the complete suite (504 passed), build the package/runtime, and
      verify AAC/M4A, Opus/WebM, Vorbis/Ogg, MP3, and diarization PCM decoding.
      Activate the GC-rooted runtime and restart the LaunchAgent; the live
      service API is healthy. Completed 2026-12-07 18:13 EST.
- [x] Register the existing Nix test check with the global Git push-evidence
      gate; the sandboxed check passes. Completed 2026-12-07 18:15 EST.

## Someday: rewrite ReClip+ out of Python (Peter, 2026-10-10)
- [ ] Port ReClip+ to a better language; Peter floated it as his first real
      Roc project. Keep new Python minimal until then, with pure cores
      (filenames, playlist resume, playlist snapshot diff) separated from I/O
      so they port cleanly.

## Next: Unlimited cache with size awareness + age purge (Peter, 2026-10-12)
Why: per-video prompt edits live in cache meta.json; LRU eviction at 1 GB
could silently delete them.
- [x] Remove max_mb / LRU eviction (and RECLIP_CACHE_MAX_MB). 11:30 EDT.
- [x] Show total size + free disk space (cache bar, footer, CLI `cache`).
- [x] Purge entries not used in N days/weeks/months (by last_accessed;
      half-written entries without meta use dir mtime); pinned are exempt.
- [ ] Optional: `reclip cache purge --older-than` CLI parity.

## Next: Editable prompts per run (Peter, 2026-10-12)
Goal: before a summary, translation or diarization (speaker naming) runs, the
UI shows its prompt for editing. Edits never change the defaults; they are
kept as metadata on that video. Built-in insertions appear as text tokens
(e.g. `{language}`, `{transcript}`) substituted at run time.
- [x] Peter chose: optional ✎ per button; edit reused for that video until
      Reset; system + user message both editable. 2026-10-12 10:58 EDT.
- [x] Pure core `prompt_templates.py`: known-token-only fill, unknown-token
      report, default templates byte-identical to the old prompts. 5906d31.
- [x] API: GET/DELETE /api/prompt; runs accept `prompt`; per-video
      `prompt_overrides` + `prompts_used` in cache meta; cached output only
      served if made by the current template; bad tokens -> 400. 5906d31.
- [x] UI: ✎ beside Diarize and each action; editor with token legend,
      System/User, params, Run / Reset to default / Cancel. 11:06 EDT.
- [ ] Peter to eyeball the editor in the browser (layout not yet seen).

## Next: Queryable transcript corpus (Peter, 2026-10-11)
Goal: ~/Code/nde-transcriptions becomes a repository of accounts he can
compile metadata about or query with AI.
- [x] Experiencer name(s) in brackets before the extension. 2026-10-11 18:09 EDT.
- [x] Markdown output with frontmatter: Greyson NDE Scale slugs as fixed
      vocabulary + free tags/topics (Peter chose this), built into
      `reclip playlist` (Peter chose in-reclip over a one-off). a7d54ea.
- [x] Existing .txt upgraded in place by the next playlist run; manifest
      updated; old files to Trash. 2026-10-11 18:09 EDT.
- [x] Conversion run: 121/135 written, 14 unavailable, 0 failed, 0
      profile_error; #135 (Jeremy Down) transcribed fresh. 2026-10-11 21:29 EDT.
- [x] Two hand-added #39 files converted (cached profiles). 21:30 EDT.
- [x] Spot-check names: unified 5 LLM spelling variants by one-off script
      (Vinney Todd/Vinney Tolman, William/Bill Tortorella, Jeffery/Jeff Olsen,
      Brianna/Bri Lafferty, Crone/Krohn); manifest updated, retellings
      relinked. Backup: .backup-after-markdown-2026-10-11.tar.gz. 21:30 EDT.
      Note: #18 and #115 share a title but are different people (Jacob King,
      Salvador Mello).
- [x] Durable fix for spelling variants: hand-kept `.experiencers.json` in the
      playlist folder, applied to new files and to existing frontmatter on
      every relink (existing filenames are not renamed). 99a2f83, 23:42 EDT.
- [x] New #136 (Olivia Imsirovic) transcribed; NDE_Accounts.md rebuilt (124
      accounts) and resent to thelio-nixos, sha256 matches. 23:48 EDT.
- [ ] Optional: variant spellings remain inside transcript bodies, speaker
      labels and summaries (e.g. "Elizabeth Crone" in #87/#98/#114 text,
      "William Tortorella:" labels in #17). Frontmatter is clean.
- [x] Profile concurrency measured with a reverse-order prewarmer: ~3.7 s/KB
      with two at once vs 3.3-4.7 s/KB alone, so roughly break-even (long
      prompts, short replies). No `--jobs` option built. 19:30 EDT.
- [x] ~/Documents/NDE_Accounts.md (123 accounts, 4.08 MB) scp'd to
      thelio-nixos:~/Documents/, sha256 matches. 21:30 EDT.

## Active: Weekly playlist snapshot + "Gone Missing" report (2026-10-10)
- [x] Move `safe_filename` to `filenames.py` (refactor under existing tests). 2026-10-10 10:14 EDT.
- [x] Pure core `playlist_archive.py`: placeholder classifier, known-title
      ledger keyed on video ID, gone-missing diff (placeholder vs dropped),
      titles-file and report renderers, case-insensitive filename dedupe.
      Curiosity poke: a failed playlist fetch must carry last week's entries
      forward, never report the whole playlist as dropped. Vanished playlists
      keep their titles file and are reported. Done 2026-10-10 10:25 EDT.
- [x] `reclip playlists snapshot` into ~/Documents/YouTube Playlists, with
      `Gone Missing/YYYY-MM-DD.md`; a renamed playlist's old file goes to Trash.
      Browser from RECLIP_YOUTUBE_ACCOUNT_BROWSER. Done 2026-10-10 10:30 EDT.
- [x] Weekly launchd job, Sunday 03:00, via the GC-rooted service runtime
      (`reclip playlists schedule`). Installed and kickstarted once; it reads
      Firefox Nightly cookies under launchd. 2026-10-10 10:35 EDT.

## Active: oMLX launch-path race after reboot (2026-10-06)
- [x] Diagnose "ffmpeg not found" on transcription. Completed 2026-10-06
      13:54 EDT: after the 2026-10-04 reboot, macOS reopen-at-login launched a
      second oMLX through LaunchServices (bare launchd PATH) 12 s before the
      LaunchAgent copy and took port 8000. oMLX resolves ffmpeg only via
      `shutil.which` (`mlx_audio/audio_io.py:77`), so its launch PATH decides.
- [x] Restore service: stop the stray instance, kickstart `com.omlx.app`, and
      verify an AAC/M4A probe transcribes through the live server. Completed
      2026-10-06 13:56 EDT.
- [x] Retire the `omlx-patches` overlay (moved to Trash). Upstream 0.7.0rc1
      ships native Qwen2-decoder embeddings (jundot/omlx#686). Completed
      2026-10-06 13:56 EDT.
- [x] Declare the launchd user PATH in the nix-darwin flake
      (`darwin-configuration.nix` extraActivation, profile links only).
      Completed 2026-10-06 23:20 EDT; evaluates into the combined activation
      script. Per launchctl(1) it applies after the next reboot.
- [x] Add oMLX as a macOS Login Item (LaunchServices, so it dedupes with
      reopen-at-login). Completed 2026-10-06 23:25 EDT.
- [x] Pin `fortune` to stable-pkgs: unstable's recode-3.7.16 check phase
      segfaults on aarch64-darwin. Full system build realized and GC-rooted
      (`darwin-system-26.11.4cff07d`, verified mise present, gemini absent, node
      absent). Completed 2026-10-06 23:38 EDT.
- [x] Switch applied (`darwin-system-26.11.4cff07d`, launchctl PATH line in
      activate) and `~/.config` committed (3ca8f2b). Completed 2026-10-10
      01:20 EDT.
- [x] oMLX LaunchAgent plist and its backup moved to Trash; the loaded job
      runs until reboot, then the Login Item owns oMLX. 2026-10-10 01:20 EDT.
- [ ] Peter reboots; then verify oMLX's LaunchServices job PATH, a single
      instance on :8000, and an M4A probe. Curiosity poke: no GUI app should
      depend on Apple's `/usr/bin` tools winning.
      2026-12-16: the Login Item still started with the bare system PATH.
      Restored the current instance with `open --env PATH=...`; persistent
      startup ordering remains unresolved (see `LOCAL_ENV.md`).
- [x] Service plist hygiene (Peter chose live source): `packages.runtime`
      buildEnv realized to `.service-runtime` (indirect GC root) by
      `install()` before teardown; plist names runtime python + live app.py,
      PATH = runtime bin + existing non-store dirs, dylib vars -> runtime lib
      links. Reinstalled live: 0 store refs, service up on :8899, diarization
      probe passes with the exact service env. Completed 2026-10-10 01:35 EDT.
      Curiosity poke: the web UI's Install button now waits on `nix build`.

## Active: Playlist batch transcription (2026-10-10)
- [x] `reclip playlist URL [-o DIR] [--no-speakers]`: diarized transcript per
      video, sequential, `NNN - <safe title>.txt`, skip-existing resume, atomic
      writes, continue past failures (exit 1). Shared `app.playlist_entries`
      adapter now backs `/api/playlist`. Completed 2026-10-10 01:15 EDT.
      Curiosity poke: private/deleted entries ("[Private video]") fail per-item
      and are listed in the summary; a reordered playlist renumbers files.
- [x] Peter ran the 134-video playlist 2026-10-10 overnight: 55 ok, 79 failed
      (~63 YouTube bot checks from #69 on, 14 terminated accounts, 1 413 from
      oMLX's 100 MB upload cap, 1 257-byte audio-less download).
- [x] Pace playlist downloads: `--delay SECONDS` (default 30) between attempted videos. 2026-10-10 08:30 EDT.
- [x] Circuit breaker: stop after 3 consecutive bot-check failures. 2026-10-10 08:30 EDT.
- [x] Record permanently unavailable videos (terminated/removed/private) in the
      manifest so reruns skip them; report separately from failures.
      Curiosity poke: classifier tested over a corpus incl. transient errors.
      Done 2026-10-10 08:30 EDT; to retry one, delete its manifest entry.
- [x] Reject audio with no readable stream after extraction (257-byte case). 2026-10-10 08:30 EDT.
- [x] YouTube android-client stub (format 18 claimed ~92 MB, sent 778 KiB, no
      audio packets): retry once via the default client with an audio-only
      format. Verified live on NQkYeyQo4xo (32.6 MB M4A). 2026-10-10 08:36 EDT.
- [x] STT upload > 100 MB: send a cached 16 kHz mono 32k AAC `audio_stt.m4a`
      (2h02m: 118.6 MB -> 30.2 MB in 15 s). 2026-10-10 08:30 EDT.
      Superseded 2026-12-16: use lossless chunks, never AAC re-encoding.
- [ ] Rerun the playlist (manifest skips the 55 done); started by Claude 2026-10-10.
- [x] yt-dlp pinned via its own `nixpkgs-ytdlp` input (bump alone with
      `nix flake update nixpkgs-ytdlp`): 2026.07.04 -> 2026.08.19, the newest
      in nixos-unstable as of 2026-10-08. Service runtime rebuilt. 2026-10-10 08:40 EDT.
- [x] Answered local tool-calling model question; Peter will evaluate
      gpt-oss-120B and GLM-5.1 quants (no Qwen). 2026-10-10 01:15 EDT.

## Completed: Duration-aware media download deadline (2026-08-30)
- [x] Replace the five-minute yt-dlp payload deadline with a last-resort
      backstop equal to three times the reported media duration, retaining a
      sensible floor and a fallback derived from the six-hour support target.
      Curiosity poke: missing, invalid, or misleading duration metadata must
      remain bounded without shortening the deadline for supported long-form
      media; yt-dlp's own socket timeout and retries remain the first line of
      defense against network stalls.
      Completed 2026-08-30 22:31 EDT: payload downloads now use a 30-minute
      minimum, three times known duration, and an 18-hour ceiling/fallback.
      The reported 51:11 interview receives 2:33:33. Full suite: 391 passed;
      `nix build` passed.

## Completed: Restore oMLX ffmpeg access (2026-08-27)
- [x] Configure oMLX's user LaunchAgent to execute the app directly with the
      stable Nix system profile on PATH. Completed 2026-08-27 12:16 EDT.
      Curiosity poke: `open -a` delegates to LaunchServices, which discards the
      helper's environment and gives GUI apps only the macOS system PATH.
- [x] Verify the formerly failing M4A decoder path directly against oMLX; a
      two-second M4A now transcribes with HTTP 200. Completed 2026-08-27 12:18
      EDT. Curiosity poke: keep ReClip's original M4A source rather than
      introducing a redundant temporary WAV when the backend is configured.
- [x] Verify the exact cached "MacOS Is Making Your Mac Slow" item through
      ReClip's Transcribe API. Completed 2026-08-27 12:21 EDT: the 31:48 M4A
      completed and cached a 32,754-character transcript.

## Completed: Cached media downloads and compatible MP3 output (2026-08-27)
- [x] Serve an existing cached audio/video artifact without contacting its
      source platform again. Curiosity poke: an audio-only card must remain an
      audio download after reload even though the page-wide mode defaults to
      Video, while a card containing both formats should honor the mode toggle.
      Completed 2026-08-27 23:24 EDT: Firefox resolved the audio-only cached
      card as audio while the global toggle remained Video, and a second click
      reused the unchanged local MP3.
- [x] Produce user-facing audio downloads as broadly compatible 192 kbps CBR
      MP3 while retaining losslessly remuxed M4A internally for transcription.
      Curiosity poke: cache the compatibility MP3 under a distinct name so an
      internal VBR MP3 codec fallback cannot be mistaken for the promised CBR
      download artifact.
      Completed 2026-08-27 23:22 EDT: live ffprobe measured the generated
      `audio-192k.mp3` at exactly 192,000 bit/s while `audio.m4a` remained.
- [x] Restore the required top-level `./build` entrypoint as a deterministic
      `nix build` wrapper. Completed 2026-08-27 23:19 EDT.

## Completed: Corrupt cached audio recovery (2026-08-24)
- [x] Reject cached audio that ffprobe cannot decode, then reacquire it instead
      of forwarding a poisoned artifact to transcription or diarization.
      Curiosity poke: validation must accept both current M4A and legacy MP3
      artifacts without turning an absent cache entry into a subprocess call.
      Completed 2026-08-24 13:04 EDT: the malformed live M4A was rejected and
      replaced with a probed 5,875-second AAC artifact.
- [x] Publish ffmpeg extraction output only after it completes and allow long
      recordings enough time to remux; clean staging files after every failure.
      Curiosity poke: a failed lossless copy must not overwrite the last cache
      artifact or prevent the existing MP3 fallback for incompatible codecs.
      Completed 2026-08-24 13:04 EDT: ffmpeg now receives ten minutes and writes
      extension-preserving staging files which replace cache entries atomically.
      Full suite: 382 passed; `nix build` passed.
      Live end-to-end Diarize completed 2026-08-24 13:15 EDT on the original
      97-minute report: 2 speakers, 1,269 turns, and both speakers named.

## Completed: Codec metadata preflight and RedGifs regression (2026-08-18)
- [x] Inspect the selected audio source's yt-dlp metadata before payload
      transfer and use its audio codec to choose lossless M4A remux versus MP3
      transcode; preserve the existing guarded fallback when an extractor
      reports no codec. Curiosity poke: metadata can be missing or wrong, so an
      unknown codec must not prevent the proven ffmpeg fallback from running.
      Completed 2026-08-18 12:50 EDT: live probes reported `mp4a.40.2` for
      YouTube and unknown for RedGifs; the latter still remuxed successfully.
- [x] Restore RedGifs downloads when its yt-dlp formats have dimensions but
      report unknown codecs, without weakening the progressive-video workaround
      used for YouTube transcription audio. Curiosity poke: both default video
      download and audio extraction need an unfiltered non-YouTube fallback,
      while quality choices should still expose RedGifs `sd` and `hd` formats.
      Completed 2026-08-18 12:50 EDT: live default-video and audio downloads
      succeeded against gallery-dl's upstream RedGifs fixture; ffprobe confirmed
      H.264/AAC video and the losslessly remuxed AAC audio artifact. Full suite:
      379 passed; `nix build` passed.

## Completed: Audio acquisition and diarization wording (2026-08-18)
- [x] Use YouTube's cookie-free Android player client to download the smallest
      progressive video-with-audio, then stream-copy AAC into a cached M4A;
      transcode to MP3 only when the source codec cannot be remuxed. Verified
      against `GhUExv6_ud8` with a 15.9 MB, 21:45 AAC artifact and no 403.
      Completed 2026-08-18 09:03 EDT.
      Curiosity poke: preserve normal video-download format selection while
      ensuring direct audio downloads and diarization share the same fix.
- [x] Make the media type and diarization operation labels describe user intent.
      Completed 2026-08-18 09:03 EDT.
      Curiosity poke: retain internal operation/cache identifiers so existing
      API, TTS, and cached result handling remains compatible.

## Completed: Configurable gallery authentication (2026-08-18)
- [x] Make gallery-dl browser-cookie extraction configurable for Firefox,
      Chrome, and Safari; surface clear UI errors when the site requires a
      login or the selected browser lacks usable site authentication.
      Browser-cookie access is opt-in for fresh configurations, and an explicit
      blank overrides a service environment value. Completed 2026-08-18 09:09 EDT.
      Curiosity poke: browser-cookie access must remain opt-in when the server
      is reachable off-loopback, and video/yt-dlp requests must not inherit it.

## Deferred Proposal: RAM-first audio acquisition (2026-08-18)
Peter selected metadata inspection only for now; this streaming proposal
was not selected for implementation and is outside the current preservation fix.
- [ ] Replace the temporary progressive-video file with a direct `yt-dlp`
      stdout to `ffmpeg` stdin pipe, leaving only the final cached audio on disk.
      Reuse the shipped metadata preflight; use a short `--download-sections`
      sample only when an extractor omits or misreports codec compatibility.
      Curiosity poke: a failed native stream copy consumes the pipe, so a
      lossless container retry would need a fresh stream. Never encode MP3.

## Active: Nix evaluation health (2026-08-17)
- [x] Replace the deprecated Darwin platform predicate in the flake and verify
      the package and test checks evaluate without warnings.
      Curiosity poke: preserve the current platform-specific dynamic-library
      filename on Darwin and Linux while changing only the Nix attribute path.
      Completed 2026-08-17 12:47 EDT: updated ReClip and its pinned
      `speakrs_ffi` input to `stdenv.hostPlatform.isDarwin`; the consumer flake
      evaluation, full test suite, and package build are warning-free.

## Active: Source-aware actions and raw-transcript readability (2026-08-17)
- [x] Rename the explicit diarization control and add its requested tooltip.
      Curiosity poke: the label must make the extra work opt-in without
      obscuring that existing diarized cache entries remain reusable.
      Completed 2026-08-17 12:35 EDT: the control is now **Diarize** with the
      requested description; endpoint, cache, and CLI compatibility remain
      unchanged.
- [x] Prefer an already-cached diarized transcript for the four shipped text
      actions, while retaining raw transcription as the no-extra-work default.
      Cache raw and diarized action variants separately so a later diarization
      never reuses output generated from mixed speaker text.
      Curiosity poke: action chains such as Translate Summary must retain the
      same source lineage as their upstream summary.
      Completed 2026-08-17 12:35 EDT: Summary, both Translate actions, and
      Counterargue select existing diarization without triggering it; their
      separate cache artifacts and UI labels preserve source lineage through
      summary translation and TTS.
- [x] Paragraphize non-diarized transcripts using timestamp pauses and sentence
      boundaries, inserting layout only and preserving transcription content.
      Curiosity poke: timestamp-free backend output still needs a deterministic
      sentence-length fallback; semantic topic segmentation remains a separate,
      language-sensitive evaluation.
      Completed 2026-08-17 12:35 EDT: a pure formatter uses long pauses at
      sentence boundaries, has a sentence-length fallback, and rejects a
      timestamp-derived layout if its word sequence differs from STT output.
- [ ] Evaluate optional semantic topic segmentation on multilingual, noisy
      transcripts before making it an automatic formatting source.
      Keep it separate from lossless paragraphization: lexical segmentation is
      language-sensitive, while an LLM approach adds latency and may rewrite
      user content.

## Active: YouTube speaker-workflow audio fetch (2026-08-17)
- [x] Prefer a verified progressive MP4 source for audio/transcription and
      retain adaptive DASH as a fallback.
      Curiosity poke: a host without a progressive source must still retain
      the prior fallback behavior and expose its final yt-dlp error.
      Completed 2026-08-17 11:44 EDT: `qSlDXTfszT0` downloaded successfully
      through progressive format 18; a deterministic 403 regression test
      verifies retrying the prior adaptive selector only after that fails.

## Active: CLI media-workflow parity (2026-08-17)
- [x] Define and test a stable CLI command surface for every web media workflow.
      Includes download, transcription, speaker diarization, registry actions,
      and text-to-speech. Curiosity poke: the CLI must use the same cached
      artifacts and backend configuration as the web app, rather than reviving
      the previously broken direct audio-only yt-dlp path.
      Completed 2026-08-17 11:15 EDT: contract covers Download, Transcribe,
      Speakers, action registry/actions, Speak, and retained shortcuts.
- [x] Implement the missing CLI commands as thin adapters over shared workflow
      behavior, then preserve the established `info`, `summarize`, and
      `translate` shortcuts. Install the checkout command at `bin/reclip` so
      Peter's existing `~/Code/*/bin` PATH discovery exposes it automatically.
      Curiosity poke: parameterized custom actions need deterministic
      `NAME=VALUE` parsing and the same required-parameter validation as the
      web UI.
      Completed 2026-08-17 11:15 EDT: CLI is a thin adapter over the web
      workflow facade; `bin/reclip` enters the checkout's Nix environment.
- [x] Add hermetic CLI regression coverage for help, media workflows, shared
      output, and error propagation; run the full suite and build.
      Curiosity poke: command tests must not contact yt-dlp, oMLX, or a running
      Flask server.
      Completed 2026-08-17 11:15 EDT: four direct CLI contracts plus 341-test
      full suite and Nix package build passed.
- [x] Update sharing documentation and expected-backend error guidance based on
      the completed readiness review.
      Curiosity poke: a clean machine needs a concrete oMLX/model bootstrap
      path, while non-loopback serving must remain explicitly single-user.
      Completed 2026-08-17 11:15 EDT: README documents oMLX bootstrap,
      `secrets.ini`, current action configuration, and unauthenticated remote
      access boundaries. Missing-model/endpoint errors name the settings to
      correct, and the package now includes all app runtime modules.

## Active: Transcription reliability + summary copy (2026-08-17)
- [x] Reproduce current locked `yt-dlp` behavior against a live YouTube URL.
      Completed 2026-08-15 11:32 EDT: default live clip did not reproduce 403;
      metadata + audio download both passed, but locked `yt-dlp` warned stale.
- [x] Refresh the Nix-pinned dependency path that provides `yt-dlp`.
      Completed 2026-08-15 11:32 EDT: nixpkgs 2026-04-09 -> 2026-08-13,
      `yt-dlp` 2026.03.17 -> 2026.07.04.
- [x] Re-run live extractor checks and the fast suite.
      Completed 2026-08-15 11:32 EDT: focused live info/audio checks passed,
      full fast suite passed, package build passed.
- [x] Report fork drift against `averygan/reclip`.
      Completed 2026-08-15 11:32 EDT: fork is ahead 60 and behind 10; upstream
      includes an auto-update `yt-dlp` launcher commit not merged here.
- [x] Rebase fork work onto upstream `main`.
      Completed 2026-08-15 15:25 EDT: rebased local `main` onto
      `averygan/reclip` upstream with the 10 upstream commits included; resolved
      the duplicate `/api/playlist` route by keeping the richer local response
      while preserving upstream's `urls` compatibility field.
- [x] Fix YouTube audio-only 403 regression.
      Completed 2026-08-17 12:42 EDT: direct yt-dlp audio/progressive extraction
      (`-x` / format 18) reproduced HTTP 403 on the live fixture while the normal
      video merge path succeeded; the initial mitigation downloaded the
      `bestvideo+bestaudio/best` source, extracted MP3 locally with ffmpeg, then
      discarded the temporary video source. Revised later the same day when a
      fresh regression proved a progressive source worked where DASH did not.
- [x] Diagnose repeated-token and repeated-segment transcription failure before
      adding any output cleanup.
      Completed 2026-08-17 10:37 EDT: cached `KwOUnk9tjUM` segment diagnostics
      identify a pathological `test` segment (compression ratio 21.33) and a
      repeated phrase loop with mean word probabilities 0.11-0.14; source audio
      is non-silent after the loop begins, so this is an STT inference failure.
- [x] Compare the installed Whisper Turbo candidate against both observed bad
      regions, including the diarization timestamp contract.
      Completed 2026-08-17 10:37 EDT: `whisper-large-v3-turbo-8bit` produced no
      repeated `test` run or duplicate phrase segment, ran about 6x faster on
      the clip tests, and returned word timestamps for all 12 sampled segments.
- [x] Run a context-preserving longer comparison and choose the STT migration
      strategy (Turbo default versus a non-Whisper backend); do not ship a
      transcript cleanup heuristic as the primary fix.
      Completed 2026-08-17 10:42 EDT: Turbo cleanly transcribed the original
      first 480s (77 consecutive word-timestamped segments, including both
      prior failure regions). It is now the tested/default model; Cohere is
      deferred because it lacks timestamps and would break diarization.
- [x] Change the live `config.ini` override to Turbo, reinstall the LaunchAgent,
      and verify the running service sees the new model.
      Completed 2026-08-17 10:42 EDT: `RECLIP_STT_MODEL` now resolves to Turbo
      and `/api/service` confirmed the LaunchAgent is installed and running.
      Cached transcripts remain historical output and require a deliberate
      re-transcription rather than silent cache mutation.
- [x] Fix the Firefox summary Copy action with a browser-compatible clipboard
      fallback and a corrected button-state selector.
      Completed 2026-08-17 10:45 EDT: Copy uses the secure Clipboard API when
      available, falls back to `textarea` plus `execCommand('copy')`, and gives
      feedback on the corresponding Copy button. Browser automation was not
      available on this machine; template regression coverage is deterministic.

## Future product and architecture
- [ ] Multi-user capability with authentication and authorization.
      Scope: identity/session handling, per-user cache/config isolation,
      ownership checks on every media/action endpoint, and a secure remote
      deployment model. Do not expose the current single-user server beyond a
      trusted network before this exists.
      Curiosity poke: gallery-dl browser cookies and user-configured backend
      credentials must never become cross-user ambient authority.
- [ ] Evaluate a Phoenix/Elixir replacement for the Flask application.
      Treat this as a behavior-preserving replacement, not an incremental port:
      first establish black-box API/cache/service contracts, then compare
      Phoenix/LiveView, Oban-style jobs, and per-user persistence against the
      existing local-first workflow. Keep Python only at unavoidable ML/FFI
      adapter boundaries, or replace those with stable external services.
      Curiosity poke: changing runtime should not silently weaken yt-dlp,
      oMLX, speaker-diarization, or cache compatibility.

## ⏸ WIND-DOWN STATE (2026-07-06 — fleet migrating to Thelio; this Mac → darwin-build appliance)
**GREEN. All work committed + pushed to `main` (origin). Working copy clean.**

Shipped this arc (all on `main`, Garnix green):
- **speakrs_ffi** sibling C FFI (github:pmarreck/speakrs_ffi) — the diarization engine
- reclip: flake input, `diarizer.py` (ctypes), `speakers.py` (merge + LLM naming), `/api/diarize` + Speakers UI
- **oMLX 0.4.4** update: Whisper word-timestamps now flow; Parakeet + Qwen3-ASR deleted (~6GB→Trash); Whisper-only STT
- **Sentence-aware merge** — assigns one speaker per sentence; killed the word-level fragmentation (109→78 clean blocks)
- `omlx-state.json` + `scripts/omlx_snapshot.py` + `LOCAL_ENV.md` — diffable record of out-of-repo oMLX state
- Configurable **actions registry** (phases 0–4): `/api/action/<id>`, `~/.config/reclip+/actions.json`, legacy routes removed
- Threads: honest "no extractor exists" handling; blank-line diarized formatting
- Abbreviation handling: **MEASURED (0 harm), not shipped**; ready constant parked below

### ⚠ Resume notes for the Thelio (CRITICAL — env changes on migration)
- **oMLX stays on the MAC** (darwin appliance), serving `localhost:8000` there. On the Thelio (linux),
  reclip's `RECLIP_STT_URL` / `RECLIP_SUMMARIZE_URL` / `RECLIP_TTS_URL` must be repointed from
  `localhost:8000` → the **Mac's tailscale IP:8000** in `~/.config/reclip+/config.ini`. (Or stand up an
  oMLX-equivalent on the Thelio.) Until then, STT/LLM/TTS 500 with connection-refused.
- **speakrs_ffi** rebuilds fine on linux (cpu mode; ORT via `ORT_DYLIB_PATH`, both wired by the flake).
- Config + secrets live in `~/.config/reclip+/{config.ini,secrets.ini,actions.json}` — NOT in the repo; recreate on Thelio.
- Only the data-centers video has word-timestamped cached segments; other cached transcripts predate 0.4.4.

### Next steps (when resumed on Thelio)
1. Repoint `RECLIP_*_URL` at the Mac's oMLX over tailscale (config.ini), verify a transcribe round-trips.
2. (optional) Re-run Speakers on a second video to get a 2nd data point for the diarization merge.
3. Actions registry backlog: Listen-from-action; per-action model/provider + API-key config (deferred).
4. Diarization (parked): ship the abbreviation constant ONLY if a transcript shows nonzero within-segment
   splits — re-run the measurement logic in the "abbreviation handling" item below.

---

## Configurable actions migration (phases 1–4 of 5; phase 0 done)
- [x] Phase 0: actions.py registry + default_actions seeding + 22 tests (2026-06-05 EST)
- [x] Phase 1: generic engine, legacy routes wrapped (2026-06-12 EST)
      summarize/translate/counterargue routes become thin wrappers (must stay
      byte-identical — tests compare against current behavior)
- [x] Phase 2: /api/actions + /api/action/<id> (2026-06-12 EST)
      cache gains `actions: {id: {...}}` map with dual-write to legacy flat fields
- [x] Phase 3: registry-driven UI buttons + params panels + error banner (2026-06-12 EST)
- [x] Phase 4: legacy routes/prompt-knobs deleted; prompts live in actions.json (2026-06-12 EST)

## Speaker diarization + naming (engine shipped as sibling project speakrs_ffi)
- [x] speakrs_ffi sibling project: C FFI around speakrs, Garnix-built
      (2026-06-10 EST: 21.5-min video → 5.8s warm, 8 speakers, 207 turns)
- [x] reclip flake input `speakrs-ffi` + dylib/ORT env wiring (2026-06-10 EST)
- [x] diarizer.py ctypes binding, 13 tests incl. real-dylib tier (2026-06-10 EST)
- [x] llm_client.transcribe returns segments; cached as transcript_segments.json (2026-06-10 EST)
- [x] speakers.py merge/format/label-map, mutation-validated (2026-06-10 EST)
- [x] naming via configured chat endpoint, confidence-gated (2026-06-10 EST)
- [x] /api/diarize + Speakers button; live e2e verified: 21.5-min video → 8 speakers,
      2 confidently named (Herndon/Winder), 6 correctly left generic (2026-06-10 EST)
- [x] "diarized" is a terminal action source (auto-runs pipeline) (2026-06-12 EST)
- [x] word_timestamps + word-level merge + STT metadata bias prompt (2026-06-12 EST)

## Notes
- TTS voice quality unsatisfying with current Qwen3-TTS VoiceDesign — revisit
  model options later (Listen-from-action idea also deferred)
- Source control is direct `git`; main branch is `main`

- [x] word_timestamps + sentence-aware merge (2026-06-20): oMLX 0.4.4 emits
      word timestamps; merge assigns one speaker per SENTENCE (majority overlap),
      changing speaker only at sentence boundaries — kills mid-utterance
      fragmentation. data-centers re-render: 78 clean blocks vs 109 shredded.
- [x] (2026-06-21) abbreviation handling — MEASURED, NOT NEEDED. Scanned the
      469-segment data-centers transcript: within-segment speaker splits = 0,
      abbreviation-induced splits = 0. Whisper segments are sentence-grained
      (avg 9.3 words, 78% end in terminal punctuation, only 1 multi-sentence
      segment), so the within-segment split where an abbreviation could mislead
      essentially never fires. Ready-to-ship constant parked below if long-
      segment content (rambling podcasts) ever shows within-segment splits.
- [ ] (future, parked) sentences spanning Whisper segments; explicit
      mid-sentence-split detector. Revisit only if a transcript shows nonzero
      within-segment speaker splits (re-run the measurement in /tmp/measure_abbrev.py).

  Parked ABBREVIATIONS constant (drop into speakers.py + guard in _ends_sentence
  only if measurement turns nonzero):
    frozenset({"mr.","mrs.","ms.","dr.","prof.","sr.","jr.","st.","rev.","hon.",
      "gen.","sen.","rep.","gov.","lt.","sgt.","col.","capt.","inc.","corp.",
      "ltd.","co.","llc.","dept.","e.g.","i.e.","etc.","vs.","al.","cf.","approx.",
      "u.s.","u.k.","u.s.a.","d.c.","n.j.","n.y.","a.m.","p.m.","jan.","feb.","mar.",
      "apr.","jun.","jul.","aug.","sep.","sept.","oct.","nov.","dec.","no.","vol."})
    plus regex for acronyms (^([a-z]\.)+$) and single initials (^[a-z]\.$).

## Interactive README

- [x] Published the [web walkthrough](https://pmarreck.github.io/reclip/README.html) using a fresh offline browser with fictional fixtures. Verified the deployed bytes, navigation, downloads, reset and static fallback. Preserved existing configuration and cache formats. (impact: 5, exposure: 10, upfront: 4, carrying: 2, id: 01a293cb621d7656844258d330d14b00, commit: 943e881, done: 2026-12-20T09:37:27.834402192-05:00)

## Elm frontend

- [x] Converted the Flask workspace, screenshot tour and Pages redirect to Elm. Verified optimized builds, Elm review, 13 Elm tests, 537 local tests and four CI targets. Checked layouts from 320 to 3440 pixels and exercised native media, editing and job recovery with isolated fixtures. Published only the [guide](https://pmarreck.github.io/reclip/README.html) and confirmed the deployed files match. (impact: 5, exposure: 10, upfront: 8, carrying: 4, id: 01a294e6e28b70bfadd74c6efd895df6, commit: 130ca43, done: 2026-12-20T16:39:13.996987213-05:00)
