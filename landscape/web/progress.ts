import { t, translate, type Key } from './text'

// Count completed prerequisites. This is deliberately not an estimate of bytes
// or remaining time. An optional failure counts only once a fallback exists.
const stages = ['engine', 'baseMap', 'ground', 'collision', 'drawing'] as const
const veil = document.getElementById('veil')!
const label = document.getElementById('opening')!
const bar = document.querySelector<HTMLProgressElement>('#loadingMeter')!
const count = document.getElementById('completed')!
const retry = document.querySelector<HTMLButtonElement>('#retry')!
const warning = document.getElementById('loadWarning')!
let relocated = false
let completed = 0
let issue: Key | undefined
function render() {
  if (!document.body.classList.contains('world')) return
  bar.max = stages.length
  bar.value = completed
  count.textContent = `${completed} / ${stages.length}`
  label.textContent = t(issue ?? stages[completed] ?? 'drawing')
  retry.textContent = t('retry')
  warning.textContent = t(relocated ? 'relocated' : 'degraded')
  document.querySelector('#recover')!.textContent = t('retry')
}
translate(render)
export function progress(done: number) {
  if (done < completed || done > stages.length) return
  completed = done
  render()
}
export function failure(key: Key = 'fatal') {
  issue = key
  document.body.classList.remove('clean', 'ready')
  retry.hidden = false
  veil.classList.add('problem')
  render()
}
export function partial(error: unknown, moved = false) {
  relocated ||= moved
  render()
  console.warn(error)
  warning.parentElement!.hidden = false
}
retry.onclick = () => location.reload()
document.getElementById('recover')!.onclick = retry.onclick
