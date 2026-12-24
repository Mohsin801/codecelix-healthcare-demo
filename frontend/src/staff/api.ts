import type { Language } from '../i18n'
import type { Card, ChatStatus, HistoryMessage } from '../widget/api'

// These types mirror backend/app/services/staff_chats.py and pms.py.

export type Reason = 'emergency' | 'patient_request' | 'low_confidence' | 'change_booking'
export type Outcome = 'returned_to_ai' | 'closed' | 'timeout'
export type Channel = 'web' | 'whatsapp' | 'voice'
export type Delivery = 'pending' | 'sent' | 'delivered' | 'read' | 'failed'
export type Words = Record<Language, string>

export interface OpenChat {
  session_id: string
  channel: Channel
  language: Language
  patient_name: string | null
  emergency: boolean
  reason: Reason
  waiting_seconds: number
  taken_by: string | null
  last_text: string | null
  needs_reply: boolean
}

export interface EndedChat {
  session_id: string
  channel: Channel
  patient_name: string | null
  reason: Reason
  outcome: Outcome | null
  closed_by: string | null
  closed_at: string
  answered: boolean
}

export interface ChatList {
  open: OpenChat[]
  ended: EndedChat[]
  /** Meta's error code while nothing can be sent to WhatsApp. "190" is an expired token. */
  whatsapp_problem: string | null
  /** The public address has stopped, so no message of a patient arrives. */
  tunnel_down: boolean
}

export interface TranscriptMessage {
  id: number
  sender: HistoryMessage['sender']
  text: string
  created_at: string
  staff_name: string | null
  card: Card | null
  delivery: Delivery | null
  delivery_error: string | null
}

export interface PatientInfo {
  name: string | null
  phone: string | null
  national_id: string | null
  insurance: Words | null
  insurance_number: string | null
  symptoms: string | null
  duration: Words | null
  age: Words | null
  specialty: Words | null
  branch: Words | null
}

export interface Appointment {
  booking_reference: string
  status: 'booked' | 'confirmed' | 'completed' | 'no_show'
  patient_name: string
  phone: string
  specialty_name_en: string
  specialty_name_ar: string
  slot: {
    doctor_name_en: string
    doctor_name_ar: string
    branch_name_en: string
    branch_name_ar: string
    timezone: string
    start_at: string
    start_local: string
  }
}

export interface Reminder {
  kind: '24h' | '2h'
  due_at: string | null
  status: 'planned' | 'waiting' | 'missed' | 'skipped' | Delivery
  reason: string | null
}

export interface Reminders {
  demo_mode: boolean
  n8n_is_running: boolean
  /** By booking reference. A visit that is missing here never gets a reminder. */
  appointments: Record<string, Reminder[]>
}

export interface ChatDetail {
  session_id: string
  channel: Channel
  language: Language
  state: ChatStatus['state']
  taken_by: string | null
  emergency: boolean
  reason: Reason
  last_alert_id: number
  /** WhatsApp only: Meta refuses a reply after this time. */
  reply_until: string | null
  messages: TranscriptMessage[]
  patient: PatientInfo
  appointments: Appointment[]
}

/** An answer that is not 2xx. `code` is a key in words.ts when staff can act on it. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string = 'failed',
    readonly takenBy: string | null = null,
  ) {
    super(`${status} ${code}`)
  }
}

const TIMEOUT_MS = 10_000
export const EVENTS_URL = '/api/v1/staff/events'

async function request<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(`/api/v1/staff${path}`, {
    signal: AbortSignal.timeout(TIMEOUT_MS),
    ...(body !== undefined && {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  })
  if (!response.ok) {
    const { error } = await response.json().catch(() => ({}))
    throw new ApiError(response.status, error?.code, error?.taken_by)
  }
  return response.status === 204 ? (undefined as T) : response.json()
}

export const whoAmI = () => request<{ name: string }>('/me')
export const logIn = (name: string, password: string) =>
  request<{ name: string }>('/login', { name, password })
export const logOut = () => request<void>('/logout', {})

export const getChats = () => request<ChatList>('/chats')
export const getChat = (id: string) => request<ChatDetail>(`/chats/${id}`)
export const getAppointments = () => request<Appointment[]>('/appointments')
export const getReminders = () => request<Reminders>('/reminders')

export const takeChat = (id: string, takenFrom: string | null) =>
  request<void>(`/chats/${id}/take`, { taken_from: takenFrom })
export const sendReply = (id: string, text: string) =>
  request<void>(`/chats/${id}/messages`, { text })
export const sendAgain = (id: string, messageId: number) =>
  request<void>(`/chats/${id}/messages/${messageId}/send-again`, {})
export const finishChat = (id: string, outcome: Outcome, lastAlertId: number) =>
  request<void>(`/chats/${id}/finish`, { outcome, last_alert_id: lastAlertId })
