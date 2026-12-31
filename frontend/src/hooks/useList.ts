import { useCallback, useEffect, useState } from 'react'
import { client } from '../services/client'
import { useAssistant } from './useAssistant'

/** Loads a list from the backend, again on reconnect and whenever `key` changes. */
export function useList<T>(method: string, key: unknown = 0) {
  const online = useAssistant((s) => s.online)
  const [items, setItems] = useState<T[] | null>(null)
  const reload = useCallback(() => client.call<T[]>(method).then(setItems).catch(() => {}), [method])
  useEffect(() => {
    if (online) void reload()
  }, [online, key, reload])
  return { items, reload }
}
