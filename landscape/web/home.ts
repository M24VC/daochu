import './home.css'
import map from './counties.json'
import { regions, crs } from './regions'
import { countyNames, lang, languageControl, local, t, translate, type County, type Key } from './text'

// Leader endpoints are display coordinates only. The polygons retain their
// projected proportions, and coordinate search uses the actual tile extent.
const labels = {
  taoyuan: [361, 103, 266, 77],
  hsinchu_city: [317, 138, 228, 118],
  hsinchu_county: [355, 159, 213, 158],
  miaoli: [305, 196, 196, 201],
  taichung: [263, 248, 164, 248],
  changhua: [232, 300, 170, 294],
  yunlin: [197, 350, 136, 342],
  chiayi_city: [225, 393, 141, 387],
  chiayi_county: [262, 403, 156, 431],
  tainan: [199, 464, 143, 477],
  kaohsiung: [243, 513, 155, 530],
  pingtung: [255, 549, 164, 590],
  keelung: [448, 75, 505, 40],
  taipei: [421, 85, 521, 85],
  newtaipei: [419, 124, 524, 132],
  yilan: [440, 187, 530, 201],
  nantou: [315, 326, 480, 300],
  hualien: [393, 347, 486, 373],
  taitung: [328, 502, 433, 522],
} satisfies Partial<Record<County, number[]>>
const offshore = ['penghu', 'kinmen', 'lienchiang'] as const
const ids = Object.keys(countyNames) as County[]
const name = (id: County) => local(countyNames[id])
const findRegion = (id: County) => regions.find((item) => item.id === id)
const root = document.getElementById('atlas')!
const get = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T
const svg = (content: string, view = '0 0 24 24') =>
  `<svg viewBox="${view}" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${content}</svg>`
const arrow = svg('<path d="M4 12h16m-7-7 7 7-7 7"/>')
const paths = Object.entries(labels)
  .map(([id]) => {
    const key = id as County
    return `<path data-id="${id}" class="land ${findRegion(key) ? 'open' : ''}" fill-rule="evenodd" d="${map.counties[key]}"/>`
  })
  .join('')
const names = Object.entries(labels)
  .map(([id, [x, y, l, r]]) => {
    const side = l < x ? -1 : 1,
      available = findRegion(id as County)
    return `<g class="label ${available ? 'open' : ''}" data-id="${id}" role="button" tabindex="0">
    <path d="M${x} ${y} L${x + side * Math.abs(y - r)} ${r} H${l - side * 9}"/>
    ${available ? `<circle class="ring" cx="${x}" cy="${y}" r="12"/>` : ''}
    <circle cx="${x}" cy="${y}" r="${available ? 6 : 3}"/>
    <rect fill="transparent" x="${l - 5}" y="${r - 18}" height="36"/><text x="${l}" y="${r + 6}" text-anchor="${side < 0 ? 'end' : 'start'}"></text></g>`
  })
  .join('')
root.innerHTML = `
  <div class="mast">${svg('<path d="M3 19 12 4l9 15M3 19h6l6-10m-3 10 5-8"/>')}<strong id="wordmark"></strong></div>
  <label class="locale">${svg('<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/>')}<select id="mapLang"></select></label>
  <section class="desk">
    <h1 id="explore"></h1>
    <form id="find" role="search">
      ${svg('<circle cx="10" cy="10" r="6.5"/><path d="m15 15 6 6"/>')}
      <input id="place" type="search" autocomplete="off" spellcheck="false" aria-controls="matches"/>
      <button id="submit">${arrow}</button>
      <div id="matches" hidden></div>
    </form>
    <div id="panel" aria-live="polite"></div>
  </section>
  <div class="chart">
    <svg id="island" viewBox="-8 0 696 742" role="group">
      <g id="zoom"><g transform="scale(.1)"><g class="depth">${map.contours.map((d) => `<path d="${d}"/>`).join('')}</g>${paths}</g></g>
      <g id="labels">${names}</g>
    </svg>
    <svg id="enlarged" aria-hidden="true"><path fill-rule="evenodd"/></svg>
  </div>
  <div id="insets">${offshore.map((id) => `<button data-id="${id}"><svg aria-hidden="true"><path d="${map.counties[id]}" fill-rule="evenodd"/></svg><span></span></button>`).join('')}<small id="insetNote"></small></div>
  <div class="compass">N${svg('<path d="M12 1 19 22l-7-5-7 5Z"/><path d="M12 1v16l-7 5Z" fill="currentColor"/>')}</div>
  <a class="source" href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">© OpenStreetMap contributors</a>`
root.hidden = false
const input = get<HTMLInputElement>('place'),
  results = get('matches'),
  panel = get('panel')
const island = root.querySelector<SVGSVGElement>('#island')!,
  enlarged = root.querySelector<SVGSVGElement>('#enlarged')!
