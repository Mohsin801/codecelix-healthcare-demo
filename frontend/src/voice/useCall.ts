import { useCallback, useEffect, useRef, useState } from 'react'
import type { Language } from '../i18n'
import { oneAtATime } from '../live'
import { loadChat, type Card, type ChatHistory } from '../widget/api'
import { loadVoiceConfig, reportEnd } from './api'
import type { Phone } from './sdk'

// Counted from the moment the microphone is allowed, because the patient may take time for that.
const CONNECT_MS = 12_000
const REFRESH_MS = 1_500
// An emergency stays on the screen after the call, even when the page is loaded again.
const EMERGENCY_KEY = 'clinic-emergency-call'

/**
 * closed: no panel. connecting, live: a call. ended: it is over, the result stays on the screen.
 * noMicrophone, failed: there was no call.
 */
export type CallPhase = 'closed' | 'connecting' | 'live' | 'ended' | 'noMicrophone' | 'failed'

export interface Caption {
  speaker: 'patient' | 'assistant'
  text: string
}

interface VapiMessage {
  type?: string
  status?: string
  role?: string
  transcriptType?: string
  transcript?: string
}

const isRefused = (error: unknown) =>
  String((error as { type?: string } | undefined)?.type ?? '').startsWith('microphone-preflight')

/** One call at a time. What was said and booked comes from our own server, not from Vapi. */
export function useCall() {
  const [phase, setPhase] = useState<CallPhase>('closed')
  const [captions, setCaptions] = useState<Caption[]>([])
  const [partial, setPartial] = useState<Caption | null>(null)
  const [muted, setMuted] = useState(false)
  const [startedAt, setStartedAt] = useState<number | null>(null)
  const [maxSeconds, setMaxSeconds] = useState(0)
  const [callId, setCallId] = useState<string | null>(null)
  const [chat, setChat] = useState<ChatHistory | null>(null)

  const phone = useRef<Phone | null>(null)
  const id = useRef<string | null>(null)
  // Goes up when a call starts or ends, so that late events of the old one are ignored.
  const run = useRef(0)

  const refresh = useRef(
    oneAtATime(async () => {
      const asked = id.current
      if (!asked) return
      const saved = await loadChat(asked).catch(() => null) // null: nothing was said yet
      if (saved && id.current === asked) setChat(saved)
    }),
  )

  /** Also stops a call that is still being set up, so none goes on unseen and costs credit. */
  const finish = useCallback((next: CallPhase) => {
    run.current += 1
    void phone.current?.stop().catch(() => {})
    phone.current = null
    setPartial(null)
    setPhase(next)
    if (id.current) reportEnd(id.current)
    void refresh.current()
  }, [])

  const start = useCallback(
    async (language: Language) => {
      if (phone.current) return
      const thisRun = ++run.current
      const replaced = () => run.current !== thisRun
      id.current = null
      setPhase('connecting')
      setCaptions([])
      setPartial(null)
      setMuted(false)
      setStartedAt(null)
      setCallId(null)
      setChat(null)
      sessionStorage.removeItem(EMERGENCY_KEY)

      const config = await loadVoiceConfig()
      if (replaced()) return
      const assistant = config?.assistants[language]
      if (!config?.public_key || !assistant) return finish('failed')
      setMaxSeconds(config.max_seconds)

      let timer: ReturnType<typeof setTimeout> | undefined
      const fail = (next: CallPhase) => {
        clearTimeout(timer)
        if (!replaced()) finish(next)
      }
      const remember = (found: string | undefined) => {
        if (replaced() || !found || found === 'unknown') return
        id.current = found
        setCallId(found)
      }
      let isLive = false
      try {
        const { createPhone } = await import('./sdk')
        if (replaced()) return
        const line = createPhone(config.public_key)
        phone.current = line

        line.on('call-start-progress', (event) => {
          const { stage, status, metadata } = event as {
            stage: string
            status: string
            metadata?: { callId?: string }
          }
          if (stage !== 'web-call-creation' || replaced()) return
          if (status === 'started') timer = setTimeout(() => fail('failed'), CONNECT_MS)
          remember(metadata?.callId)
        })
        line.on('call-start', () => {
          clearTimeout(timer)
          if (replaced()) return
          isLive = true
          setStartedAt(Date.now())
          setPhase('live')
        })
        line.on('call-end', () => fail(isLive ? 'ended' : 'failed'))
        line.on('call-start-failed', (event) => {
          const { stage } = event as { stage?: string }
          fail(stage === 'microphone-preflight' ? 'noMicrophone' : 'failed')
        })
        // After a normal end the line may also report an error, so a live call has just ended.
        line.on('error', (error) =>
          fail(isLive ? 'ended' : isRefused(error) ? 'noMicrophone' : 'failed'),
        )
        line.on('message', (value) => {
          if (replaced()) return
          const message = value as VapiMessage
          if (message.type === 'status-update' && message.status === 'ended') return fail('ended')
          if (message.type !== 'transcript' || !message.transcript) return
          const speaker = message.role === 'user' ? 'patient' : 'assistant'
          const caption: Caption = { speaker, text: message.transcript }
          if (message.transcriptType !== 'final') return setPartial(caption)
          setPartial(null)
          setCaptions((all) => {
            const last = all.at(-1)
            if (last?.speaker !== speaker) return [...all, caption]
            return [...all.slice(0, -1), { speaker, text: `${last.text} ${caption.text}` }]
          })
          void refresh.current()
        })

        const call = await line.start(assistant)
        if (replaced()) return void line.stop().catch(() => {})
        if (!call) return fail('failed')
        remember(call.id)
      } catch {
        fail('failed')
      }
    },
    [finish],
  )

  // The booking card and the emergency numbers come from our server while the call goes on.
  useEffect(() => {
    if (phase !== 'live') return
    const timer = setInterval(() => void refresh.current(), REFRESH_MS)
    return () => clearInterval(timer)
  }, [phase])

  const emergency = chat?.messages.findLast(({ notice }) => notice === 'emergency') ?? null
  useEffect(() => {
    if (emergency && callId) sessionStorage.setItem(EMERGENCY_KEY, callId)
  }, [emergency, callId])
  useEffect(() => {
    const saved = sessionStorage.getItem(EMERGENCY_KEY)
    if (!saved) return
    id.current = saved
    setCallId(saved)
    setPhase('ended')
    void refresh.current()
  }, [])

  // Leaving the page ends the call.
  useEffect(() => () => void phone.current?.stop().catch(() => {}), [])

  function toggleMute() {
    phone.current?.setMuted(!muted)
    setMuted(!muted)
  }

  function close() {
    if (phase === 'connecting' || phase === 'live') finish('closed')
    sessionStorage.removeItem(EMERGENCY_KEY)
    id.current = null
    setPhase('closed')
  }

  const card: Card | null = chat?.messages.findLast((message) => message.card)?.card ?? null
  return {
    ...{ phase, captions, partial, muted, startedAt, maxSeconds, callId, chat, card, emergency },
    ...{ start, hangUp: () => finish('ended'), toggleMute, close },
  }
}

export type Call = ReturnType<typeof useCall>
