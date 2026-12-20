// The static articles supply Elm's flags even from a saved, offline copy.
{
  const node = document.querySelector('#tour')
  try {
    const slides = Array.from(node.querySelectorAll('article'), item => ({
      key: item.id, label: item.getAttribute('aria-label'),
      heading: item.querySelector('h2').textContent,
      hint: item.querySelector('p').textContent,
      sample: item.querySelector('blockquote').textContent,
      image: item.querySelector('img').src,
      caption: item.querySelector('figcaption').firstChild.textContent,
      file: item.querySelector('.save')?.href ?? null
    }))
    const flags = {slides, hash: location.hash, title: document.title,
      episode: node.querySelector('.label').textContent}
    const {ports} = Elm.Tour.init({node, flags})
    const sync = () => ports.locationChanged.send(location.hash)
    const present = ({title, modal, fragment}) => {
      if (typeof title !== 'string' || typeof modal !== 'boolean' ||
          (fragment !== '' && !slides.some(s => '#' + s.key === fragment))) throw Error('Invalid tour event')
      document.title = title
      if (fragment && location.hash !== fragment) history.pushState(null, '', fragment)
      const dialog = document.querySelector('#tour dialog')
      if (modal && !dialog.open) dialog.showModal()
      if (!modal && dialog.open) dialog.close()
    }
    ports.present.subscribe(present)
    addEventListener('hashchange', sync)
    addEventListener('pagehide', event => {
      if (event.persisted) return
      removeEventListener('hashchange', sync)
      ports.present.unsubscribe(present)
    })
  } catch {
    document.querySelector('.note').prepend('Interactive controls unavailable. ')
  }
}
