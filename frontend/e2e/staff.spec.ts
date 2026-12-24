import { expect, test, type Browser, type Page } from '@playwright/test'
import { text } from '../src/i18n'
import { word } from '../src/staff/words'

// Patient and staff in separate browser windows, on the real app. The other tests run at the same
// time and leave chats of their own in the list, so every test looks for its own patient message.

const DESKTOP = { width: 1280, height: 590 }
const passwords = {
  Sara: `${process.env.E2E_STAFF_PASSWORD}-s`,
  Omar: `${process.env.E2E_STAFF_PASSWORD}-o`,
}

async function newWindow(browser: Browser, locale = 'en-US'): Promise<Page> {
  const context = await browser.newContext({ locale, viewport: DESKTOP, reducedMotion: 'reduce' })
  return context.newPage()
}

async function picture(page: Page, name: string) {
  if (process.env.PICTURES) {
    await page.screenshot({ path: `e2e-results/pictures/staff-${name}.png` })
  }
}

async function logIn(page: Page, name: keyof typeof passwords) {
  await page.goto('/staff')
  await page.getByLabel('Name').fill(name)
  await page.getByLabel('Password').fill(passwords[name])
  await page.getByRole('button', { name: 'Log in' }).click()
  await expect(page.getByTestId('me')).toHaveText(name)
}

const chatWindow = (page: Page) => page.getByRole('dialog')
const line = (page: Page, words: string) =>
  page.getByTestId('open-chats').getByRole('button').filter({ hasText: words })
const transcript = (page: Page) => page.getByRole('log')
const press = (page: Page, name: string) => page.getByRole('button', { name, exact: true }).click()

async function say(page: Page, message: string) {
  await chatWindow(page).getByRole('textbox').fill(message)
  await chatWindow(page).getByRole('textbox').press('Enter')
  await expect(chatWindow(page).getByRole('textbox')).toHaveValue('')
}

async function askForStaff(page: Page, message: string, language: 'en' | 'ar' = 'en') {
  await page.goto('/')
  await page.getByRole('button', { name: text('openChat', language) }).click()
  await chatWindow(page).getByRole('button', { name: text('staff', language) }).click()
  await expect(chatWindow(page).getByText(text('handoffTitle', language))).toBeVisible()
  await say(page, message)
}

async function answer(page: Page, message: string, language: 'en' | 'ar' = 'en') {
  const box = page.getByLabel(word('typeReply', language))
  await box.fill(message)
  await box.press('Enter')
  await expect(box).toHaveValue('')
}

async function expectNoPageScroll(page: Page, size = 'laptop') {
  const extra = () =>
    page.evaluate(() => {
      const { scrollWidth, scrollHeight, clientWidth, clientHeight } = document.documentElement
      return [scrollWidth - clientWidth, scrollHeight - clientHeight]
    })
  // Polled, because Chrome needs a moment for the new layout after a change of the window size.
  await expect.poll(extra, size).toEqual([0, 0])
}

test('patient and staff chat live, and the AI takes over again', async ({ browser }) => {
  const [patient, sara] = [await newWindow(browser), await newWindow(browser)]
  await logIn(sara, 'Sara')
  await askForStaff(patient, 'It is about my crown')

  await line(sara, 'It is about my crown').click() // appeared without a refresh
  await expect(transcript(sara)).toContainText('I am passing this chat to our staff')
  await picture(sara, '01-waiting')
  await press(sara, 'Take this chat')
  await expect(chatWindow(patient).getByText('You are chatting with our staff')).toBeVisible()

  await answer(sara, 'Hello, which tooth is it?')
  await expect(chatWindow(patient).getByText('Hello, which tooth is it?')).toBeVisible()
  await say(patient, 'what are your opening hours?') // the AI would know this, but it is silent
  await expect(transcript(sara)).toContainText('what are your opening hours?')
  await expect(transcript(sara).getByText('AI assistant')).toHaveCount(1)
  await picture(sara, '02-chat')
  await picture(patient, '03-patient')

  await chatWindow(patient).getByRole('button', { name: 'Close chat' }).click()
  await answer(sara, 'We are open until 5 PM.')
  await expect(patient.getByTestId('unread')).toHaveText('1')
  await patient.getByRole('button', { name: 'Chat with us, new message' }).click()

  await press(sara, 'Back to AI')
  await expect(sara.getByText('The AI has this chat now.')).toBeVisible()
  await expect(line(sara, 'what are your opening hours?')).toHaveCount(0)
  await expect(chatWindow(patient).getByText('The clinic assistant is back')).toBeVisible()
  await chatWindow(patient).getByRole('button', { name: 'Book an appointment' }).click()
  await expect(chatWindow(patient).getByRole('button', { name: 'Dentistry' })).toBeVisible()
})

