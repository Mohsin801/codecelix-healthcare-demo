import { useEffect, useState } from 'react'
import { text, type Language, type TextKey } from '../i18n'
import { Icon } from '../icons'
import { ambulanceFor } from './ambulance'
import type { Step } from './api'

const HOLD_SECONDS = 5 * 60

const STAGES: { label: TextKey; steps: Step[] }[] = [
  { label: 'stageReason', steps: ['symptom', 'duration', 'age'] },
  { label: 'stageDepartment', steps: ['specialty', 'branch'] },
  { label: 'stageTime', steps: ['day', 'time'] },
  {
    label: 'stageDetails',
    steps: ['name', 'phone', 'national_id', 'insurance', 'insurance_number'],
  },
  { label: 'stageConfirm', steps: ['confirm'] },
]

export function Progress({ step, language }: { step: Step; language: Language }) {
  const now = STAGES.findIndex((stage) => stage.steps.includes(step))
  return (
    <ol className="flex gap-1.5 border-b border-line bg-white px-4 py-2.5">
      {STAGES.map((stage, index) => (
        <li
          key={stage.label}
          aria-current={index === now ? 'step' : undefined}
          className={`flex-1 text-center text-xs ${index === now ? 'font-semibold text-brand-700' : 'text-ink-soft'}`}
        >
          <span
            className={`mb-1.5 block h-1 rounded-full ${index <= now ? 'bg-brand-500' : 'bg-line'}`}
          />
          {text(stage.label, language)}
        </li>
      ))}
    </ol>
  )
}

/** Seconds until the hold ends, updated every second. 0 means that it has ended. */
export function useSecondsLeft(holdUntil: number | null): number | null {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    if (holdUntil === null) return
    setNow(Date.now())
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [holdUntil])
  return holdUntil === null ? null : Math.max(0, Math.ceil((holdUntil - now) / 1000))
}

export function HoldTimer({ seconds, language }: { seconds: number; language: Language }) {
  const hurry = seconds <= 60
  const shown = Math.min(seconds, HOLD_SECONDS)
  const clock = `${Math.floor(shown / 60)}:${String(shown % 60).padStart(2, '0')}`
  return (
    <div
      className={`relative flex items-center justify-between px-4 py-2 text-sm font-medium ${hurry ? 'bg-amber-100 text-amber-900' : 'bg-brand-50 text-brand-900'}`}
    >
      <span className="flex items-center gap-2">
        <Icon name="clock" className="size-4" />
        {text('held', language)}
      </span>
      <span role="timer" dir="ltr" className="font-semibold tabular-nums">
        {clock}
      </span>
      <span
        className={`absolute start-0 bottom-0 h-0.5 ${hurry ? 'bg-amber-500' : 'bg-brand-500'}`}
        style={{ width: `${(shown / HOLD_SECONDS) * 100}%` }}
      />
    </div>
  )
}

export function EmergencyPanel(props: { country: string | null; language: Language }) {
  const { country, language } = props
  return (
    <section role="alert" className="bg-red-700 px-4 pt-3 pb-4 text-white">
      <h2 className="flex items-center gap-2 text-xl font-bold">
        <Icon name="alert" className="size-6" />
        {text('emergencyTitle', language)}
      </h2>
      <p className="mt-1 text-sm text-red-50">{text('emergencyText', language)}</p>
      <div className="mt-3 grid auto-cols-fr grid-flow-col gap-2">
        {ambulanceFor(country).map((item) => (
          <a
            key={item.number}
            href={`tel:${item.number}`}
            aria-label={`${text('call', language)} ${item.number}, ${item.country[language]}`}
            className="flex flex-col items-center rounded-2xl bg-white px-2 py-3 text-red-800 hover:bg-red-50"
          >
            <span dir="ltr" className="flex items-center gap-1.5 text-2xl font-bold">
              <Icon name="phone" />
              {item.number}
            </span>
            <span className="text-sm">{item.country[language]}</span>
          </a>
        ))}
      </div>
    </section>
  )
}

export function HandoffPanel(props: { language: Language; staffJoined: boolean }) {
  const { language, staffJoined } = props
  return (
    <section role="status" className="flex gap-3 border-b border-line bg-brand-50 px-4 py-3">
      <span className="grid size-10 shrink-0 place-items-center rounded-full bg-brand-600 text-white">
        <Icon name="person" />
      </span>
      <div className="text-sm">
        <h2 className="font-semibold text-brand-900">
          {text(staffJoined ? 'staffJoinedTitle' : 'handoffTitle', language)}
        </h2>
        <p className="text-ink-soft">
          {text(staffJoined ? 'staffJoinedText' : 'handoffText', language)}
        </p>
      </div>
    </section>
  )
}

const BOX = 'animate-rise rounded-2xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950'
const FILLED = 'min-h-11 rounded-xl bg-brand-600 px-4 font-medium text-white hover:bg-brand-700'
const OUTLINE =
  'min-h-11 rounded-xl border border-brand-200 bg-white px-4 font-medium text-brand-700 hover:bg-brand-50'

export function ExpiredPanel(props: {
  language: Language
  onRenew: () => void
  onOther: () => void
}) {
  const { language } = props
  return (
    <section role="alert" className={BOX}>
      <h2 className="flex items-center gap-2 text-base font-semibold">
        <Icon name="clock" />
        {text('expiredTitle', language)}
      </h2>
      <p className="mt-1">{text('expiredText', language)}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <button type="button" onClick={props.onRenew} className={FILLED}>
          {text('renew', language)}
        </button>
        <button type="button" onClick={props.onOther} className={OUTLINE}>
          {text('otherTime', language)}
        </button>
      </div>
    </section>
  )
}

export function FailedPanel({ language, onRetry }: { language: Language; onRetry: () => void }) {
  return (
    <section role="alert" className={BOX}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-semibold">{text('failed', language)}</span>
        <button type="button" onClick={onRetry} className={FILLED}>
          {text('retry', language)}
        </button>
      </div>
      <UrgentNumbers language={language} />
    </section>
  )
}

export function OfflinePanel({ language }: { language: Language }) {
  return (
    <section role="alert" className={BOX}>
      <h2 className="flex items-center gap-2 text-base font-semibold">
        <Icon name="offline" />
        {text('offlineTitle', language)}
      </h2>
      <p className="mt-1">{text('offlineText', language)}</p>
      <UrgentNumbers language={language} />
    </section>
  )
}

/** The emergency check runs on the server, so without it these numbers must be on the screen. */
function UrgentNumbers({ language }: { language: Language }) {
  return (
    <p className="mt-3 border-t border-amber-200 pt-3">
      {text('urgent', language)}{' '}
      {ambulanceFor(null).map((item) => (
        <a
          key={item.number}
          href={`tel:${item.number}`}
          className="me-3 inline-block py-1 font-semibold text-red-700 underline underline-offset-4"
        >
          {item.country[language]} <bdi>{item.number}</bdi>
        </a>
      ))}
    </p>
  )
}
