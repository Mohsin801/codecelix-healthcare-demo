import { expect, test, type Page } from '@playwright/test'
import { text, type Language, type TextKey } from '../src/i18n'

// Calls with a fake Vapi in the browser: no microphone, no network, no credit. What the caller says
// goes to our real backend in the form that Vapi uses.

let language: Language
const t = (key: TextKey) => text(key, language)
const words = (en: string, ar: string) => (language === 'ar' ? ar : en)

/** Takes the place of src/voice/sdk.ts. */
const FAKE_SDK = `
export function createPhone() {
  const listeners = {}
  const emit = (event, value) => (listeners[event] ?? []).forEach((listener) => listener(value))
  const id = crypto.randomUUID()
  const messages = []
  const speak = (role, transcript) => {
    messages.push({ role, content: transcript })
    emit('message', { type: 'transcript', transcriptType: 'final', role, transcript })
  }
  window.say = async (words) => {
    speak('user', words)
    const response = await fetch('/webhooks/vapi/chat/completions', {
      method: 'POST',
      headers: { Authorization: 'Bearer made-up-vapi-secret' },
      body: JSON.stringify({ call: { id }, messages, stream: true, metadata: { language: window.assistant } }),
    })
    const events = (await response.text()).split('\\n\\n').filter((event) => event.includes('{'))
    const parts = events.map((event) => JSON.parse(event.slice(6)).choices[0].delta.content ?? '')
    const answer = parts.join('')
    speak('assistant', answer)
    if (/Goodbye and take care|مع السلامة وانتبه لنفسك/.test(answer)) emit('call-end')
    return answer
  }
  return {
    on: (event, listener) => (listeners[event] ??= []).push(listener),
    async start(assistant) {
      window.assistant = assistant
      if (window.noCredit) {
        emit('call-start-failed', { stage: 'web-call-creation' })
        return null
      }
      emit('call-start')
      speak('assistant', 'Hello')
      return { id }
    },
    async stop() {},
    setMuted() {},
  }
}`

declare global {
  interface Window {
    say: (words: string) => Promise<string>
    noCredit?: boolean
  }
}

test.beforeEach(async ({ page, locale }) => {
  language = locale?.startsWith('ar') ? 'ar' : 'en'
  await page.route('**/assets/sdk-*.js', (route) =>
    route.fulfill({ contentType: 'text/javascript', body: FAKE_SDK }),
  )
  await page.goto('/')
})

const panel = (page: Page) => page.getByRole('dialog')
const say = (page: Page, en: string, ar: string) =>
  page.evaluate((spoken) => window.say(spoken), words(en, ar))

async function call(page: Page) {
  await page.getByRole('button', { name: t('callClinic') }).click()
  await expect(page.getByTestId('call-status')).toHaveText(t('callLive'))
}

async function picture(page: Page, name: string) {
  if (!process.env.PICTURES) return
  await page.screenshot({ path: `e2e-results/pictures/${test.info().project.name}-${name}.png` })
}

test('books by voice, and the reference stays on the screen', async ({ page }) => {
  await picture(page, '01-landing')
  await call(page)
  await say(page, 'I need a dentist appointment in Dubai', 'أبغى أحجز موعد أسنان في دبي')
  await say(page, 'Tuesday', 'الثلاثاء')
  await say(page, 'the first one', 'الأول')
  await say(page, 'Sara Test', 'سارة تجربة')
  const readBack = await say(page, 'oh five oh one two three four five six seven', '٠٥٠١٢٣٤٥٦٧')
  expect(readBack).toContain(words('Shall I book it?', 'هل أؤكد الحجز؟'))
  await expect(panel(page).getByRole('article')).toContainText(words('Sara Test', 'سارة تجربة'))
  await picture(page, '02-read-back')
  await say(page, 'yes please', 'نعم')
  await expect(panel(page).getByTestId('reference')).toHaveText(/^CC-/)
  await say(page, 'no thanks', 'لا شكراً')
  await expect(page.getByTestId('call-status')).toHaveText(t('callEnded'))
  await expect(panel(page).getByTestId('reference')).toBeInViewport({ ratio: 1 })
  await picture(page, '03-booked')
})

test('an emergency stays red after the call, also after a refresh', async ({ page }) => {
  await call(page)
  const answer = await say(page, 'I have chest pain', 'عندي ألم في الصدر')
  expect(answer).toContain('9 9 8')
  await expect(page.getByTestId('call-status')).toHaveText(t('emergencyTitle'))
  await expect(panel(page).getByRole('link', { name: /998/ })).toBeInViewport()
  await picture(page, '04-emergency')
  await page.reload()
  await expect(panel(page).getByRole('link', { name: /998/ })).toBeInViewport()
})

test('talk to a person goes on in the chat', async ({ page }) => {
  await call(page)
  await say(page, 'I want to talk to a person', 'أبغى أتكلم مع موظف')
  await expect(page.getByTestId('call-status')).toHaveText(t('callEnded'))
  await picture(page, '05-handoff')
  await panel(page).getByRole('button', { name: t('continueInChat') }).click()
  await expect(page.getByTestId('call-status')).toBeHidden()
  await expect(panel(page)).toContainText(t('handoffTitle'))
  await expect(panel(page)).toContainText(
    words('I want to talk to a person', 'أبغى أتكلم مع موظف'),
  )
})

test('without credit the chat is offered', async ({ page }) => {
  await page.evaluate(() => {
    window.noCredit = true
  })
  await page.getByRole('button', { name: t('callClinic') }).click()
  await expect(page.getByTestId('call-status')).toHaveText(t('callFailedTitle'))
  await expect(panel(page).getByRole('link', { name: /998/ })).toBeVisible()
  await picture(page, '06-no-credit')
  await panel(page).getByRole('button', { name: t('startChat') }).click()
  await expect(panel(page).getByRole('textbox')).toBeVisible()
})
