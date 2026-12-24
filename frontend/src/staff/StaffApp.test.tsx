import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { FakeEventSource } from '../test-setup'
import type { Appointment, ChatDetail, ChatList, OpenChat, Reminders } from './api'
import type { TranscriptMessage } from './api'
import { StaffApp } from './StaffApp'

// A small fake server. Each test changes what it answers.
let loggedIn: boolean
let list: ChatList
let details: Record<string, ChatDetail>
let appointments: Appointment[]
let reminders: Reminders
let onPost: (path: string, body: unknown) => Response
let posted: [string, unknown][]
let tones: number

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })
const done = () => new Response(null, { status: 204 })
const refused = (code: string, taken_by: string | null = null) =>
  json({ error: { code, message: '', taken_by } }, 409)

const openChat = (session_id: string, fields: Partial<OpenChat> = {}): OpenChat => ({
  ...{ session_id, channel: 'web', language: 'en', emergency: false },
  patient_name: `Patient ${session_id}`,
  ...{ reason: 'patient_request', waiting_seconds: 200, taken_by: null },
  ...{ last_text: 'hi', needs_reply: true },
  ...fields,
})
const detail = (session_id: string, fields: Partial<ChatDetail> = {}): ChatDetail => ({
  ...{ session_id, language: 'en', state: 'HUMAN_HANDOFF', taken_by: null, emergency: false },
  ...{ channel: 'web', reply_until: null, messages: [], appointments: [] },
  ...{ reason: 'patient_request', last_alert_id: 7 },
  patient: {
    ...{ name: `Patient ${session_id}`, phone: '+971501234567', national_id: '•••5671' },
    ...{ insurance: null, insurance_number: null, symptoms: null, duration: null, age: null },
    ...{ specialty: { en: 'Dentistry', ar: 'طب الأسنان' }, branch: null },
  },
  ...fields,
})

class FakeAudio extends EventTarget {
  state = 'suspended'
  currentTime = 0
  destination = {}
  async resume() {
    this.state = 'running'
    this.dispatchEvent(new Event('statechange'))
  }
  createOscillator() {
    const tone = { frequency: { value: 0 }, connect: (next: unknown) => next, stop() {} }
    return { ...tone, start: () => (tones += 1) }
  }
  createGain() {
    const gain = { setValueAtTime() {}, exponentialRampToValueAtTime() {} }
    return { gain, connect: (next: unknown) => next }
  }
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  loggedIn = true
  list = { open: [], ended: [], whatsapp_problem: null, tunnel_down: false }
  details = {}
  appointments = []
  reminders = { demo_mode: false, n8n_is_running: true, appointments: {} }
  posted = []
  tones = 0
  onPost = done
  vi.stubGlobal('AudioContext', FakeAudio)
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    const path = url.replace('/api/v1/staff', '')
    if (init?.method === 'POST') {
      const body = JSON.parse(String(init.body))
      posted.push([path, body])
      return onPost(path, body)
    }
    if (!loggedIn) return json({ detail: 'Please log in.' }, 401)
    if (path === '/me') return json({ name: 'Sara' })
    if (path === '/chats') return json(list)
    if (path === '/appointments') return json(appointments)
    if (path === '/reminders') return json(reminders)
    return json(details[path.replace('/chats/', '')])
  })
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const pass = (ms = 10) => act(() => vi.advanceTimersByTimeAsync(ms))
const button = (name: string | RegExp) => screen.getByRole('button', { name })
async function press(name: string | RegExp) {
  fireEvent.click(button(name))
  await pass()
}
async function signal() {
  act(() => FakeEventSource.signal())
  await pass()
}
async function start() {
  render(<StaffApp />)
  await pass()
  await signal()
}
const lines = () => within(screen.getByTestId('open-chats')).getAllByRole('button')
const box = () => screen.getByLabelText('Write to the patient') as HTMLTextAreaElement

describe('login', () => {
  it('asks for a login, and again when the login has ended', async () => {
    loggedIn = false
    render(<StaffApp />)
    await pass()
    onPost = () => json({ detail: '' }, 401)
    fireEvent.submit(button('Log in').closest('form')!)
    await pass()
    expect(screen.getByRole('alert').textContent).toBe('Wrong name or password.')

    loggedIn = true
    onPost = () => json({ name: 'Sara' })
    fireEvent.submit(button('Log in').closest('form')!)
    await pass()
    expect(screen.getByTestId('me').textContent).toBe('Sara')

    loggedIn = false
    await signal()
    expect(button('Log in')).toBeTruthy()
    expect(FakeEventSource.open).toHaveLength(0)
  })
})

