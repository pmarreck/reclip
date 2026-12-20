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
  for (const [width, script] of [[1360,true],[390,true],[320,false]]) {
    const page = await browser.newPage({viewport:{width,height:900},javaScriptEnabled:script,
      serviceWorkers:'block',acceptDownloads:true})
    const errors = []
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
      for (const id of ['diarize','summarize','translate']) {
        const link = page.locator('.steps a[href="#'+id+'"]')
        await link.click()
        assert.equal(await link.getAttribute('aria-current'),'step')
        assert.equal(await page.locator('article:visible blockquote').textContent(),sample[id])
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth<=innerWidth),true)
      }
      const deep = page.url()
      assert.ok(deep.endsWith('?sample=1#translate'))
      await page.locator('.zoom:visible').click()
      assert.ok(await page.locator('dialog').isVisible())
      await page.keyboard.press('Escape')
      const [file] = await Promise.all([page.waitForEvent('download'),page.locator('.save:visible').click()])
      assert.equal(readFileSync(await file.path(),'utf8'),sample.translate+'\n')
      await page.goBack()
      await page.locator('#summarize:visible').waitFor()
      await page.goForward()
      await page.locator('#translate:visible').waitFor()
      await page.locator('.reset').click()
      assert.ok(await page.locator('#fetch').isVisible())
      await page.goto(url+'#unknown')
      assert.ok(await page.locator('#fetch').isVisible())
      const fresh = await browser.newPage()
      await fresh.goto(deep)
      await fresh.reload()
      assert.ok(await fresh.locator('#translate').isVisible())
      await fresh.close()
    }
    await page.locator('summary').click()
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth<=innerWidth),true)
    assert.deepEqual(errors,[])
    console.log(width, script ? 'walkthrough passed' : 'static fallback passed')
    await page.close()
  }
} finally {
  await browser.close()
}
