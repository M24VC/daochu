import type { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { retry } from './world'

declare const __MODEL_RANGES__: Record<string, [string, number, number]>
const ranges = __MODEL_RANGES__
const shared = new URL('shared/', document.baseURI)
const packs = new Map<string, Promise<ArrayBuffer>>()
const remaining = new Map<string, number>()
for (const [file] of Object.values(ranges)) remaining.set(file, (remaining.get(file) ?? 0) + 1)

export async function model(loader: GLTFLoader, path: string) {
  const range = ranges[path]
  if (range) {
    const [file, start, end] = range
    if (!packs.has(file)) {
      packs.set(
        file,
        retry(async () => {
          const r = await fetch(new URL(file, document.baseURI), { signal: AbortSignal.timeout(20000) })
          if (!r.ok) throw Error(`${file} ${r.status}`)
          return new Response(r.body!.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer()
        }),
      )
    }
    try {
      const buf = await packs.get(file)!
      return await loader.parseAsync(buf.slice(start, end), shared.href)
    } catch (e) {
      console.warn('Using individual model', path, e)
    } finally {
      const count = remaining.get(file)! - 1
      if (!count) packs.delete(file)
      remaining.set(file, count)
    }
  }
  return retry(() => loader.loadAsync(new URL(path, shared).href))
}

// Share one per-frame queue across actors and static scenery.
const queue: (() => void)[] = []
let scheduled = 0
function resume() {
  queue.shift()?.()
  scheduled = queue.length ? requestAnimationFrame(resume) : 0
}
// When the compositor stops issuing frames, continue one job per idle tick.
// Cancel the old callback so that resuming the tab never doubles the queue.
export function idleModel() {
  if (!queue.length) return
  cancelAnimationFrame(scheduled)
  resume()
}
export function slot() {
  return new Promise<void>((resolve) => {
    if (!queue.length) scheduled = requestAnimationFrame(resume)
    queue.push(resolve)
  })
}

// Decode away from the draw call. glTF maps are already oriented for WebGL.
export function bitmap(url: string, flip = false) {
  return retry(async () => {
    const r = await fetch(url, { signal: AbortSignal.timeout(20000) })
    if (!r.ok) throw Error(`${url} ${r.status}`)
    return createImageBitmap(await r.blob(), {
      imageOrientation: flip ? 'flipY' : 'none',
      colorSpaceConversion: 'none',
      premultiplyAlpha: 'none',
    })
  })
}
