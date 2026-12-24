import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { App } from './App'
import { FakeEventSource } from './test-setup'
import type { Card, ChatAnswer, ChatHistory, HistoryMessage } from './widget/api'
import { maskNumber } from './widget/useChat'

// A small fake server. Each test decides what it answers.
let onSend: (body: Record<string, string>) => Partial<ChatAnswer> | Promise<Response>
let onLoad: () => Response
let sent: Record<string, string>[]

const extras = { options: [], notice: null, card: null, country: null }
const answer = (fields: Partial<ChatAnswer>): ChatAnswer => ({
  ...extras,
  ...{ session_id: 'x', language: 'en', state: 'AI_ACTIVE', step: null, hold_seconds: null },
  ...{ reply: 'ok', staff_joined: false },
  ...fields,
})
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })
const saved = (sender: HistoryMessage['sender'], text: string, more = {}): HistoryMessage => ({
  ...extras,
  ...{ id: Math.random(), sender, text },
  ...more,
})
const history = (messages: HistoryMessage[], fields: Partial<ChatHistory> = {}) => {
  const { reply: _, options: _o, notice: _n, card: _c, country: _y, ...status } = answer({})
  return json({ ...status, ...fields, messages })
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  sent = []
  onSend = () => ({})
  onLoad = () => json({}, 404)
  vi.stubGlobal('fetch', async (_url: string, init?: RequestInit) => {
    if (init?.method !== 'POST') return onLoad()
    const body = JSON.parse(String(init.body))
    sent.push(body)
    const result = await onSend(body)
    return result instanceof Response ? result : json(answer(result))
  })
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const BOOKING: Card = {
  ...{ kind: 'booking', replaces: 'Booked CC-7K4M9XQ2', reference: 'CC-7K4M9XQ2' },
  ...{ name: 'Sara Test', phone: '+971501234567', national_id: '•••5671' },
  map_url: 'https://maps.example/dubai',
  en: {
    ...{ insurance: 'Self-pay', doctor: 'Dr. Demo Sara', branch: 'Demo Clinic, Dubai' },
    time: 'Sunday 27 Dec, 12:30 PM (Dubai time)',
  },
  ar: {
    ...{ insurance: 'دفع ذاتي (بدون تأمين)', doctor: 'د. سارة', branch: 'عيادة دبي' },
    time: 'الأحد 27 ديسمبر، 12:30 مساءً (بتوقيت دبي)',
  },
}

const button = (name: string | RegExp) => screen.getByRole('button', { name })
const chat = () => screen.getByRole('dialog')
const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))

function openChat() {
  render(<App />)
  fireEvent.click(button('Chat with us'))
}
async function type(message: string) {
  fireEvent.change(screen.getByRole('textbox'), { target: { value: message } })
  fireEvent.click(button('Send'))
  await pass(10)
}
async function press(name: string | RegExp) {
  fireEvent.click(within(chat()).getByRole('button', { name }))
  await pass(10)
}

