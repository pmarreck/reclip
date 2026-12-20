import { dirname, join } from 'node:path'
import assert from 'node:assert/strict'
import { readFileSync, existsSync } from 'node:fs'

const path = process.argv[2] || "docs/README.html"
assert.ok(existsSync(path), 'The interactive README is missing')
const page = readFileSync(path, 'utf8')
assert.equal(readFileSync(join(dirname(path),'index.html'),'utf8') === readFileSync('docs/index.html','utf8'),true,'Regenerate the landing page')
const md = readFileSync('README.md', 'utf8')
assert.ok(page.includes(md.split('\n\n')[1].replaceAll('\n', ' ')), 'missing Markdown introduction')
assert.ok(page.includes('git clone https://github.com/pmarreck/reclip.git'))
assert.equal(page.match(/id="frontmatter"/g)?.length, 1)
const meta = JSON.parse(page.match(/id="frontmatter">([^<]+)<\/script>/)[1])
assert.equal(meta.schema, 1)
for (const source of meta.sources) assert.ok(existsSync(source), source)
for (const step of ['fetch', 'diarize', 'summarize', 'translate']) {
  assert.equal(page.split('id="' + step + '"').length, 2, step)
  assert.ok(page.includes('href="#' + step + '"'))
  const data = readFileSync('site/' + step + '.webp').toString('base64')
  assert.ok(page.includes('src="data:image/webp;base64,' + data + '"'), step)
}
assert.ok(page.includes('No model runs'))
assert.ok(!/@@[A-Z]+@@|localStorage|sessionStorage|indexedDB|fetch\(/.test(page))
assert.ok(readFileSync('docs/README.html', 'utf8') === page, 'Regenerate docs/README.html with nix build .#pages')
