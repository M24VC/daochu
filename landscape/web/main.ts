import { idleModel, slot } from './models'
import TileWorker from './worker?worker&inline'
import { failure, partial, progress } from './progress'
import { regionFor, crs } from './regions'
import { building, t, translate, type Key, type Feature } from './text'
import { Streetside } from './streetside'
import { Walking } from './walking'
import { Player } from './player'
import { Furniture } from './props'
import type { prepareStreet } from './street'
import * as T from 'three'
import proj4 from 'proj4'
import { unpack, json, compressed, height, colors } from './world'
import {
  facades,
  plain,
  subway,
  surface,
  atmosphere,
  hills,
  night,
  trust,
  regionSize,
  loadCanopy,
} from './materials'
const $ = (id: string) => document.getElementById(id) as HTMLInputElement
let info: Key | Feature | null = null
let status: Key | (() => string) = 'loading'
function showInfo(value: typeof info) {
  info = value
  $('info').textContent = !value ? '' : typeof value === 'string' ? t(value) : building(value)
}
function showStatus(value: typeof status) {
  status = value
  $('status').textContent = typeof value === 'function' ? value() : t(value)
}
const query = new URLSearchParams(location.search),
  region = regionFor(query)
if (!region) throw new Error('Unavailable region')
let base = new URL(region.path, document.baseURI).href
declare const __INDEX_FALLBACK__: typeof import('../sample/region/index.json')
async function loadIndex() {
  if (query.has('pilot')) {
    const pilot = new URL('pilot/', document.baseURI).href
    const response = await fetch(pilot + 'index.json')
    if (response.status === 404 || response.headers.get('Content-Type')?.includes('text/html')) {
      showInfo('standard')
    } else {
      base = pilot
      if (response.ok) return response.json()
    }
  }
  return json(base + 'index.json').catch((error) => {
    if (region?.path !== 'region/' || query.has('pilot')) throw error
    partial(error)
    return __INDEX_FALLBACK__
  })
}
const config = await loadIndex(),
  [E, N, X, Y] = config.bounds,
  W = X - E,
  H = Y - N
regionSize.set(W, H)
const renderer = new T.WebGLRenderer({
  antialias: true,
  powerPreference: 'high-performance',
  logarithmicDepthBuffer: false,
})
const canvas = renderer.domElement
let contextLost = false
canvas.addEventListener('webglcontextlost', () => {
  contextLost = true
  document.body.classList.remove('clean')
  showStatus('lost')
})
canvas.addEventListener('webglcontextrestored', () => {
  contextLost = false
  dirty = true
  renderer.shadowMap.needsUpdate = true
})
$('scene').append(canvas)
renderer.toneMapping = T.ACESFilmicToneMapping
renderer.toneMappingExposure = 0.93
renderer.shadowMap.type = T.PCFSoftShadowMap
renderer.shadowMap.autoUpdate = false
const scene = new T.Scene(),
  cam = new T.PerspectiveCamera(66, 1, 0.14, 26000),
  sun = new T.DirectionalLight(),
  hemi = new T.HemisphereLight(0xd8efff, 0x968269, 1.75)
const sky = new T.Mesh(new T.SphereGeometry(21000, 48, 24), atmosphere)
scene.add(sun, sun.target, hemi, sky)
sky.renderOrder = -3
scene.fog = new T.FogExp2(0xd2e3e5, 0.00056)
const shadow = sun.shadow.camera
Object.assign(shadow, { left: -85, right: 85, top: 85, bottom: -85, near: 1, far: 600 })
shadow.updateProjectionMatrix()
sun.shadow.normalBias = 0.055
sun.shadow.bias = -0.0002
let quality = 2,
  detail = false,
  q = config.levels[quality],
  revision = 0,
  dirty = true,
  lastLight = new T.Vector3(1e6, 0, 0)
