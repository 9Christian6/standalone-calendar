// Preserve elapsed duration when a changed start would otherwise invalidate the event.
export function adjustedEndForStart(previousStart, nextStart, end) {
  if (!previousStart || !nextStart || !end || nextStart < end || end <= previousStart) return null
  return new Date(nextStart.getTime() + end.getTime() - previousStart.getTime())
}
