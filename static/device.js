// Only browser-specific operations cross this boundary. Elm owns all requests
// except binary speech responses, which may also carry a JSON job handle.
async function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) {
    try { await navigator.clipboard.writeText(text); return true } catch {}
  }
  const previous = document.activeElement
  const field = document.createElement('textarea')
  field.readOnly = true
  field.value = text
  field.style.cssText = 'position:fixed;top:0;opacity:0'
  document.body.append(field)
  try {
    field.select()
    return document.execCommand('copy')
  } finally {
    field.remove()
    previous?.focus({preventScroll:true})
  }
}

// Keep play() and fullscreen in the originating click, including keyboard
// activation. Waiting for metadata or a port round trip can lose Safari's gesture.
function playPreview(event) {
  const trigger = event.target.closest?.('button[data-playback]')
  if (!trigger) return
  const dialog = document.querySelector('#playback')
  if (dialog.open) return
  const video = dialog.querySelector('video')
  const session = new AbortController()
  const options = {signal:session.signal}
  function exit() {
    if (!video.error) dialog.close()
  }
  document.addEventListener('fullscreenchange', () => {
    if (!document.fullscreenElement) exit()
  }, options)
  video.addEventListener('webkitendfullscreen', exit, options)
  video.addEventListener('error', () => {
    // Reveal the Elm error and Close button even after entering fullscreen.
    if (document.fullscreenElement === video) document.exitFullscreen().catch(() => {})
    else if (video.webkitDisplayingFullscreen) video.webkitExitFullscreen()
  }, options)
  dialog.addEventListener('close', () => {
    session.abort()
    video.pause()
    video.removeAttribute('src')
    video.load()
  }, options)
  dialog.showModal()
  video.src = trigger.dataset.playback
  // iPhone can enter its native player on play() when playsinline is absent.
  // If either request is denied, the full-window dialog has native controls.
  video.play().catch(() => {})
  if (document.fullscreenEnabled && video.requestFullscreen)
    video.requestFullscreen().catch(() => {})
  else if (video.webkitEnterFullscreen) {
    try { video.webkitEnterFullscreen() } catch {}
  }
}

function connect({device,events}) {
  const lifetime = new AbortController()
  const blobs = new Set()
  function release(url) {
    if (blobs.delete(url)) URL.revokeObjectURL(url)
  }
  async function run({tag,card,serial,key,opened,text,body,url}) {
    if (tag === 'reload') return location.reload()
    if (tag === 'release') return release(url)
    if (tag === 'modal' && typeof opened === 'boolean') {
      const dialog = document.querySelector('#settings-modal')
      if (opened && !dialog.open) dialog.showModal()
      if (!opened && dialog.open) dialog.close()
      return
    }
    if (!Number.isInteger(card) || !Number.isInteger(serial) || typeof key !== 'string')
      throw Error('Invalid request identity')
    const reply = data => {
      if (!lifetime.signal.aborted) events.send({...data,card,serial,key,tag})
    }
    try {
      if (tag === 'copy' && typeof text === 'string') return reply({ok:await copyText(text)})
      if (!['listen','save'].includes(tag) || typeof body?.url !== 'string' ||
          typeof body.source !== 'string' || (tag==='save' && body.format!=='original'))
        throw Error('Invalid speech request')
      const res = await fetch(tag === 'save' ? '/api/speak/download' : '/api/speak', {
        method:'POST', headers:{'Content-Type':'application/json'},body:JSON.stringify(body),
        signal:AbortSignal.any([lifetime.signal,AbortSignal.timeout(120000)])
      })
      if (res.headers.get('content-type')?.includes('application/json')) {
        const data = await res.json()
        if (res.ok && tag === 'listen' && typeof data.job_id === 'string' && data.job_id)
          return reply({job_id:data.job_id})
        throw Error(data.error || 'Invalid speech response')
      }
      if (!res.ok) throw Error('Speech request failed (HTTP ' + res.status + ')')
      const blob = await res.blob()
      if (!blob.size || !blob.type.startsWith('audio/')) throw Error('Invalid audio')
      if (lifetime.signal.aborted) return
      const audio = URL.createObjectURL(blob)
      blobs.add(audio)
      if (tag === 'listen') return reply({audio,mime:blob.type})
      const link = document.createElement('a')
      link.href = audio
      link.download = body.source + '.wav'
      link.click()
      release(audio)
      reply({ok:true})
    } catch (error) { reply({ok:false,error:error.message}) }
  }
  device.subscribe(run)
  addEventListener('click', playPreview, {signal:lifetime.signal})
  addEventListener('pagehide', event => {
    if (event.persisted) return
    lifetime.abort()
    device.unsubscribe(run)
    blobs.forEach(release)
  })
}