function qualitySet(i: number) {
  quality = i
  q = config.levels[i]
  revision++
  dirty = true
  sun.castShadow = renderer.shadowMap.enabled = !!q[3]
  sun.shadow.map?.dispose()
  sun.shadow.map = null
  sun.shadow.mapSize.set(q[3], q[3])
  renderer.shadowMap.needsUpdate = true
}
qualitySet(2)
function light(id: string) {
  const modes: Record<string, number[]> = {
    morning: [0.79, 0.42, 0.35, 0x76a6c9, 0xfee8c0, 0xffdbad, 2.35, 1.65],
    noon: [0.47, 0.85, -0.36, 0x2e77b5, 0xc2d6df, 0xfff3de, 2.15, 1.85],
    sunset: [-0.92, 0.22, 0.2, 0x615d8b, 0xffb16c, 0xffa655, 2.7, 1.1],
    night: [-0.6, 0.65, 0.24, 0x051129, 0x324263, 0x9cb8ef, 0.28, 0.39],
  }
  const [a, b, c, top, bottom, color, power, ambient] = modes[id] || modes.noon,
    u = atmosphere.uniforms
  $('time').value = id
  u.sun.value.set(a, b, c).normalize()
  u.top.value.setHex(top)
  u.bottom.value.setHex(bottom)
  scene.fog!.color.setHex(bottom)
  night.value = id === 'night' ? 1 : 0
  u.day.value = 1 - night.value
  sun.intensity = power
  sun.color.setHex(color)
  hemi.intensity = ambient
  dirty = true
}
light(query.get('time') || 'noon')
$('time').onchange = () => light($('time').value)
$('quality').onchange = () => qualitySet(($('quality') as unknown as HTMLSelectElement).selectedIndex)
function resize() {
  cam.aspect = innerWidth / innerHeight
  cam.updateProjectionMatrix()
  renderer.setSize(innerWidth, innerHeight)
}
resize()
window.onresize = resize
const far = await unpack(base + 'horizon.bin').catch((error) => {
    partial(error)
    // Don't fabricate an elevation for a missing horizon. Only installed terrain
    // may support walking; keep the locator available on an empty base map.
    return { w: 0, h: 0, z: new Uint8Array(), map: new Uint8Array() }
  }),
  fz = new Int16Array(far.z.slice().buffer),
  f = config.horizon
const map = $('map') as unknown as HTMLCanvasElement,
  mc = map.getContext('2d')!,
  mm = document.createElement('canvas')
mm.width = W / 10
mm.height = H / 10
const mx = mm.getContext('2d')!
for (let j = 0; j < mm.height; j++)
  for (let i = 0; i < mm.width; i++) {
    mx.fillStyle = colors[far.map[j * (mm.width + 1) + i]] || '#888'
    mx.fillRect(i, mm.height - 1 - j, 1, 1)
  }
const grid = new T.BufferGeometry(),
  pos = [],
  cols = [],
  idx = []
for (let j = 0; j < far.h; j++)
  for (let i = 0; i < far.w; i++) {
    const k = j * far.w + i,
      x = i * far.s - f,
      y = j * far.s - f,
      h = fz[k] * 0.5
    pos.push(
      x,
      h -
        (x >= 0 && x <= W && y >= 0 && y <= H
          ? Math.min(65, 0.6 + Math.min(x, W - x, y, H - y) * 0.6)
          : 0.6),
      -y,
    )
    const col = new T.Color(h <= 0 ? 0x689b9e : 0x52694d).multiplyScalar(
      0.88 + 0.11 * Math.cos(i * 0.8 + j * 0.12) + 0.085 * Math.sin(j * 3.77 - i * 6.86),
    )
    cols.push(...col.toArray())
    if (i < far.w - 1 && j < far.h - 1) idx.push(k, k + 1, k + far.w, k + 1, k + 1 + far.w, k + far.w)
  }
