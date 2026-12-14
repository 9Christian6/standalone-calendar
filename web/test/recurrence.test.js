import { test } from 'node:test'
import { strict as assert } from 'node:assert'
import ICAL from 'ical.js'
import { simpleRecurrence } from '../src/recurrence.js'

test('reads simple recurrence rules produced by ical.js', () => {
  const rule = new ICAL.Recur({ freq: 'WEEKLY', interval: 2, count: 5 })
  assert.deepEqual(simpleRecurrence(rule.toString()), { frequency: 'WEEKLY', interval: '2', count: '5', until: '' })
  const component = new ICAL.Component('vevent')
  component.addPropertyWithValue('rrule', rule)
  assert.match(component.toString(), /RRULE:FREQ=WEEKLY/)
})
test('keeps complex recurrence rules out of the simple editor', () => {
  assert.equal(simpleRecurrence('FREQ=WEEKLY;BYDAY=MO,WE'), null)
  assert.equal(simpleRecurrence('FREQ=DAILY;UNTIL=20280101T000000Z').until, '20280101T000000Z')
  assert.equal(simpleRecurrence('FREQ=DAILY;COUNT=3;UNTIL=20280101T000000Z'), null)
  assert.equal(simpleRecurrence('FREQ=DAILY;INTERVAL=0'), null)
})

test('serializes an inclusive floating end date in the recurrence rule', () => {
  const until = ICAL.Time.fromJSDate(new Date(2028, 0, 1, 23, 59, 59), false)
  const rule = new ICAL.Recur({ freq: 'DAILY', until })
  assert.equal(rule.toString(), 'FREQ=DAILY;UNTIL=20280101T235959')
  assert.equal(simpleRecurrence(rule.toString()).until, '20280101T235959')
})
