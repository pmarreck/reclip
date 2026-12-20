import { readFileSync, writeFileSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import assert from 'node:assert/strict'

// @big_o {"function":"generate.read","id":"read_site","n":"bytes","work":"bytes read","model":"O(n)"}
const read = path => readFileSync(path, 'utf8')
// @big_o {"function":"generate.escape","id":"escape_site","n":"characters","work":"characters scanned","model":"O(n)"}
const escape = s => s.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;')
// @big_o {"function":"generate.markdown","id":"render_docs","n":"Markdown bytes","work":"bytes supplied to pandoc","model":"O(n)"}
const markdown = input => execFileSync('pandoc',
  ['-f','gfm-raw_html','-t','html5','--wrap=none','--syntax-highlighting=none'], {input, encoding:'utf8'})

const md = read('README.md')
const example = JSON.parse(read('site/example.json'))
const steps = [
  ['fetch', 'Fetch', 'Start with a link',
    'Paste the link, choose Video and select Fetch. Check the title and duration on the card before you start a transcript.',
    'The fictional radio episode appears below the URL field.'],
  ['diarize', 'Diarize', 'Who said what?',
    'Choose Diarize to group the transcript by speaker. Here, Mira asks the question and Sol answers it.',
    'The Diarize result separates the two speakers.'],
  ['summarize', 'Summarize', 'Find the advice',
    'Select Summarize. The “diarized” label tells you which transcript ReClip used. You can still read the full exchange above it.',
    'The summary appears below the speaker turns.'],
  ['translate', 'Translate', 'Share it in Spanish',
    'Choose Translate Summary, enter Spanish and confirm. Use Translate Transcript instead when you need the whole interview.',
    'The Spanish translation follows the English summary.']
]
const url = 'https://pmarreck.github.io/reclip/README.html'
const meta = {schema:1, kind:'guide', language:'en', sources:['README.md','site/example.json','site/reference.md'],
  demo:'Screenshots of the web app with fictional API responses'}
const parts = {
  EPISODE: escape(example.uploader) + " · 00:" + example.duration,
  TITLE: 'ReClip+ · From video to translated notes',
  DESC: escape(md.split('\n\n')[1].split('. ')[0] + '.'),
  URL: url, PREVIEW: new URL('preview.png',url).href, ALT: 'ReClip+ · From video to translated notes. Two meteors cross a night sky.',
  META: JSON.stringify(meta).replaceAll('<', '\\u003c'),
  LEAD: markdown(md.split('\n\n')[1]),
  GUIDE: markdown(md.slice(md.indexOf('## Quick start'),md.indexOf('## Development'))),
  REFERENCE: markdown(read('site/reference.md')),
  LICENSES: escape(read('licenses.txt')),
  SCRIPT: read('Tour.js') + '\n;' + read('site/tour.js'),
  STEPS: steps.map(([id,label], i) =>
    `<a href="#${id}"><span>0${i+1}</span> ${label}</a>`).join('\n'),
  CARDS: steps.map(([id,label,heading,hint,caption]) => {
    const data = readFileSync('site/' + id + '.webp').toString('base64')
    const text = id === 'fetch' ? example.url : example[id]
    const output = id === 'fetch' ? '<p>Fictional URL for this example</p>' :
      `<a class="save" download="night-sky-${id}.txt" href="data:text/plain;charset=utf-8,${encodeURIComponent(text+'\n')}">Save sample text ↓</a>`
    return `<article id="${id}" aria-label="${label}">
<div><h2>${heading}</h2><p>${hint}</p>
<blockquote lang="${id === 'translate' ? 'es' : 'en'}">${escape(text)}</blockquote>${output}</div>
<figure><img src="data:image/webp;base64,${data}" alt="ReClip web app after ${label}">
<figcaption class="row">${caption}<button class="zoom" hidden>Enlarge ↗</button></figcaption></figure>
</article>`
  }).join('\n')
}
const used = new Set()
const landing = read('site/index.html').replace(/@@([A-Z]+)@@/g, (_,key) => {
  if (key === 'LANDING') return read('Landing.js')
  assert.ok(Object.hasOwn(parts,key))
  return parts[key]
})
writeFileSync('index.html',landing)
const html = read('site/page.html').replace(/@@([A-Z]+)@@/g, (_,key) => {
  used.add(key)
  return parts[key]
})
assert.deepEqual(used, new Set(Object.keys(parts)))
writeFileSync('README.html', html)
