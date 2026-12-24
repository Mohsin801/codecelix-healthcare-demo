import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { App } from '../App'
import type { ChatHistory, HistoryMessage } from '../widget/api'

/** A fake of Vapi's SDK. No test starts a real call. */
class FakePhone {
  static last: FakePhone
  static starts: string[] = []
  static onStart: (phone: FakePhone) => Promise<{ id?: string } | null>
  listeners: Record<string, ((value?: unknown) => void)[]> = {}
  stopped = 0
  muted = false

  constructor(readonly publicKey: string) {
    FakePhone.last = this
  }
  on(event: string, listener: (value?: unknown) => void) {
    ;(this.listeners[event] ??= []).push(listener)
  }
  emit(event: string, value?: unknown) {
    for (const listener of this.listeners[event] ?? []) listener(value)
  }
  start(assistant: string) {
    FakePhone.starts.push(assistant)
    return FakePhone.onStart(this)
  }
  async stop() {
    this.stopped += 1
  }
  setMuted(muted: boolean) {
    this.muted = muted
  }
}
vi.mock('./sdk', () => ({ createPhone: (key: string) => new FakePhone(key) }))

const CALL = '11111111-1111-1111-1111-111111111111'
const CONFIG = {
  ...{ available: true, public_key: 'made-up-public', max_seconds: 240 },
  assistants: { en: 'assistant-en', ar: 'assistant-ar' },
}
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })
const message = (sender: HistoryMessage['sender'], text: string, more = {}): HistoryMessage => ({
  ...{ options: [], notice: null, card: null, country: null },
  ...{ id: Math.random(), sender, text },
  ...more,
})

let config: () => Response
let saved: ChatHistory | null
let posted: string[]

function history(messages: HistoryMessage[], more: Partial<ChatHistory> = {}): ChatHistory {
  return {
    ...{ session_id: CALL, language: 'en', state: 'AI_ACTIVE', step: null, hold_seconds: null },
    ...{ staff_joined: false, messages },
    ...more,
  }
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  FakePhone.starts = []
  FakePhone.onStart = async (phone) => {
    phone.emit('call-start-progress', { stage: 'web-call-creation', status: 'started' })
    phone.emit('call-start')
    return { id: CALL }
  }
  config = () => json(CONFIG)
  saved = null
  posted = []
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    if (init?.method === 'POST') {
      posted.push(url)
      return new Response(null, { status: 204 })
    }
    if (url.endsWith('/voice/config')) return config()
    return saved ? json(saved) : json({}, 404)
  })
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const button = (name: string | RegExp) => screen.getByRole('button', { name })
const status = () => screen.getByTestId('call-status').textContent
const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
const emit = (event: string, value?: unknown) =>
  act(async () => FakePhone.last.emit(event, value))
const said = (role: string, transcript: string, transcriptType = 'final') =>
  emit('message', { type: 'transcript', role, transcript, transcriptType })

async function call() {
  render(<App />)
  fireEvent.click(button('Call the clinic'))
  await pass(50)
}

describe('a call', () => {
  it('uses the public key and the assistant of the page language', async () => {
    await call()
    expect(FakePhone.last.publicKey).toBe('made-up-public')
    expect(FakePhone.starts).toEqual(['assistant-en'])
    expect(status()).toBe('Speak in English or Arabic')
    fireEvent.click(button('Hang up'))
    await pass(50)
    fireEvent.click(button('Close'))
    fireEvent.click(button('العربية'))
    fireEvent.click(button('اتصل بالعيادة'))
    await pass(50)
    expect(FakePhone.starts.at(-1)).toBe('assistant-ar')
  })

  it('shows what is said, mutes, and reports the end', async () => {
    await call()
    await said('assistant', 'Hello,')
    await said('assistant', 'how can I help?')
    await said('user', 'I need a den', 'partial')
    expect(screen.getByText('Hello, how can I help?')).toBeTruthy()
    expect(screen.getByText('I need a den')).toBeTruthy()
    fireEvent.click(button('Mute'))
    expect(FakePhone.last.muted).toBe(true)
    fireEvent.click(button('Hang up'))
    await pass(50)
    expect(status()).toBe('The call has ended')
    expect(FakePhone.last.stopped).toBe(1)
    expect(posted).toEqual([`/api/v1/voice/calls/${CALL}/end`])
  })

  it('shows the booking card without an ID, also after the call', async () => {
    const words = { insurance: 'x', doctor: 'Dr. Demo', branch: 'Dubai', time: 'Monday, 10:30 AM' }
    const card = {
      ...{ kind: 'booking', replaces: '', name: 'Sara Test', phone: '+971501234567' },
      ...{ national_id: null, en: words, ar: words, reference: 'CC-7K4M9XQ2', map_url: null },
    }
    await call()
    saved = history([message('patient', 'yes'), message('ai', 'Booked', { card })])
    await pass(1_600)
    expect(screen.getByTestId('reference').textContent).toBe('CC-7K4M9XQ2')
    expect(screen.queryByText('ID')).toBeNull()
    await emit('call-end')
    expect(screen.getByTestId('reference')).toBeTruthy()
  })
})

