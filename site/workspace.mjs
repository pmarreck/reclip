// Browser contract for the real Flask template. Network requests never leave
// this context. Every server mutation is a synthetic request to .invalid.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

export async function workspace(browser, files, defaults, out) {
  const origin = 'https://fixture.invalid'
  const url = origin + '/observatory/82-82?q=β'
  const errors = []
  const page = await browser.newPage({offline:true,serviceWorkers:'block',hasTouch:true,acceptDownloads:true})
  page.on('pageerror', error=>errors.push(error.message))
  page.on('requestfailed', request=>errors.push(request.url()))
  page.on('console', m=>{ if(m.type()==='error') errors.push(m.text()) })
  const calls = []
  const replies = new Map(defaults)
  let entries = []
  let holdStatus
  let late
  const paused = new Promise(resolve=>{late=resolve})
  const prompt = {template:{system:'Default',user:'{input}'},tokens:[{name:'input',description:'Transcript'}],overridden:false}
  const thumbnail = origin+'/static/favicon.svg'
  const video = {title:'Night watch',thumbnail,formats:[{id:'v1',label:'1080p'},{id:'v2',label:'720p'}]}
  const audio = Buffer.alloc(1644)
  audio.write('RIFF'); audio.writeUInt32LE(audio.length-8,4); audio.write('WAVEfmt ',8)
  audio.writeUInt32LE(16,16); audio.writeUInt16LE(1,20); audio.writeUInt16LE(1,22)
  audio.writeUInt32LE(8000,24); audio.writeUInt32LE(16000,28); audio.writeUInt16LE(2,32); audio.writeUInt16LE(16,34)
  audio.write('data',36); audio.writeUInt32LE(audio.length-44,40)
  await page.route('**/*',async route=>{
    const req = route.request()
    const uri = new URL(req.url())
    const path = uri.pathname
    if (uri.origin===origin) {
      if(files.has(path)) return route.fulfill({path:files.get(path)})
      if(path==='/expired.jpg') return route.fulfill({body:'expired',contentType:'image/jpeg'})
      if(['/api/cache/entry/legacy/preview','/api/cache/entry/stale/preview'].includes(path))
        return route.fulfill({path:files.get('/static/favicon.svg')})
      const body = req.postData() ? req.postDataJSON() : null
      calls.push({path,body,method:req.method(),query:uri.searchParams})
      const send = json=>route.fulfill({json})
      if(path==='/api/cache/entries') return send({...replies.get(path),entries})
      if(path==='/api/info'){
        if(body.url.endsWith('/slow')) { await paused; return send({title:'Expired'}) }
        if(body.url.endsWith('/bad')) return send({formats:[false],title:'Invalid'})
        if(body.url.endsWith('/private')) return send({error:'Gallery authentication required: sign in\nHTTP Error 403'})
        if(body.url.endsWith('/images')) return send({kind:'images',entry_hash:'abc',items:[{url:'/static/favicon.svg',filename:'sky.svg'}]})
        return send(video)
      }
      if(path==='/api/prompt') return send(prompt)
      if(path==='/api/download') return send({job_id:'native'})
      if(path==='/api/status/native'){
        if(holdStatus) await holdStatus
        return send({status:'done',filename:'night.webm',video_hash:last('download').body.format==='video'?'fresh':null})
      }
      if(path==='/api/cache/entry/stale/video') return route.fulfill({body:'invalid',contentType:'video/webm'})
      if(['/api/cache/entry/legacy/video','/api/cache/entry/fresh/video'].includes(path))
        return route.fulfill({path:'play.webm',contentType:'video/webm'})
      if(path==='/api/file/native') return route.fulfill({body:'original',contentType:'video/webm'})
      if(path==='/api/speak' || path==='/api/speak/download') return route.fulfill({body:audio,contentType:'audio/wav'})
      if(path==='/api/transcribe') return send({job_id:new URL(body.url).pathname.split('/').pop()})
      if(path.startsWith('/api/status/')) return send({status:'done',text:'Transcript '+path.split('/').pop(),filename:'transcript.txt'})
      if(path==='/api/playlist') return send({entries:Array.from({length:10},(_,i)=>({url:origin+'/job'+i,title:'Clip '+i}))})
      if(path==='/api/cache/purge'){entries=[];return send({ok:true,removed:1,freed_mb:8})}
      if(path.endsWith('/pin')){entries[0].pinned=body.pinned;return send({ok:true,pinned:body.pinned})}
      if(path.endsWith('/reveal')) return send({ok:true})
      if(path==='/api/settings') return send(req.method()==='GET'?{content:'MODEL=sample',path:'sample.ini'}:{ok:true})
      if(replies.has(path)) return send(replies.get(path))
    }
    errors.push(req.url())
    return route.abort()
  })
  const last = path => calls.filter(c=>c.path==='/api/'+path).at(-1)
  const button = name => page.getByRole('button',{name,exact:true})
  const input = page.locator('#urls')
  const submit = async value=>{await input.fill(value);await input.press('Enter')}
  const expectText = async value=>page.getByText(value,{exact:true}).first().waitFor()
  const reset = async ()=>{await button('Reset').click();await page.locator('.card').first().waitFor({state:'detached'})}
  await page.goto(origin)
  await button('Settings').waitFor()
  assert.equal(last('cache/entries').query.get('workspace'),'1')
  assert.equal(last('cache/stats'),undefined)
  assert.equal(last('config'),undefined)
  await page.getByRole('button',{name:'Fetch',exact:true}).waitFor()
  assert.deepEqual(await page.evaluate(()=>Object.keys(Elm)),['Main'])
  for (const width of [320,390,1360,3440]) {
    await page.setViewportSize({width,height:width===3440?1440:900})
    await submit('invalid')
    await page.getByText(/Enter complete http/).waitFor()
    await input.fill(url.replace('82-82?q=β','82-2'))
    await input.press('ArrowLeft')
    await input.press('8')
    await input.press('Control+Home')
    await input.press('Delete')
    await input.press('h')
    await input.press('Control+End')
    await input.press('Backspace')
    await input.press('2')
    await page.keyboard.insertText('?q=β')
    await input.press('Enter')
    await expectText(video.title)
    assert.equal(last('info').body.url,url)
    assert.equal(await input.evaluate(el=>getComputedStyle(el).caretColor!=='transparent'),true)
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    assert.equal(await button('Fetch').evaluate(el=>{
      const range=document.createRange()
      range.selectNodeContents(el)
      return range.getClientRects().length
    }),1,'Fetch must fit on one line')
    const edits=page.locator('.prompt-edit-btn')
    assert.ok(await edits.count() > 1)
    assert.ok(await edits.evaluateAll(icons=>icons.every(icon=>{
      const action=icon.previousElementSibling
      if(!action || action.tagName!=='BUTTON') return false
      const first=action.getBoundingClientRect(),second=icon.getBoundingClientRect()
      return Math.abs(first.y-second.y)<1 && Math.abs(first.right-second.left)<6
    })),'each edit button belongs on the same row as its action')
    assert.equal(await button('Diarize').getAttribute('title'),'Do an extra pass to identify individual speakers when there are more than 1.')
    for(const el of await page.locator('button:enabled:visible,a:visible,summary:visible').all())
      assert.equal(await el.evaluate(e=>getComputedStyle(e).cursor),'pointer')
    await button('Audio').tap()
    await page.locator('[data-format=audio][aria-pressed=true]').waitFor()
    await button('Video').press('Space')
    await button('720p').waitFor()
    if(width===3440) assert.ok((await page.locator('.card').boundingBox()).width>1400)
    await page.screenshot({path:out+'workspace-'+width+'.png',animations:'disabled'})
    await reset()
  }
  await submit(origin+'/bad')
  await page.getByText(/Unexpected server response/).waitFor()
  assert.equal(await page.locator('.card').count(),0)
  await submit(origin+'/private')
  await page.getByText(/Gallery authentication required: sign in/).waitFor()
  assert.ok(!(await page.locator('.errors').textContent()).includes('403'))
  await submit(origin+'/slow')
  await button('Stop').click()
  await submit(url)
  await expectText(video.title)
  late()
  await button('720p').click()
  assert.equal(await page.locator('[data-playback]').count(),0)
  await button('Download').click()
  await page.locator('a[download="night.webm"]').waitFor()
  assert.equal(last('download').body.format_id,'v2')
  assert.equal(last('download').body.format,'video')
  assert.equal(last('download').body.thumbnail,thumbnail)
  const playing = () => page.waitForFunction(()=>{
    const v=document.querySelector('#playback[open] video')
    return v && !v.paused && v.currentTime>0 && v.videoWidth===160
  })
  const stopped = () => page.waitForFunction(()=>{
    const v=document.querySelector('#playback video')
    return !v.closest('dialog').open && v.paused && !v.hasAttribute('src')
  })
  const fresh = button('Play fullscreen · Night watch')
  assert.equal(last('cache/entry/fresh/video'),undefined)
  await fresh.press('Enter')
  await playing()
  await page.waitForFunction(()=>document.fullscreenElement===document.querySelector('#playback video'))
  assert.ok(last('cache/entry/fresh/video'))
  await page.evaluate(()=>document.exitFullscreen())
  await stopped()
  assert.ok(await fresh.evaluate(el=>el===document.activeElement))
  for(const [name,key,path] of [['Diarize','speakers','diarize'],['Summarize','summarize','action/summarize']]){
    await button('Edit '+name+' prompt').click()
    await page.getByLabel('System',{exact:true}).fill('Use first names')
    assert.equal(last('prompt').query.get('url'),url)
    assert.equal(last('prompt').query.get('key'),key)
    await button('Reset to default').click()
    await page.locator('.prompt-editor textarea').first().waitFor()
    await page.waitForFunction(()=>document.querySelector('.prompt-editor textarea')?.value==='Default')
    assert.equal(last('prompt').method,'DELETE')
    await page.getByLabel('User',{exact:true}).fill('Short: {input}')
    await button('Run').click()
    await page.locator('.copy-btn[data-op="'+key+'"]').waitFor()
    assert.deepEqual(last(path).body.prompt,{system:'Default',user:'Short: {input}'})
  }
  await expectText('Summarize (diarized)')
  await page.evaluate(()=>{Object.defineProperty(navigator,'clipboard',{value:undefined});document.execCommand=cmd=>cmd==='copy'})
  await page.locator('[data-op=summarize]').click()
  await button('Copied!').waitFor()
  assert.equal(await page.locator('[data-op=summarize]').textContent(),'Copied!')
  assert.equal(await page.locator('[data-op=speakers]').textContent(),'Copy')
  await button('Listen').last().click()
  await button('WAV').waitFor()
  assert.equal(last('speak').body.source,'summary-diarized')
  const [wave] = await Promise.all([page.waitForEvent('download'),button('WAV').click()])
  assert.equal(last('speak/download').body.format,'original')
  assert.deepEqual(readFileSync(await wave.path()),audio)
  await reset()
  await submit(origin+'/images')
  await page.locator('.image-grid img').waitFor()
  assert.equal(await page.getByText('Download All (zip)').getAttribute('href'),'/api/download-all/abc')
  await reset()
  await submit(origin+'/playlist?list=10')
  await button('Transcribe All').click()
  await page.locator('.op-result-text').nth(9).waitFor()
  assert.equal(new Set(await page.locator('.op-result-text').allTextContents()).size,10)
  assert.equal(calls.filter(c=>c.path.startsWith('/api/status/job')).length,10)
  assert.equal(await page.getByText('Expired').count(),0)
  // A freshly loaded page from a warm worker must support both workflows
  // together. A successful HTTP response alone missed a stale script reference.
  const checkImage = async (title,source)=>{
    const image=page.locator('.card').filter({hasText:title}).locator('.card-thumb img')
    await image.scrollIntoViewIfNeeded()
    await page.waitForFunction(src=>Array.from(document.images).some(el=>el.src===src && el.naturalWidth>0),source)
    assert.equal(await image.evaluate(async el=>{await el.decode();return el.currentSrc}),source)
  }
  entries=[
    {url,title:video.title,entry_hash:'fresh',has_video:true,thumbnail:last('download').body.thumbnail},
    {url:origin+'/old',title:'Old recording',entry_hash:'legacy',has_video:true},
    {url:origin+'/stale',title:'Expired artwork',entry_hash:'stale',has_video:true,thumbnail:origin+'/expired.jpg'}
  ]
  await page.reload()
  await checkImage(video.title,thumbnail)
  await checkImage('Old recording',origin+'/api/cache/entry/legacy/preview')
  await checkImage('Expired artwork',origin+'/api/cache/entry/stale/preview')
  assert.equal(last('cache/entry/legacy/video'),undefined)
  await page.setViewportSize({width:820,height:1180})
  await button('Play fullscreen · Old recording').tap()
  await playing()
  await page.waitForFunction(()=>document.fullscreenElement===document.querySelector('#playback video'))
  assert.ok(last('cache/entry/legacy/video'))
  await page.evaluate(()=>document.exitFullscreen())
  await stopped()
  await page.setViewportSize({width:390,height:844})
  await page.evaluate(()=>{
    const video=document.querySelector('#playback video')
    video.requestFullscreen=()=>Promise.reject(new Error('Fullscreen unavailable'))
  })
  await fresh.tap()
  await playing()
  assert.deepEqual(await page.locator('#playback').boundingBox(),{x:0,y:0,width:390,height:844})
  await button('Close').tap()
  await stopped()
  await page.evaluate(()=>{
    const video=document.querySelector('#playback video')
    video.requestFullscreen=undefined
    video.webkitEnterFullscreen=()=>{video.dataset.gesture=String(navigator.userActivation.isActive)}
  })
  await fresh.tap()
  await playing()
  assert.equal(await page.locator('#playback video').getAttribute('data-gesture'),'true')
  await page.locator('#playback video').dispatchEvent('webkitendfullscreen')
  await stopped()
  await button('Play fullscreen · Expired artwork').tap()
  await page.locator('#playback [role=alert]').waitFor()
  await page.keyboard.press('Escape')
  await stopped()
  await fresh.tap()
  await playing()
  assert.equal(await page.locator('#playback [role=alert]').count(),0)
  await button('Close').tap()
  await stopped()
  entries=[{url:origin+'/saved',title:'Audio only',thumbnail,entry_hash:'abc',has_audio:true,has_video:false,audio_format:'opus',size_mb:8}]
  await page.reload()
  await expectText('Audio only')
  await checkImage('Audio only',thumbnail)
  assert.equal(await page.locator('[data-playback]').count(),0)
  for (const width of [320,390,1200,1360,3440]) {
    await page.setViewportSize({width,height:900})
    const form = await page.locator('.input-section').boundingBox()
    const history = await page.locator('.results').boundingBox()
    assert.ok(form.y + form.height <= history.y, `URL form must sit above history at ${width}px`)
  }
  await input.fill(url)
  await button('Fetch').click()
  await expectText(video.title)
  await button('Download').click()
  await page.locator('a[download="night.webm"]').waitFor()
  assert.equal(last('download').body.url,url)
  assert.equal(last('download').body.format,'video')
  await expectText('Audio only')
  await button('Reset').click()
  await page.locator('a[download="night.webm"]').waitFor({state:'detached'})
  await button('Download OPUS').click()
  await page.locator('a[download="night.webm"]').waitFor()
  assert.equal(last('download').body.format,'audio')
  await page.locator('#clear-all-bar').getByText(/0 KB used.*1 GB free on disk/).waitFor()
  await button('Pin').click()
  await button('Pinned').waitFor()
  await button('Open Folder').click()
  await page.waitForFunction(()=>!document.querySelector('.cache-controls button').disabled)
  await page.locator('#purge-count').fill('2')
  await page.locator('#purge-unit').selectOption('weeks')
  await button('Purge older').click()
  await button('Confirm').click()
  await page.getByText(/Purged 1/).waitFor()
  assert.equal(last('cache/purge').body.older_than_days,14)
  assert.equal(await page.getByText(/LRU eviction/).count(),0)
  await button('Settings').click()
  await page.locator('dialog[open] textarea').fill('MODEL=other')
  await page.locator('dialog[open]').getByRole('button',{name:'Save'}).click()
  await page.locator('dialog[open]').waitFor({state:'detached'})
  assert.equal(last('settings').body.content,'MODEL=other')
  // An installed app may resume without a navigation. Check the served
  // release again on visibility, but never interrupt a job or reload silently.
  assert.equal(last('version').method,'GET')
  const check = button('Check for updates')
  await check.click()
  await expectText('ReClip+ is up to date.')
  replies.set('/api/version',{})
  await check.click()
  await page.getByText(/Couldn’t check for updates/).waitFor()
  let finish
  holdStatus = new Promise(resolve=>{finish=resolve})
  await submit(url)
  const pending = page.waitForRequest(req=>new URL(req.url()).pathname==='/api/status/native')
  await button('Download').click()
  await pending
  replies.set('/api/version',{version:'next-release'})
  await input.fill('unsaved draft')
  await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')))
  const reload = button('Reload to update')
  await reload.waitFor()
  assert.ok(await reload.isDisabled())
  assert.equal(await input.inputValue(),'unsaved draft')
  finish()
  await page.locator('a[download="night.webm"]').waitFor()
  assert.ok(await reload.isEnabled())
  assert.equal(await input.inputValue(),'unsaved draft')
  replies.set('/api/version',defaults.get('/api/version'))
  const loaded = page.waitForEvent('load')
  await reload.click()
  await loaded
  await check.waitFor()
  assert.equal(await input.inputValue(),'')
  await check.click()
  await expectText('ReClip+ is up to date.')

  // Keep distant history accessible without laying it all out on first paint.
  await page.setViewportSize({width:390,height:844})
  entries=Array.from({length:188},(_,i)=>({url:origin+'/audio/'+i,title:'Recording '+i,
    entry_hash:String(i),has_audio:true,audio_format:'opus'}))
  replies.set('/api/cache/entries',{stats:{used_mb:1,disk_free_mb:1024},config:null})
  const startup=[]
  const observe = request=>{
    const path=new URL(request.url()).pathname
    if(path.startsWith('/api/')) startup.push(path)
  }
  page.on('request',observe)
  await page.reload()
  const lastCard=page.locator('.card').nth(187)
  await lastCard.waitFor({state:'attached'})
  await lastCard.locator('[aria-label="Edit Summarize prompt"]').waitFor({state:'attached'})
  page.off('request',observe)
  assert.equal(await button('Settings').count(),0)
  assert.deepEqual(startup.sort(),['/api/actions','/api/cache/entries','/api/version'])
  // The article itself has a placeholder box. Its descendants are skipped
  // until the browser needs to paint them, after the first layout pass.
  const rendered = visible=>page.waitForFunction(expected=>
    document.querySelector('#cards .card:last-child .card-body')
      .checkVisibility({contentVisibilityAuto:true})===expected,visible)
  assert.equal(await lastCard.evaluate(el=>getComputedStyle(el).contentVisibility),'auto')
  await rendered(false)
  await input.fill('retain while browsing')
  await lastCard.evaluate(el=>el.scrollIntoView({block:'center'}))
  await rendered(true)
  await lastCard.getByText('Recording 187',{exact:true}).waitFor()
  await lastCard.getByRole('button',{name:'Download OPUS'}).click()
  await lastCard.locator('a[download="night.webm"]').waitFor()
  assert.equal(last('download').body.url,origin+'/audio/187')
  assert.equal(await input.inputValue(),'retain while browsing')
  assert.equal(await page.locator('.card').count(),188)
  assert.deepEqual(errors,[])
  await page.close()
  for(const javaScriptEnabled of [true,false]){
    const fallback = await browser.newPage({offline:true,javaScriptEnabled})
    await fallback.route('**/*',r=>{
      const path=new URL(r.request().url()).pathname
      return path==='/static/Main.js'|| !files.has(path) ? r.abort() : r.fulfill({path:files.get(path)})
    })
    await fallback.goto(origin)
    await fallback.getByText(/bin\/reclip --help/).waitFor()
    await fallback.close()
  }
  console.log('Workspace inputs, errors, jobs, prompts, downloads, settings, cache and fallback passed')
}
