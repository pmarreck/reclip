// Run only through the sandboxed screenshots derivation.
import { readFileSync } from 'node:fs'
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
const { chromium } = await import(process.env.PLAYWRIGHT)
const sample = JSON.parse(readFileSync('site/example.json'))
const thumbnail = 'data:image/svg+xml;base64,' + readFileSync('site/night.svg').toString('base64')
const browser = await chromium.launch({executablePath: process.env.CHROMIUM})
const out = process.env.out + '/'
try {
  const page = await browser.newPage({viewport: {width: 856, height: 1200}, deviceScaleFactor: 1.5,
    serviceWorkers: 'block', offline: true})
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  const files = new Map([
    ['/', 'index.html'], ['/api/actions', 'actions.json'],
    ...['job_status.js','media_formats.js','favicon.svg'].map(name => ['/static/' + name, 'static/' + name])
  ])
  const responses = new Map([
    ['/api/config', {}], ['/api/service', {}], ['/api/cache/stats', {}],
    ['/api/cache/entries', {entries: []}],
    ['/api/info', {title: sample.title, uploader: sample.uploader, duration: sample.duration, thumbnail}],
    ['/api/diarize', {cached: true, text: sample.diarize}],
    ['/api/action/summarize', {cached: true, text: sample.summarize, filename: 'summary-diarized.txt'}],
    ['/api/action/translate', {cached: true, text: sample.translate, filename: 'translation-diarized.txt'}]
  ])
  await page.route('**/*', route => {
    const req = route.request()
    const {origin, pathname} = new URL(req.url())
    if (origin === 'https://fonts.googleapis.com') return route.abort()
    if (origin === 'https://fixture.invalid') {
      if (files.has(pathname)) return route.fulfill({path: files.get(pathname)})
      if (responses.has(pathname)) {
        if (req.method() === 'POST') {
          const data = req.postDataJSON()
          assert.equal(data.url, sample.url)
          if (pathname === '/api/action/translate') assert.equal(data.params.language, 'Spanish')
        }
        return route.fulfill({json: responses.get(pathname)})
      }
    }
    errors.push(req.url())
    return route.abort()
  })
  await page.goto('https://fixture.invalid/')
  await page.locator('#urls').fill(sample.url)
  await page.locator('#goBtn').click()
  await page.getByText(sample.title).waitFor()
  const card = page.locator('.card')
  const button = name => page.getByRole('button', {name, exact:true})
  await button('Summarize').waitFor()
  for (const step of ['fetch','diarize','summarize','translate']) {
    if (step === 'diarize') await button('Diarize').click()
    if (step === 'summarize') await button('Summarize').click()
    if (step === 'translate') {
      await button('Translate Summary').click()
      await page.getByPlaceholder('Language').fill('Spanish')
      await page.locator('.translate-panel button').click()
    }
    if (step !== 'fetch') await page.getByText(sample[step], {exact: true}).waitFor()
    await page.mouse.move(0, 0)
    await page.evaluate(async () => {
      await Promise.all([...document.images].map(img => img.decode()))
      await Promise.all(document.getAnimations().map(a => a.finished))
    })
    const {y, height} = await card.boundingBox()
    const top = step === 'fetch' ? (await page.locator('#urls').boundingBox()).y - 16 : y - 18
    await page.screenshot({path: 'frame.png', clip: {x: 0, y: top, width: 856, height: y+height+18-top}})
    execFileSync('cwebp', ['-quiet','-lossless','frame.png','-o',out + step + '.webp'])
    if (step === 'summarize') {
      await page.screenshot({path: out + 'example.png', clip: {x:0,y:36,width:856,height:y+height-12}})
    }
  }
  assert.deepEqual(errors, [])
  await page.setViewportSize({width:800,height:420})
  await page.setContent(`<body style="margin:0;background:#17172f;color:white;display:flex;align-items:center;font:32px Georgia,serif"><div style="margin:55px"><span style="font-size:96px">Re<i style="color:#ffad7a">Clip+</i></span><p>From video to <br>translated notes</p></div><img width="380" style="border-radius:20px" src="${thumbnail}"></body>`)
  await page.screenshot({path:out+"preview.png"})
} finally {
  await browser.close()
}
