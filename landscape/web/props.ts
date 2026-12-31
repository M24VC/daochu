import { bitmap, model, slot } from './models'
import * as T from 'three'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js'
import { height, json } from './world'
import { lowland, night, regionSize } from './materials'

// All scene tiles share one set of meshes per asset/LOD. Keep masked foliage and flat colours separate.
type SetOfMeshes = { parts: T.InstancedMesh[]; n: number; limit: number; stem?: number }
const PLANT = 16
const loader = new GLTFLoader()
const white = new T.Color('white'),
  dummy = new T.Object3D(),
  tint = new T.Color()
function pack(root: T.Group, limit: number, level: number) {
  const chunks: T.BufferGeometry[] = [],
    parts: T.InstancedMesh[] = []
  const install = (g: T.BufferGeometry, mat: T.MeshLambertMaterial) => {
    const o = new T.InstancedMesh(g, mat, limit)
    o.instanceMatrix.setUsage(T.DynamicDrawUsage)
    o.castShadow = level < 2
    o.receiveShadow = true
    o.frustumCulled = false
    o.count = 0
    o.visible = false
    o.setColorAt(0, white)
    parts.push(o)
  }
  root.updateMatrixWorld(true)
  root.traverse((o: any) => {
    if (!o.isMesh || o.material.name === 'contact_shadow' || o.material.name === 'plate_bg') return
    const g: T.BufferGeometry = o.geometry.clone().applyMatrix4(o.matrixWorld)
    const light = o.material.color.clone()
    if (o.material.name === 'glass') light.setHex(0x3b535e)
    if (o.material.name === 'paint') light.lerp(new T.Color(0xa7a8a6), 0.37)
    for (const name of Object.keys(g.attributes))
      if (!['position', 'normal'].includes(name)) g.deleteAttribute(name)
    const arr = new Float32Array(g.attributes.position.count * 3)
    for (let i = 0; i < arr.length; i += 3) light.toArray(arr, i)
    g.setAttribute('color', new T.BufferAttribute(arr, 3))
    if (!g.index) g.setIndex(Array.from({ length: arr.length / 3 }, (_, i) => i))
    chunks.push(g)
  })
  if (chunks.length)
    install(mergeGeometries(chunks)!, new T.MeshLambertMaterial({ vertexColors: true, side: T.DoubleSide }))
  return { parts, n: 0, limit }
}
// 網站可能放在子路徑，不能用根目錄網址。
const shared = new URL('shared/', document.baseURI).href

// One shared texture per external URI, even when many GLBs arrive together.
const maps = new Map<string, Promise<T.Texture>>()
const manager = new T.LoadingManager()
manager.addHandler(
  /\.webp$/i,
  Object.assign(new T.TextureLoader(), {
    load(url: string, ok: (map: T.Texture) => void, _progress: unknown, fail: (e: unknown) => void) {
      if (!maps.has(url))
        maps.set(
          url,
          bitmap(url).then((image) => {
            const map = new T.Texture(image)
            map.needsUpdate = true
            return map
          }),
        )
      maps.get(url)!.then(ok, fail)
    },
  }),
)
const plants = new GLTFLoader(manager)
type Species = {
  id: string
  targetHeightM: number
  lods: { path: string }[]
  switchDistancesMeters: number[]
  impostor: { uvRects: number[][] }
}
const models: Species[] = lowland.models
const canopy = lowland.lowlandVegetation.canopy
const idOf = (s: string) => models.findIndex((m) => m.id === 'lowland_' + s)
const streetTrees = ['camphor_1', 'acacia_1', 'mulberry_2', 'tung_1', 'acacia_2'].map(idOf)
const shrubs = ['shrub_1', 'shrub_2', 'shrub_3'].map(idOf)

