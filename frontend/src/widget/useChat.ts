import { useCallback, useEffect, useRef, useState } from 'react'
import { text, type Language } from '../i18n'
import { listen, oneAtATime } from '../live'
import {
  chatEventsUrl,
  loadChat,
  Offline,
  sendMessage,
  type Card,
  type ChatAnswer,
  type ChatHistory,
  type ChatStatus,
  type HistoryMessage,
  type Notice,
  type Option,
  type Outgoing,
  type Step,
} from './api'

const SESSION_KEY = 'clinic-chat'
const SLOW_AFTER_MS = 3_000
const RECONNECT_MS = 3_000
const CHECKS_FOR_LATE_ANSWER = 3
const CHECK_AGAIN_MS = 1_500

export interface UiMessage {
  key: string
  sender: 'patient' | 'ai' | 'staff'
  text: string
  options: Option[]
  notice: Notice | null
  card: Card | null
  country: string | null
}

/**
 * ready: waiting for the patient. sending, slow: waiting for an answer.
 * failed: no answer came, the patient can retry. offline: reconnecting by itself.
 */
export type Connection = 'ready' | 'sending' | 'slow' | 'failed' | 'offline'

interface Status {
  state: ChatStatus['state']
  step: Step | null
  holdUntil: number | null // clock time in ms; in the past means that the hold has ended
  staffJoined: boolean
}

const NEW_CHAT: Status = { state: 'AI_ACTIVE', step: null, holdUntil: null, staffJoined: false }
const NO_EXTRAS = { options: [], notice: null, card: null, country: null }

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

const statusOf = (chat: ChatStatus): Status => ({
  state: chat.state,
  step: chat.step,
  holdUntil: chat.hold_seconds === null ? null : Date.now() + chat.hold_seconds * 1000,
  staffJoined: chat.staff_joined,
})

const countPatientMessages = (chat: ChatHistory | null) =>
  chat?.messages.filter((message) => message.sender === 'patient').length ?? 0

/** Keeps the bubbles that are already on the screen, so nothing blinks or scrolls without reason. */
function mergeSaved(shown: UiMessage[], saved: HistoryMessage[]): UiMessage[] {
  const isShown = (message: HistoryMessage, index: number) =>
    shown[index]?.sender === message.sender && shown[index].text === message.text
  if (shown.length === saved.length && saved.every(isShown)) return shown
  return saved.map((message, index) =>
    isShown(message, index) ? shown[index] : { ...message, key: `saved-${message.id}` },
  )
}

/** Staff do not have to answer, so during a handoff a saved message is enough. */
const isAnswered = (chat: ChatHistory | null) =>
  chat?.state !== 'AI_ACTIVE' || chat.messages.at(-1)?.sender !== 'patient'

/** Shows the ID the way the server saves it, so it looks the same after a refresh. */
export function maskNumber(value: string): string {
  let toHide = (value.match(/\p{Nd}/gu)?.length ?? 0) - 4
  return value.replace(/\p{Nd}/gu, (digit) => (toHide-- > 0 ? '•' : digit))
}

