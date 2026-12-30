import { model, slot } from './models'
import * as T from 'three'
import { GLTFLoader, type GLTF } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js'
import { bindRoadLight, roadLightCode } from './materials'
import { aspect, dist, rider, size, type Signal } from './network'
import type { Actor } from './simulation'
import type { Point } from './collide'

type Floor = (x: number, y: number) => number
type Motion = { stride: number; turn: number; wheels: string[] }
const frames = 32,
  rows = (frames + 1) * 2,
  capacity = 64
const loader = new GLTFLoader(),
  dummy = new T.Object3D(),
  tint = new T.Color()

// Sample both source skeleton clips once. Each instance addresses its own pair of
// rows, so we can draw an entire model/LOD with one call and independent phases.
function palette(file: GLTF, rig: T.Skeleton) {
  const mixer = new T.AnimationMixer(file.scene),
    width = rig.bones.length * 4
  const data = new Float32Array(width * rows * 4)
  for (const [k, name] of ['Walk', 'Idle'].entries()) {
    const clip = T.AnimationClip.findByName(file.animations, name)
    if (!clip) throw Error(`Missing actor clip ${name}`)
    mixer.stopAllAction()
    mixer.clipAction(clip).play()
    for (let i = 0; i <= frames; i++) {
      mixer.setTime((i * clip.duration) / frames)
      file.scene.updateMatrixWorld(true)
      rig.update()
      data.set(rig.boneMatrices!, 4 * width * (k * (frames + 1) + i))
    }
  }
  const tex = new T.DataTexture(data, width, rows, T.RGBAFormat, T.FloatType)
  tex.needsUpdate = true
  return tex
}
const bones = `
uniform sampler2D poses;
uniform int influences;
attribute vec4 joints,weights;
mat4 fetchPose(int x,int y){return mat4(texelFetch(poses,ivec2(x,y),0),texelFetch(poses,ivec2(x+1,y),0),
  texelFetch(poses,ivec2(x+2,y),0),texelFetch(poses,ivec2(x+3,y),0));}
mat4 sampleClip(float j,float time){int i=int(j)*4,t=int(time); float f=fract(time);
  return fetchPose(i,t)*(1.-f)+fetchPose(i,t+1)*f;}
mat4 bone(float j){
 mat4 a=sampleClip(j,state.w<.001?state.z:state.x);
 if(state.w<.001 || state.w>.999)return a;
 return (1.-state.w)*sampleClip(j,state.z)+state.w*a;
}
`
// Keep one joint loop. Four expanded copies of the clip blend make the
// first driver draw stall even after KHR_parallel_shader_compile completes.
const skin = `mat4 skin=mat4(0.);
 for(int j=0;j<influences;j++)if(weights[j]>0.)skin+=bone(joints[j])*weights[j];
 vec3 local=(skin*vec4(position,1.)).xyz;objectNormal=mat3(skin)*objectNormal;`
const wheels = `vec3 local=position;
 if(pivot.x>0.){float c=cos(state.x),s=sin(state.x);mat2 wheel=mat2(c,s,-s,c);
 local.yz=wheel*(local.yz-pivot.yz)+pivot.yz;objectNormal.yz=wheel*objectNormal.yz;}`

