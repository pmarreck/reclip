// Test the delivered file in a fresh context per viewport and mode.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
const { chromium } = await import(process.env.PLAYWRIGHT)
const url = process.argv[2] || pathToFileURL(resolve('docs/README.html')).href
const sample = JSON.parse(readFileSync('site/example.json'))
const browser = await chromium.launch({executablePath:process.env.CHROMIUM})
try {
  for(const enabled of [true,false]){
    const entry = await browser.newPage({javaScriptEnabled:enabled})
    const errors = []
    entry.on('pageerror',e=>errors.push(e.message))
    entry.on('console',m=>{if(m.type()==='error')errors.push(m.text())})
    const index = new URL('index.html?sample=1#diarize',url)
    await entry.goto(index.href, {waitUntil:'commit'})
    await entry.waitForURL(enabled ? url+'?sample=1#diarize' : target=>target.pathname.endsWith('/README.html'))
    await entry.locator('#diarize:visible').waitFor()
    assert.deepEqual(errors,[])
    await entry.close()
  }
  for (const [width, script] of [[1360,true],[390,true],[320,true],[3440,true],[320,false]]) {
    const page = await browser.newPage({viewport:{width,height:width===3440?1440:900},hasTouch:width<500,javaScriptEnabled:script,
      serviceWorkers:'block',acceptDownloads:true})
    const errors = []
    page.on('console', m => { if (m.type()==='error') errors.push(m.text()) })
    page.on('pageerror', e => errors.push(e.message))
    await page.route('**/*', route => {
      const req = route.request()
      if (req.resourceType() === 'document' && req.url().split(/[?#]/)[0] === url) return route.continue()
      if (req.url() === new URL('icon.png', url).href) return route.continue()
      if (req.url().startsWith('data:')) return route.continue()
      errors.push(req.url())
      return route.abort()
    })
    await page.goto(url + '?sample=1')
    assert.equal(await page.locator('article:visible').count(),script?1:4)
    const meta = JSON.parse(await page.locator('#frontmatter').textContent())
    assert.equal(meta.schema,1)
    assert.equal(await page.locator('article img').count(),4)
    assert.equal(await page.evaluate(() => Array.from(document.images).filter(i => i.closest('article')).every(i => i.naturalWidth>0)),true)
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth<=innerWidth),true)
    if (process.env.PREVIEWS) await page.screenshot({path: process.env.PREVIEWS + '/' + width + '.png'})
    if (script) {
      await page.locator('#tour.enhanced').waitFor()
      assert.equal(await page.evaluate(() => typeof Elm.Tour.init), 'function')
      if (width===3440) assert.ok((await page.locator('.walk').boundingBox()).width>1500)
      for (const id of ['diarize','summarize','translate']) {
        const link = page.locator('.steps a[href="#'+id+'"]')
        assert.equal(await link.evaluate(el=>getComputedStyle(el).cursor),'pointer')
        if (width < 500) await link.tap()
        else await link.press('Enter')
        await page.locator('#'+id+':visible').waitFor()
        assert.equal(await link.getAttribute('aria-current'),'step')
        assert.equal(await page.locator('article:visible blockquote').textContent(),sample[id])
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth<=innerWidth),true)
      }
      const deep = page.url()
      assert.ok(deep.endsWith('?sample=1#translate'))
      await page.locator('.zoom:visible').click()
      await page.locator('dialog[open]').waitFor()
      await page.keyboard.press('Escape')
      const [file] = await Promise.all([page.waitForEvent('download'),page.locator('.save:visible').click()])
      assert.equal(readFileSync(await file.path(),'utf8'),sample.translate+'\n')
      await page.goBack()
      await page.locator('#summarize:visible').waitFor()
      await page.goForward()
      await page.locator('#translate:visible').waitFor()
      await page.locator('.reset').click()
      await page.locator('#fetch:visible').waitFor()
      assert.ok(await page.locator('#fetch').isVisible())
      await page.goto(url+'#unknown')
      assert.ok(await page.locator('#fetch').isVisible())
      const fresh = await browser.newPage()
      await fresh.goto(deep)
      await fresh.reload()
      assert.ok(await fresh.locator('#translate').isVisible())
      await fresh.close()
    }
    const summary = page.locator('#reference summary')
    assert.equal(await summary.evaluate(el=>getComputedStyle(el).cursor),'pointer')
    await summary.press('Space')
    await page.locator('#reference[open]').waitFor()
    const licenses = page.locator('#licenses summary')
    await licenses.scrollIntoViewIfNeeded()
    for(const part of [licenses,licenses.locator('span')]){
      assert.equal(await part.evaluate(el=>{
        const rect=el.getBoundingClientRect()
        return getComputedStyle(document.elementFromPoint(rect.x+rect.width/2,rect.y+rect.height/2)).cursor
      }),'pointer')
    }
    await licenses.press('Enter')
    await page.locator('#licenses[open] pre').waitFor()
    assert.match(await page.locator('#licenses pre').textContent(),/elm\/browser/)
    if(width<500) await licenses.tap()
    else await licenses.click()
    await page.locator('#licenses:not([open])').waitFor()
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth<=innerWidth),true)
    assert.deepEqual(errors,[])
    console.log(width, script ? 'walkthrough passed' : 'static fallback passed')
    await page.close()
  }
} finally {
  await browser.close()
}
