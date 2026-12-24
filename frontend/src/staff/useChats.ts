import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { listen, oneAtATime } from '../live'
import { ApiError, EVENTS_URL, getChat, getChats, type ChatDetail, type ChatList } from './api'

const EMPTY: ChatList = { open: [], ended: [], whatsapp_problem: null, tunnel_down: false }

/** The chat list and the open chat, kept up to date by live signals. */
export function useChats(onLoggedOut: () => void) {
  const [list, setList] = useState<ChatList>(EMPTY)
  const [detail, setDetail] = useState<ChatDetail | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [online, setOnline] = useState(true)
  const [updates, setUpdates] = useState(0) // so that the appointment list refreshes as well
  const selectedRef = useRef<string | null>(null)

  const refresh = useMemo(
    () =>
      oneAtATime(async () => {
        const id = selectedRef.current
        try {
          const [chats, chat] = await Promise.all([getChats(), id ? getChat(id) : null])
          setList(chats)
          if (selectedRef.current === id) setDetail(chat)
          setOnline(true)
          setUpdates((count) => count + 1)
        } catch (error) {
          if (error instanceof ApiError && error.status === 401) onLoggedOut()
          else setOnline(false)
        }
      }),
    [onLoggedOut],
  )

  useEffect(
    () =>
      listen(
        EVENTS_URL,
        () => void refresh(),
        () => {
          setOnline(false)
          void refresh() // also finds out whether the login has ended
        },
      ),
    [refresh],
  )

  const select = useCallback(
    (id: string) => {
      if (selectedRef.current === id) return
      selectedRef.current = id
      setSelected(id)
      setDetail(null)
      void refresh()
    },
    [refresh],
  )

  return { list, detail, selected, online, updates, refresh, select }
}