grid.setAttribute('position', new T.Float32BufferAttribute(pos, 3))
grid.setAttribute('color', new T.Float32BufferAttribute(cols, 3))
grid.setIndex(idx)
grid.computeVertexNormals()
const horizon = new T.Mesh(grid, hills)
if (far.w) scene.add(horizon)
const furniture = new Furniture()
const walk = new Walking(W, H)
let kit: Streetside | undefined
const player = new Player(scene)
let firstReady = 0
progress(2)
async function prepare(group: T.Object3D) {
  await renderer.compileAsync(group, cam, scene)
}
function background() {
  // Never compete with the spawn tile. Let the first frame present before any
  // optional GLB work and space out the independent queues.
  dirty = true
  void furniture
    .open(scene, partial, prepare)
    .catch(partial)
    .finally(() => {
      furniture.ready = true
      walk.releaseReservations()
      dirty = true
    })
  setTimeout(() => {
    kit = new Streetside(walk)
  }, 450)
  setTimeout(() => {
    void loadCanopy().catch(partial)
  }, 950)
  setTimeout(() => {
    void import('./traffic')
      .then(({ startTraffic }) => {
        traffic = startTraffic(scene, base, config.tiles, floor, walk, night, partial, prepare)
      })
      .catch(partial)
  }, 650)
}
const lampMaterial = new T.PointsMaterial({
  size: 5,
  depthWrite: false,
  transparent: true,
  blending: T.AdditiveBlending,
  color: 0xffcc78,
})
lampMaterial.onBeforeCompile = (s) => {
  s.uniforms.night = night
  s.fragmentShader =
    'uniform float night;\n' +
    s.fragmentShader.replace(
      '#include <opaque_fragment>',
      `float d=length(gl_PointCoord-.5);diffuseColor.a*=night*(exp(-d*10.)+.55*exp(-d*49.));
#include <opaque_fragment>`,
    )
}
// Keep every boundary sample, including between dissimilar LODs. Only simplify interiors.
function patchIndices(stride: number) {
  const indices: number[] = []
  for (let j = 0; j < 100; j += stride)
    for (let i = 0; i < 100; i += stride) {
      const k = i + j * 101,
        w = stride,
        h = stride * 101
      if (stride === 1 || (i > 0 && j > 0 && i + stride < 100 && j + stride < 100)) {
        indices.push(k, k + w, k + h, k + w, k + w + h, k + h)
        continue
      }
      const rim: number[] = []
      const edge = (a: number, step: number, full: boolean) => {
        if (full) for (let m = 0; m < stride; m++) rim.push(a + m * step)
        else rim.push(a)
      }
      edge(k, 1, j === 0)
      edge(k + w, 101, i + w === 100)
      edge(k + h + w, -1, j + w === 100)
      edge(k + h, -101, i === 0)
      const center = k + Math.floor(stride / 2) * 102
      for (let m = 0; m < rim.length; m++) indices.push(center, rim[m], rim[(m + 1) % rim.length])
    }
  return new Uint16Array(indices)
}
const terrainIndices = [1, 2, 5].map(patchIndices)
const groundUV = new Float32Array(10201 * 2)
for (let k = 0; k < 10201; k++) {
  groundUV[k * 2] = (k % 101) / 100
  groundUV[k * 2 + 1] = Math.floor(k / 101) / 100
}
let street: Awaited<ReturnType<typeof prepareStreet>> | undefined
async function setDetail(on: boolean) {
  if (!config.street || config.pilot) return
  const btn = $('details')
  btn.disabled = true
  try {
    if (!street) {
      btn.textContent = t('detailBusy')
      street = await (await import('./street')).prepareStreet()
      scene.add(street.root)
    }
    street.toggle(on)
    detail = on
    furniture.dirty = true
    for (const tile of loaded.values()) street.apply(tile, on)
    btn.classList.toggle('active', detail)
    dirty = true
  } catch (error) {
    showInfo('failed')
    console.error(error)
  } finally {
    btn.disabled = false
    btn.textContent = t('details')
  }
}
if (config.street && !config.pilot) {
  $('details').hidden = false
  $('details').onclick = () => setDetail(!detail)
}
const loaded = new Map<string, any>(),
  busy = new Set<string>(),
  workers: Worker[] = [],
  targets = new Map<string, any>()
const arrivals: any[] = []
const perf = {
  installed: 0,
  peakInstall: 0,
  peakUpload: 0,
  uploadSteps: 0,
  idleDrain: 0,
  peakFrameWork: 0,
  peakRefresh: 0,
  peakQueue: 0,
  shadowFrames: 0,
  peakSubmit: 0,
  submitOver14: 0,
}
let pending: any[] = [],
  errors: string[] = [],
  bad = 0