describe('an emergency', () => {
  const emergency = () =>
    history([message('patient', 'chest pain'), message('ai', 'Call', { notice: 'emergency' })], {
      state: 'HUMAN_HANDOFF',
    })

  it('stays red with the numbers after the call and after a new load of the page', async () => {
    await call()
    saved = emergency()
    await said('user', 'I have chest pain')
    await pass(50)
    expect(screen.getByRole('link', { name: /998/ }).getAttribute('href')).toBe('tel:998')
    await emit('message', { type: 'status-update', status: 'ended' })
    await emit('call-end')
    await emit('error', { type: 'daily-error' })
    expect(status()).toBe('Call an ambulance now')
    await pass(60_000)
    expect(screen.getByRole('link', { name: /998/ })).toBeTruthy()

    cleanup()
    render(<App />)
    await pass(50)
    expect(screen.getByRole('link', { name: /998/ })).toBeTruthy()
    fireEvent.click(button('Close'))
    expect(screen.queryByRole('link', { name: /998/ })).toBeNull()
    expect(sessionStorage.getItem('clinic-emergency-call')).toBeNull()
  })
})

describe('after "talk to a person"', () => {
  it('goes on in the chat with the same conversation', async () => {
    await call()
    saved = history([message('patient', 'a person please'), message('ai', 'All right')], {
      state: 'HUMAN_HANDOFF',
    })
    await said('user', 'a person please')
    await emit('call-end')
    await pass(50)
    expect(screen.getByRole('status').textContent).toContain('answer in the chat')
    fireEvent.click(button('Continue in the chat'))
    await pass(50)
    expect(sessionStorage.getItem('clinic-chat')).toBe(CALL)
    expect(screen.getByRole('dialog').textContent).toContain('a person please')
    expect(screen.queryByTestId('call-status')).toBeNull()
  })
})

describe('when no call is possible', () => {
  it.each([
    ['no keys or no public address', () => json({ ...CONFIG, available: false })],
    ['our server has an error', () => json({}, 500)],
  ])('%s: Vapi is not even asked', async (_, answer) => {
    config = answer
    await call()
    expect(status()).toBe('Calls are not available now')
    expect(FakePhone.starts).toEqual([])
  })

  it('no credit is left', async () => {
    FakePhone.onStart = async (phone) => {
      phone.emit('call-start-progress', { stage: 'web-call-creation', status: 'started' })
      phone.emit('call-start-failed', { stage: 'web-call-creation' })
      phone.emit('error', { type: 'start-method-error' })
      return null
    }
    await call()
    expect(status()).toBe('Calls are not available now')
  })

  it('the microphone is blocked', async () => {
    FakePhone.onStart = async (phone) => {
      phone.emit('call-start-failed', { stage: 'microphone-preflight' })
      phone.emit('error', { type: 'microphone-preflight-NotAllowedError' })
      return null
    }
    await call()
    expect(status()).toBe('No microphone')
  })

  it('Vapi does not answer: it gives up after 12 seconds and ends the call', async () => {
    FakePhone.onStart = (phone) => {
      phone.emit('call-start-progress', { stage: 'web-call-creation', status: 'started' })
      return new Promise(() => {})
    }
    await call()
    await pass(11_000)
    expect(status()).toBe('Connecting')
    await pass(1_500)
    expect(status()).toBe('Calls are not available now')
    expect(FakePhone.last.stopped).toBe(1)
    await emit('call-start') // too late
    expect(status()).toBe('Calls are not available now')
  })

  it('waits as long as the patient needs to allow the microphone', async () => {
    FakePhone.onStart = () => new Promise(() => {})
    await call()
    await pass(60_000)
    expect(status()).toBe('Connecting')
    fireEvent.click(button('Cancel'))
    await pass(50)
    expect(screen.queryByTestId('call-status')).toBeNull()
    expect(FakePhone.last.stopped).toBe(1)
  })

  it('offers the chat and the ambulance numbers', async () => {
    config = () => json({}, 500)
    await call()
    const panel = within(screen.getByRole('dialog'))
    expect(panel.getByRole('alert').textContent).toContain('998')
    fireEvent.click(panel.getByRole('button', { name: 'Book in the chat' }))
    await pass(50)
    expect(screen.queryByTestId('call-status')).toBeNull()
    expect(screen.getByRole('textbox')).toBeTruthy()
  })
})