test('two staff members cannot take the same chat', async ({ browser }) => {
  const patient = await newWindow(browser)
  const [sara, omar] = [await newWindow(browser), await newWindow(browser)]
  await Promise.all([logIn(sara, 'Sara'), logIn(omar, 'Omar'), askForStaff(patient, 'race me')])
  for (const page of [sara, omar]) {
    await line(page, 'race me').click()
    await expect(page.getByRole('button', { name: 'Take this chat' })).toBeEnabled()
  }

  await Promise.all([press(sara, 'Take this chat'), press(omar, 'Take this chat')])

  const box = (page: Page) => page.getByLabel('Write to the patient')
  await expect
    .poll(async () => (await box(sara).count()) + (await box(omar).count()))
    .toBe(1)
  const saraWon = (await box(sara).count()) === 1
  const [winner, loser] = saraWon ? [sara, omar] : [omar, sara]
  await expect(loser.getByText('has this chat', { exact: false }).first()).toBeVisible()
  await picture(loser, '04-taken')

  // A planned take over works, after a question.
  await press(loser, 'Take over')
  await loser.getByRole('dialog').getByRole('button', { name: 'Take over' }).click()
  await expect(box(loser)).toBeVisible()
  await expect(box(winner)).toHaveCount(0)
})

test('an emergency is red, on top and loud, and only staff can end it', async ({ browser }) => {
  const [patient, sara] = [await newWindow(browser), await newWindow(browser)]
  await sara.addInitScript(() => {
    const start = OscillatorNode.prototype.start
    Object.assign(window, { tones: 0 })
    OscillatorNode.prototype.start = function (...when) {
      ;(window as unknown as { tones: number }).tones += 1
      start.apply(this, when)
    }
  })
  await logIn(sara, 'Sara')
  await askForStaff(patient, 'first a normal question')
  await line(sara, 'first a normal question').click()
  await say(patient, 'now I have chest pain, tooth 41')
  const emergency = line(sara, 'chest pain, tooth 41')

  await expect(emergency).toContainText('Emergency')
  const isRed = await emergency.evaluate((item) => item.className.includes('bg-red'))
  expect(isRed).toBe(true)
  // Every line above it is an emergency as well.
  const lines = await sara.getByTestId('open-chats').getByRole('button').allTextContents()
  const position = lines.findIndex((words) => words.includes('chest pain, tooth 41'))
  expect(lines.slice(0, position).every((words) => words.includes('Emergency'))).toBe(true)
  await expect(sara.getByText('An emergency is waiting')).toBeVisible()
  await expect(sara).toHaveTitle(/🔴 Emergency/)
  await expect
    .poll(() => sara.evaluate(() => (window as unknown as { tones: number }).tones))
    .toBeGreaterThan(0)
  await expect(sara.getByRole('button', { name: 'Turn on alert sound' })).toHaveCount(0)
  await picture(sara, '05-emergency')
  await expect(chatWindow(patient).getByRole('link', { name: /998/ })).toBeVisible()

  await press(sara, 'Take this chat')
  await press(sara, 'Close chat')
  const question = sara.getByRole('dialog')
  await expect(question).toContainText('End this emergency?')
  await picture(sara, '06-confirm')
  await question.getByRole('button', { name: 'Cancel' }).click()
  await expect(emergency).toBeVisible()
  await press(sara, 'Close chat')
  await question.getByRole('button', { name: 'Close chat' }).click()

  await expect(sara.getByText('This chat is closed.')).toBeVisible()
  await expect(emergency).toHaveCount(0)
  await expect(chatWindow(patient).getByText('Our staff have closed this chat')).toBeVisible()
})

test('Arabic, from right to left, and everything fits the screen', async ({ browser }) => {
  const [patient, sara] = [await newWindow(browser, 'ar-AE'), await newWindow(browser)]
  await logIn(sara, 'Sara')
  await askForStaff(patient, 'أريد تغيير موعد ابنتي', 'ar')
  await line(sara, 'أريد تغيير موعد ابنتي').click()
  await press(sara, 'Take this chat')
  await answer(sara, 'أهلاً بك، ما رقم الحجز؟')
  await expect(chatWindow(patient).getByText('أهلاً بك، ما رقم الحجز؟')).toBeVisible()
  for (let number = 1; number <= 8; number++) await answer(sara, `Line ${number}`)

  // An Arabic message reads from right to left, also on the English dashboard.
  const direction = (page: Page, words: string) =>
    transcript(page).getByText(words).evaluate((item) => getComputedStyle(item).direction)
  expect(await direction(sara, 'أريد تغيير موعد ابنتي')).toBe('rtl')
  expect(await direction(sara, 'Line 1')).toBe('ltr')
  await picture(sara, '07-arabic-message')

  await sara.getByRole('button', { name: 'العربية' }).click()
  await expect(sara.locator('html')).toHaveAttribute('dir', 'rtl')
  expect(await direction(sara, 'أريد تغيير موعد ابنتي')).toBe('rtl')
  expect(await direction(sara, 'Line 1')).toBe('ltr')
  await picture(sara, '08-arabic-dashboard')

  for (const [width, height] of [[1280, 590], [1366, 640], [1024, 600], [1920, 940]]) {
    await sara.setViewportSize({ width, height })
    await expectNoPageScroll(sara, `${width} x ${height}`)
    await expect(sara.getByLabel(word('typeReply', 'ar'))).toBeInViewport({ ratio: 1 })
    await expect(sara.getByRole('button', { name: word('close', 'ar') })).toBeInViewport({ ratio: 1 })
  }
  await sara.reload() // the login, the language and the chat are still there
  await expect(line(sara, 'Line 8')).toContainText(word('you', 'ar'))
})

