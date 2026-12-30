// The horizontal landing forms the top tread. The remaining count - 1
// surfaces start at its front lip. Retain the shoe's 298 mm sampling span.
export function flight(run: number, rise: number) {
  const count = rise / run < 0.12 ? 1 : Math.min(Math.ceil(rise / 0.17), Math.floor(run / 0.302))
  const landing = count === 1 ? Math.min(0.7, run * 0.32) : Math.min(1.5, run / 4, run - (count - 1) * 0.302)
  return { landing, count, pitch: (run - landing) / Math.max(1, count - 1), step: rise / count }
}
export function offset(run: number, rise: number, d: number, smooth = false) {
  const { landing, count, pitch, step } = flight(run, rise)
  if (count === 1) return rise * Math.min(1, Math.max(0, (d - landing) / pitch))
  if (d >= run) return rise
  if (smooth) return step * Math.max(0, Math.min(count, (d - landing) / pitch + 0.5))
  return d < landing ? 0 : step * Math.min(count - 1, 1 + Math.floor((d - landing) / pitch))
}