function batch(file: GLTF, night: T.IUniform<number>,id:number) {
  const meta: Motion = file.parser.json.asset.extras
  const parts: T.BufferGeometry[] = []
  let skeleton: T.Skeleton | undefined
  file.scene.updateMatrixWorld(true)
  file.scene.traverse((o) => {
    if (!(o instanceof T.Mesh)) return
    const name = o.material.name
    if (name === 'contact_shadow') return
    const g: T.BufferGeometry = o.geometry.clone().applyMatrix4(o.matrixWorld)
    const n = g.attributes.position.count,
      colors = new Float32Array(3 * n),
      roles = new Float32Array(n)
    let role = ['', 'paint', 'headlight', 'tail', 'brake'].indexOf(name)
    if(rider(id)){
      if(['green','cloth','rain','rainblue'].includes(name))role=5
      if(['white','yellow'].includes(name))role=6
    }
    for (let i = 0; i < n; i++) o.material.color.toArray(colors, 3 * i)
    g.setAttribute('color', new T.BufferAttribute(colors, 3))
    g.setAttribute('role', new T.BufferAttribute(roles.fill(role), 1))
    if (o instanceof T.SkinnedMesh) {
      skeleton = o.skeleton
      g.setAttribute('joints', g.attributes.skinIndex)
      g.setAttribute('weights', g.attributes.skinWeight)
    } else {
      const pivot = new Float32Array(3 * n)
      for (let node: T.Object3D | null = o; node; node = node.parent) {
        if (!meta.wheels.includes(node.name)) continue
        for (let i = 0; i < n; i++) pivot.set([1, node.position.y, node.position.z], 3 * i)
        break
      }
      g.setAttribute('pivot', new T.BufferAttribute(pivot, 3))
    }
    for (const attr of Object.keys(g.attributes))
      if (!['position', 'normal', 'color', 'role', 'pivot', 'joints', 'weights'].includes(attr))
        g.deleteAttribute(attr)
    if (!g.index) g.setIndex(Array.from({ length: n }, (_, i) => i))
    parts.push(g)
  })
  const g = mergeGeometries(parts)!,
    texture = skeleton ? palette(file, skeleton) : null
  const state = new T.InstancedBufferAttribute(new Float32Array(capacity * 4), 4)
  g.setAttribute('state', state)
  const mat = new T.MeshLambertMaterial({ vertexColors: true })
  mat.customProgramCacheKey = () => (texture ? 'walk' : 'drive')
  mat.onBeforeCompile = (s) => {
    bindRoadLight(s)
    s.uniforms.poses = { value: texture }
    s.uniforms.influences = { value: 4 }
    s.uniforms.dark = night
    s.vertexShader =
      roadLightCode + `attribute vec4 state;attribute float role;uniform float dark;varying vec3 glow;
    ${texture ? bones : 'attribute vec3 pivot;'}\n` +
      s.vertexShader
        .replace(
          '#include <color_vertex>',
          `vColor=role==1.?instanceColor:color;
      float fabric=fract(state.z*.618);
      if(role==5.)vColor=fabric<.3?vec3(.068,.12,.16):fabric<.6?vec3(.50,.146,.072):fabric<.8?vec3(.13,.29,.19):vec3(.76,.52,.11);
      if(role==6.)vColor=fract(state.z*.37)<.36?vec3(.72,.74,.75):fract(state.z*.37)<.64?vec3(.034,.039,.046):vec3(.44,.085,.04);
      glow=role==2.?vec3(4.,3.6,2.8)*dark:role==3.?vec3(.85,.01,.005)*dark:role==4.?vec3(2.,.02,.01)*state.y:vec3(0.);`,
        )
        .replace(
          '#include <beginnormal_vertex>',
          `#include <beginnormal_vertex>\n${texture ? skin : wheels}`,
        )
        .replace('#include <begin_vertex>', 'vec3 transformed=local;glow+=illumination((modelMatrix*instanceMatrix*vec4(local,1.)).xyz)*(vColor+.035)*.95;')
    s.fragmentShader =
      'varying vec3 glow;\n' +
      s.fragmentShader.replace(
        'totalEmissiveRadiance = emissive',
        'totalEmissiveRadiance = emissive + glow',
      )
  }
  const mesh = new T.InstancedMesh(g, mat, capacity)
  mesh.count = 0
  mesh.frustumCulled = false
  mesh.receiveShadow = true
  mesh.setColorAt(0, tint)
  return { mesh, meta, state }
}