function dispose(group: T.Group) {
  scene.remove(group)
  group.traverse((o: any) => {
    if (o.isPoints) o.geometry.dispose()
    else if (o.isBatchedMesh)
      return // streetside releases its geometry and batch textures
    else if (o.isInstancedMesh) o.dispose()
    else if (o.isMesh) {
      o.geometry.dispose()
      if (o.userData.ground) {
        o.userData.mask?.dispose()
        o.material.map.dispose()
        o.material.dispose()
      }
    }
  })
}
function install(t: any) {
  const key = t.key,
    old = loaded.get(key)
  if (old) dispose(old.group)
  const group = new T.Group()
  group.position.set(t.x0, 0, -t.y0)
  // Streetside builds a group synchronously on the tile. Compile each new
  // material variant offscreen, including late replacements of the kit.
  group.addEventListener('childadded', ({ child }) => {
    if (!(child instanceof T.Group)) return
    child.visible = false
    queueMicrotask(async () => {
      if (!child.children.some((o) => o instanceof T.BatchedMesh)) {
        child.visible = true
        return
      }
      try {
        await prepare(child)
      } catch (error) {
        partial(error)
      }
      for (const part of child.children) part.visible = false
      child.visible = true
      for (const part of child.children) {
        await slot()
        if (!child.parent) return
        part.visible = true
      }
      renderer.shadowMap.needsUpdate = true
    })
  })
  scene.add(group)
  const texture = t.surfaceMap as T.DataTexture
  const g = new T.BufferGeometry()
  g.setAttribute('position', new T.BufferAttribute(t.groundP, 3))
  g.setAttribute('normal', new T.BufferAttribute(t.groundN, 3))
  g.setAttribute('uv', new T.BufferAttribute(groundUV, 2))
  g.setIndex(new T.BufferAttribute(terrainIndices[t.lod], 1))
  g.boundingSphere = new T.Sphere(new T.Vector3(250, t.z[5100], -250), 435)
  const edgeSize = Math.sqrt(t.asphalt.length)
  const mask = new T.DataTexture(t.asphalt, edgeSize, edgeSize, T.RedFormat)
  mask.magFilter = T.LinearFilter
  mask.minFilter = T.LinearFilter
  mask.needsUpdate = true
  const ground = new T.Mesh(g, surface(texture, mask))
  ground.userData.mask = mask
  ground.receiveShadow = true
  ground.userData.ground = true
  group.add(ground)
  for (const batch of [t.build, t.street, t.tracks]) {
    if (!batch.p.length) continue

    const geo = new T.BufferGeometry(),
      isB = batch === t.build
    geo.setAttribute('position', new T.BufferAttribute(batch.p, 3))
    geo.setAttribute('color', new T.BufferAttribute(batch.c, 3))
    geo.setIndex(new T.BufferAttribute(batch.idx, 1))
    if (isB) {
      geo.setAttribute('uv', new T.BufferAttribute(batch.uv, 2))
      geo.setAttribute('style', new T.BufferAttribute(batch.s, 1))
      geo.setAttribute('cladding', new T.BufferAttribute(batch.cladding, 1))
      geo.setAttribute('verified', new T.BufferAttribute(t.verified, 1))
    }
    geo.boundingSphere = new T.Sphere(new T.Vector3(250, t.z[5100], -250), 455)
    geo.setAttribute('normal', new T.BufferAttribute(batch.normals, 3))
    if (batch === t.tracks)
      geo.setAttribute('lining',new T.BufferAttribute(Uint8Array.from(batch.ids,(id:number)=>id>=-3 && id<0 ? -id : 0),1))
    const m = new T.Mesh(geo, isB ? facades : batch===t.tracks ? subway : plain)
    m.castShadow = m.receiveShadow = t.lod === 0
    if (batch === t.tracks) m.userData.rail = batch.ids
    if (isB) {
      // Rehydrate shared provenance instead of repeating strings in each tile.
      const features = t.meta.map(
        ([building_id, height_source, building_type, height_m, levels, bays, clearance]: [
          string,
          string,
          string,
          number,
          number,
          number,
          number,
        ]) => {
          const osm = building_id.includes('-OSM-')
          return {
            building_id,
            height_source,
            building_type,
            height_m,
            levels,
            bays,
            clearance,
            frontage: bays ? 'estimated' : undefined,
            addressCounty: height_source === 'estimated' && config.layers?.infill?.context ? config.city : undefined,
            source: height_source === 'estimated' ? 'estimated' : osm ? 'OSM' : 'Overture',
            source_date: osm || height_source === 'estimated' ? config.snapshot : config.release.slice(0, 10),
            confidence: ['estimated', 'type', 'context', 'wsf_area', 'ghs_area', 'photo_lv', 'photo_h'].includes(
              height_source,
            )
              ? 'estimated'
              : 'derived',
            appearance: 'estimated',
            pending_survey: true,
          }
        },
      )
      m.userData = { ids: batch.ids, meta: t.meta, features }
      group.userData.pick = m
    }
    group.add(m)
  }
  if (t.lamps.length) {
    const g = new T.BufferGeometry()
    g.setAttribute('position', new T.Float32BufferAttribute(t.lamps.flat(), 3))
    group.add(new T.Points(g, lampMaterial))
  }
  loaded.set(key, {
    group,
    z: t.z,
    lod: t.lod,
    revision: t.revision,
    trees: t.trees,
    decor: t.decor || [],
    streetKit: t.streetKit,
    roadside: t.roadside,
    cables: t.cables,
    ownerIds: t.meta.map(([id]: [string]) => id),
  })
  walk.street(key, t.x0, t.y0, t.lod === 0 ? t.street.p : undefined)
  if (t.lod === 0) {
    walk.reserve(key, t.x0, t.y0, t.trees, t.decor, t.streetKit)
    if (furniture.ready) walk.releaseReservations()
  }
  if (!firstReady && key === keyAt(x, y)) progress(3)
  if (t.d < 650) furniture.dirty = true
  if (detail) street?.apply(loaded.get(key), true)
  // A far tile cannot affect the 170 m shadow map.
  if (t.d < 160) dirty = true
}
const broken = new Set<string>()
const active = new Map<Worker, { key: string; blob: string }>()
function finish(w: Worker, data: (typeof arrivals)[number]) {
  const job = active.get(w)
  if (!job) return
  if (job.blob) URL.revokeObjectURL(job.blob)
  active.delete(w)
  arrivals.push(data)
  workers.push(w)
  perf.peakQueue = Math.max(perf.peakQueue, arrivals.length)
  pump()
}
function pump() {
  while (pending.length && workers.length && arrivals.length < 4) {
    if (!firstReady && pending[0].d > 80) break
    const t = pending.shift()
    if (busy.has(t.key) || broken.has(t.key)) continue
    const w = workers.pop()!
    busy.add(t.key)
    active.set(w, { key: t.key, blob: '' })
    // Worker accepts a URL. Give it a temporary handle to the same compressed
    // bytes used by the collision layer, and revoke as soon as it replies.
    compressed(t.url)
      .then((bytes) => {
        if (!active.has(w)) return
        const blob = URL.createObjectURL(bytes)
        active.set(w, { key: t.key, blob })
        w.postMessage({ ...t, url: blob, forest: config.planting?.forest ?? 0.53 })
      })
      .catch((error) => finish(w, { key: t.key, error: String(error) }))
  }
}
for (let i = 0; i < 4; i++) {
  const w = new TileWorker()
  workers.push(w)
  w.onmessage = (e) => finish(w, e.data)
  w.onerror = (e) => {
    const job = active.get(w)
    if (job?.blob) URL.revokeObjectURL(job.blob)
    active.delete(w)
    if (job) busy.delete(job.key)
    const at = workers.indexOf(w)
    if (at >= 0) workers.splice(at, 1)
    if (!workers.length && !active.size) failure('blocked')
    else {
      partial(e.message)
      dirty = true
    }
  }
}
let x = 0,
  y = 0,
  yaw = 0,
  pitch = 0,
  alt = 1.65,
  flying = false,
  lastX = -1e6,
  lastY = -1e6
