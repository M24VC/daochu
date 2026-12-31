import { createHash } from 'node:crypto'
import { readdirSync, readFileSync } from 'node:fs'
import { gzipSync } from 'node:zlib'

// Only combine the viewer's existing small GLBs. Group by model family and
// display distance so background detail cannot delay the nearest geometry.
// Keep original files as fallback. The source directory is never written.
export function modelPacks(publicDir) {
  const folder = new URL('shared/', publicDir)
  const read = (path) => JSON.parse(readFileSync(new URL(path, publicDir), 'utf8'))
  const solids = read('shared/streetside.json').models.map((m) => (m.solid ? m.bounds : null))
  const groups = new Map(),
    table = {},
    assets = new Map()
  for (const name of readdirSync(folder).sort()) {
    const m = /^(lowland_.*_lod|actor_\d+_|\d+-)([012])\.glb$/.exec(name)
    if (!m) continue
    const key = name.split(/[_\d]/)[0] + m[2]
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(name)
  }
  for (const files of groups.values()) {
    let data = [],
      length = 0,
      ranges = {}
    function emit() {
      if (!length) return
      const packed = gzipSync(Buffer.concat(data), { level: 6 })
      const digest = createHash('sha256').update(packed).digest('hex').slice(0, 16)
      const filename = `assets/models-${digest}.bin`
      assets.set(filename, packed)
      for (const [name, range] of Object.entries(ranges)) table[name] = [filename, ...range]
      data = []
      length = 0
      ranges = {}
    }
    for (const name of files) {
      const bytes = readFileSync(new URL(name, folder))
      if (length + bytes.length > 1600000) emit()
      data.push(bytes)
      ranges[name] = [length, length + bytes.length]
      length += bytes.length
    }
    emit()
  }
  return {
    name: 'local-model-packs',
    resolveId(id) {
      if (id==='virtual:roadside-bounds') return '\0'+id
    },
    load(id) {
      if (id!=='\0virtual:roadside-bounds') return
      const boxes=read('shared/roadside_props.json').models.map(m=>[m.category,m.boundsM,m.blocksWalking])
      return `export default ${JSON.stringify(boxes)}`
    },
    config() {
      return {
        define: {
          __MODEL_RANGES__: JSON.stringify(table),
          __STREET_SOLIDS__: JSON.stringify(solids),
          __LOWLAND_FALLBACK__: JSON.stringify(read('shared/lowland.json')),
          __INDEX_FALLBACK__: JSON.stringify(read('region/index.json')),
        },
      }
    },
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const bytes = assets.get(req.url?.slice(1))
        if (!bytes) return next()
        res.setHeader('Content-Type', 'application/octet-stream')
        res.end(bytes)
      })
    },
    generateBundle() {
      for (const [fileName, source] of assets) this.emitFile({ type: 'asset', fileName, source })
    },
  }
}
