import type { County } from './text'

// Publish each landscape folder alongside region/ and add it here. The tile
// index supplies the actual bounds. The first entry serves legacy links.
export const regions: { id: County; path: string }[] = [{ id: 'miaoli', path: 'region/' }]
// Only legacy links without a region may fall back to the first sample.
export function regionFor(params: URLSearchParams) {
  const id = params.get('region')
  return id === null ? regions[0] : regions.find((item) => item.id === id)
}
export const crs =
  '+proj=tmerc +lat_0=0 +lon_0=121 +k=0.9999 +x_0=250000 +y_0=0 +ellps=GRS80 +units=m +no_defs'
