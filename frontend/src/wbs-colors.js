// Keep group colors away from the red used for overdue titles.
const hues = [42, 90, 150, 195, 235, 280]

function distance(a, b) {
  const delta = Math.abs(a - b)
  return Math.min(delta, 360 - delta)
}

export function visibleGroupHues(rows, positions, preferences) {
  const groups = new Map()
  let previous
  for (const row of rows) {
    const { root, hue } = positions.get(row.id)
    if (groups.has(root)) continue
    const preferred = preferences?.get(root) ?? hue
    const candidates = hues.filter(color => previous === undefined || distance(color, previous) >= 85)
    const chosen = candidates.reduce((best, color) => distance(color, preferred) < distance(best, preferred) ? color : best)
    groups.set(root, chosen)
    previous = chosen
  }
  return groups
}

export function randomGroupHues(rows, positions, lastColors) {
  const colors = new Map()
  let previous
  for (const row of rows) {
    const { root } = positions.get(row.id)
    if (colors.has(root)) continue
    const choices = hues.filter(hue => hue !== lastColors?.get(root) &&
      (previous === undefined || distance(hue, previous) >= 85))
    previous = choices[Math.floor(Math.random() * choices.length)]
    colors.set(root, previous)
  }
  return colors
}
