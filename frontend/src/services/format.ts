export function bytes(value: number) {
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let unit = 0
  while (value >= 1000 && unit < units.length - 1) {
    value /= 1024
    unit++
  }
  return `${value < 10 && unit > 0 ? value.toFixed(1) : Math.round(value)} ${units[unit]}`
}

export function ago(seconds: number, now = Date.now() / 1000) {
  const gap = now - seconds
  if (gap < 45) return 'Just now'
  if (gap < 3600) return `${Math.max(1, Math.round(gap / 60))} min ago`
  if (gap < 86400) return `${Math.round(gap / 3600)} h ago`
  if (gap < 7 * 86400) return `${Math.round(gap / 86400)} d ago`
  return new Date(seconds * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
}

export function dateTime(seconds: number) {
  return new Date(seconds * 1000).toLocaleString(undefined, {
    weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit',
  })
}

/** Turns a key press into the shortcut format Electron understands, or null if it isn't a full one yet. */
export function shortcutFrom(event: Pick<KeyboardEvent, 'ctrlKey' | 'altKey' | 'shiftKey' | 'metaKey' | 'code'>) {
  const keys = [event.ctrlKey && 'Control', event.altKey && 'Alt', event.shiftKey && 'Shift', event.metaKey && 'Super']
    .filter(Boolean) as string[]
  const match = /^(?:Key([A-Z])|Digit(\d)|(F\d{1,2})|(Space))$/.exec(event.code)
  const key = match?.slice(1).find(Boolean)
  if (!key || (!keys.some((k) => k !== 'Shift') && !/^F\d/.test(key))) return null
  return [...keys, key].join('+')
}