describe('chat list', () => {
  it('shows new chats by itself, in the order of the server', async () => {
    await start()
    expect(screen.getByText('Nobody is waiting')).toBeTruthy()

    list.open = [
      openChat('b', { emergency: true, reason: 'emergency' }),
      openChat('a', { waiting_seconds: 3900 }),
      openChat('c', { taken_by: 'Omar' }),
    ]
    await signal()

    expect(lines().map((line) => line.querySelector('strong')!.textContent)).toEqual([
      ...['Patient b', 'Patient a', 'Patient c'],
    ])
    expect(lines()[0].className).toContain('bg-red')
    expect(lines()[1].textContent).toContain('1 h 5 min')
    expect(lines()[2].textContent).toContain('Omar')
    expect(document.title).toBe('(2) 🔴 Emergency · Staff dashboard')
  })

  it('shows ended chats that never got a reply', async () => {
    const ended = { session_id: 'z', patient_name: null, reason: 'low_confidence' } as const
    const closed_at = new Date().toISOString()
    const end = { outcome: 'timeout', closed_by: null, closed_at, answered: false } as const
    list.ended = [{ ...ended, ...end, channel: 'whatsapp' }]
    await start()

    const section = screen.getByTestId('ended-chats')
    expect(section.textContent).toContain('Timed out')
    expect(section.textContent).toContain('No staff reply')
    expect(section.textContent).toContain('WhatsApp')
  })

  it('says when the live connection is gone', async () => {
    await start()
    vi.stubGlobal('fetch', async () => {
      throw new TypeError('offline')
    })
    act(() => FakeEventSource.open[0].fail())
    await pass()
    expect(screen.getByText(/server cannot be reached/)).toBeTruthy()
  })
})

describe('emergency alarm', () => {
  const RING = 3 // tones

  it('rings every 10 seconds until somebody takes the chat', async () => {
    list.open = [openChat('a', { emergency: true, reason: 'emergency' })]
    await start()
    fireEvent.pointerDown(document.body) // Chrome allows sound after the first click
    await pass()
    expect(tones).toBe(RING)
    await pass(10_000)
    expect(tones).toBe(2 * RING)

    list.open[0].taken_by = 'Omar'
    await signal()
    await pass(30_000)
    expect(tones).toBe(2 * RING)
    expect(screen.queryByText('An emergency is waiting')).toBeNull()
    expect(lines()[0].className).toContain('bg-red') // still red until it is closed
  })

  it('also rings for my own chat while I look at another one', async () => {
    details = { a: detail('a', { taken_by: 'Sara' }), b: detail('b', { taken_by: 'Sara' }) }
    list.open = [openChat('a', { taken_by: 'Sara' }), openChat('b', { taken_by: 'Sara' })]
    await start()
    await press(/Patient b/)
    list.open[0] = openChat('a', { taken_by: 'Sara', emergency: true, reason: 'emergency' })
    await signal()
    expect(tones).toBe(RING)

    await press('Open')
    await pass(30_000)
    expect(tones).toBe(RING) // it is on my screen now
  })
})

