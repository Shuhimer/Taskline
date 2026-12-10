// Friendly schedule choices <-> five-field cron expressions.
export const WEEKDAYS = [1, 2, 3, 4, 5, 6, 0]   // Monday first; 0 is Sunday

export function buildCron({ frequency, time = '09:00', weekday = 1, monthDay = 1, custom = '' }) {
  if (frequency === 'custom') return custom.trim()
  const [hour, minute] = time.split(':').map(Number)
  const clock = `${minute || 0} ${hour || 0}`
  if (frequency === 'weekdays') return `${clock} * * 1-5`
  if (frequency === 'weekly') return `${clock} * * ${weekday}`
  if (frequency === 'monthly') return `${clock} ${monthDay} * *`
  return `${clock} * * *`
}

export function parseCron(expression) {
  const custom = { frequency: 'custom', custom: expression, time: '09:00', weekday: 1, monthDay: 1 }
  const match = /^(\d{1,2}) (\d{1,2}) (\*|\d{1,2}) \* (\*|1-5|[0-7])$/.exec((expression || '').trim())
  if (!match) return custom
  const [, minute, hour, day, weekday] = match
  if (+minute > 59 || +hour > 23) return custom
  const time = `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`
  if (day === '*' && weekday === '*') return { ...custom, frequency: 'daily', time }
  if (day === '*' && weekday === '1-5') return { ...custom, frequency: 'weekdays', time }
  if (day === '*' && /^[0-7]$/.test(weekday)) return { ...custom, frequency: 'weekly', time, weekday: +weekday % 7 }
  if (weekday === '*' && day !== '*' && +day >= 1 && +day <= 31) return { ...custom, frequency: 'monthly', time, monthDay: +day }
  return custom
}
