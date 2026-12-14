// Equal-width months, with dates positioned according to the actual length of each month.
export function monthPosition(value, exclusiveEnd = false) {
  const [year, month, day] = value.split('-').map(Number)
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0)
  const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
  return year * 12 + month - 1 + (day - 1 + Number(exclusiveEnd)) / days[month - 1]
}

export function dayPosition(value, exclusiveEnd = false) {
  return Date.parse(value + 'T00:00:00Z') / 86400000 + Number(exclusiveEnd)
}

export function taskBarBounds(task, start, end, position) {
  const last = task.due_date || task.planned_start
  if (!last) return null
  const first = task.planned_start && task.planned_start <= last ? task.planned_start : last
  const left = Math.max(start, position(first))
  const right = Math.min(end, position(last, true))
  return left < right ? { left, right } : null
}
