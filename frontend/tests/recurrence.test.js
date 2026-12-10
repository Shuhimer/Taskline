import test from 'node:test'
import assert from 'node:assert/strict'
import { buildCron, parseCron } from '../src/recurrence.js'

test('friendly choices build the expected cron expressions', () => {
  assert.equal(buildCron({ frequency: 'daily', time: '09:30' }), '30 9 * * *')
  assert.equal(buildCron({ frequency: 'weekdays', time: '08:00' }), '0 8 * * 1-5')
  assert.equal(buildCron({ frequency: 'weekly', time: '09:00', weekday: 0 }), '0 9 * * 0')
  assert.equal(buildCron({ frequency: 'monthly', time: '18:05', monthDay: 15 }), '5 18 15 * *')
  assert.equal(buildCron({ frequency: 'custom', custom: ' 0 0 29 2 * ' }), '0 0 29 2 *')
})

test('cron expressions round-trip and unusual ones stay custom', () => {
  for (const choice of [{ frequency: 'daily', time: '07:45' }, { frequency: 'weekdays', time: '09:00' }, { frequency: 'weekly', time: '09:00', weekday: 3 }, { frequency: 'monthly', time: '10:00', monthDay: 28 }]) {
    const parsed = parseCron(buildCron(choice))
    assert.equal(parsed.frequency, choice.frequency)
    assert.equal(buildCron(parsed), buildCron(choice))
  }
  assert.equal(parseCron('0 9 * * 7').weekday, 0)
  for (const odd of ['*/15 * * * *', '0 9 1 1 *', '0 9 1,15 * *', '0 25 * * *', '0 9 * * mon', '']) assert.equal(parseCron(odd).frequency, 'custom', odd)
})