const buttons = Array.from(root.querySelectorAll<HTMLElement>('[data-id]:not(.land)'))
let selected: County | undefined,
  notice: Key | undefined,
  revision = 0
const prepared = new Map<string, Promise<{ bounds: number[] }>>()
function index(path: string) {
  if (!prepared.has(path))
    prepared.set(
      path,
      fetch(path + 'index.json')
        .then((r) => {
          if (!r.ok) throw Error(String(r.status))
          return r.json()
        })
        .catch((error) => {
          prepared.delete(path)
          throw error
        }),
    )
  return prepared.get(path)!
}
const warmed = new Set<string>()
function warm(id: County) {
  const area = findRegion(id)
  if (!area || warmed.has(area.path)) return
  warmed.add(area.path)
  void index(area.path)
    .then(() => fetch(area.path + 'horizon.bin', {priority: 'low'}))
    .then((response) => response.arrayBuffer())
    .catch(() => warmed.delete(area.path))
}
function enter(id: County, lat?: number, lon?: number) {
  if (!findRegion(id)) return
  const url = new URL(location.href)
  url.search = new URLSearchParams({ region: id, view: '0', lang }).toString()
  if (lat !== undefined && lon !== undefined) {
    url.searchParams.set('lat', String(lat))
    url.searchParams.set('lon', String(lon))
  }
  get('opening').textContent = t('loading')
  document.body.classList.remove('ready')
  window.setTimeout(() => location.assign(url), 130)
}
function showPanel() {
  panel.replaceChildren()
  if (selected) {
    const current = selected,
      area = findRegion(current)
    panel.innerHTML =
      `<button id="reset">← ${t('resetMap')}</button><h2>${name(current)}</h2>` +
      (area ? `<button id="enter">${t('enter')} ${arrow}</button>` : `<p>${t('unavailable')}</p>`)
    get('reset').onclick = () => {
      select()
      input.focus({ preventScroll: true })
    }
    if (area) get('enter').onclick = () => enter(current)
  } else if (notice) {
    panel.textContent = t(notice)
  } else {
    panel.innerHTML = `<div class="legend"><span>${t('ready')}</span><span>${t('unavailable')}</span></div>`
  }
}
function select(id?: County) {
  // A reset must stay on the map, even for a link with a legacy view parameter.
  const url = new URL(location.href)
  if (url.searchParams.has('region') && url.searchParams.get('region') !== id) {
    for (const key of ['region', 'view', 'clean', 'lat', 'lon', 'pilot']) url.searchParams.delete(key)
    history.replaceState(history.state, '', url)
  }
  revision++
  selected = id
  notice = undefined
  input.value = ''
  results.hidden = true
  island.querySelectorAll('.label').forEach((e) => e.setAttribute('tabindex', id ? '-1' : '0'))
  root.classList.toggle('selected', !!id)
  const inset = !!id && !(id in labels)
  root.classList.toggle('detailInset', inset)
  let transform = 'none'
  if (id) {
    warm(id)
    if (inset) {
      enlarged.querySelector('path')!.setAttribute('d', map.counties[id])
      fit(enlarged)
    } else {
      const box = island.querySelector<SVGPathElement>(`.land[data-id="${id}"]`)!.getBBox()
      const scale = Math.min(12, 4040 / box.width, 4880 / box.height)
      const x = 334 - (scale * (box.x + box.width / 2)) / 10,
        y = 365 - (scale * (box.y + box.height / 2)) / 10
      transform = `translate(${x}px,${y}px) scale(${scale})`
    }
  }
  get('zoom').style.transform = transform
  for (const el of root.querySelectorAll('[data-id]'))
    el.classList.toggle('chosen', el.getAttribute('data-id') === id)
  showPanel()
}
function fit(svg: SVGSVGElement) {
  const b = svg.querySelector('path')!.getBBox(),
    pad = Math.max(b.width, b.height) * 0.06
  svg.setAttribute('viewBox', `${b.x - pad} ${b.y - pad} ${b.width + 2 * pad} ${b.height + 2 * pad}`)
}
for (const el of root.querySelectorAll<SVGSVGElement>('#insets svg')) fit(el)
for (const el of root.querySelectorAll<HTMLElement>('[data-id]')) {
  const id = el.dataset.id as County
  el.addEventListener('pointerenter', (event) => {
    if (event.pointerType === 'mouse') warm(id)
    root.querySelectorAll(`[data-id="${id}"]`).forEach((node) => node.classList.add('over'))
  })
  el.addEventListener('pointerleave', () =>
    root.querySelectorAll(`[data-id="${id}"]`).forEach((node) => node.classList.remove('over')),
  )
  el.addEventListener('click', () => select(id))
  if (el.matches('[role=button]'))
    el.onkeydown = (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault()
        select(id)
        get(findRegion(id) ? 'enter' : 'reset').focus()
      }
    }
}
const normalize = (s: string) => s.normalize('NFKC').toLowerCase().replace(/臺/g, '台').replace(/[\s-]/g, '')
function matches() {
  const key = normalize(input.value)
  return key ? ids.filter((id) => [id, ...countyNames[id]].some((n) => normalize(n).includes(key))) : []
}
function suggest() {
  const choices = matches().slice(0, 6)
  results.replaceChildren()
  results.hidden = !choices.length
  for (const id of choices) {
    const button = document.createElement('button')
    button.type = 'button'
    button.textContent = name(id)
    button.onclick = () => {
      select(id)
      get(findRegion(id) ? 'enter' : 'reset').focus()
    }
    results.append(button)
  }
}
input.oninput = () => {
  revision++
  if (notice) {
    notice = undefined
    showPanel()
  }
  suggest()
}
get('find').addEventListener('focusout', (e) => {
  if (!get('find').contains(e.relatedTarget as Node)) results.hidden = true
})
input.onfocus = suggest
get('find').onkeydown = (e) => {
  if (['ArrowDown', 'ArrowUp'].includes(e.key) && !results.hidden) {
    e.preventDefault()
    const items = Array.from(results.querySelectorAll('button'))
    const i = items.findIndex((el) => el === e.target)
    items[
      i < 0
        ? e.key === 'ArrowDown'
          ? 0
          : items.length - 1
        : (i + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length
    ].focus()
  }
}
window.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    e.preventDefault()
    select()
    input.focus()
  }
})
get('find').onsubmit = async (e) => {
  e.preventDefault()
  const value = input.value.trim(),
    items = matches()
  if (items.length) {
    const exact = items.find((id) => [id, ...countyNames[id]].some((n) => normalize(n) === normalize(value)))
    if (!exact && items.length > 1) {
      suggest()
      results.querySelector('button')?.focus()
      return
    }
    select(exact ?? items[0])
    input.blur()
    return
  }
  select()
  input.value = value
  const token = revision,
    parts = value.split(/[,，\s]+/).map(Number)
  if (parts.length !== 2 || !parts.every(Number.isFinite)) notice = 'noMatch'
  else {
    let [lat, lon] = parts
    if (Math.abs(lat) > 90 && Math.abs(lon) <= 90) [lat, lon] = [lon, lat]
    if (Math.abs(lat) > 90 || Math.abs(lon) > 180) notice = 'invalid'
    else
      try {
        const { default: proj4 } = await import('proj4')
        const [x, y] = proj4('EPSG:4326', crs, [lon, lat])
        const data = await Promise.allSettled(regions.map((r) => index(r.path)))
        if (token !== revision) return
        const i = data.findIndex((result) => {
          if (result.status === 'rejected') return false
          const [a, b, c, d] = result.value.bounds
          return x >= a && y >= b && x < c && y < d
        })
        if (i !== -1) {
          enter(regions[i].id, lat, lon)
          return
        }
        notice = data.some((r) => r.status === 'rejected') ? 'failed' : 'notCovered'
      } catch {
        if (token === revision) notice = 'failed'
      }
  }
  showPanel()
}
languageControl(get<HTMLSelectElement>('mapLang'))
translate(() => {
  document.title = `${t('allTaiwan')} · ${t('brand')}`
  get('wordmark').textContent = t('brand')
  get('explore').textContent = t('explore')
  input.placeholder = t('findPlace')
  input.setAttribute('aria-label', t('findPlace'))
  get('submit').setAttribute('aria-label', t('find'))
  island.setAttribute('aria-label', t('allTaiwan'))
  root.querySelector('.compass')!.setAttribute('aria-label', t('north'))
  get('insetNote').textContent = t('inset')
  for (const el of buttons) {
    const id = el.dataset.id as County
    el.querySelector('text,span')!.textContent = name(id)
    const text = el.querySelector('text')
    if (text) {
      const bounds = text.getBBox(),
        hit = el.querySelector('rect')!
      hit.setAttribute('x', String(bounds.x - 6))
      hit.setAttribute('width', String(bounds.width + 12))
    }
    el.setAttribute('aria-label', `${name(id)} · ${t(findRegion(id) ? 'ready' : 'unavailable')}`)
  }
  if (!results.hidden) suggest()
  showPanel()
})
const requested = new URLSearchParams(location.search).get('region')
if (requested !== null) {
  const id = ids.find((key) => key === requested)
  if (id) select(id)
  else {
    notice = 'noMatch'
    showPanel()
  }
}
window.addEventListener('pageshow', (e) => {
  if (e.persisted) {
    select()
    document.body.classList.add('ready')
  }
})
document.body.classList.add('ready')
