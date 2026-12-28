import * as T from 'three'

type Pose = { x: number; y: number; dx: number; dy: number }
type Ground = (x: number, y: number) => number
// Height, half-width, depth, longitudinal centre, seam shading.
type Ring = [number, number, number, number, number?]
const sides = 32

function contact() {
  const data = new Uint8Array(64 * 64 * 4)
  for (let i = 0; i < 4096; i++) {
    const r = (((i % 64) - 31.5) ** 2 + (Math.floor(i / 64) - 31.5) ** 2) / 1024
    data[4 * i + 3] = 200 * (1 - T.MathUtils.smoothstep(r, 0.14, 1))
  }
  const texture = new T.DataTexture(data, 64, 64)
  texture.magFilter = T.LinearFilter
  texture.needsUpdate = true
  return texture
}

function cloth(parent: T.Group, color: number, rings: Ring[]) {
  const xyz: number[] = [],
    rgb: number[] = [],
    index: number[] = []
  for (const [i, [h, w, d, z, tone = 1]] of rings.entries()) {
    for (let j = 0; j < sides; j++) {
      const a = (j * 2 * Math.PI) / sides
      xyz.push(w * Math.cos(a), h, z + d * Math.sin(a))
      const value = tone * (0.97 + 0.03 * Math.sin(3 * a + h * 4))
      rgb.push(value, value, value)
      if (!i) continue
      const b = i * sides + j,
        c = i * sides + ((j + 1) % sides)
      index.push(b - sides, b, c, b - sides, c, c - sides)
    }
  }
  const g = new T.BufferGeometry()
  g.setAttribute('position', new T.Float32BufferAttribute(xyz, 3))
  g.setAttribute('color', new T.Float32BufferAttribute(rgb, 3))
  g.setIndex(index)
  g.computeVertexNormals()
  const mesh = new T.Mesh(g, new T.MeshLambertMaterial({ color, vertexColors: true }))
  mesh.receiveShadow = true
  mesh.frustumCulled = false
  parent.add(mesh)
  return g
}

function leg(parent: T.Group, side: number, map: T.DataTexture) {
  const shade = new T.Mesh(
    new T.PlaneGeometry(0.225, 0.43),
    new T.MeshBasicMaterial({ map, transparent: true, depthWrite: false }),
  )
  shade.geometry.rotateX(-Math.PI / 2).translate(0, 0, -0.057)
  parent.add(shade)
  const foot = new T.Group()
  parent.add(foot)
  cloth(foot, 0xe1ddce, [
    [0, 0.054, 0.147, -0.057, 0.36],
    [0.009, 0.061, 0.152, -0.057, 0.54],
    [0.031, 0.061, 0.152, -0.057],
    [0.036, 0.06, 0.15, -0.057, 0.76],
  ])
  cloth(foot, 0x886044, [
    [0.033, 0.06, 0.15, -0.057],
    [0.052, 0.061, 0.15, -0.057],
    [0.073, 0.059, 0.142, -0.052],
    [0.084, 0.058, 0.125, -0.038, 0.74],
    [0.092, 0.056, 0.102, -0.025],
    [0.116, 0.054, 0.081, -0.006],
    [0.136, 0.052, 0.068, 0, 0.56],
    [0.136, 0, 0, 0],
  ])
  const lace = new T.MeshLambertMaterial({ color: 0xe9dcc7 })
  for (let i = 0; i < 5; i++) {
    const strap = new T.Mesh(new T.CapsuleGeometry(0.0026, 0.06, 3, 6), lace)
    strap.rotation.z = Math.PI / 2
    strap.rotation.y = i % 2 ? 0.11 : -0.11
    strap.position.set(0, 0.094 + 0.007 * i, -0.121 + i * 0.012)
    foot.add(strap)
  }
  const g = cloth(parent, 0x475978, [
    [0.113, 0.059, 0.064, 0, 0.54],
    [0.12, 0.066, 0.071, 0],
    [0.14, 0.067, 0.071, 0],
    [0.143, 0.062, 0.067, 0, 0.6],
    [0.16, 0.066, 0.07, 0],
    [0.19, 0.063, 0.07, -0.004, 0.86],
    [0.23, 0.068, 0.074, 0.002],
    [0.35, 0.073, 0.079, 0.008],
    [0.43, 0.071, 0.08, 0.002],
    [0.464, 0.072, 0.077, 0, 0.78],
    [0.488, 0.074, 0.084, -0.003],
    [0.53, 0.078, 0.087, 0],
    [0.56, 0.078, 0.085, 0.003, 0.8],
    [0.61, 0.081, 0.088, -0.002],
    [0.77, 0.091, 0.101, 0.003],
    [0.86, 0.099, 0.106, 0.005],
    [0.97, 0.088, 0.093, 0.008],
  ])
  const position = g.getAttribute('position')
  return { side, foot, shade, g, position, rest: position.array.slice() }
}

