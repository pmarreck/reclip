// Real anchors and complete static articles remain usable without JavaScript.
const steps = [...document.querySelectorAll('.steps a')]
const cards = steps.map(link => document.querySelector(link.hash))
const reset = document.querySelector('.reset')
const dialog = document.querySelector('dialog')
const title = document.title

// @big_o {"function":"tour.render","id":"show_step","n":"steps","work":"step visits","model":"O(n)"}
function render() {
  const index = Math.max(0, steps.findIndex(link => link.hash === location.hash))
  steps.forEach((link, i) => {
    cards[i].hidden = i !== index
    if (i === index) link.setAttribute('aria-current', 'step')
    else link.removeAttribute('aria-current')
  })
  dialog.close()
  document.title = cards[index].querySelector('h2').textContent + ' · ' + title
}

// @big_o {"function":"tour.select","id":"select_step","n":"steps","work":"step visits","model":"O(n)"}
function select(link) {
  if (link.hash !== location.hash) history.pushState(null, '', link.hash)
  render()
}

if (typeof dialog.showModal === 'function') {
  steps.forEach(link => link.addEventListener('click', event => {
    if (event.button || event.metaKey || event.altKey || event.shiftKey || event.ctrlKey) return
    event.preventDefault()
    select(link)
  }))
  cards.forEach(card => {
    const image = card.querySelector('img')
    const zoom = card.querySelector('.zoom')
    image.onclick = zoom.onclick = () => {
      const large = dialog.querySelector('img')
      large.src = image.src
      large.alt = image.alt
      dialog.showModal()
    }
    zoom.hidden = false
  })
  reset.onclick = () => select(steps[0])
  reset.hidden = false
  window.addEventListener('hashchange', render)
  window.addEventListener('popstate', render)
  document.querySelector('#tour').classList.add('enhanced')
  render()
}
