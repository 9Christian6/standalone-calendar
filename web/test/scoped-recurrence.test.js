import { test } from 'node:test'
import { strict as assert } from 'node:assert'
import ICAL from 'ical.js'
import { applyScopedRecurrence } from '../src/scoped-recurrence.js'

const ics = `BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:test\r\nDTSTAMP:20260101T000000Z\r\nDTSTART:20260101T100000Z\r\nDTEND:20260101T110000Z\r\nRRULE:FREQ=DAILY;COUNT=5\r\nSUMMARY:Original\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n`
const make = () => new ICAL.Component(ICAL.parse(ics))
const options = { occurrenceId: '2026-01-02T10:00:00Z', originalStart: new Date('2026-01-02T10:00:00Z'), originalEnd: new Date('2026-01-02T11:00:00Z'), start: new Date('2026-01-02T12:00:00Z'), end: new Date('2026-01-02T13:00:00Z'), allDay: false, changes: { summary: 'Changed' } }
const events = doc => {
  const master = doc.getAllSubcomponents('vevent').find(item => !item.hasProperty('recurrence-id'))
  const series = new ICAL.Event(master), iterator = series.iterator(), result = []
  let occurrence
  while ((occurrence = iterator.next())) { const d = series.getOccurrenceDetails(occurrence); result.push({ title: d.item.summary, start: d.startDate.toJSDate().toISOString() }) }
  return result
}
test('edits one occurrence while keeping the master rule', () => {
  const doc = make()
  applyScopedRecurrence(doc, { ...options, scope: 'one' })
  assert.deepEqual(events(doc).map(x => x.title), ['Original', 'Changed', 'Original', 'Original', 'Original'])
  assert.equal(events(doc)[1].start, '2026-01-02T12:00:00.000Z')
  assert.match(doc.toString(), /RRULE:FREQ=DAILY;COUNT=5/)
})
test('applies a range exception to this and following occurrences', () => {
  const doc = make()
  applyScopedRecurrence(doc, { ...options, scope: 'following' })
  assert.deepEqual(events(doc).map(x => x.title), ['Original', 'Changed', 'Changed', 'Changed', 'Changed'])
  assert.equal(events(doc)[4].start, '2026-01-05T12:00:00.000Z')
  assert.match(doc.toString(), /RECURRENCE-ID;RANGE=THISANDFUTURE/)
})
test('edits only occurrences in an inclusive date range', () => {
  const doc = make()
  applyScopedRecurrence(doc, { ...options, scope: 'range', from: '2026-01-02', to: '2026-01-03' })
  assert.deepEqual(events(doc).map(x => x.title), ['Original', 'Changed', 'Changed', 'Original', 'Original'])
})
test('does not silently overwrite later exceptions when editing following events', () => {
  const doc = make()
  applyScopedRecurrence(doc, { ...options, scope: 'one' })
  assert.throws(() => applyScopedRecurrence(doc, { ...options, scope: 'following' }), /existing exceptions/)
})

test('resizes selected occurrence without changing other durations', () => {
  const doc = make()
  applyScopedRecurrence(doc, { ...options, scope: 'one', start: options.originalStart, end: new Date('2026-01-02T12:30:00Z'), changes: {} })
  const exception = doc.getAllSubcomponents('vevent').find(item => item.hasProperty('recurrence-id'))
  assert.equal(new ICAL.Event(exception).endDate.toJSDate().toISOString(), '2026-01-02T12:30:00.000Z')
  assert.deepEqual(events(doc).map(x => x.title), Array(5).fill('Original'))
})
