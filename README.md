# ReClip+

Turn a video link into a transcript you can search, a summary you can share, or a translation you can listen to. ReClip’s self-hosted web app and CLI can also save the original media without re-encoding it. Here’s how ReClip labels speakers and summarizes a fictional interview about meteor showers.

[Explore the interactive screenshot walkthrough](https://pmarreck.github.io/reclip/README.html)

![ReClip web app showing Mira and Sol’s conversation and a summary of how to watch a meteor shower](docs/example.png)

[Read the setup and command reference](site/reference.md)

## Quick start

Install [Nix](https://nixos.org/download/) with flakes enabled, then run

```bash
git clone https://github.com/pmarreck/reclip.git
cd reclip
./run
```

Open [localhost:8899](http://localhost:8899). Paste a media URL, choose **Video** or **Audio**, then select **Fetch**. Pick a quality if offered and choose **Download**. Downloads work without a model. ReClip uses [yt-dlp](https://github.com/yt-dlp/yt-dlp) for media and [gallery-dl](https://github.com/mikf/gallery-dl) for supported image galleries.

### On iPhone

Open your private ReClip server address in Safari. Tap **Share → Add to Home Screen**, leave **Open as Web App** on if shown, then tap **Add**. Your phone needs a connection to the server to use ReClip.

ReClip checks for updates on launch, when you return to the app and every 15 minutes while it’s visible. You can also tap **Check for updates** below the URL form. When an update is available, finish your work and tap **Reload to update**. Reloading clears unsaved edits.

## Work with speech

For **Transcribe**, configure an OpenAI-compatible speech endpoint. **Diarize** adds speaker turns. **Summarize**, **Translate** and **Counterargue** need a chat endpoint. They use speaker labels if already cached. **Listen** needs a speech synthesis endpoint and produces WAV audio.

ReClip defaults to a local server on port 8000. Set the URLs and model names in **Settings** or `~/.config/reclip+/config.ini`. Remote providers receive the input for their step. Keep ReClip on loopback unless you control access to the service. It has no built-in user authentication.

## Local files

- Keep `config.ini` local. It can contain machine paths, server addresses and browser profile selectors. Literal settings override environment values. The generated defaults use environment expansion.
- Put API keys in `secrets.ini` beside it. Start from [secrets.ini.example](https://github.com/pmarreck/reclip/blob/main/secrets.ini.example) and restrict permissions to the owner. Environment values take precedence over this file.
- Review `actions.json` before sharing it. It defines buttons and prompts. Per-video edits stay in the cache, along with downloaded media and transcripts. ReClip has no automatic eviction.

## Development

Use `./build` for the Nix package and `./test` for the offline test suite. [Walkthrough maintenance](site/README.md) covers screenshot capture and the Pages build.

Respect the source site’s terms and download only material you have permission to use.

[MIT license](LICENSE)

[![Mechatron Prime CI](https://img.shields.io/endpoint?url=https%3A%2F%2Fthelio-nixos.tail66c90.ts.net%2Fbadges%2Freclip.json&style=for-the-badge)](https://thelio-nixos.tail66c90.ts.net/mechatron-prime/)