describe('language and direction', () => {
  it('switches the page and the chat to Arabic, right to left', async () => {
    openChat()
    expect(chat().dir).toBe('ltr')
    fireEvent.click(screen.getAllByRole('button', { name: 'العربية' })[0])
    await pass(10)

    expect(document.documentElement.dir).toBe('rtl')
    expect(chat().dir).toBe('rtl')
    expect(within(chat()).getByRole('button', { name: 'حجز موعد' })).toBeTruthy()
    expect(sent).toEqual([]) // nothing was asked yet, so there is nothing to repeat
  })

  it('turns the page and the chat when the patient types in Arabic', async () => {
    onSend = () => ({ language: 'ar', reply: 'أهلاً' })
    openChat()
    await type('مرحبا')

    expect(chat().dir).toBe('rtl')
    expect(document.documentElement.dir).toBe('rtl')
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('احجز طبيبك في محادثة قصيرة')
  })

  it('switches the page from the chat, and the chat from the page', async () => {
    openChat()
    await press('العربية')
    expect(document.documentElement.dir).toBe('rtl')
    expect(screen.getByRole('heading', { name: 'الفروع' })).toBeTruthy()

    fireEvent.click(within(screen.getAllByRole('banner')[0]).getByRole('button', { name: 'English' }))
    await pass(10)
    expect(chat().dir).toBe('ltr')
    expect(screen.getByRole('heading', { name: 'Branches' })).toBeTruthy()
  })

  it('keeps a switch that was made while an answer was on its way', async () => {
    onSend = ({ choice }) =>
      choice === 'action:language'
        ? { language: 'ar', reply: 'أي قسم تحتاج؟' }
        : new Promise((resolve) => setTimeout(() => resolve(json(answer({}))), 1000))
    openChat()
    await press('Book an appointment')
    await press('العربية')
    await pass(1100)

    expect(chat().dir).toBe('rtl')
    expect(document.documentElement.dir).toBe('rtl')
    expect(sent.map((body) => body.choice)).toEqual(['action:book', 'action:language'])
    expect(screen.getByText('أي قسم تحتاج؟')).toBeTruthy()
  })

  it('also switches during a handoff', async () => {
    onSend = () => ({ state: 'HUMAN_HANDOFF', notice: 'handoff' })
    openChat()
    await press('Talk to staff')
    onSend = () => ({ state: 'HUMAN_HANDOFF', reply: null, language: 'ar' })
    await press('العربية')

    expect(screen.getByText('سيرد عليك فريقنا هنا')).toBeTruthy()
    expect(document.documentElement.dir).toBe('rtl')
  })

  it('repeats the open question after a manual switch', async () => {
    onSend = () => ({ step: 'specialty', reply: 'Which department?' })
    openChat()
    await press('Book an appointment')
    onSend = () => ({ step: 'specialty', reply: 'أي قسم تحتاج؟', language: 'ar' })
    await press('العربية')

    expect(sent[1]).toMatchObject({ choice: 'action:language', language: 'ar' })
    expect(screen.getByText('أي قسم تحتاج؟')).toBeTruthy()
  })
})

describe('conversation', () => {
  it('sends buttons as choices and shows only the newest buttons', async () => {
    onSend = () => ({ options: [{ value: 'specialty:dental', label: 'Dentistry' }] })
    openChat()
    await press('Book an appointment')

    expect(sent[0]).toMatchObject({ choice: 'action:book', language: 'en' })
    expect(within(chat()).queryByRole('button', { name: 'Talk to staff' })).toBeNull()
    await press('Dentistry')
    expect(sent[1].choice).toBe('specialty:dental')
    expect(sent[1].session_id).toBe(sent[0].session_id)
  })

  it('hides an ID in the chat, but sends it for the format check', async () => {
    onSend = () => ({ step: 'national_id' })
    openChat()
    await press('Book an appointment')
    await type('784-1990-1234567-1')

    expect(sent[1].text).toBe('784-1990-1234567-1')
    expect(screen.getByText('•••-••••-••••567-1')).toBeTruthy()
    expect(maskNumber('١٠١٢٣٤٥٦٧٨')).toBe('••••••٥٦٧٨')
  })

  it('shows the booking as a card instead of the same text twice', async () => {
    onSend = () => ({ reply: 'Booked CC-7K4M9XQ2', card: BOOKING })
    openChat()
    await press('Book an appointment')

    expect(screen.getByTestId('reference').textContent).toBe('CC-7K4M9XQ2')
    expect(screen.queryByText('Booked CC-7K4M9XQ2')).toBeNull()
    expect(screen.getAllByText('Demo check, not real verification')).toHaveLength(1) // only the ID
  })

  it('shows a card that is already in the chat in the new language', async () => {
    onSend = () => ({ reply: 'Booked CC-7K4M9XQ2', card: BOOKING })
    openChat()
    await press('Book an appointment')
    const card = within(screen.getByRole('article'))
    for (const value of Object.values(BOOKING.en)) expect(card.getByText(value)).toBeTruthy()

    onSend = () => ({ language: 'ar', reply: 'كيف أقدر أساعدك؟' })
    await press('العربية')
    for (const value of Object.values(BOOKING.ar)) expect(card.getByText(value)).toBeTruthy()
    for (const value of Object.values(BOOKING.en)) expect(card.queryByText(value)).toBeNull()
  })
})

