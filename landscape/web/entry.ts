import { failure, progress } from './progress'
import { regionFor } from './regions'
import { lang, languageControl, t, translate, type Key } from './text'

const byId = (id: string) => document.getElementById(id)!
languageControl(byId('language') as HTMLSelectElement)
function options(id: 'time' | 'quality', labels: Key[]) {
  const select = byId(id) as HTMLSelectElement
  select.setAttribute('aria-label', t(id))
  labels.forEach((key, i) => {
    select.options[i].text = t(key)
  })
}
let loading = true
let failed = false
translate(() => {
  for (const key of ['brand', 'go', 'help', 'estimate', 'trust'] as const) byId(key).textContent = t(key)
  options('time', ['morning', 'noon', 'sunset', 'night'])
  options('quality', ['low', 'medium', 'high'])
  byId('map').title = t('map')
  byId('ll').setAttribute('placeholder', t('coordinates'))
  for (const [id, key] of [
    ['mode', 'changeMode'],
    ['map', 'map'],
    ['joy', 'joystick'],
    ['ll', 'coordinates'],
    ['scene', 'title'],
  ] as const)
    byId(id).setAttribute('aria-label', t(key))
  if (loading || failed) byId('status').textContent = t(failed ? 'fatal' : 'loading')
})
const params = new URLSearchParams(location.search)
const direct = params.has('region')
  ? !!regionFor(params)
  : ['view', 'lat', 'lon', 'clean', 'pilot'].some((key) => params.has(key))
const back = byId('return') as HTMLAnchorElement
translate(() => {
  back.href = `?lang=${lang}`
  back.textContent = `← ${t('allTaiwan')}`
  if (!direct) byId('opening').textContent = t('allTaiwan')
})
if (direct) {
  document.body.className = 'world'
  progress(0)
  import('./main')
    .then(() => {
      loading = false
    })
    .catch((error) => {
      failed = true
      failure()
      byId('status').textContent = t('fatal')
      console.error(error)
    })
} else {
  document.body.className = 'overview'
  import('./home').catch((error) => {
    byId('opening').textContent = t('mapError')
    console.error(error)
  })
}
