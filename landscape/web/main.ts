import type { prepareStreet } from './street'
import * as T from 'three'
import proj4 from 'proj4'
import { unpack, height, colors } from './world'
import { facades, plain, surface, atmosphere, night, trust } from './materials'
const $ = (id: string) => document.getElementById(id) as HTMLInputElement
const query = new URLSearchParams(location.search),
  base = new URL(query.has('pilot') ? 'pilot/' : 'region/', document.baseURI).href
const config = await (await fetch(base + 'index.json')).json(),
  [E, N, X, Y] = config.bounds,
  W = X - E,
  H = Y - N
const crs = '+proj=tmerc +lat_0=0 +lon_0=121 +k=0.9999 +x_0=250000 +y_0=0 +ellps=GRS80 +units=m +no_defs'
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
  $('status').textContent = '顯示卡連線中斷，等待 WebGL 恢復'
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
const far = await unpack(base + 'horizon.bin'),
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
    const col = new T.Color(h <= 0 ? 0x689b9e : 0x416040).multiplyScalar(
      0.88 + 0.11 * Math.cos(i * 0.8 + j * 0.12) + 0.085 * Math.sin(j * 3.77 - i * 6.86),
    )
    cols.push(...col.toArray())
    if (i < far.w - 1 && j < far.h - 1) idx.push(k, k + 1, k + far.w, k + 1, k + 1 + far.w, k + far.w)
  }
grid.setAttribute('position', new T.Float32BufferAttribute(pos, 3))
grid.setAttribute('color', new T.Float32BufferAttribute(cols, 3))
grid.setIndex(idx)
grid.computeVertexNormals()
const horizon = new T.Mesh(grid, plain)
scene.add(horizon)
const rough = new T.IcosahedronGeometry(1, 0),
  crown = new T.DodecahedronGeometry(1, 0),
  trunk = new T.CylinderGeometry(0.11, 0.19, 1, 5),
  leaves = new T.MeshLambertMaterial(),
  bark = new T.MeshLambertMaterial({ color: 0x65523e })