describe('special situations', () => {
  it('shows large ambulance buttons in an emergency', async () => {
    onSend = () => ({ state: 'HUMAN_HANDOFF', notice: 'emergency', reply: 'Call now' })
    openChat()
    await type('chest pain')

    const numbers = within(screen.getByRole('alert')).getAllByRole('link')
    expect(numbers.map((link) => link.getAttribute('href'))).toEqual(['tel:998', 'tel:997', 'tel:999'])

    // The panel stays when the patient writes more.
    onSend = () => ({ state: 'HUMAN_HANDOFF', reply: null })
    await type('please hurry')
    expect(screen.getByRole('alert')).toBeTruthy()
  })

  it('shows only the number of a known country', async () => {
    const fields = { notice: 'emergency', country: 'SA', reply: 'Call' } as const
    onSend = () => ({ state: 'HUMAN_HANDOFF', ...fields })
    openChat()
    await type('chest pain')

    expect(within(screen.getByRole('alert')).getAllByRole('link')).toHaveLength(1)
  })

  it('shows a handoff and can start a new chat', async () => {
    onSend = () => ({ state: 'HUMAN_HANDOFF', notice: 'handoff' })
    openChat()
    await press('Talk to staff')
    expect(screen.getByText('Our staff will reply here')).toBeTruthy()

    await press('New chat')
    expect(screen.queryByText('Our staff will reply here')).toBeNull()
    await press('Book an appointment')
    expect(sent[1].session_id).not.toBe(sent[0].session_id)
  })

  it('says that a time was taken and offers new ones', async () => {
    const options = [{ value: 'slot:2', label: '9:30 AM' }]
    onSend = () => ({ notice: 'slot_taken', step: 'time', options })
    openChat()
    await press('Book an appointment')

    expect(screen.getByText('That time was just taken')).toBeTruthy()
    expect(button('9:30 AM')).toBeTruthy()
  })

  it('counts the hold down and offers to renew it', async () => {
    onSend = () => ({ step: 'name', hold_seconds: 300 })
    openChat()
    await press('Book an appointment')
    expect(screen.getByRole('timer').textContent).toMatch(/^(5:00|4:59)$/)
    await pass(60_000)
    expect(screen.getByRole('timer').textContent).toMatch(/^(4:00|3:59)$/)
    await pass(240_000)

    expect(screen.getByText('Your 5-minute hold has ended')).toBeTruthy()
    await press('Hold it again')
    expect(sent[1].choice).toBe('hold:renew')
    expect(screen.getByRole('timer')).toBeTruthy()
  })
})

describe('slow, failed and offline', () => {
  it('says so when an answer takes long', async () => {
    onSend = () => new Promise((resolve) => setTimeout(() => resolve(json(answer({}))), 5000))
    openChat()
    await type('hello')
    await pass(3100)
    expect(screen.getByText('Still working on it, one moment')).toBeTruthy()

    await pass(3000)
    expect(screen.getByText('ok')).toBeTruthy()
  })

  it('offers a retry when the server did not get the message', async () => {
    onSend = async () => json({ error: { code: 'CHAT_BUSY' } }, 409)
    openChat()
    await type('hello')
    expect(screen.getByText('No answer came back.')).toBeTruthy()

    onSend = () => ({ reply: 'Hello again' })
    await press('Try again')
    await pass(10)
    expect(screen.getByText('Hello again')).toBeTruthy()
    expect(screen.getAllByText('hello')).toHaveLength(1)
  })

  it('does not send a message twice when only the answer was lost', async () => {
    onSend = async () => json({}, 409)
    onLoad = () => history([saved('patient', 'hello'), saved('ai', 'Saved answer')])
    openChat()
    await type('hello')

    expect(screen.getByText('Saved answer')).toBeTruthy()
    expect(sent).toHaveLength(1)
  })

  it('reconnects by itself and then sends the message', async () => {
    onSend = async () => json({}, 502)
    onLoad = () => json({}, 502)
    openChat()
    await type('hello')
    expect(screen.getByText('We cannot reach the clinic')).toBeTruthy()
    expect(screen.getByRole('link', { name: /998/ })).toBeTruthy()

    onSend = () => ({ reply: 'Back online' })
    onLoad = () => json({}, 404)
    await pass(3100)
    expect(screen.getByText('Back online')).toBeTruthy()
    expect(screen.queryByText('We cannot reach the clinic')).toBeNull()
  })
})

