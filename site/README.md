# Maintaining the web app and walkthrough

The [Flask workspace](../frontend/src/Main.elm) runs against ReClip’s API. Its [device adapter](../static/device.js) handles clipboard access, binary audio responses, the native settings dialog and reloads. Keep requests, validation, job transitions, and view changes in Elm. **Stop watching** ends browser polling. The server has no cancellation endpoint, so the job can still complete.

GitHub Pages serves `main` from `/docs`. [Landing](../frontend/src/Landing.elm) sends the root to `README.html` and carries the query and fragment along. [Tour](../frontend/src/Tour.elm) reads the four static articles. Each step has an anchor, so a shared link works in a fresh browser. Without JavaScript, the root has a redirect and a link, and all four articles remain readable. The public guide runs offline with fictional media links and downloadable sample text.

Edit the introduction and quick start in [README.md](../README.md) and the longer [reference](reference.md) here. The Pages build renders Markdown with Pandoc. The guide has one preview image for all steps. Keep internal documentation out of the site via [the Pages configuration](../docs/_config.yml).

## Rebuild the workspace

Use the project’s pinned Elm compiler. Nix prepares the package registry offline, checks that both manifests match their sources, compiles each entry point with `--optimize`, and minifies the result. After changing a dependency, run `elm2nix convert > elm-srcs.nix` in the directory with the changed `elm.json`. Stage new source files before building a Git flake.

```sh
nix build .#web -o result-web
cat result-web/Main.js > static/Main.js
cat result-web/licenses.txt > static/licenses.txt
```

These release files let Docker and source installations serve the same workspace. The package and tests compare them byte for byte with a fresh build.

## Refresh the screenshots

Run the sandboxed capture on Linux x86-64. The build renders the Flask template and default action registry with a private home, empty cache and fresh config. Playwright drives Chromium offline. The screenshots use [fictional responses](example.json) and an [illustrated thumbnail](night.svg). Never use an existing profile, a live service, model credentials or cached media.

```sh
nix build .#screenshots -o result-capture
```

Inspect each frame. Publish the four WebP frames under `site/` and the example and preview PNGs under `docs/`. The additional workspace layout captures from `nix build .#checks.x86_64-linux.workspace` are for inspection only. The touch icon comes from [the app favicon](../static/favicon.svg) at 180 × 180 pixels.

## Rebuild and verify Pages

```sh
nix build .#pages -o result-pages
cat result-pages/README.html > docs/README.html
cat result-pages/index.html > docs/index.html
./test
```

The suite checks the generated pages, Elm formatting, tests, review, and backend behavior. On Linux x86-64 it also exercises the optimized entry points in Chromium at 320, 390, 1360 and 3440 pixels. Review the diff and the rendered pages before pushing. For terminal reading, use `pandoc -f html -t plain --columns=88 docs/README.html`.
