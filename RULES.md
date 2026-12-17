---
purpose: Record media preservation requirements that all workflows must obey.
audience: both
maintained_by: agent
---

# Media Preservation

- Never automatically re-encode downloaded media. This supersedes the former
  192 kbps MP3 compatibility-download preference (Peter, 2026-12-16).
- Preserve source codecs and containers where possible. Extracting or merging
  streams must use stream copy; a container mismatch is never permission to
  select a lossy encoder. Conversion is Peter's separate, deliberate choice.
- Backend upload limits must be handled without another lossy generation:
  lossless chunking is permitted, with transcript timestamps preserved.
- Decoding/resampling PCM for model inference does not replace the cached
  source. Preserve the downloaded artifact and do not silently serve an old
  lossy derivative when a preserved source is available.
- Download labels, filenames, and media types must describe the actual file.
  Generated speech keeps its lossless WAV output without an automatic MP3 copy.