export class Player {
  private body = new T.Group()
  private contactMap = contact()
  private legs = [-1, 1].map((side) => leg(this.body, side, this.contactMap))
  private phase = 0
  private weight = 0
  private forward = 0
  private right = 0
  private reach = 0

  constructor(scene: T.Scene) {
    // The eyes sit ahead of the hips. A continuous shirt hem occludes the waist.
    const shirt = new T.Group()
    shirt.position.z = 0.095
    this.body.add(shirt)
    cloth(shirt, 0x75877b, [
      [0.835, 0.206, 0.134, 0.205, 0.55],
      [0.841, 0.219, 0.146, 0.204],
      [0.858, 0.218, 0.146, 0.204],
      [0.863, 0.215, 0.141, 0.204, 0.72],
      [0.88, 0.219, 0.146, 0.205],
      [0.94, 0.209, 0.14, 0.207],
      [0.968, 0.204, 0.137, 0.213, 0.84],
      [0.978, 0.208, 0.144, 0.213],
      [1.12, 0.184, 0.123, 0.227],
      [1.36, 0.204, 0.133, 0.265],
      [1.51, 0.213, 0.122, 0.29],
    ])
    this.body.visible = false
    scene.add(this.body)
  }

  hide() {
    this.body.visible = false
    this.weight = this.phase = 0
  }

  update({ x, y, dx, dy }: Pose, yaw: number, pitch: number, dt: number, floor: Ground) {
    const distance = Math.hypot(dx, dy),
      moving = distance > 1e-5
    const sin = Math.sin(yaw),
      cos = Math.cos(yaw)
    if (moving) {
      this.forward = (dx * sin + dy * cos) / distance
      this.right = (dx * cos - dy * sin) / distance
      this.reach = (distance > 5 * dt ? 0.44 : 0.34) / (1 + Math.abs(this.right) * 2.8)
      this.phase = (this.phase + distance / (4 * this.reach)) % 1
    }
    this.weight = T.MathUtils.damp(this.weight, moving ? 1 : 0, moving ? 18 : 26, dt)
    if (this.weight < 0.001) this.weight = 0
    this.body.visible = pitch < -32
    if (!this.body.visible) return
    const base = floor(x, y)
    this.body.rotation.y = -yaw
    this.body.position.set(x, base, -y)
    for (const { side, foot, shade, position, rest, g } of this.legs) {
      // During the planted half of each stride the foot travels backwards by
      // precisely the ground distance. The return arc clears the surface.
      const phase = (this.phase + (side > 0 ? 0.5 : 0)) % 1
      const swing = phase < 0.5 ? 1 - phase * 4 : Math.cos(phase * 2 * Math.PI)
      const lift = phase < 0.5 ? 0 : 0.135 * Math.sin(phase * 2 * Math.PI) ** 2 * this.weight
      const stride = swing * this.weight * this.reach
      const lateral = side * 0.139 + stride * this.right
      const depth = 0.071 + side * 0.016 - stride * this.forward
      const ground = (u: number, v: number) =>
        floor(x + u * cos - v * sin, y - u * sin - v * cos) - base
      const heel = ground(lateral, depth + 0.09),
        toe = ground(lateral, depth - 0.208)
      const slope = (heel - toe) / 0.298
      const bank = (ground(lateral + 0.06, depth) - ground(lateral - 0.06, depth)) / 0.12
      const rise = Math.max(ground(lateral, depth), heel - 0.09 * slope) + 0.005 + lift
      foot.position.set(lateral, rise, depth)
      shade.position.set(lateral, rise - lift + 0.002, depth)
      shade.material.opacity = 0.75 / (1 + 22 * lift)
      shade.rotation.set(-Math.atan(slope), -side * 0.11, Math.atan(bank), 'ZXY')
      foot.rotation.copy(shade.rotation)
      foot.rotateX(lift * 0.8)
      // Bend the continuous trouser surface from ankle through knee to hip.
      for (let i = 0; i < position.count; i++) {
        const h = rest[3 * i + 1],
          t = T.MathUtils.smoothstep(h, 0.12, 0.91)
        const knee = Math.sin(t * Math.PI)
        position.setXYZ(
          i,
          rest[3 * i] + T.MathUtils.lerp(lateral, side * 0.095, t),
          h + rise * (1 - t),
          rest[3 * i + 2] + T.MathUtils.lerp(depth, 0.292, t) - knee * (0.104 + lift * 0.88),
        )
      }
      position.needsUpdate = true
      g.computeVertexNormals()
    }
  }
}