function schedule() {
  lastX = x
  lastY = y
  targets.clear()
  pending = []
  for (const [i, j] of config.tiles) {
    const key = i + '-' + j,
      d = Math.hypot(
        Math.max(0, Math.abs(i * 500 + 250 - x) - 250),
        Math.max(0, Math.abs(j * 500 + 250 - y) - 250),
      )
    if (d > q[0] || (!firstReady && d > 300)) continue
    const lod = d < q[2] ? 0 : d < q[1] ? 1 : 2,
      t = { key, lod, d, q, revision, url: base + key + '.bin', detail }
    targets.set(key, t)
    const old = loaded.get(key)
    if ((!old || old.lod !== lod || old.revision !== revision) && !busy.has(key)) pending.push(t)
  }
  for (const [key, t] of loaded)
    if (!targets.has(key)) {
      furniture.dirty = true
      dispose(t.group)
      loaded.delete(key)
      walk.removeStreet(key)
    }
  walk.prepare(targets)
  pending.sort((a, b) => a.d - b.d)
  pump()
}
const keyAt = (a: number, b: number) => Math.floor(a / 500) + '-' + Math.floor(b / 500)
function floor(a: number, b: number) {
  if (detail && street && street.distance(a, b) < 0) return street.sample(a, b)
  const t = loaded.get(keyAt(a, b))
  return t
    ? height(t.z, a % 500, b % 500)
    : (fz[Math.round((a + f) / 100) + Math.round((b + f) / 100) * far.w] ?? 0) / 2
}
const footHeight = (x: number, y: number) => walk.surface(x, y, floor, false, true)
function go(v: number[]) {
  ;[x, y, yaw, alt, pitch] = v
  x = T.MathUtils.clamp(x, 0.01, W - 0.01)
  y = T.MathUtils.clamp(y, 0.01, H - 0.01)
  flying = alt > 1.66
  walk.land()
  player.hide()
  $('mode').textContent = t(flying ? 'fly' : 'walk')
  schedule()
  dirty = true
}
function ll(a: number, b: number) {
  if (!Number.isFinite(a + b) || Math.abs(a) > 90 || Math.abs(b) > 180) return showInfo('invalid')
  const [e, n] = proj4('EPSG:4326', crs, [b, a])
  if (e < E || n < N || e >= X || n >= Y) {
    showInfo('outside')
    return
  }
  showInfo(null)
  go([e - E, n - N, yaw, alt, pitch])
}
const first = config.views[Number(query.get('view') || 0)] ?? config.views[0]
go([...first])
if (query.has('heading') && Number.isFinite(Number(query.get('heading'))))
  yaw = Number(query.get('heading'))