function install(scene: T.Group, g: T.BufferGeometry, mat: T.Material, count: number) {
  const mesh = new T.InstancedMesh(g, mat, count)
  mesh.count = 0
  mesh.frustumCulled = false
  scene.add(mesh)
  return mesh
}
function update(m: T.InstancedMesh) {
  m.visible = m.count > 0
  if (!m.count) return
  m.instanceMatrix.needsUpdate = true
  if (m.instanceColor) m.instanceColor.needsUpdate = true
}
export class Fleet {
  private sets = new Map<number, ReturnType<typeof batch>>()
  private scene: T.Group
  private lenses: T.InstancedMesh
  private housings:T.InstancedMesh
  private shadows: T.InstancedMesh
  constructor(scene: T.Group) {
    this.scene = scene
    this.lenses = install(
      scene,
      new T.CircleGeometry(.163, 20),
      new T.MeshBasicMaterial({ toneMapped: false }),
      2400,
    )
    this.lenses.setColorAt(0, tint)
    this.housings=install(scene,new T.BoxGeometry(1.57,.58,.16),new T.MeshBasicMaterial({color:0x242e2d,toneMapped:false}),800)
    const pixels = new Uint8Array(64 * 64 * 4)
    for (let i = 0; i < 4096; i++)
      pixels[i * 4 + 3] =
        158 *
        (1 -
          T.MathUtils.smoothstep(
            (((i % 64) - 32) / 32) ** 4 + ((Math.floor(i / 64) - 32) / 32) ** 4,
            0.09,
            1,
          ))
    const map = new T.DataTexture(pixels, 64, 64)
    map.magFilter = T.LinearFilter
    map.needsUpdate = true
    this.shadows = install(
      scene,
      new T.PlaneGeometry(1, 1).rotateX(-Math.PI / 2),
      new T.MeshBasicMaterial({ map, transparent: true, depthWrite: false }),
      capacity,
    )
  }
  async load(night: T.IUniform<number>, fail: (e: unknown) => void, prepare: (o: T.Object3D) => Promise<void>) {
    const signals = prepare(this.scene)
    const queue: [number,number][] = []
    for (const level of [1, 2, 0]) {
      for (let i = 0; i < 13; i++) {
        if (!level && (i === 10 || i === 11)) continue
        queue.push([i, level])
      }
    }
    const loadNext = async () => {
      while (queue.length) {
        const [i, level] = queue.shift()!
        const path = `actor_${i}_${level}.glb`
        try {
          await slot()
          const data = await model(loader,path)
          await slot()
          const part = batch(data, night, i)
          await prepare(part.mesh)
          this.sets.set(i * 3 + level, part)
          this.scene.add(part.mesh)
        } catch (error) {
          fail(error)
        }
        await new Promise(requestAnimationFrame)
      }
    }
    await Promise.all([signals, loadNext(), loadNext(), loadNext()])
  }
  hasModel(model: number) {
    return [1, 2, 0].some(level => this.sets.has(model * 3 + level))
  }
  draw(actors: Actor[], lights: Signal[], clock: number, eye: Point, floor: Floor, pavement:Floor) {
    const lamps = this.lenses,
      shade = this.shadows
    shade.count = lamps.count = this.housings.count = 0
    for (const { mesh } of this.sets.values()) mesh.count = 0
    for (const a of actors) {
      const d = dist(a, eye),
        id = 3 * a.model,
        level = d < 21 ? 0 : d < 65 ? 1 : 2
      const set = this.sets.get(id + level) ?? this.sets.get(id + 1) ?? this.sets.get(id + 2) ?? this.sets.get(id)
      if (!set) continue
      const { mesh, meta, state } = set,
        i = mesh.count++,
        { x, y, u, v } = a
      const h = (a.car || (a.lift??0)<0 ? floor : pavement)(x, y) + (a.lift ?? 0),
        l = a.car ? 1.3 : 0.28,
        w = a.car ? 0.77 : 0.16
      const slope = (floor(x + l * u, y + l * v) - floor(x - l * u, y - l * v)) / (2 * l) + (a.grade ?? 0)
      const bank = (floor(x - w * v, y + w * u) - floor(x + w * v, y - w * u)) / (2 * w)
      dummy.position.set(x, h + 0.012, -y)
      dummy.rotation.set(a.car?-Math.atan(slope):0, Math.atan2(u, -v), a.car?Math.atan(bank):0, 'YXZ')
      dummy.scale.setScalar(1)
      dummy.updateMatrix()
      mesh.setMatrixAt(i, dummy.matrix)
      mesh.setColorAt(i, tint.setHex(a.paint))
      const phase = a.car
        ? (a.distance / meta.turn) * 2 * Math.PI
        : ((a.distance / meta.stride) % 1) * frames
      state.setXYZW(i, phase, +a.braking, a.car?a.id:frames + 1 + (((clock + a.idle) % 3) * frames) / 3, a.blend)
      const bounds = size(a.model)
      dummy.scale.set(a.car ? bounds.width*2.35 : .64, 1, a.car ? bounds.half*2.32 : .55)
      if(!a.car)dummy.rotation.set(-Math.atan(slope),Math.atan2(u,-v),Math.atan(bank),'YXZ')
      dummy.position.y -= 0.004
      dummy.updateMatrix()
      shade.setMatrixAt(shade.count++, dummy.matrix)
    }
    for (const { mesh, state } of this.sets.values()) {
      update(mesh)
      if (mesh.count) state.needsUpdate = true
    }
    // Each face has its own screen-right axis. A shared double-sided row
    // would reverse the order for traffic approaching from the other end.
    const boxes=this.housings
    dummy.scale.setScalar(1)
    for(const s of lights){
      if(dist(s,eye)>290||lamps.count+12>2400)continue
      const h=floor(s.pole?.x??s.x+Math.sin(s.angle)*s.reach,s.pole?.y??s.y-Math.cos(s.angle)*s.reach)+5.295
      for(let face=0;face<4;face++){
        const heading=s.angle+face*Math.PI/2,u=Math.cos(heading),v=Math.sin(heading)
        const active=aspect(s,face%2,clock)
        dummy.rotation.set(0,Math.atan2(-u,v),0)
        dummy.position.set(s.x-u*.73,h,-s.y+v*.73)
        dummy.updateMatrix();boxes.setMatrixAt(boxes.count++,dummy.matrix)
        for(let i=0;i<3;i++){
          const z=(i-1)*.43
          dummy.position.set(s.x-u*.82+v*z,h,-s.y+v*.82+u*z)
          dummy.updateMatrix();lamps.setMatrixAt(lamps.count,dummy.matrix)
          lamps.setColorAt(lamps.count++,tint.setHex(i===active?[0xff3122,0xffbb21,0x20ff83][i]:[0x552623,0x504120,0x154033][i]))
        }
      }
    }
    update(boxes)
    update(lamps)
    update(shade)
  }
}
