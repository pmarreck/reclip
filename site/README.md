# Maintaining the walkthrough

Edit the introduction and quick start in [README.md](../README.md), and the longer [reference](reference.md) here. The Pages build uses Pandoc for Markdown and Node for the template. The public page includes all four screenshots and the downloadable sample text. The web tour has a single preview card shared by its fragment links.

## Rebuild the page

From the project root, run

```sh
nix build .#pages -o result-pages
cat result-pages/README.html > docs/README.html
./test
```

For terminal reading, use `pandoc -f html -t plain --columns=88 docs/README.html`. Plain output preserves the examples without printing embedded images.

The test compares the published file with a fresh render of the current inputs. Review the diff and open the file at desktop and phone widths before pushing. GitHub Pages serves `main` from `/docs`. The root redirects to `README.html`. Keep internal documentation out of the site via `docs/_config.yml`.

## Refresh screenshots

Use a sandboxed Nix build on Linux x86-64. The build renders the Flask template and default action registry with a private home, empty cache and fresh config. Playwright drives Chromium offline. All media and job responses come from [example.json](example.json) and [night.svg](night.svg). Web fonts are blocked, so the browser uses fallback fonts. No running service is needed.

```sh
nix build .#screenshots -o result-capture
```

Inspect each output. Publish the four WebP frames under `site/` and the two PNGs under `docs/`, then rebuild the page. The touch icon comes from [the app favicon](../static/favicon.svg) at 180 × 180 pixels. Keep fonts, profiles and cached media out of the repository.
