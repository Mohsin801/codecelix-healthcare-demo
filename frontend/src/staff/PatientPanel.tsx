import type { Language } from '../i18n'
import type { ChatDetail } from './api'
import { PhoneNumber } from './PhoneNumber'
import { dayOf, timeOf, word, type WordKey } from './words'

export function PatientPanel({ chat, language }: { chat: ChatDetail | null; language: Language }) {
  if (!chat) return <aside className="hidden border-s border-line bg-white xl:block" />
  const { patient } = chat
  const rows: [WordKey, string | null | undefined][] = [
    ['name', patient.name],
    ['phone', patient.phone],
    ['nationalId', patient.national_id],
    ['insurance', patient.insurance?.[language]],
    ['policy', patient.insurance_number],
    ['symptoms', patient.symptoms],
    ['duration', patient.duration?.[language]],
    ['age', patient.age?.[language]],
    ['department', patient.specialty?.[language]],
    ['branch', patient.branch?.[language]],
  ]
  const known = rows.filter(([, value]) => value)
  // These always read from left to right, also in Arabic.
  const isNumber = (key: WordKey) => ['nationalId', 'policy'].includes(key)
  return (
    <aside
      aria-label={word('details', language)}
      className="hidden overflow-y-auto border-s border-line bg-white px-4 py-3 text-sm xl:block"
    >
      <h2 className="font-semibold">{word('details', language)}</h2>
      <dl className="mt-1 divide-y divide-line">
        {known.map(([key, value]) => (
          <div key={key} className="flex justify-between gap-3 py-1.5">
            <dt className="shrink-0 text-ink-soft">{word(key, language)}</dt>
            <dd className="min-w-0 text-end font-medium break-words">
              {key === 'phone' ? (
                <PhoneNumber key={chat.session_id} phone={value!} language={language} />
              ) : (
                <bdi dir={isNumber(key) ? 'ltr' : 'auto'}>{value}</bdi>
              )}
            </dd>
          </div>
        ))}
        <div className="flex justify-between gap-3 py-1.5">
          <dt className="text-ink-soft">{word('language', language)}</dt>
          <dd className="font-medium">{word(chat.language, language)}</dd>
        </div>
      </dl>
      {known.length === 0 && (
        <p className="mt-2 text-ink-soft">{word('nothingYet', language)}</p>
      )}
      {chat.appointments.length > 0 && (
        <>
          <h3 className="mt-4 font-semibold">{word('bookedHere', language)}</h3>
          <ul className="mt-1 space-y-2">
            {chat.appointments.map(({ booking_reference, slot }) => (
              <li key={booking_reference} className="rounded-xl border border-line bg-brand-50 p-2.5">
                <strong dir="ltr" className="block font-semibold">
                  {booking_reference}
                </strong>
                <span className="block">
                  {dayOf(slot.start_at, language, slot.timezone)}
                  {language === 'ar' ? '، ' : ', '}
                  {timeOf(slot.start_at, language, slot.timezone)}
                </span>
                <span className="block text-ink-soft">{slot[`doctor_name_${language}`]}</span>
                <span className="block text-ink-soft">{slot[`branch_name_${language}`]}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </aside>
  )
}
