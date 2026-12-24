import { useEffect, useState } from 'react'
import type { Language } from '../i18n'
import { getAppointments, getReminders } from './api'
import type { Appointment, Reminder, Reminders } from './api'
import { PhoneNumber } from './PhoneNumber'
import { dayOf, reasonOf, timeOf, word, type WordKey } from './words'

const COLUMNS: WordKey[] = [
  ...(['time', 'patient', 'phone', 'doctor', 'department', 'branch'] as const),
  ...(['reference', 'status', 'reminders'] as const),
]

const dayKey = ({ slot }: Appointment) => slot.start_local.slice(0, 10)

/** Is it already this day at the branch? */
const isToday = ({ slot }: Appointment) =>
  slot.start_local.slice(0, 10) ===
  new Intl.DateTimeFormat('en-CA', { timeZone: slot.timezone }).format(new Date())

export function Appointments({ language, updates }: { language: Language; updates: number }) {
  const [items, setItems] = useState<Appointment[] | null>(null)
  const [reminders, setReminders] = useState<Reminders | null>(null)

  useEffect(() => {
    let stopped = false
    // A problem already shows in the bar at the top, and the next update tries again.
    getAppointments().then((found) => !stopped && setItems(found), () => {})
    getReminders().then((found) => !stopped && setReminders(found), () => {})
    return () => {
      stopped = true
    }
  }, [updates])

  const days = Map.groupBy(items ?? [], dayKey)
  return (
    <main className="min-h-0 flex-1 overflow-y-auto px-4 pb-6">
      <p className="py-2 text-sm text-ink-soft">
        {word('localTimes', language)}
        {reminders?.demo_mode && <> · {word('remindersDemo', language)}</>}
      </p>
      {reminders && !reminders.n8n_is_running && (
        <p role="status" className="mb-2 rounded-xl bg-amber-100 px-3 py-2 text-sm font-medium">
          {word('n8nQuiet', language)}
        </p>
      )}
      {items?.length === 0 && (
        <p className="py-10 text-center font-medium">{word('noAppointments', language)}</p>
      )}
      {items && items.length > 0 && (
        <table className="w-full overflow-hidden rounded-2xl bg-white text-sm shadow-card">
          <thead className="sticky top-0 bg-brand-100 text-brand-900">
            <tr>
              {COLUMNS.map((column) => (
                <th key={column} scope="col" className="px-3 py-2 text-start font-semibold">
                  {word(column, language)}
                </th>
              ))}
            </tr>
          </thead>
          {[...days.entries()]
            .sort(([a], [b]) => a.localeCompare(b))
            .map(([day, rows]) => (
              <tbody key={day} className="divide-y divide-line">
                <tr className="bg-sand">
                  <th colSpan={COLUMNS.length} scope="rowgroup" className="px-3 py-1.5 text-start">
                    {isToday(rows[0]) && `${word('today', language)} · `}
                    {dayOf(rows[0].slot.start_at, language, rows[0].slot.timezone)}
                  </th>
                </tr>
                {rows.map((item) => (
                  <Row
                    key={item.booking_reference}
                    item={item}
                    // Until the answer is here, the cell stays empty.
                    reminders={reminders && (reminders.appointments[item.booking_reference] ?? [])}
                    language={language}
                  />
                ))}
              </tbody>
            ))}
        </table>
      )}
    </main>
  )
}

interface RowProps {
  item: Appointment
  reminders: Reminder[] | null
  language: Language
}

function Row({ item, reminders, language }: RowProps) {
  const { slot } = item
  const cell = 'px-3 py-2'
  return (
    <tr>
      <td className={`${cell} font-semibold whitespace-nowrap`}>
        {timeOf(slot.start_at, language, slot.timezone)}
      </td>
      <td className={cell}>
        <bdi>{item.patient_name}</bdi>
      </td>
      <td className={`${cell} whitespace-nowrap`}>
        <PhoneNumber phone={item.phone} language={language} />
      </td>
      <td className={cell}>{slot[`doctor_name_${language}`]}</td>
      <td className={cell}>{item[`specialty_name_${language}`]}</td>
      <td className={cell}>{slot[`branch_name_${language}`]}</td>
      <td className={`${cell} whitespace-nowrap`}>
        <bdi dir="ltr">{item.booking_reference}</bdi>
      </td>
      <td className={`${cell} ${item.status === 'confirmed' ? 'font-semibold text-brand-700' : ''}`}>
        {word(item.status, language)}
      </td>
      <td className={cell}>
        {reminders?.length === 0 && (
          <span className="text-ink-soft">{word('noReminders', language)}</span>
        )}
        {reminders?.map((reminder) => (
          <div key={reminder.kind}>
            <strong className="font-semibold">{word(`reminder_${reminder.kind}`, language)}</strong>:{' '}
            {reminderState(reminder, language, slot.timezone)}
          </div>
        ))}
      </td>
    </tr>
  )
}

function reminderState(reminder: Reminder, language: Language, timeZone: string): string {
  const { status, due_at, reason } = reminder
  if (status === 'planned') {
    const comma = language === 'ar' ? '، ' : ', '
    const when = due_at && dayOf(due_at, language, timeZone) + comma + timeOf(due_at, language, timeZone)
    return `${word('reminder_planned', language)} ${when}`
  }
  if (status === 'waiting' || status === 'missed') return word(`reminder_${status}`, language)
  const words = status === 'skipped' ? word('reminder_skipped', language) : word(`delivery_${status}`, language)
  return reason ? `${words}: ${reasonOf(reason, language)}` : words
}
