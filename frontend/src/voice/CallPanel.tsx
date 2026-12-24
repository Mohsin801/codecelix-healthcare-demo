import { useEffect, useRef, useState } from 'react'
import { directionOf, text, type Language, type TextKey } from '../i18n'
import { Icon } from '../icons'
import { AppointmentCard } from '../widget/AppointmentCard'
import { ambulanceFor } from '../widget/ambulance'
import { EmergencyPanel } from '../widget/StatusPanels'
import type { Call, Caption } from './useCall'

interface Props {
  call: Call
  language: Language
  /** Opens the chat. With an id it goes on with what was said in this call. */
  onChat: (callId: string | null) => void
}

/** The call window. It stays open after the call, so the booking or the emergency can be read. */
export function CallPanel({ call, language, onChat }: Props) {
  const { phase, emergency } = call
  const t = (key: TextKey) => text(key, language)
  const main = useRef<HTMLDivElement>(null)
  useEffect(() => main.current?.focus(), [phase])
  const list = useRef<HTMLDivElement>(null)
  useEffect(() => {
    list.current?.scrollTo({ top: list.current.scrollHeight })
  }, [call.captions, call.partial, call.card])
  // The reference is at the top of the card, and it matters more than the last words.
  const cardBox = useRef<HTMLDivElement>(null)
  const booked = call.card?.kind === 'booking'
  useEffect(() => {
    if (booked && list.current && cardBox.current) {
      list.current.scrollTo({ top: cardBox.current.offsetTop - list.current.offsetTop - 12 })
    }
  }, [booked, call.captions, call.partial, phase])

  if (phase === 'closed') return null
  const active = phase === 'connecting' || phase === 'live'
  const broken = phase === 'failed' || phase === 'noMicrophone'
  const talked = call.chat !== null || call.captions.some(({ speaker }) => speaker === 'patient')
  const handedOff = call.chat?.state === 'HUMAN_HANDOFF'
  const title: TextKey = emergency
    ? 'emergencyTitle'
    : phase === 'connecting'
      ? 'callConnecting'
      : phase === 'live'
        ? 'callLive'
        : phase === 'ended'
          ? 'callEnded'
          : phase === 'noMicrophone'
            ? 'noMicrophoneTitle'
            : 'callFailedTitle'

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-ink/50 sm:items-center sm:p-5">
      <div
        ref={main}
        role="dialog"
        aria-modal="true"
        aria-label={t('callTitle')}
        tabIndex={-1}
        dir={directionOf(language)}
        className="flex max-h-dvh w-full max-w-md animate-rise flex-col overflow-hidden rounded-t-3xl bg-white shadow-panel outline-none sm:max-h-[calc(100dvh-2.5rem)] sm:rounded-3xl"
      >
        <header
          className={`flex items-center gap-3 px-4 py-3 text-white ${emergency ? 'bg-red-800' : 'bg-brand-600'}`}
        >
          <span className="grid size-10 shrink-0 place-items-center rounded-full bg-white/15">
            <Icon name="phone" />
          </span>
          <div className="min-w-0 flex-1">
            <h2 className="font-semibold">{t('callTitle')}</h2>
            <p className="text-sm text-white/90" aria-live="polite" data-testid="call-status">
              {t(title)}
            </p>
          </div>
          {phase === 'live' && call.startedAt && (
            <Clock from={call.startedAt} max={call.maxSeconds} language={language} />
          )}
          {!active && (
            <button
              type="button"
              onClick={call.close}
              aria-label={t('closeCall')}
              title={t('closeCall')}
              className="grid size-11 place-items-center rounded-xl hover:bg-white/15"
            >
              <Icon name="close" />
            </button>
          )}
        </header>

        {emergency && <EmergencyPanel country={emergency.country} language={language} />}

        <div ref={list} className="min-h-0 flex-1 space-y-3 overflow-y-auto px-4 py-4">
          {broken && <Broken phase={phase} language={language} />}
          {phase === 'connecting' && <p className="text-ink-soft">{t('allowMicrophone')}</p>}
          {phase === 'live' && !call.captions.length && !call.partial && (
            <p className="text-ink-soft">{t('listen')}</p>
          )}
          {call.captions.map((caption, index) => (
            <Words key={index} caption={caption} language={language} />
          ))}
          {call.partial && <Words caption={call.partial} language={language} faint />}
          {call.card && (
            <div ref={cardBox}>
              <AppointmentCard card={call.card} language={language} />
            </div>
          )}
          {phase === 'ended' && handedOff && !emergency && (
            <p role="status" className="rounded-2xl bg-brand-50 px-4 py-3 font-medium">
              {t('callHandoff')}
            </p>
          )}
        </div>

        <footer className="space-y-3 border-t border-line px-4 py-4">
          {active ? (
            <div className="flex gap-3">
              {phase === 'live' && (
                <button
                  type="button"
                  onClick={call.toggleMute}
                  aria-pressed={call.muted}
                  className="min-h-13 flex-1 rounded-2xl border border-line font-semibold text-brand-700 hover:bg-brand-50"
                >
                  {t(call.muted ? 'unmute' : 'mute')}
                </button>
              )}
              <button
                type="button"
                onClick={phase === 'live' ? call.hangUp : call.close}
                className="min-h-13 flex-1 rounded-2xl bg-red-700 font-semibold text-white hover:bg-red-800"
              >
                {t(phase === 'live' ? 'hangUp' : 'cancelCall')}
              </button>
            </div>
          ) : (
            <button
              type="button"
              onClick={() => onChat(talked ? call.callId : null)}
              className="flex min-h-13 w-full items-center justify-center gap-2.5 rounded-2xl bg-brand-600 font-semibold text-white hover:bg-brand-700"
            >
              <Icon name="chat" />
              {t(talked ? 'continueInChat' : 'startChat')}
            </button>
          )}
          <p className="text-center text-xs text-ink-soft">{t('callPrivacy')}</p>
        </footer>
      </div>
    </div>
  )
}

