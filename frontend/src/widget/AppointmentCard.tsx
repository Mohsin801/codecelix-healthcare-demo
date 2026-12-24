import { useState, type ReactNode } from 'react'
import { text, type Language, type TextKey } from '../i18n'
import { Icon } from '../icons'
import type { Card } from './api'

/** The appointment: a summary to confirm, or the finished booking with its reference. */
export function AppointmentCard({ card, language }: { card: Card; language: Language }) {
  const booked = card.kind === 'booking'
  const words = card[language]
  return (
    <article className="overflow-hidden rounded-2xl border border-line bg-white shadow-card">
      {booked ? (
        <header className="bg-brand-600 px-4 py-4 text-white">
          <p className="flex items-center gap-2 font-semibold">
            <span className="grid size-6 place-items-center rounded-full bg-white text-brand-600">
              <Icon name="check" className="size-4" strokeWidth={2.6} />
            </span>
            {text('booked', language)}
          </p>
          <Reference value={card.reference!} language={language} />
        </header>
      ) : (
        <h3 className="border-b border-line bg-brand-50 px-4 py-3 font-semibold text-brand-900">
          {text('checkDetails', language)}
        </h3>
      )}

      <dl className="divide-y divide-line px-4 text-sm">
        <Row label="time" language={language}>
          <strong className="font-semibold">{words.time}</strong>
        </Row>
        <Row label="doctor" language={language}>
          {words.doctor}
        </Row>
        <Row label="branch" language={language}>
          {words.branch}
        </Row>
        <Row label="patient" language={language}>
          <bdi>{card.name}</bdi>
        </Row>
        <Row label="phone" language={language}>
          <bdi dir="ltr">{card.phone}</bdi>
        </Row>
        {card.national_id && (
          <Row label="nationalId" language={language} demo>
            <bdi dir="ltr">{card.national_id}</bdi>
          </Row>
        )}
        <Row label="insurance" language={language} demo={words.insurance.includes('•')}>
          <bdi>{words.insurance}</bdi>
        </Row>
      </dl>

      {booked && (
        <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-line bg-sand px-4 py-3 text-sm">
          <span>{text('arriveEarly', language)}</span>
          {card.map_url && (
            <a
              href={card.map_url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex min-h-11 items-center gap-1.5 font-semibold text-brand-700 underline underline-offset-4"
            >
              <Icon name="pin" />
              {text('openMap', language)}
            </a>
          )}
        </footer>
      )}
    </article>
  )
}

function Row(props: { label: TextKey; language: Language; demo?: boolean; children: ReactNode }) {
  return (
    <div className="flex justify-between gap-4 py-2.5">
      <dt className="shrink-0 text-ink-soft">{text(props.label, props.language)}</dt>
      <dd className="text-end">
        {props.children}
        {props.demo && (
          <span className="block text-xs text-amber-800">{text('demoCheck', props.language)}</span>
        )}
      </dd>
    </div>
  )
}

function Reference({ value, language }: { value: string; language: Language }) {
  const [copied, setCopied] = useState(false)

  async function copy() {
    await navigator.clipboard.writeText(value)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  return (
    <div className="mt-3 flex items-end justify-between gap-3">
      <div>
        <p className="text-xs text-brand-100">{text('reference', language)}</p>
        <p dir="ltr" className="text-2xl font-bold tracking-wide" data-testid="reference">
          {value}
        </p>
      </div>
      <button
        type="button"
        onClick={copy}
        className="flex min-h-11 items-center gap-1.5 rounded-xl bg-white/15 px-3 text-sm font-medium hover:bg-white/25"
      >
        <Icon name={copied ? 'check' : 'copy'} className="size-4" />
        <span aria-live="polite">{text(copied ? 'copied' : 'copy', language)}</span>
      </button>
    </div>
  )
}
