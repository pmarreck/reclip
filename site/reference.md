## Backend setup

For a local backend on Apple Silicon, install and start [oMLX](https://github.com/jundot/omlx). The macOS app's first-run flow configures storage,
an optional API key, and server startup. Its admin dashboard can download
models directly. Download/load models whose API-visible names match the
ReClip settings in the table below, or choose your own and set the corresponding
`RECLIP_*_MODEL` value. Check the names exposed by `GET /v1/models` or the
oMLX admin dashboard; directory aliases are valid model names.

If your server requires a key, create `secrets.ini` in the config directory. This command leaves an existing file intact.

```bash
mkdir -p ~/.config/reclip+
(umask 077 && set -C && cat secrets.ini.example > ~/.config/reclip+/secrets.ini)
```

Edit `RECLIP_API_KEY` there. ReClip reloads the file for terminal and service launches.

### First-request troubleshooting

The default STT model is `whisper-large-v3-turbo-8bit`; it must be available
to the configured STT endpoint. Summaries and translations also need a chat
model, and Listen needs a TTS model. When a backend rejects a model, ReClip
reports the attempted model plus the exact `RECLIP_*_MODEL` setting to change.
When it cannot connect, it reports the endpoint and its `RECLIP_*_URL` setting.
Use the oMLX admin dashboard or `GET /v1/models` to verify the model name
before changing ReClip's config.

If transcription reports `ffmpeg not found` even though ReClip's Nix shell has
ffmpeg, the message is coming from the separate STT server process. macOS GUI
apps launched at login do not inherit your shell PATH. Quit oMLX and start its
executable from a shell where `command -v ffmpeg` succeeds:

```bash
/Applications/oMLX.app/Contents/MacOS/oMLX
```

For persistent launch-at-login use, configure oMLX's LaunchAgent to execute
that binary directly with an `EnvironmentVariables` PATH containing the stable
package-manager bin directory (for Nix, `/run/current-system/sw/bin`; for Apple
Silicon Homebrew, `/opt/homebrew/bin`). Do not pin a changing `/nix/store/...`
path. ReClip also appends this process-PATH guidance to backend ffmpeg errors.

### CLI

```bash
# Run from the checkout
read -r -p "Media URL? " url
./bin/reclip info "$url"

# Download audio or video through the same fallback-aware workflow as the UI
./bin/reclip download "$url" --format audio

# Transcribe, then optionally diarize speakers
./bin/reclip transcribe "$url"
./bin/reclip speakers "$url"

# Built-in action shortcuts
./bin/reclip summarize "$url"
./bin/reclip translate "$url" Spanish

# Discover and run custom actions; repeat --param as needed
./bin/reclip actions
./bin/reclip action "$url" translate --param language=French

# Synthesize a summary or other cached text source
./bin/reclip speak "$url" --source summary --format wav
```

## LLM Backend Configuration

Transcription, actions, and TTS are independently configurable via
`~/.config/reclip+/config.ini` or `RECLIP_*` environment variables. They use
the OpenAI-compatible wire format, so any compatible server works.

### Full configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `RECLIP_API_KEY` | (empty) | Common API key fallback for all backends |
| `RECLIP_HOST` | `127.0.0.1` | Server bind address. Set to `0.0.0.0` for LAN/Tailscale (see [Remote access](#remote-access)) |
| `RECLIP_PORT` | `8899` | Server port |
| `RECLIP_CACHE_DIR` | `$XDG_CACHE_HOME/reclip` | Cache directory |
| `RECLIP_GALLERY_DL_BROWSER` | (empty) | Opt-in browser cookie source for image-host auth: `firefox`, `chrome`, `safari`, or an explicit profile (see [Image-host extraction](#image-host-extraction)). |
| `RECLIP_GALLERY_DL_COOKIES` | (empty) | Path to a Netscape-format `cookies.txt` file. Wins over `_BROWSER` when both are set. |
| `RECLIP_STT_URL` | `http://localhost:8000/v1/audio/transcriptions` | Speech-to-text endpoint |
| `RECLIP_STT_API_KEY` | `$RECLIP_API_KEY` | STT-specific API key |
| `RECLIP_STT_MODEL` | `whisper-large-v3-turbo-8bit` | Whisper model name (see [STT model notes](#stt-model-notes)) |
| `RECLIP_STT_PROMPT` | (empty) | Optional STT priming prompt |
| `RECLIP_SUMMARIZE_URL` | `http://localhost:8000/v1/chat/completions` | Summarization endpoint |
| `RECLIP_SUMMARIZE_API_KEY` | `$RECLIP_API_KEY` | Summarization-specific API key |
| `RECLIP_SUMMARIZE_MODEL` | `gemma4-heretical-mlx-8bit` | Summarization model |
| `RECLIP_TRANSLATE_URL` | `http://localhost:8000/v1/chat/completions` | Translation endpoint |
| `RECLIP_TRANSLATE_API_KEY` | `$RECLIP_API_KEY` | Translation-specific API key |
| `RECLIP_TRANSLATE_MODEL` | `gemma4-heretical-mlx-8bit` | Translation model |
| `RECLIP_COUNTERARGUE_URL` | `http://localhost:8000/v1/chat/completions` | Counter-argument endpoint |
| `RECLIP_COUNTERARGUE_API_KEY` | `$RECLIP_API_KEY` | Counter-argument API key |
| `RECLIP_COUNTERARGUE_MODEL` | `gemma4-heretical-mlx-8bit` | Counter-argument model |
| `RECLIP_TTS_URL` | `http://localhost:8000/v1/audio/speech` | TTS endpoint |
| `RECLIP_TTS_API_KEY` | `$RECLIP_API_KEY` | TTS API key |
| `RECLIP_TTS_MODEL` | `Qwen3-TTS-12Hz-1.7B-VoiceDesign-8bit` | TTS model (see [TTS model notes](#tts-model-notes)) |
| `RECLIP_TTS_VOICE` | *warm feminine voice…* | Voice description, preset name, or path to a reference clip |
| `RECLIP_TTS_VOICE_TEXT` | (empty) | Transcript of `RECLIP_TTS_VOICE` clip (only if VOICE is a path) |

Prompts and action definitions are configured in
`~/.config/reclip+/actions.json`, not environment variables. ReClip seeds the
file with Summarize, Translate Summary, Translate Transcript, and Counterargue
on first launch, then hot-reloads valid edits.

### STT model notes

The default `RECLIP_STT_MODEL` is `whisper-large-v3-turbo-8bit` on oMLX 0.4.4+.
It retains word timestamps for diarization and passed ReClip's long-form
regression sample without the repeated-token and repeated-segment failures that
occurred with the former fp16 default. Other tested options on oMLX:

| Model | Status | Notes |
|-------|--------|-------|
| `whisper-large-v3-turbo-8bit` | ✅ Recommended | ~860 MB; word timestamps work on oMLX 0.4.4+ and it is ReClip's default. |
| `whisper-large-v3-fp16` | ✅ Alternate | ~3 GB, full precision. It remains selectable, but repeated-token/segment corruption was observed in ReClip's long-form regression sample. |
| `mlx-community/whisper-large-v3-8bit` | ✅ Works | ~860 MB, quantized non-turbo. HF processor included. |
| `mlx-community/whisper-large-v3-mlx` | ❌ Doesn't load | Ships `weights.npz` instead of `model.safetensors`; oMLX's model discovery ignores it. |

ReClip+ has a workaround for the oMLX "stale processor" caching bug: when it sees `Processor not found` from `/v1/audio/transcriptions`, it POSTs to `/v1/models/{model}/unload` and retries once. That handles transient stale-state cases.

#### oMLX 0.3.x: WhisperProcessor fails for ALL models

oMLX 0.3.8rc1's bundle pins `transformers 5.x` against `mistral_common 1.9.x`. `transformers/tokenization_mistral_common.py` imports `ReasoningEffort` (added in `mistral_common 1.10`), and `WhisperProcessor.from_pretrained()` walks the transformers module map during processor discovery, so it hits the broken import and silently falls back to `_processor=None`. oMLX then misreports this as "missing `preprocessor_config.json`", even on models with complete HF processor files.

Check the installed version before applying the legacy workaround.

```bash
nix run .#fix-omlx        # apply the patch
nix run .#fix-omlx -- --check    # report patched/unpatched
nix run .#fix-omlx -- --revert   # restore from .reclip-backup
```

The patch makes the `ReasoningEffort` import optional. Restart oMLX after applying or reverting it.

### TTS model notes

Set `RECLIP_TTS_VOICE` to a description or a supported preset name. A reference clip path sends audio for voice cloning. Use only a voice you have permission to reproduce. Set `RECLIP_TTS_VOICE_TEXT` to the matching transcript or ReClip will transcribe the reference. Leaving the voice field empty uses a sample from the current video.

**Tested TTS models** (all from `mlx-community` on HuggingFace, downloadable from oMLX's admin UI):

| Model | Voice control | Notes |
|-------|--------------|-------|
| `Qwen3-TTS-12Hz-1.7B-VoiceDesign-8bit` (default) | Pure description-driven generation | Built specifically for natural-language voice descriptions. Best fit for the default *"warm feminine voice…"* style and the most consistent of the Qwen3-TTS variants when no ref_audio is supplied. |
| `Qwen3-TTS-12Hz-1.7B-CustomVoice-8bit` | 9 fixed premium voices | Pick a voice by name via `RECLIP_TTS_VOICE`. No cloning. |
| `Qwen3-TTS-12Hz-1.7B-Base-8bit` | Description prompt OR ref_audio cloning | ~860 MB. The only Qwen3-TTS variant that supports cloning, but known to roll different voices across calls when given only a sample (issue [#80](https://github.com/QwenLM/Qwen3-TTS/issues/80)), providing both `ref_audio` AND `ref_text` (which ReClip+ does automatically) is the documented stable form. Pronunciation can occasionally slip (e.g. "fix" → "feeks"). |
| `Voxtral-4B-TTS-2603-mlx-4bit` | Preset voices | Mistral's TTS, larger but very high quality. No cloning. |
| `Marvis-AI/marvis-tts-250m-v0.2-MLX-8bit` | Preset voices | Tiny, designed for streaming. |
| Kokoro variants in mlx-audio | 54 preset voices | Most consistent narrator quality on the open-source side; no cloning. |

Choose a different model with `RECLIP_TTS_MODEL` in Settings. Changes can take about five seconds to load.

## Image-host extraction

ReClip uses [gallery-dl](https://github.com/mikf/gallery-dl) for supported social sites. It displays a grid of images from the post.

- **Long-press** (mobile) or **right-click** (desktop) → native "Save Image"
- **Tap** the image → opens the raw bytes in a new tab (no HTML framing)
- **Download All (zip)** → bundles every item from the post into a single zip

The browser loads thumbnails from the source site. If a link expires, fetch the post again. **Download All** saves the files to the server cache.

### Authentication for protected hosts

Instagram and most modern social sites bounce anonymous requests to a login wall. Browser-cookie access is disabled by default. To opt in, configure a browser where you are already logged in:

```ini
# ~/.config/reclip+/config.ini
RECLIP_GALLERY_DL_BROWSER=firefox
```

To select a specific Firefox profile, use its directory name, for example `firefox:example.default-nightly`.

For an exported Netscape-format cookies.txt (e.g. via the *cookies.txt* browser extension), use `RECLIP_GALLERY_DL_COOKIES=/path/to/cookies.txt`. It wins over `_BROWSER` when both are set.

> **Security:** when `RECLIP_HOST` is non-loopback, anyone on your LAN/Tailscale who can reach the server can trigger image fetches that *ride* your session cookies (they cannot read them, but they can use them on the configured host). ReClip+ prints a red startup warning when both conditions hold. Set `RECLIP_GALLERY_DL_BROWSER=""` to disable, or pin `RECLIP_HOST=127.0.0.1`.

When gallery-dl cannot authenticate, the card distinguishes an unconfigured cookie source from a configured browser that is not logged in, has expired cookies, or points at the wrong profile. Change the browser selector in **Settings** and retry the URL.

## Remote access

Keep the default loopback address for personal use. Changing `RECLIP_HOST` requires a restart. Anyone who can reach the service can submit jobs, access cached results and trigger requests using configured cookies. Settings are restricted to loopback, but other routes remain accessible.

## Cache

The cache stores downloaded audio, video, transcripts, summaries, and
translations keyed by normalized URL (tracking parameters stripped). Repeated
operations on the same URL reuse cached results and the Download button serves existing
media without contacting the source platform again. ReClip retains native
audio/video formats, including WebM, Opus, Ogg, AAC/M4A, and MP3. Extraction
or merging may change a container using stream copy, but never re-encodes
lossy media. Conversion for a particular player is a separate, manual step
(for example with FFmpeg). Generated speech is downloadable as its native WAV.

Audio exceeding the speech server's 100 MiB upload cap is split into temporary,
packet-preserving chunks. Transcript and word timestamps are merged back onto
the original timeline; no compact AAC/MP3 replacement is generated. Inference
may decode/resample to PCM internally without modifying the source cache.
Historical compatibility MP3s remain on disk, but preserved source audio takes
precedence when both exist.

Use the cache controls in the loopback web UI to pin, delete, or clear cached
entries. `./bin/reclip cache` reports the shared cache location and usage.

When accessed from localhost, the web UI footer shows cache stats and configured LLM endpoints.

## Supported Sites

See the [yt-dlp video list](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md) and [gallery-dl image list](https://github.com/mikf/gallery-dl/blob/master/docs/supportedsites.md). Availability depends on the site, region, credentials and extractor version.