function Words(props: { caption: Caption; language: Language; faint?: boolean }) {
  const { caption, language, faint } = props
  const patient = caption.speaker === 'patient'
  return (
    <p
      className={`w-fit max-w-[85%] rounded-2xl px-3.5 py-2.5 leading-relaxed ${patient ? 'ms-auto bg-brand-600 text-white' : 'bg-sand'} ${faint ? 'opacity-70' : ''}`}
    >
      <span className="sr-only">{text(patient ? 'you' : 'assistant', language)}: </span>
      <bdi>{caption.text}</bdi>
    </p>
  )
}

function Broken({ phase, language }: { phase: Call['phase']; language: Language }) {
  return (
    <div role="alert" className="space-y-3">
      <p>{text(phase === 'noMicrophone' ? 'noMicrophoneText' : 'callFailedText', language)}</p>
      <p className="text-sm text-ink-soft">
        {text('urgent', language)}{' '}
        {ambulanceFor(null).map((item) => (
          <a key={item.number} href={`tel:${item.number}`} className="me-3 font-semibold underline">
            {item.country[language]} <bdi dir="ltr">{item.number}</bdi>
          </a>
        ))}
      </p>
    </div>
  )
}

const clock = (seconds: number) =>
  `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`

function Clock({ from, max, language }: { from: number; max: number; language: Language }) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])
  const seconds = Math.min(max, Math.max(0, (now - from) / 1000))
  return (
    <span
      role="timer"
      dir="ltr"
      aria-label={text('callTime', language)}
      className={`rounded-lg px-2 py-1 text-sm font-semibold tabular-nums ${max - seconds <= 30 ? 'bg-amber-100 text-amber-900' : ''}`}
    >
      {clock(seconds)} / {clock(max)}
    </span>
  )
}