describe('one chat', () => {
  async function openTaken(fields: Partial<ChatDetail> = {}) {
    details = { a: detail('a', { taken_by: 'Sara', ...fields }), b: detail('b', { taken_by: 'Sara' }) }
    list.open = [openChat('a', { taken_by: 'Sara' }), openChat('b', { taken_by: 'Sara' })]
    await start()
    await press(/Patient a/)
  }
  const write = (words: string) => fireEvent.change(box(), { target: { value: words } })

  it('says who was faster when a chat is already taken', async () => {
    details = { a: detail('a') }
    list.open = [openChat('a')]
    await start()
    await press(/Patient a/)
    expect(screen.queryByLabelText('Write to the patient')).toBeNull()
    onPost = () => {
      details.a.taken_by = 'Omar'
      return refused('TAKEN', 'Omar')
    }
    await press('Take this chat')

    expect(posted).toEqual([['/chats/a/take', { taken_from: null }]])
    expect(screen.getByRole('alert').textContent).toBe('Someone else has this chat: Omar')
    expect(button('Take over')).toBeTruthy()
  })

  it('sends with Enter, but not with Shift and Enter', async () => {
    await openTaken()
    write('Hello')
    fireEvent.keyDown(box(), { key: 'Enter', shiftKey: true })
    expect(posted).toEqual([])
    fireEvent.keyDown(box(), { key: 'Enter' })
    await pass()

    expect(posted).toEqual([['/chats/a/messages', { text: 'Hello' }]])
    expect(box().value).toBe('')
  })

  it('keeps the text when sending fails', async () => {
    await openTaken()
    onPost = () => json({}, 500)
    write('Hello')
    await press('Send')
    expect(box().value).toBe('Hello')
    expect(screen.getByRole('alert').textContent).toContain('did not work')
  })

  it('never carries an unsent text to another patient', async () => {
    await openTaken()
    write('Only for patient a')
    await press(/Patient b/)
    expect(box().value).toBe('')
    await press(/Patient a/)
    expect(box().value).toBe('Only for patient a')
  })

  it('asks before an emergency ends, and stops for a new one', async () => {
    await openTaken({ emergency: true, reason: 'emergency' })
    await press('Close chat')
    expect(posted).toEqual([])
    onPost = () => refused('NEW_EMERGENCY')
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Close chat' }))
    await pass()

    expect(posted).toEqual([['/chats/a/finish', { outcome: 'closed', last_alert_id: 7 }]])
    expect(screen.getByText(/new emergency message has just arrived/)).toBeTruthy()
  })

  it('gives a normal chat back without a question', async () => {
    await openTaken()
    await press('Back to AI')
    expect(posted[0][1]).toEqual({ outcome: 'returned_to_ai', last_alert_id: 7 })
  })

  it('switches every fixed word and the direction to Arabic', async () => {
    await openTaken()
    expect(screen.getByText('Dentistry')).toBeTruthy()
    await press('العربية')

    expect(document.documentElement.dir).toBe('rtl')
    expect(screen.getByText('طب الأسنان')).toBeTruthy()
    expect(button('إغلاق المحادثة')).toBeTruthy()
  })
})

describe('WhatsApp', () => {
  const reply = (id: number, fields: Partial<TranscriptMessage>): TranscriptMessage => ({
    ...{ id, sender: 'staff', staff_name: 'Sara', text: `Reply ${id}`, card: null },
    ...{ created_at: new Date().toISOString(), delivery: 'sent', delivery_error: null },
    ...fields,
  })
  const inHours = (hours: number) => new Date(Date.now() + hours * 3_600_000).toISOString()

  async function open(fields: Partial<ChatDetail>) {
    const whatsapp = { channel: 'whatsapp', taken_by: 'Sara' } as const
    details = { a: detail('a', { ...whatsapp, reply_until: inHours(5), ...fields }) }
    list.open = [openChat('a', whatsapp), openChat('b')]
    await start()
    await press(/Patient a/)
  }

  it('has a label only on WhatsApp chats', async () => {
    await open({})
    expect(lines()[0].textContent).toContain('WhatsApp')
    expect(lines()[1].textContent).not.toContain('WhatsApp')
  })

  it('shows what happened to every message, and sends a failed one again', async () => {
    await open({
      messages: [
        reply(1, { delivery: 'read' }),
        reply(2, { delivery: 'failed', delivery_error: '131030' }),
        reply(3, { delivery: 'failed', delivery_error: '99999' }),
        reply(4, { sender: 'patient', delivery: null }),
      ],
    })
    const text = screen.getByRole('log').textContent
    expect(text).toContain('Read')
    expect(text).toContain('Not delivered: this number is not on the test list in Meta')
    expect(text).toContain('Not delivered: error 99999')

    fireEvent.click(screen.getAllByRole('button', { name: 'Send again' })[0])
    await pass()
    expect(posted).toEqual([['/chats/a/messages/2/send-again', {}]])
  })

  it('offers no second try in a chat of someone else', async () => {
    const failed = reply(2, { delivery: 'failed', delivery_error: '131026' })
    await open({ taken_by: 'Omar', messages: [failed] })
    expect(screen.getByRole('log').textContent).toContain('Not delivered')
    expect(screen.queryByRole('button', { name: 'Send again' })).toBeNull()
  })

  it('closes the reply box after 24 hours, but the chat can still be ended', async () => {
    await open({ reply_until: inHours(-1) })
    expect(screen.queryByLabelText('Write to the patient')).toBeNull()
    expect(screen.getByText(/more than 24 hours ago/)).toBeTruthy()
    expect(button('Close chat')).toBeTruthy()
  })

  it('warns when nothing can be sent', async () => {
    list.whatsapp_problem = '190'
    await start()
    expect(screen.getByRole('alert').textContent).toContain('the token has expired')
    list.whatsapp_problem = '131031'
    await signal()
    expect(screen.getByRole('alert').textContent).toContain('131031')
  })

  it('warns on every page while the public address is down', async () => {
    list.tunnel_down = true
    await start()
    expect(screen.getByRole('alert').textContent).toContain('do not arrive')
    await press('Appointments')
    expect(screen.getByRole('alert').textContent).toContain('Start Clinic Demo')
    list.tunnel_down = false
    await signal()
    expect(screen.queryByRole('alert')).toBeNull()
  })
})