// Cross-fade adjacent geometries with complementary coverage, not alpha blending.
// The distance is always measured at the same scaled root, including on slopes.
function vegetation(root: T.Group, model: Species, lod: number): SetOfMeshes {
  const parts: T.InstancedMesh[] = [],
    limit = [192, 768, 2400][lod]
  const grass = /_(shrub|silvergrass)_/.test(model.id),
    bamboo = model.id.includes('_bamboo_')
  let stem = 0
  root.updateMatrixWorld(true)
  root.traverse((node: any) => {
    if (!node.isMesh) return
    const geo = node.geometry.applyMatrix4(node.matrixWorld),
      source = node.material
    const leaf = !!source.map,
      far = lod === 2
    const opt = {
      map: source.map,
      alphaTest: source.alphaTest,
      vertexColors: !!geo.attributes.color,
      side: T.DoubleSide,
    }
    const mat = far
      ? new T.MeshBasicMaterial({ ...opt, toneMapped: false })
      : new T.MeshLambertMaterial(opt)
    if (!grass && !leaf && !lod) {
      const a = geo.attributes.position
      for (let k = 0; k < a.count; k++)
        if (a.getY(k) < 0.55) stem = Math.max(stem, Math.hypot(a.getX(k), a.getZ(k)))
      stem = bamboo ? Math.min(1.4, Math.max(0.53, stem)) : Math.min(0.42, Math.max(0.085, stem))
    }
    if (leaf && !far && mat instanceof T.MeshLambertMaterial) mat.emissive.setRGB(0.013, 0.027, 0.009)
    mat.customProgramCacheKey = () => `lowland${lod}-${leaf}`
    mat.onBeforeCompile = (sh) => {
      sh.uniforms.ranges = { value: new T.Vector2().fromArray(model.switchDistancesMeters) }
      sh.uniforms.bounds = { value: regionSize }
      sh.uniforms.uvBox = { value: new T.Vector4().fromArray(model.impostor.uvRects[0]) }
      sh.uniforms.uNight = night
      const sharedShader = `varying vec3 fade;varying vec3 sectorUV;
`
      sh.vertexShader =
        sharedShader +
        `uniform vec2 ranges,bounds;uniform vec4 uvBox;
` +
        sh.vertexShader.replace(
          '#include <begin_vertex>',
          `#include <begin_vertex>
      vec3 root=instanceMatrix[3].xyz;
      vec3 delta=cameraPosition-root;
      float dist=max(.001,length(delta)), meters=dist/length(instanceMatrix[0].xyz);
      vec2 swap=smoothstep(ranges*.89,ranges*1.11,vec2(meters));
      vec2 edge=min(vec2(root.x,-root.z),bounds-vec2(root.x,-root.z));
      float overhead=smoothstep(.66,${Math.sin((canopy.overheadDegrees * Math.PI) / 180).toFixed(5)},delta.y/dist)*smoothstep(38.,100.,dist);
      float reach=mix(128.,${Number(canopy.impostorEndMeters).toFixed(1)},smoothstep(0.,95.,min(edge.x,edge.y)));
      fade=vec3(swap,max(overhead,smoothstep(.65*reach,reach,dist)));
      ${
        far
          ? `float a=atan(delta.x,delta.z)-atan(instanceMatrix[2].x,instanceMatrix[2].z);
        float sector=mod(a*1.273239544735,8.);
        transformed.xz=vec2(cos(a),-sin(a))*position.x;
        sectorUV=vec3(mix(uvBox.xy,uvBox.zw,vec2(step(0.,position.x),1.-step(.01,position.y))),sector);`
          : ''
      }`,
        )
      sh.fragmentShader =
        sharedShader +
        'uniform float uNight;\n' +
        sh.fragmentShader.replace(
          '#include <map_fragment>',
          `
      float dither=fract(52.982*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715))));
      if(${lod === 0 ? 'dither<fade.x' : lod === 1 ? 'dither>=fade.x || dither<fade.y' : 'dither>=fade.y'})discard;
      if(fade.z>fract(dither*13.7+.21))discard;
      ${
        far
          ? `float k=floor(sectorUV.z);
       vec2 offset=vec2(1./${Number(lowland.lowlandVegetation.far.grid[0]).toFixed(1)},0.);
       vec4 front=texture2D(map,sectorUV.xy+offset*k);
       vec4 nextView=texture2D(map,sectorUV.xy+offset*mod(k+1.,8.));
       diffuseColor*=mix(front,nextView,smoothstep(.24,.76,fract(sectorUV.z)));
       diffuseColor.rgb*=mix(vec3(.57,.72,.49),vec3(.10,.13,.17),uNight);`
          : '#include <map_fragment>'
      }`,
        )
    }
    const mesh = new T.InstancedMesh(geo, mat, limit)
    mesh.frustumCulled = false
    mesh.castShadow = !lod
    mesh.receiveShadow = lod < 2
    mesh.count = 0
    mesh.visible = false
    mesh.instanceMatrix.setUsage(T.DynamicDrawUsage)
    mesh.setColorAt(0, white)
    parts.push(mesh)
  })
  return { parts, limit, n: 0, stem }
}
export class Furniture {
  sets = new Map<number, SetOfMeshes>()
  last = new T.Vector3(1e6, 1e6, 1e6)
  dirty = true
  ready = false
  async open(scene: T.Scene, fail: (error: unknown) => void, prepare: (group: T.Group) => Promise<void>) {
    const { models } = await json(shared + 'manifest.json')
    const requests: number[][] = []
    for (const lod of [0, 1, 2]) {
      for (const id of [0, 1, 2, 3, 4, 5, 11]) if (models[id]) requests.push([id, lod])
      for (let i = 0; i < lowland.models.length; i++) requests.push([PLANT + i, lod])
    }
    const next = async () => {
      while (requests.length) {
        const [id, lod] = requests.shift()!,
          m = lowland.models[id - PLANT]
        try {
          await slot()
          const gltf = m ? await model(plants, m.lods[lod].path) : await model(loader, `${id}-${lod}.glb`)
          await slot()
          const batch = m ? vegetation(gltf.scene, m, lod) : pack(gltf.scene, 340, lod)
          const group = new T.Group()
          for (const part of batch.parts) group.add(part)
          await prepare(group)
          await slot()
          this.sets.set(id * 3 + lod, batch)
          scene.add(group)
          this.dirty = true
        } catch (e) {
          // 少一種模型仍要能走動，不要讓整頁停住。
          fail(e)
        }
      }
    }
    await Promise.all(Array.from({ length: 3 }, next))
    this.ready = true
    this.dirty = true
  }
  place(id: number, lod: number, x: number, y: number, z: number, angle: number, size: number, c: number) {
    const set = this.sets.get(id * 3 + lod)
    if (!set || set.n >= set.limit) return
    dummy.rotation.y = angle
    dummy.position.set(x, y, z)
    dummy.scale.setScalar(size)
    dummy.updateMatrix()
    if (id >= PLANT) tint.setRGB(0.88 + c * 0.29, 0.89 + c * 0.23, 0.86 + c * 0.25)
    else if ([2, 3, 4, 5, 11].includes(id))
      tint.setHex([0xfffef6, 0xe4f0ff, 0x7794b3, 0x626667, 0xc66459, 0xf3efde][Math.floor(c * 6) % 6])
    else tint.copy(white)
    for (const part of set.parts) {
      part.setMatrixAt(set.n, dummy.matrix)
      part.setColorAt(set.n, tint)
    }
    set.n++
  }
  plant(cam: T.Vector3, x: number, y: number, z: number, i: number, seed: number, scale: number) {
    const r = Math.hypot(x - cam.x, y - cam.y, z - cam.z)
    if (r > canopy.impostorEndMeters + 3 || (cam.y - y > 0.84 * r && r > 105)) return
    const [near, mid] = models[i].switchDistancesMeters
    const yaw = seed * 2.399963,
      shade = (seed % 53) / 53
    // Keep the overlap buffer just outside the shader blend. Refresh before
    // the camera can traverse the one-metre guard on the shortest grass LOD.
    if (r < near * scale * 1.11 + 1) this.place(PLANT + i, 0, x, y, z, yaw, scale, shade)
    if (r > near * scale * 0.89 - 1 && r < mid * scale * 1.11 + 1)
      this.place(PLANT + i, 1, x, y, z, yaw, scale, shade)
    if (r > mid * scale * 0.89 - 1) this.place(PLANT + i, 2, x, y, z, yaw, scale, shade)
  }
  update(cam: T.Vector3, items: Map<string, any>, hidden?: (x: number, y: number) => boolean) {
    if (!this.sets.size) return false
    if (!this.dirty && this.last.distanceToSquared(cam) < 0.9025) return false
    this.last.copy(cam)
    this.dirty = false
    for (const set of this.sets.values()) set.n = 0
    for (const t of items.values()) {
      const x = t.group.position.x,
        n = -t.group.position.z
      if (Math.abs(x + 250 - cam.x) > 555 || Math.abs(n + 250 + cam.z) > 555) continue
      const a = t.trees
      for (let j = 0; j < a.length; j += 5) {
        const X = x + a[j],
          Z = a[j + 2] - n
        if ((X - cam.x) ** 2 + (Z - cam.z) ** 2 > 92500 || hidden?.(X, -Z)) continue
        const k = a[j + 4]
        this.plant(cam, X, a[j + 1] - 0.085, Z, a[j + 3], k & 255, k >= 256 ? .53 : 0.83 + (k % 31) * 0.011)
      }
      for (const [id, u, v, angle, k] of t.decor) {
        const X = x + u,
          N = n + v,
          d = (X - cam.x) ** 2 + (N + cam.z) ** 2
        if (d > 92500 || hidden?.(X, N)) continue
        const base = height(t.z, u, v)
        if (id >= 12) this.plant(cam, X, base + 0.36, -N, shrubs[k % 3], k, id === 12 ? 0.47 : 0.67)
        else if (id === 6 || id === 7)
          this.plant(cam, X, base - 0.06, -N, streetTrees[k % streetTrees.length], k, 0.65 + k / 1150)
        else if (d < 49000)
          this.place(
            id,
            d < 1800 ? 0 : d < 7800 ? 1 : 2,
            X,
            base + 0.014,
            -N,
            Math.PI / 2 + angle,
            1,
            k / 251,
          )
      }
    }
    for (const { parts, n } of this.sets.values())
      for (const part of parts) {
        part.visible = n > 0
        part.count = n
        if (n) {
          part.instanceMatrix.clearUpdateRanges()
          part.instanceMatrix.addUpdateRange(0, n * 16)
          part.instanceMatrix.needsUpdate = true
          const c = part.instanceColor!
          c.clearUpdateRanges()
          c.addUpdateRange(0, n * 3)
          c.needsUpdate = true
        }
      }
    return true
  }
}