describe('page refresh', () => {
  it('restores the open chat, its buttons and its language', async () => {
    onSend = () => ({ step: 'specialty' })
    openChat()
    await press('Book an appointment')
    cleanup()

    const options = [{ value: 'specialty:dental', label: 'طب الأسنان' }]
    const messages = [saved('patient', 'حجز موعد'), saved('ai', 'أي قسم تحتاج؟', { options })]
    onLoad = () => history(messages, { language: 'ar', step: 'specialty' })
    render(<App />)
    await waitFor(() => expect(screen.getByText('أي قسم تحتاج؟')).toBeTruthy())

    expect(chat().dir).toBe('rtl')
    expect(button('طب الأسنان')).toBeTruthy()
    expect(sent).toHaveLength(1)
  })

  it('starts fresh when the server no longer knows the chat', async () => {
    onSend = () => ({ step: 'specialty', reply: 'Which department?' })
    openChat()
    await press('Book an appointment')
    cleanup()
    render(<App />)
    await pass(10)

    expect(button('Book an appointment')).toBeTruthy()
    expect(sessionStorage.getItem('clinic-chat')).toBeNull()
  })
})

describe('live chat with staff', () => {
  const handoff = [
    saved('patient', 'Talk to staff'),
    saved('ai', 'ok', { notice: 'handoff' }),
    saved('staff', 'Hello, how can we help?'),
  ]
  const withStaff = { state: 'HUMAN_HANDOFF', staff_joined: true } as const
  const signal = async () => {
    act(() => FakeEventSource.signal())
    await pass(10)
  }
  async function startHandoff() {
    onSend = () => ({ state: 'HUMAN_HANDOFF', notice: 'handoff' })
    openChat()
    await press('Talk to staff')
  }

  it('listens only during a handoff and shows a staff reply without a refresh', async () => {
    openChat()
    await type('hello')
    expect(FakeEventSource.open).toHaveLength(0)
    onSend = () => ({ state: 'HUMAN_HANDOFF', notice: 'handoff' })
    await type('a person please')
    expect(FakeEventSource.open.map(({ url }) => url)).toEqual([
      `/api/v1/chat/sessions/${sent[0].session_id}/events`,
    ])

    onLoad = () => history(handoff, withStaff)
    await signal()
    expect(screen.getByText('Hello, how can we help?')).toBeTruthy()
    expect(screen.getByText('Clinic staff')).toBeTruthy()
    expect(screen.getByText('You are chatting with our staff')).toBeTruthy()

    onLoad = () => history([...handoff, saved('ai', 'The assistant is back')])
    await signal()
    expect(screen.getByText('The assistant is back')).toBeTruthy()
    expect(FakeEventSource.open).toHaveLength(0)
  })

  it('keeps the bubble of a message that is still on its way', async () => {
    await startHandoff()
    onLoad = () => history(handoff, withStaff)
    onSend = () =>
      new Promise((resolve) =>
        setTimeout(() => resolve(json(answer({ ...withStaff, reply: null }))), 1000),
      )
    await type('my question')
    await signal()
    expect(screen.getByText('my question')).toBeTruthy()
    expect(screen.queryByText('Hello, how can we help?')).toBeNull()

    // Once it is sent, the missed signal is made up for.
    onLoad = () => history([...handoff, saved('patient', 'my question')], withStaff)
    await pass(1100)
    expect(screen.getByText('Hello, how can we help?')).toBeTruthy()
    expect(screen.getAllByText('my question')).toHaveLength(1)
  })

  it('shows on the closed button that staff have answered', async () => {
    await startHandoff()
    await press('Close chat')
    expect(screen.queryByTestId('unread')).toBeNull()
    onLoad = () => history(handoff, withStaff)
    await signal()

    expect(screen.getByTestId('unread').textContent).toBe('1')
    fireEvent.click(button('Chat with us, new message'))
    await press('Close chat')
    expect(screen.queryByTestId('unread')).toBeNull()
  })

  it('connects again after an error page', async () => {
    await startHandoff()
    act(() => FakeEventSource.open[0].fail())
    expect(FakeEventSource.open).toHaveLength(0)
    await pass(3100)
    expect(FakeEventSource.open).toHaveLength(1)
  })

  it('lets the patient go on after staff have closed the chat', async () => {
    await startHandoff()
    const options = [{ value: 'action:book', label: 'Book an appointment' }]
    onLoad = () =>
      history([...handoff, saved('ai', 'Our staff have closed this chat.', { options })], {
        state: 'CLOSED',
      })
    await signal()

    onSend = () => ({ step: 'specialty', reply: 'Which department?' })
    await press('Book an appointment')
    expect(sent.at(-1)!.choice).toBe('action:book')
    expect(screen.getByText('Which department?')).toBeTruthy()
  })
})
