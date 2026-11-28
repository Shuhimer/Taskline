// Keep group colors away from the red used for overdue titles.
const hues = [210, 155, 270, 42]

function distance(a, b) {
  const delta = Math.abs(a - b)
  return Math.min(delta, 360 - delta)
}

export function visibleGroupHues(rows, positions) {
  const groups = new Map()
  let previous
  for (const row of rows) {
    const { root, hue } = positions.get(row.id)
    if (groups.has(root)) continue
    const candidates = hues.filter(color => previous === undefined || distance(color, previous) >= 85)
    const chosen = candidates.reduce((best, color) => distance(color, hue) < distance(best, hue) ? color : best)
    groups.set(root, chosen)
    previous = chosen
  }
  return groups
}