if (query.has('lat') && query.has('lon')) ll(Number(query.get('lat')), Number(query.get('lon')))
map.onclick = (e) => {
  const r = map.getBoundingClientRect()
  go([((e.clientX - r.left) * W) / r.width, ((r.bottom - e.clientY) * H) / r.height, yaw, alt, pitch])
}
$('jump').onsubmit = (e) => {
  e.preventDefault()
  const coords = $('ll')
    .value.trim()
    .split(/[,，\s]+/)
    .map(Number)
  if (coords.length === 2) ll(coords[0], coords[1])
  else showInfo('invalid')
}
$('trust').onclick = () => {
  trust.value = 1 - trust.value
  $('trust').classList.toggle('active', !!trust.value)
  $('trust').setAttribute('aria-pressed', String(!!trust.value))
  showInfo(trust.value ? 'key' : null)
}
const keys = new Set<string>()
let drag: number[] | null = null,
  joy = [0, 0]
function mode() {
  flying = !flying
  walk.land()
  alt = flying ? Math.max(alt, 4) : 1.65
  $('mode').textContent = t(flying ? 'fly' : 'walk')
}
$('mode').onclick = mode
window.onkeydown = (e) => {
  if (e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement) return
  keys.add(e.code)
  if (!e.repeat && e.code === 'KeyF') mode()
  if (!e.repeat && e.code === 'KeyH') document.body.classList.toggle('clean')
}
window.onkeyup = (e) => keys.delete(e.code)
window.onblur = () => keys.clear()
canvas.onpointerdown = (e) => {
  canvas.setPointerCapture(e.pointerId)
  drag = [e.clientX, e.clientY, yaw, pitch]
}
canvas.onpointermove = (e) => {
  if (drag) {
    yaw = drag[2] + (e.clientX - drag[0]) * 0.21
    pitch = T.MathUtils.clamp(drag[3] - (e.clientY - drag[1]) * 0.18, -89, 89)
  }
}
canvas.onpointerup = (e) => {
  if (drag && Math.hypot(e.clientX - drag[0], e.clientY - drag[1]) < 4) {
    const ray = new T.Raycaster()
    ray.setFromCamera(
      new T.Vector2((e.clientX / innerWidth) * 2 - 1, 1 - (e.clientY / innerHeight) * 2),
      cam,
    )
    const hit = ray.intersectObjects(
      [...loaded.values()].map((t) => t.group.userData.pick).filter(Boolean),
      false,
    )[0]
    if (hit?.face) {
      const u = hit.object.userData
      showInfo(u.features[u.ids[hit.face.a]])
    } else showInfo(null)
  }
  drag = null
}
canvas.onwheel = (e) => {
  flying = true
  alt = T.MathUtils.clamp(alt - e.deltaY * 0.12, 1.65, 1800)
  $('mode').textContent = t('fly')
}
$('joy').onpointerdown = (e) => {
  $('joy').setPointerCapture(e.pointerId)
}
$('joy').onpointermove = (e) => {
  if (e.buttons) joy = [(e.offsetX - 54) / 54, (54 - e.offsetY) / 54]
}
$('joy').onpointerup = $('joy').onpointercancel = () => (joy = [0, 0])
canvas.onpointercancel = () => {
  drag = null
}
const rad = Math.PI / 180
let prev = performance.now(),
  tick = prev,
  frames = 0
