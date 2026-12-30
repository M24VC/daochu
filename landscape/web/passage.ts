// Whole-way coordinates, relative to the region, shared between overlapping tiles.
export type Sample = [number, number, number, number] // east, north, depth, road elevation
export type Passage = [number, string, number, number, number, Sample[], boolean]
export const covered = (r: Passage, a: Sample, b: Sample) =>
  r[6] && Math.min(a[2],b[2]) >= (r[2] <= 2.1 ? 2.75 : 4.65)

// On a covered crossing the same XY has two valid floors. Keep the current
// one until it runs into a portal, and test the wall against the walker's disc.
export function floorAt(rows: Passage[], x: number, y: number, depth: number, radius: number) {
  let best = Infinity, hit
  for (const row of rows) {
    const curve = row[5], width = row[2]/2
    for (let i = 1; i < curve.length; i++) {
      const a = curve[i-1], b = curve[i]
      if (Math.abs(a[0]-x) > width+4 || Math.abs(a[1]-y) > width+4) continue
      if (depth < 1.5 && covered(row,a,b)) continue
      const u = b[0]-a[0], v = b[1]-a[1], den = u*u+v*v || 1
      const t = Math.min(1,Math.max(0,((x-a[0])*u+(y-a[1])*v)/den))
      const distance = Math.hypot(x-a[0]-t*u,y-a[1]-t*v)
      const d = a[2]+(b[2]-a[2])*t, gap = distance + .16*Math.abs(d-depth)
      if (distance > width+radius || gap >= best || (depth > 1.5 && Math.abs(depth-d)>1)) continue
      best = gap
      hit = { depth:d, level:a[3]+(b[3]-a[3])*t, wall:d>.17 && distance>width-radius }
    }
  }
  return hit
}

// Keep the signal at its mapped node. Extend the mounting arm when a
// portal is parallel to the crossing street and the default pole is inside it.
export function arm(rows: Passage[] | undefined, x:number, y:number, dx:number, dy:number, reach:number) {
  // At a portal the orthogonal arm may point along a ramp. Put the pole
  // on a diagonal beyond both carriageways, leaving the lamp at the node.
  if (rows?.length && floorAt(rows,x+dy*reach,y-dx*reach,0,.55)) {
    for (const along of [3,-3,5,-5]) for (const sign of [1,-1]) {
      const u = dy*reach*sign+dx*along, v = -dx*reach*sign+dy*along
      if (!floorAt(rows,x+u,y+v,0,.75)) return [u,v]
    }
  }
  return [dy*reach,-dx*reach]
}