describe('patient details', () => {
  const panel = () => screen.getByRole('complementary').textContent

  it('hides the phone number until staff ask for it, and again for the next patient', async () => {
    details = { a: detail('a'), b: detail('b') }
    list.open = [openChat('a'), openChat('b')]
    await start()
    await press(/Patient a/)
    expect(panel()).toContain('•••4567')
    expect(document.body.textContent).not.toContain('+971501234567')

    await press('Show: Mobile')
    expect(panel()).toContain('+971501234567')
    await press(/Patient b/)
    expect(panel()).not.toContain('+971501234567')
  })

  it('shows self-pay in the chosen language', async () => {
    details = { a: detail('a') }
    details.a.patient.insurance = { en: 'Self-pay', ar: 'دفع ذاتي' }
    list.open = [openChat('a')]
    await start()
    await press(/Patient a/)
    expect(panel()).toContain('Self-pay')
    await press('العربية')
    expect(panel()).toContain('دفع ذاتي')
  })
})

describe('appointments', () => {
  const visit = (booking_reference: string, status: Appointment['status'] = 'booked') => ({
    ...{ booking_reference, status, patient_name: 'Sara Test', phone: '+971501234567' },
    ...{ specialty_name_en: 'Dentistry', specialty_name_ar: 'طب الأسنان' },
    slot: {
      ...{ doctor_name_en: 'Dr. Fake', doctor_name_ar: 'د. وهمي' },
      ...{ branch_name_en: 'Dubai', branch_name_ar: 'دبي', timezone: 'Asia/Dubai' },
      ...{ start_at: '2026-12-27T08:00:00Z', start_local: '2026-12-27T12:00:00+04:00' },
    },
  })
  const row = (reference: string) => screen.getByRole('row', { name: new RegExp(reference) })

  it('shows what happened to each reminder, and why one was not sent', async () => {
    appointments = [visit('CC-WHATSAPP'), visit('CC-LATER', 'confirmed'), visit('CC-WEBSITE')]
    const day = { kind: '24h', due_at: '2026-12-26T08:00:00Z' } as const
    const hours = { kind: '2h', due_at: '2026-12-27T06:00:00Z' } as const
    reminders.appointments = {
      'CC-WHATSAPP': [
        { ...day, status: 'skipped', reason: 'window_closed' },
        { ...hours, status: 'failed', reason: '131026' },
      ],
      'CC-LATER': [
        { ...day, status: 'read', reason: null },
        { ...hours, status: 'planned', reason: null },
      ],
    }
    await start()
    await press('Appointments')

    const text = row('CC-WHATSAPP').textContent
    expect(text).toContain('24 h: not sent: the patient last wrote more than 24 hours before')
    expect(text).toContain('2 h: Not delivered: this phone cannot receive it')
    expect(row('CC-LATER').textContent).toContain('Confirmed24 h: Read')
    expect(row('CC-LATER').textContent).toMatch(/2 h: planned for Sunday.* 10:00/)
    expect(row('CC-WEBSITE').textContent).toMatch(/None$/)
    expect(screen.queryByRole('status')).toBeNull()
    expect(screen.queryByText(/Demo mode/)).toBeNull()
  })

  it('follows a confirmation, and warns when n8n has stopped', async () => {
    appointments = [visit('CC-ONE')]
    reminders = { demo_mode: true, n8n_is_running: false, appointments: {} }
    await start()
    await press('Appointments')
    expect(screen.getByRole('status').textContent).toContain('n8n has not called')
    expect(screen.getByText(/Demo mode/)).toBeTruthy()

    appointments = [visit('CC-ONE', 'confirmed')]
    reminders = { ...reminders, n8n_is_running: true }
    await signal()
    expect(row('CC-ONE').textContent).toContain('Confirmed')
    expect(screen.queryByRole('status')).toBeNull()
  })
})