// Allocate sRGB storage first, then stage at most one MiB per frame. Old LODs
// remain visible until the last strip and its mip chain are complete. Both the
// camera and screenshots see the original resolution, filter and anisotropy.
function upload(d: any) {
  const size = Math.sqrt(d.texture.length / 4)
  if (!d.surfaceMap) {
    const target = new T.DataTexture(d.texture, size, size)
    target.colorSpace = T.SRGBColorSpace
    target.anisotropy = d.lod === 0 ? 8 : 2
    target.magFilter = T.LinearFilter
    target.minFilter = T.LinearMipmapLinearFilter
    target.generateMipmaps = true
    target.source.dataReady = size <= 512
    target.needsUpdate = true
    renderer.initTexture(target)
    d.surfaceMap = target
    if (size <= 512) return true
    d.sourceMap = new T.DataTexture(d.texture, size, size)
    d.row = 0
    return false
  }
  const rows = 262144 / size,
    end = Math.min(size, d.row + rows)
  d.surfaceMap.generateMipmaps = end === size
  renderer.copyTextureToTexture(
    d.sourceMap,
    d.surfaceMap,
    new T.Box2(new T.Vector2(0, d.row), new T.Vector2(size, end)),
    new T.Vector2(0, d.row),
  )
  d.row = end
  if (end === size) {
    // Keep CPU pixels available if Three has to restore a lost WebGL context.
    d.surfaceMap.source.dataReady = true
    return true
  }
  return false
}
// Retain the previous LOD until its replacement has arrived. Submit no more than one new tile per animation frame.
function drain() {
  if (!arrivals.length) return
  arrivals.sort((a, b) => (targets.get(a.key)?.d ?? Infinity) - (targets.get(b.key)?.d ?? Infinity))
  const d = arrivals[0],
    due = targets.get(d.key)
  if (!d.error && due && d.revision === revision) {
    const begin = performance.now(),
      complete = upload(d)
    perf.uploadSteps++
    perf.peakUpload = Math.max(perf.peakUpload, performance.now() - begin)
    if (!complete) return
  }
  const start = performance.now()
  arrivals.shift()
  busy.delete(d.key)
  if (d.error) {
    bad++
    errors.push(d.error)
    broken.add(d.key)
    walk.missing.add(d.key)
    partial(d.error)
    dirty = true
  } else if (due && d.revision === revision) {
    install(d)
    perf.installed++
    if (due.lod !== d.lod) dirty = true
  } else {
    d.surfaceMap?.dispose()
    if (due) dirty = true
  }
  perf.peakInstall = Math.max(perf.peakInstall, performance.now() - start)
  pump()
}
// A browser can suspend animation callbacks while downloads keep arriving.
// Continue bounded queue work on a timer while suspended, without issuing any
// render calls or changing the animation clock. Normal drawing uses one strip.
setInterval(() => {
  if (contextLost) return
  const idle = performance.now() - prev
  if (firstReady && idle > 225) idleModel()
  if (!arrivals.length || idle < 150) return
  perf.idleDrain++
  drain()
}, 32)
let traffic: ReturnType<typeof import('./traffic').startTraffic> | undefined
function relocate() {
  // An unavailable origin has no safe ground. Use the nearest fully covered
  // tile centre, never the coarse horizon or a walkable hole in a failed tile.
  const choices: number[][] = config.tiles.map(([i, j]: number[]) => [i * 500 + 250, j * 500 + 250])
  choices.sort(([a, b], [u, v]) => Math.hypot(x - a, y - b) - Math.hypot(x - u, y - v))
  const safe = choices.find(([a, b]) => !walk.unsafe(a, b))
  if (!safe) {
    failure('blocked')
    return false
  }
  go([...safe, yaw, 1.65, pitch])
  partial('Moved to available terrain', true)
  return true
}
// A successful submit precedes the GPU's first completed frame. Poll without
// blocking the browser or accepting movement while the loading screen is up.
function present() {
  const gl = renderer.getContext() as WebGL2RenderingContext
  const fence = gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE, 0)
  gl.flush()
  function check() {
    if (fence && gl.clientWaitSync(fence, 0, 0) === gl.TIMEOUT_EXPIRED) {
      requestAnimationFrame(check)
      return
    }
    if (fence) gl.deleteSync(fence)
    if (!gl.isContextLost() && loaded.has(keyAt(x, y)) && (flying || walk.ready(x, y))) {
      firstReady = prev = performance.now()
      progress(5)
      document.body.classList.add('ready')
      background()
    }
    requestAnimationFrame(frame)
  }
  requestAnimationFrame(check)
}
let compiled = false
function frame(now: number) {
  if (contextLost) {
    requestAnimationFrame(frame)
    return
  }
  const workStart = performance.now()
  drain()
  const dt = Math.min(0.1, (now - prev) / 1000)
  prev = now
  frames++
  const s =
      (!firstReady ? 0 : flying ? 25 : 3) * (keys.has('ShiftLeft') || keys.has('ShiftRight') ? 5 : 1) * dt,
    axis = (a: string, b: string) => Number(keys.has('Key' + a)) - Number(keys.has('Key' + b)),
    r = yaw * rad,
    A = axis('W', 'S') + joy[1],
    B = axis('D', 'A') + joy[0],
    dx = s * (A * Math.sin(r) + B * Math.cos(r)),
    dy = s * (A * Math.cos(r) - B * Math.sin(r))
  if (flying) {
    x = T.MathUtils.clamp(x + dx, 0.01, W - 0.01)
    y = T.MathUtils.clamp(y + dy, 0.01, H - 0.01)
    alt = T.MathUtils.clamp(alt + s * axis('E', 'Q'), 1.65, 1800)
  }
  if (Math.hypot(x - lastX, y - lastY) > 35 || dirty) schedule()
  cam.position.set(x, alt + floor(x, y), -y)
  cam.rotation.set(pitch * rad, -r, 0, 'YXZ')
  const refreshStart = performance.now()
  if (
    furniture.update(
      cam.position,
      loaded,
      detail && street ? (x, n) => street!.distance(x, n) < 0 : undefined,
    )
  ) {
    walk.props(furniture)
    perf.peakRefresh = Math.max(perf.peakRefresh, performance.now() - refreshStart)
  }
  kit?.update(cam.position, loaded, night.value, detail ? street : undefined)
  if ((!flying || !firstReady) && (walk.unsafe(x, y) || !targets.has(keyAt(x, y)))) {
    if (relocate()) requestAnimationFrame(frame)
    return
  }
  if (flying) player.hide()
  else {
    // Keep the previous frame during a teleport until the destination is safe.
    const step = walk.ready(x, y) && walk.step(x, y, dx, dy, floor)
    if (!step) {
      dirty = false
      if (step === undefined) {
        failure('blocked')
        return
      }
      requestAnimationFrame(frame)
      return
    }
    x = step.x
    y = step.y
    cam.position.set(x, alt + walk.camera(x, y, floor, dt), -y)
    player.update(step, r, pitch, dt, footHeight)
  }
  sky.position.copy(cam.position)
  if (dirty || Math.hypot(lastLight.x - x, lastLight.z + y) > 12) {
    perf.shadowFrames++
    lastLight.copy(cam.position)
    lastLight.y -= alt
    sun.target.position.copy(lastLight)
    sun.position.copy(lastLight).addScaledVector(atmosphere.uniforms.sun.value, 250)
    renderer.shadowMap.needsUpdate = true
    dirty = false
  }
  traffic?.tick(dt, cam, quality, flying)
  kit?.tick()
  if (!firstReady) {
    if (!loaded.has(keyAt(x, y))) {
      requestAnimationFrame(frame)
      return
    }
    if (!compiled) {
      progress(4)
      prepare(scene)
        .then(() => {
          compiled = true
          requestAnimationFrame(frame)
        })
        .catch(() => failure())
      return
    }
  }
  const beforeDraw = performance.now()
  renderer.render(scene, cam)
  const draw = performance.now() - beforeDraw
  perf.peakSubmit = Math.max(perf.peakSubmit, draw)
  if (draw > 14) perf.submitOver14++
  if (!firstReady && loaded.has(keyAt(x, y)) && !renderer.getContext().isContextLost()) {
    present()
    return
  }
  if (now - tick > 500) {
    const fps = Math.round((frames * 1000) / (now - tick))
    showStatus(
      () =>
        `${fps} fps　${t('tiles').replace('{n}', String(loaded.size))}　${Math.round(cam.position.y)} m`,
    )
    frames = 0
    tick = now
    const lonlat = proj4(crs, 'EPSG:4326', [x + E, y + N])
    $('location').textContent = lonlat
      .reverse()
      .map((v) => v.toFixed(5))
      .join(' · ')
    mc.drawImage(mm, 0, 0, 248, 248)
    mc.save()
    mc.translate((x / W) * 248, (1 - y / H) * 248)
    mc.rotate(r)
    mc.fillStyle = '#fff'
    mc.strokeStyle = '#162633'
    mc.lineWidth = 3
    mc.beginPath()
    mc.moveTo(0, -12)
    mc.lineTo(7, 7)
    mc.lineTo(0, 4)
    mc.lineTo(-7, 7)
    mc.closePath()
    mc.stroke()
    mc.fill()
    mc.restore()
  }
  perf.peakFrameWork = Math.max(perf.peakFrameWork, performance.now() - workStart)
  requestAnimationFrame(frame)
}
;(window as any).tw = {
  go,
  config,
  light,
  setDetail,
  street: () => street?.data,
  pose: (v: number[]) => {
    ;[x, y, yaw, alt, pitch] = v
    walk.land()
  },
  traffic: () => traffic?.stats(),
  resetPerf: () => {
    for (const k of Object.keys(perf) as (keyof typeof perf)[]) perf[k] = 0
  },
  stats: () => ({
    x,
    y,
    alt,
    yaw,
    pitch,
    firstReady,
    footHeight: footHeight(x, y),
    eyeHeight: cam.position.y,
    loaded: loaded.size,
    waiting: pending.length + busy.size + Number(!furniture.ready) + walk.waiting,
    perf,
    errors,
    bad,
    calls: renderer.info.render.calls,
    tris: renderer.info.render.triangles,
    ...renderer.info.memory,
  }),
  has: (a: number, b: number) => loaded.has(keyAt(a, b)),
}
translate(() => {
  $('mode').textContent = t(flying ? 'fly' : 'walk')
  $('details').textContent = t($('details').disabled ? 'detailBusy' : 'details')
  showInfo(info)
  showStatus(status)
})
if (query.has('clean')) document.body.classList.add('clean')
requestAnimationFrame(frame)

if (query.get('detail') === '1') void setDetail(true)