test('appointments of today and later', async ({ browser, request }) => {
  const slots = await (await request.get('/api/v1/pms/slots?specialty_id=1&branch_id=1')).json()
  const { slot_id } = slots.at(-1)
  const session_id = crypto.randomUUID()
  await request.post('/api/v1/pms/reserve', { data: { slot_id, session_id } })
  const patient = { full_name: 'ليلى التجريبية', phone: '+971501112233', language: 'ar' }
  const booked = await request.post('/api/v1/pms/booking', { data: { slot_id, session_id, patient } })
  const { booking_reference } = await booked.json()

  const sara = await newWindow(browser)
  await logIn(sara, 'Sara')
  await press(sara, 'Appointments')

  const row = sara.getByRole('row').filter({ hasText: booking_reference })
  await expect(row).toContainText('ليلى التجريبية')
  await expect(row).toContainText('•••2233')
  await expect(row).not.toContainText('+971501112233')
  await row.getByRole('button', { name: 'Show: Mobile' }).click()
  await expect(row).toContainText('+971501112233')
  await expectNoPageScroll(sara)
  await picture(sara, '09-appointments')
})

test('a wrong password, and a logout', async ({ page }) => {
  await page.goto('/staff')
  await page.getByLabel('Name').fill('Omar')
  await page.getByLabel('Password').fill('wrong')
  await press(page, 'Log in')
  await expect(page.getByRole('alert')).toHaveText('Wrong name or password.')
  await picture(page, '10-login')

  await logIn(page, 'Omar')
  await press(page, 'Log out')
  await expect(page.getByLabel('Password')).toBeVisible()
  await page.reload()
  await expect(page.getByLabel('Password')).toBeVisible()
})

test('a WhatsApp chat: label, live answers, delivery and a failed message', async ({
  browser,
  request,
}) => {
  const phone = '971500000067' // made up
  const write = (message: string) =>
    request.post('/e2e/whatsapp', { params: { phone, text: message } })
  const received = async () =>
    ((await (await request.get('/e2e/whatsapp', { params: { phone } })).json()) as string[]).join()

  const sara = await newWindow(browser)
  await logIn(sara, 'Sara')
  await write('I want to talk to a person')
  await expect.poll(received).toContain('passing this chat')
  await write('It is about my WhatsApp bill')

  const chat = line(sara, 'It is about my WhatsApp bill')
  await expect(chat).toContainText('WhatsApp')
  await chat.click()
  await press(sara, 'Take this chat')
  await expect(sara.getByText('•••0067')).toBeVisible()
  await expect(sara.getByText('+971500000067')).toHaveCount(0)
  await press(sara, 'Show: Mobile')
  await expect(sara.getByText('+971500000067')).toBeVisible()
  await press(sara, 'Hide: Mobile')
  await answer(sara, 'Hello from the desk')
  await expect.poll(received).toContain('Hello from the desk')
  await expect(transcript(sara).getByText('Sent', { exact: true }).last()).toBeVisible()

  await request.post('/e2e/whatsapp-fails', { params: { code: '131026' } })
  await answer(sara, 'Your bill is ready')
  await expect(transcript(sara)).toContainText('Not delivered: this phone cannot receive it')
  expect(await received()).not.toContain('Your bill is ready')
  await expectNoPageScroll(sara)
  await picture(sara, '10-whatsapp')
  await press(sara, 'Send again')
  await expect.poll(received).toContain('Your bill is ready')
  await expect(transcript(sara)).not.toContainText('Not delivered')

  await press(sara, 'Back to AI')
  await expect.poll(received).toContain('assistant is back')
})

test('a WhatsApp reminder, and the patient confirms', async ({ browser, request }) => {
  const phone = '971500000068' // made up
  const write = (message: string) =>
    request.post('/e2e/whatsapp', { params: { phone, text: message } })
  const received = async () =>
    ((await (await request.get('/e2e/whatsapp', { params: { phone } })).json()) as string[]).join()

  // Department, branch, day, time, name, demo ID, no insurance, yes
  for (const message of ['book', '1', '1', '1', '1', 'Mona Test', '1', '3', '1']) await write(message)
  await expect.poll(received).toContain('Your appointment is booked')
  const reference = (await received()).match(/CC-\w{8}/)![0]

  const sara = await newWindow(browser)
  await logIn(sara, 'Sara')
  await press(sara, 'Appointments')
  const row = sara.getByRole('row').filter({ hasText: reference })
  await expect(row).toContainText('24 h: planned for')
  await expect(row).toContainText('Booked')

  await request.post('/e2e/remind', { params: { seconds: 70 } })
  await expect.poll(received).toContain('Reminder: Mona Test has an appointment')
  await expect(row).toContainText('24 h: Sent')
  await write('1')
  await expect.poll(received).toContain('your appointment is confirmed')
  await expect(row).toContainText('Confirmed') // without a refresh
  await expectNoPageScroll(sara)
  await picture(sara, '11-reminders')
})