/** The chat with the server. Its language is also the language of the page. */
export function useChat(firstLanguage: () => Language) {
  const [language, setLanguage] = useState(firstLanguage)
  const [messages, setMessages] = useState<UiMessage[]>([])
  const [status, setStatus] = useState<Status>(NEW_CHAT)
  const [connection, setConnection] = useState<Connection>(() =>
    sessionStorage.getItem(SESSION_KEY) ? 'sending' : 'ready',
  )

  const sessionId = useRef<string | null>(sessionStorage.getItem(SESSION_KEY))
  const pending = useRef<Outgoing | null>(null)
  const languageRef = useRef(language)
  // The patient pressed the language button, and the server still has to repeat its question.
  const askAgain = useRef(false)
  // How many patient messages the server has. A higher number in its history means that it did
  // receive the message we are unsure about, so it must not be sent again.
  const received = useRef(0)
  // Goes up when a chat is replaced, so that late answers of the old one are ignored.
  const run = useRef(0)

  const changeLanguage = useCallback((next: Language) => {
    languageRef.current = next
    setLanguage(next)
  }, [])

  const showHistory = useCallback(
    (chat: ChatHistory) => {
      received.current = countPatientMessages(chat)
      setMessages((shown) => mergeSaved(shown, chat.messages))
      setStatus(statusOf(chat))
      if (!askAgain.current) changeLanguage(chat.language)
    },
    [changeLanguage],
  )

  const showAnswer = useCallback(
    (answer: ChatAnswer) => {
      const { reply, options, notice, card, country } = answer
      if (reply !== null) {
        const message = { options, notice, card, country, sender: 'ai' as const, text: reply }
        setMessages((all) => [...all, { ...message, key: crypto.randomUUID() }])
      }
      setStatus(statusOf(answer))
      if (!askAgain.current) changeLanguage(answer.language)
    },
    [changeLanguage],
  )

  const forgetSession = () => {
    sessionStorage.removeItem(SESSION_KEY)
    sessionId.current = null
  }

  /**
   * Sends the pending message. When it is unclear whether the server got it, the saved chat is
   * read first, so a message is never sent twice. Without a pending message it only loads the chat.
   */
  const deliver = useCallback(
    async (firstTime: boolean) => {
      const thisRun = ++run.current
      const replaced = () => run.current !== thisRun
      const id = sessionId.current!
      let checkFirst = !firstTime
      let mayResend = true
      let checksLeft = CHECKS_FOR_LATE_ANSWER

      setConnection('sending')
      const slow = setTimeout(() => !replaced() && setConnection('slow'), SLOW_AFTER_MS)
      try {
        while (true) {
          try {
            if (checkFirst) {
              const chat = await loadChat(id)
              if (replaced()) return
              const saved = countPatientMessages(chat)
              const isNew = saved > received.current
              if (!pending.current || (isNew && isAnswered(chat))) {
                pending.current = null
                if (chat) showHistory(chat)
                else forgetSession()
                return setConnection('ready')
              }
              if (isNew && checksLeft-- > 0) {
                await wait(CHECK_AGAIN_MS) // the server is still working on it
                if (replaced()) return
                continue
              }
              if (isNew) received.current = saved // it stopped halfway, so a retry may send again
              if (isNew || !mayResend) return setConnection('failed')
            }
            const answer = await sendMessage(id, pending.current!, languageRef.current)
            if (replaced()) return
            pending.current = null
            received.current += 1
            showAnswer(answer)
            return setConnection('ready')
          } catch (error) {
            if (replaced()) return
            checkFirst = true
            mayResend = error instanceof Offline
            if (mayResend) {
              clearTimeout(slow)
              setConnection('offline')
              await wait(RECONNECT_MS)
              if (replaced()) return
            }
          }
        }
      } finally {
        clearTimeout(slow)
      }
    },
    [showAnswer, showHistory],
  )

  // After a page refresh, ask the server for the chat.
  useEffect(() => {
    if (!sessionId.current) return
    void deliver(false)
    return () => {
      run.current += 1
    }
  }, [deliver])

  // While staff have the chat, their messages arrive live. The connection is open only then.
  const missedSignal = useRef(false)
  const refresh = useRef<(() => Promise<void>) | null>(null)
  const { state } = status
  useEffect(() => {
    const id = sessionId.current
    if (state !== 'HUMAN_HANDOFF' || !id) return
    let stopped = false
    refresh.current = oneAtATime(async () => {
      // The saved chat may not have the message that is being sent, so its bubble would vanish.
      missedSignal.current = pending.current !== null
      if (missedSignal.current) return
      const thisRun = run.current
      const chat = await loadChat(id).catch(() => null) // the next signal tries again
      if (stopped || !chat) return
      if (run.current !== thisRun) missedSignal.current = true
      else showHistory(chat)
    })
    const stop = listen(chatEventsUrl(id), () => void refresh.current?.())
    return () => {
      stopped = true
      refresh.current = null
      stop()
    }
  }, [state, showHistory])

  useEffect(() => {
    if (connection === 'ready' && missedSignal.current) void refresh.current?.()
  }, [connection])

  // After a failure the patient may also type something new, such as an emergency.
  const busy = connection !== 'ready' && connection !== 'failed'

  function send(message: Outgoing, shownText: string) {
    if (busy) return
    if (!sessionId.current) {
      sessionId.current = crypto.randomUUID()
      sessionStorage.setItem(SESSION_KEY, sessionId.current)
    }
    const secret = status.step === 'national_id' || status.step === 'insurance_number'
    const shown = secret && message.text ? maskNumber(shownText) : shownText
    const extras = { ...NO_EXTRAS, key: crypto.randomUUID() }
    const bubble = { ...extras, sender: 'patient' as const, text: shown }
    setMessages((all) => [...all, bubble])
    pending.current = message
    void deliver(true)
  }

  function retry() {
    void deliver(false)
  }

  function startNewChat() {
    run.current += 1
    forgetSession()
    pending.current = null
    received.current = 0
    askAgain.current = false
    setMessages([])
    setStatus(NEW_CHAT)
    setConnection('ready')
  }

  /** Goes on with a chat that began as a voice call. */
  function continueChat(id: string) {
    startNewChat()
    sessionId.current = id
    sessionStorage.setItem(SESSION_KEY, id)
    void deliver(false)
  }

  /** Changes every fixed word at once. The open question follows as soon as the server is free. */
  function switchLanguage(next: Language) {
    if (next === languageRef.current) return
    askAgain.current = sessionId.current !== null
    changeLanguage(next)
  }

  useEffect(() => {
    if (!askAgain.current || connection !== 'ready') return
    askAgain.current = false
    if (sessionId.current) send({ choice: 'action:language' }, text('continueIn', language))
  })

  return {
    ...{ language, messages, connection, busy, ...status },
    ...{ send, retry, startNewChat, continueChat, switchLanguage },
  }
}

export type Chat = ReturnType<typeof useChat>
