import { test } from 'node:test'
import { strict as assert } from 'node:assert'
import ICAL from 'ical.js'
import { simpleRecurrence } from '../src/recurrence.js'

test('reads simple recurrence rules produced by ical.js', () => {
  const rule = new ICAL.Recur({ freq: 'WEEKLY', interval: 2, count: 5 })
  assert.deepEqual(simpleRecurrence(rule.toString()), { frequency: 'WEEKLY', interval: '2', count: '5' })
  const component = new ICAL.Component('vevent')
  component.addPropertyWithValue('rrule', rule)
  assert.match(component.toString(), /RRULE:FREQ=WEEKLY/)
})
test('keeps complex recurrence rules out of the simple editor', () => {
  assert.equal(simpleRecurrence('FREQ=WEEKLY;BYDAY=MO,WE'), null)
  assert.equal(simpleRecurrence('FREQ=DAILY;UNTIL=20280101T000000Z'), null)
  assert.equal(simpleRecurrence('FREQ=DAILY;INTERVAL=0'), null)
})
