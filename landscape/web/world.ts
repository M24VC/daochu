import { decode } from '@msgpack/msgpack'
async function read(path: string) {
  const r = await fetch(path)
  if (!r.ok) throw new Error(path + ' ' + r.status)
  return decode(await new Response(r.body!.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer())
}
// 連線偶爾會中斷，重試兩次，否則畫面會缺一塊或停住。
export async function retry<R>(load: () => Promise<R>): Promise<R> {
  for (const wait of [400, 1500]) {
    try {
      return await load()
    } catch {
      await new Promise((done) => setTimeout(done, wait))
    }
  }
  return load()
}
export const unpack = (path: string): Promise<any> => retry(() => read(path))
export const json = (path: string | URL): Promise<any> =>
  retry(async () => {
    const r = await fetch(path)
    if (!r.ok) throw new Error(path + ' ' + r.status)
    return r.json()
  })
export function height(z: Float32Array, x: number, n: number) {
  const u = Math.min(99.99999, Math.max(0, x / 5)),
    v = Math.min(99.99999, Math.max(0, n / 5)),
    i = Math.floor(u),
    j = Math.floor(v),
    k = j * 101 + i,
    a = u - i,
    b = v - j
  return a + b < 1
    ? z[k] * (1 - a - b) + a * z[k + 1] + b * z[k + 101]
    : z[k + 102] * (a + b - 1) + (1 - b) * z[k + 1] + (1 - a) * z[k + 101]
}
export const colors: Record<number, string> = {
  10: '#41623a',
  30: '#98a659',
  40: '#a8b85a',
  42: '#697e41',
  50: '#bcb3a1',
  60: '#b2a17f',
  80: '#4e8f91',
  90: '#73945b',
}
export function hash(x: number, y: number) {
  let t = Math.imul(x, 1597334677) ^ Math.imul(y, 3812015801)
  t = Math.imul(t ^ (t >>> 16), 2246822519)
  return ((t ^ (t >>> 13)) >>> 0) / 4294967296
}