// Give each crown an irregular silhouette, with light falling off below the upper leaves.
const cp = crown.attributes.position
for (let k = 0; k < cp.count; k++) {
  const x = cp.getX(k),
    y = cp.getY(k),
    z = cp.getZ(k),
    a = 1 + 0.17 * Math.sin(8 * x + 7 * z + 5 * y)
  cp.setXYZ(k, x * a, y * a, z * a)
}
crown.computeVertexNormals()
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
const indices: number[] = []
for (let i = 0; i < 10100; i++) {
  if (i % 101 !== 100) indices.push(i, i + 1, i + 101, i + 1, i + 102, i + 101)
}
let street: Awaited<ReturnType<typeof prepareStreet>> | undefined
async function setDetail(on: boolean) {
  if (!config.street || config.pilot) return
  const btn = $('details')
  btn.disabled = true
  try {
    if (!street) {
      btn.textContent = '讀取街區…'
      street = await (await import('./street')).prepareStreet()
      scene.add(street.root)
    }
    street.toggle(on)
    detail = on
    for (const tile of loaded.values()) street.apply(tile, on)
    btn.classList.toggle('active', detail)
    dirty = true
  } finally {
    btn.disabled = false
    btn.textContent = '精細街區'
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
let pending: any[] = [],
  errors: string[] = [],
  bad = 0
function dispose(group: T.Group) {
  scene.remove(group)
  group.traverse((o: any) => {
    if (o.isPoints) o.geometry.dispose()
    else if (o.isInstancedMesh) o.dispose()
    else if (o.isMesh) {
      o.geometry.dispose()
      if (o.userData.ground) {
        o.material.map.image.close()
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
  scene.add(group)
  const texture = new T.Texture(t.texture)
  texture.flipY = false
  texture.colorSpace = T.SRGBColorSpace
  texture.anisotropy = t.lod === 0 ? 8 : 2
  texture.needsUpdate = true
  const g = new T.BufferGeometry(),
    p = [],
    uv = []
  for (let j = 0; j <= 100; j++)
    for (let i = 0; i <= 100; i++) {
      p.push(i * 5, t.z[j * 101 + i], -j * 5)
      uv.push(i / 100, j / 100)
    }
  g.setAttribute('position', new T.Float32BufferAttribute(p, 3))
  g.setAttribute('uv', new T.Float32BufferAttribute(uv, 2))
  g.setIndex(indices)
  g.computeVertexNormals()
  const ground = new T.Mesh(g, surface(texture))
  ground.receiveShadow = true
  ground.userData.ground = true
  group.add(ground)
  for (const batch of [t.build, t.street]) {
    if (!batch.p.length) continue
    if (!batch.p.every(Number.isFinite)) bad++
    const geo = new T.BufferGeometry(),
      isB = batch === t.build
    geo.setAttribute('position', new T.BufferAttribute(batch.p, 3))
    geo.setAttribute('color', new T.BufferAttribute(batch.c, 3))
    geo.setIndex(new T.BufferAttribute(batch.idx, 1))
    if (isB) {
      geo.setAttribute('uv', new T.BufferAttribute(batch.uv, 2))
      geo.setAttribute('style', new T.BufferAttribute(batch.s, 1))
      geo.setAttribute(
        'verified',
        new T.BufferAttribute(
          Float32Array.from(batch.ids, (i: number) =>
            ['type', 'ghs_area'].includes(t.meta[i][1]) ? 0 : 1,
          ),
          1,
        ),
      )
    }
    geo.setAttribute('normal', new T.BufferAttribute(batch.normals, 3))
    const m = new T.Mesh(geo, isB ? facades : plain)
    m.castShadow = m.receiveShadow = t.lod === 0
    if (isB) {
      // Rehydrate shared provenance instead of repeating strings in each tile.
      const features = t.meta.map(
        ([building_id, height_source, building_type, height_m]: [string, string, string, number]) => {
          const osm = building_id.includes('-osm-')
          return {
            building_id,
            height_source,
            building_type,
            height_m,
            source: osm ? 'OSM' : 'Overture',
            source_date: osm ? config.snapshot : config.release.slice(0, 10),
            confidence: ['type', 'ghs_area'].includes(height_source) ? 'estimated' : 'derived',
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
  const count = t.trees.length / 5,
    obj = new T.Object3D()
  if (count) {
    const canopy = new T.InstancedMesh(
        t.lod === 0 ? crown : rough,
        leaves,
        t.lod === 0 ? count * 3 : count,
      ),
      stem = new T.InstancedMesh(trunk, bark, count)
    canopy.castShadow = t.lod === 0
    for (let j = 0; j < count; j++) {
      const [x, y, z, h, c] = t.trees.subarray(j * 5, j * 5 + 5)
      obj.position.set(x, y + 0.65 * h, z)
      obj.rotation.y = c * 6.28
      obj.scale.set((0.38 + 0.12 * c) * h, (0.39 + 0.21 * c) * h, 0.44 * h)
      obj.updateMatrix()
      canopy.setMatrixAt(j, obj.matrix)
      canopy.setColorAt(j, new T.Color().setHSL(0.212 + c * 0.073, 0.31 + c * 0.12, 0.075 + c * 0.09))
      if (!t.lod)
        for (let k = 1; k < 3; k++) {
          obj.position.set(
            x + Math.cos(c * 32 + k * 3.1) * h * 0.27,
            y + (0.5 + k * 0.105) * h,
            z + Math.sin(c * 32 + k * 3.1) * h * 0.27,
          )
          obj.scale.set(0.28 * h, 0.29 * h, 0.25 * h)
          obj.updateMatrix()
          canopy.setMatrixAt(j + k * count, obj.matrix)
          canopy.setColorAt(
            j + k * count,
            new T.Color().setHSL(0.21 + c * 0.07, 0.38, 0.095 + c * 0.105),
          )
        }
      obj.position.set(x, y + 0.2 * h, z)
      obj.scale.set(1, h * 0.43, 1)
      obj.updateMatrix()
      stem.setMatrixAt(j, obj.matrix)
    }
    group.add(canopy)
    if (t.lod < 2) group.add(stem)
    else stem.dispose()
  }
  loaded.set(key, { group, z: t.z, lod: t.lod, revision: t.revision })
  if (detail) street?.apply(loaded.get(key), true)
  // A far tile cannot affect the 170 m shadow map.
  if (t.d < 160) dirty = true
}
function pump() {
  while (pending.length && workers.length) {
    const t = pending.shift()
    if (busy.has(t.key)) continue
    const w = workers.pop()!
    busy.add(t.key)
    w.postMessage(t)
  }
}
for (let i = 0; i < 4; i++) {
  const w = new Worker(new URL('./worker.ts', import.meta.url), { type: 'module' })
  workers.push(w)
  w.onmessage = (e) => {
    const d = e.data
    busy.delete(d.key)
    workers.push(w)
    if (d.error) {
      errors.push(d.error)
      console.error(d.error)
    } else if (targets.has(d.key) && d.revision === revision) {
      install(d)
      if (targets.get(d.key).lod !== d.lod) dirty = true
    } else {
      d.texture.close()
      if (targets.has(d.key)) dirty = true
    }
    pump()
  }
  w.onerror = (e) => {
    errors.push(e.message)
    console.error(e.message)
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
    if (d > q[0]) continue
    const lod = d < q[2] ? 0 : d < q[1] ? 1 : 2,
      t = { key, lod, d, q, revision, url: base + key + '.bin', detail }
    targets.set(key, t)
    const old = loaded.get(key)
    if ((!old || old.lod !== lod || old.revision !== revision) && !busy.has(key)) pending.push(t)
  }
  for (const [key, t] of loaded)
    if (!targets.has(key)) {
      dispose(t.group)
      loaded.delete(key)
    }
  pending.sort((a, b) => a.d - b.d)
  pump()
}
const keyAt = (a: number, b: number) => Math.floor(a / 500) + '-' + Math.floor(b / 500)
function floor(a: number, b: number) {
  if (detail && street && street.distance(a, b) < 0) return street.sample(a, b)
  const t = loaded.get(keyAt(a, b))
  return t
    ? height(t.z, a % 500, b % 500)
    : fz[Math.round((a + f) / 100) + Math.round((b + f) / 100) * far.w] / 2
}
function go(v: number[]) {
  ;[x, y, yaw, alt, pitch] = v
  flying = alt > 1.66
  $('mode').textContent = flying ? '飛行' : '步行'
  schedule()
  dirty = true
}
function ll(a: number, b: number) {
  if (!Number.isFinite(a + b) || Math.abs(a) > 90 || Math.abs(b) > 180) return
  const [e, n] = proj4('EPSG:4326', crs, [b, a])
  if (e < E || n < N || e >= X || n >= Y) {
    $('info').textContent = '座標超出樣區'
    return
  }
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
document.querySelector('form')!.onsubmit = (e) => {
  e.preventDefault()
  const [a, b] = $('ll')
    .value.trim()
    .split(/[,，\s]+/)
    .map(Number)
  if (Number.isFinite(a + b)) ll(a, b)
}
$('trust').onclick = () => {
  trust.value = 1 - trust.value
  $('trust').classList.toggle('active', !!trust.value)
  $('info').textContent = trust.value ? '橘色　推估高度\n藍色　有高度或樓層資料' : ''
}
const keys = new Set<string>()
let drag: number[] | null = null,
  joy = [0, 0]
function mode() {
  flying = !flying
  alt = flying ? Math.max(alt, 4) : 1.65
  $('mode').textContent = flying ? '飛行' : '步行'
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
      const u = hit.object.userData,
        feature = u.features[u.ids[hit.face.a]],
        { building_id: id, height_source: how, building_type: ty, height_m: h } = feature,
        typeName: Record<string, string> = {
          town: '一般建物',
          farm: '農舍',
          tank: '儲槽',
          temple: '廟宇',
          factory: '廠房',
          school: '校舍',
        },
        method: Record<string, string> = {
          type: '類型推估',
          osm_lv: 'OSM 樓層推導',
          osm_h: 'OSM 高度',
          ov_h: 'Overture 高度',
          ov_lv: 'Overture 樓層推導',
          ghs_area: 'GHS 區域推估',
        }
      $('info').textContent =
        `${id}\n${feature.source} ${feature.source_date}\n${typeName[ty] || ty}　${h} m　${method[how] || how}\n外觀推估 · 待補測`
    } else $('info').textContent = ''
  }
  drag = null
}
canvas.onwheel = (e) => {
  flying = true
  alt = T.MathUtils.clamp(alt - e.deltaY * 0.12, 1.65, 1800)
  $('mode').textContent = '飛行'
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
  frames = 0,
  firstReady = 0
function frame(now: number) {
  if (contextLost) {
    requestAnimationFrame(frame)
    return
  }
  const dt = Math.min(0.1, (now - prev) / 1000)
  prev = now
  frames++
  const s = (flying ? 25 : 3) * (keys.has('ShiftLeft') ? 5 : 1) * dt,
    axis = (a: string, b: string) => Number(keys.has('Key' + a)) - Number(keys.has('Key' + b)),
    r = yaw * rad,
    A = axis('W', 'S') + joy[1],
    B = axis('D', 'A') + joy[0]
  x = T.MathUtils.clamp(x + s * (A * Math.sin(r) + B * Math.cos(r)), 0.01, W - 0.01)
  y = T.MathUtils.clamp(y + s * (A * Math.cos(r) - B * Math.sin(r)), 0.01, H - 0.01)
  if (flying) alt = T.MathUtils.clamp(alt + s * axis('E', 'Q'), 1.65, 1800)
  if (Math.hypot(x - lastX, y - lastY) > 35 || dirty) schedule()
  cam.position.set(x, alt + floor(x, y), -y)
  cam.rotation.set(pitch * rad, -r, 0, 'YXZ')
  sky.position.copy(cam.position)
  if (dirty || Math.hypot(lastLight.x - x, lastLight.z + y) > 12) {
    lastLight.copy(cam.position)
    lastLight.y -= alt
    sun.target.position.copy(lastLight)
    sun.position.copy(lastLight).addScaledVector(atmosphere.uniforms.sun.value, 250)
    renderer.shadowMap.needsUpdate = true
    dirty = false
  }
  renderer.render(scene, cam)
  if (!firstReady && loaded.has(keyAt(x, y)) && !renderer.getContext().isContextLost())
    firstReady = performance.now()
  if (now - tick > 500) {
    $('status').textContent =
      `${Math.round((frames * 1000) / (now - tick))} fps　${loaded.size} 片　${Math.round(cam.position.y)} m`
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
  },
  stats: () => ({
    x,
    y,
    alt,
    yaw,
    pitch,
    firstReady,
    loaded: loaded.size,
    waiting: pending.length + busy.size,
    errors,
    bad,
    calls: renderer.info.render.calls,
    tris: renderer.info.render.triangles,
    ...renderer.info.memory,
  }),
  has: (a: number, b: number) => loaded.has(keyAt(a, b)),
}
if (query.has('clean')) document.body.classList.add('clean')
requestAnimationFrame(frame)

if (query.get('detail') === '1') void setDetail(true)
