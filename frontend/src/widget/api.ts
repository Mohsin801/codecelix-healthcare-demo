import type { Language } from '../i18n'

// These types mirror backend/app/api/chat.py.

export interface Option {
  value: string
  label: string
}

export type Step =
  | 'symptom'
  | 'duration'
  | 'age'
  | 'specialty'
  | 'branch'
  | 'day'
  | 'time'
  | 'name'
  | 'phone'
  | 'national_id'
  | 'insurance'
  | 'insurance_number'
  | 'confirm'

export type Notice =
  | 'emergency'
  | 'handoff'
  | 'slot_taken'
  | 'llm_unavailable'
  | 'insurance_active'
  | 'insurance_inactive'
  | 'goodbye'

/** The parts of a card that read differently in each language. */
interface CardWords {
  insurance: string
  doctor: string
  branch: string
  time: string
}

export interface Card {
  kind: 'summary' | 'booking'
  replaces: string
  name: string
  phone: string
  national_id: string | null // empty after a voice call
  en: CardWords
  ar: CardWords
  reference: string | null
  map_url: string | null
}

interface ReplyExtras {
  options: Option[]
  notice: Notice | null
  card: Card | null
  country: string | null
}

export interface ChatStatus {
  session_id: string
  language: Language
  state: 'AI_ACTIVE' | 'HUMAN_HANDOFF' | 'CLOSED'
  step: Step | null
  hold_seconds: number | null
  staff_joined: boolean
}

export interface ChatAnswer extends ChatStatus, ReplyExtras {
  reply: string | null
}

export interface HistoryMessage extends ReplyExtras {
  id: number
  sender: 'patient' | 'ai' | 'staff'
  text: string
}

export interface ChatHistory extends ChatStatus {
  messages: HistoryMessage[]
}

export interface Outgoing {
  text?: string
  choice?: string
}

/** The server cannot be reached, or it has an internal error. */
export class Offline extends Error {}
/** The server is up but gave no usable answer to this message. */
export class NoAnswer extends Error {}

const ANSWER_TIMEOUT_MS = 15_000 // the backend itself gives up on the LLM after 8 seconds
const HISTORY_TIMEOUT_MS = 5_000

export async function sendMessage(
  sessionId: string,
  message: Outgoing,
  language: Language,
): Promise<ChatAnswer> {
  const response = await request('/api/v1/chat/messages', ANSWER_TIMEOUT_MS, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: sessionId, language, ...message }),
  })
  if (!response.ok) throw new NoAnswer(`status ${response.status}`)
  return response.json()
}

export const chatEventsUrl = (sessionId: string) => `/api/v1/chat/sessions/${sessionId}/events`

/** Returns null when the server does not know this chat. */
export async function loadChat(sessionId: string): Promise<ChatHistory | null> {
  const url = `/api/v1/chat/sessions/${sessionId}`
  const response = await request(url, HISTORY_TIMEOUT_MS).catch((error) => {
    throw new Offline(String(error)) // reading a chat is quick, so a timeout means trouble
  })
  if (response.status === 404) return null
  if (!response.ok) throw new Offline(`status ${response.status}`)
  return response.json()
}

async function request(url: string, timeout: number, init?: RequestInit): Promise<Response> {
  let response: Response
  try {
    response = await fetch(url, { ...init, signal: AbortSignal.timeout(timeout) })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'TimeoutError') {
      throw new NoAnswer('timeout')
    }
    throw new Offline(String(error))
  }
  if (response.status >= 500) throw new Offline(`status ${response.status}`)
  return response
}
