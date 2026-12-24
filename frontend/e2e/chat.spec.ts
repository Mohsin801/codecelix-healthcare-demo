import { expect, test, type Page } from '@playwright/test'
import { text, type Language, type TextKey } from '../src/i18n'

// Runs in English and Arabic, on a phone and a desktop. See playwright.config.ts.

let language: Language
const t = (key: TextKey) => text(key, language)
const words = (en: string, ar: string) => (language === 'ar' ? ar : en)

test.beforeEach(async ({ page, locale }) => {
  language = locale?.startsWith('ar') ? 'ar' : 'en'
  await page.goto('/')
})

const chat = (page: Page) => page.getByRole('dialog')
const press = (page: Page, name: string | RegExp) =>
  chat(page).getByRole('button', { name, exact: typeof name === 'string' }).first().click()

/** Run with PICTURES=1 to save screenshots in e2e-results/pictures. */
async function picture(page: Page, name: string, whileWaiting = false) {
  if (!process.env.PICTURES) return
  if (!whileWaiting) await expect(chat(page).getByTestId('typing')).toBeHidden()
  await page.screenshot({ path: `e2e-results/pictures/${test.info().project.name}-${name}.png` })
}

async function type(page: Page, message: string) {
  await chat(page).getByRole('textbox').fill(message)
  await press(page, t('send'))
}

/** Tests run side by side, so each project takes another time of the same day. */
const projectNumber = () =>
  ['desktop-en', 'mobile-ar', 'desktop-ar', 'mobile-en'].indexOf(test.info().project.name)

const openChat = (page: Page) => page.getByRole('button', { name: t('openChat') }).click()

/** From the menu to a held time at the Dubai dentist. */
async function holdTime(page: Page) {
  await openChat(page)
  await press(page, t('book'))
  await press(page, words('Dentistry', 'طب الأسنان'))
  await press(page, /Dubai|دبي/)
  await press(page, /Monday|الاثنين/)
  await chat(page).getByRole('button', { name: /^\d+:\d\d/ }).nth(projectNumber()).click()
  await expect(chat(page).getByRole('timer')).toBeVisible()
}

async function noSidewaysScroll(page: Page) {
  const extra = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  )
  expect(extra).toBeLessThanOrEqual(0)
}

test('books an appointment from symptoms to reference @all', async ({ page }) => {
  await expect(page.locator('html')).toHaveAttribute('dir', words('ltr', 'rtl'))
  await noSidewaysScroll(page)
  await picture(page, '01-landing')
  await openChat(page)
  await expect(chat(page)).toHaveAttribute('dir', words('ltr', 'rtl'))
  await picture(page, '02-welcome')
  await press(page, t('symptoms'))
  await picture(page, '03-symptoms')
  await press(page, words('Tooth or gum pain', 'ألم في الأسنان أو اللثة'))
  await press(page, words('A few days', 'منذ أيام'))
  await press(page, words('An adult', 'شخص بالغ'))
  await press(page, /Riyadh|الرياض/)
  await picture(page, '04-days')
  await press(page, /Tuesday|الثلاثاء/)
  await picture(page, '05-times')
  await chat(page).getByRole('button', { name: /^\d+:\d\d/ }).nth(projectNumber()).click()
  await type(page, words('Sara Test', 'سارة التجريبية'))
  await type(page, '0501234567')
  await picture(page, '06-national-id')
  await type(page, '12345')
  await expect(chat(page).getByRole('log')).toContainText(words('right format', 'لا يطابق صيغة'))
  await press(page, words('Use a demo ID', 'استخدام هوية تجريبية'))
  await press(page, words('Demo Care Insurance', 'ديمو كير للتأمين'))
  await type(page, 'DEMO-12345670')
  await expect(chat(page).getByText(t('policyInactive'))).toBeVisible()
  await press(page, words('Demo Care Insurance', 'ديمو كير للتأمين'))
  await press(page, words('Use a demo policy', 'استخدام وثيقة تجريبية'))
  await expect(chat(page).getByText(t('checkDetails'))).toBeVisible()
  const yes = chat(page).getByRole('button', { name: words('Yes, book it', 'نعم، احجز') })
  await expect(yes).toBeInViewport({ ratio: 1 })
  await picture(page, '07-confirm')
  await press(page, words('Yes, book it', 'نعم، احجز'))

  await expect(chat(page).getByTestId('reference')).toHaveText(/^CC-[A-Z0-9]{8}$/)
  await expect(chat(page).getByTestId('reference')).toBeInViewport({ ratio: 1 })
  await noSidewaysScroll(page)
  await picture(page, '08-booked')

  // The finished card follows a language switch completely.
  const card = chat(page).getByRole('article').last()
  const [here, there] = [/\(Riyadh time\)/, /\(بتوقيت الرياض\)/]
  await expect(card).toContainText(words('Demo Care Insurance', 'ديمو كير للتأمين'))
  await expect(card).toContainText(language === 'ar' ? there : here)
  await press(page, t('switchTo'))
  await expect(card).toContainText(language === 'ar' ? here : there)
  await expect(card).toContainText(words('ديمو كير للتأمين', 'Demo Care Insurance'))
  await expect(card).toContainText(words('د. نورة التجريبية', 'Dr. Demo Noura'))
  await expect(card).toContainText(words('الرياض', 'Riyadh'))
  await picture(page, '09-switched-card')

  const reference = await chat(page).getByTestId('reference').textContent()
  await page.reload()
  await expect(chat(page).getByTestId('reference')).toHaveText(reference!)
})

test('an emergency shows the ambulance numbers', async ({ page }) => {
  await openChat(page)
  await type(page, words('I have chest pain', 'صدري يعورني'))

  await expect(chat(page).getByRole('link', { name: /998/ })).toHaveAttribute('href', 'tel:998')
  await picture(page, '10-emergency')
  await page.reload()
  await expect(chat(page).getByRole('link', { name: /998/ })).toBeVisible()
  await press(page, t('newChat'))
  await expect(chat(page).getByRole('button', { name: t('book') })).toBeVisible()
})

test('a handoff pauses the assistant', async ({ page }) => {
  await openChat(page)
  await press(page, t('staff'))
  await expect(chat(page).getByText(t('handoffTitle'))).toBeVisible()
  await type(page, words('It is about my last visit', 'بخصوص زيارتي السابقة'))
  await expect(chat(page).getByRole('textbox')).toHaveValue('')
  await picture(page, '11-handoff')
})

test('a time that someone else takes first', async ({ page, request }) => {
  await openChat(page)
  await press(page, t('book'))
  await press(page, words('Dentistry', 'طب الأسنان'))
  await press(page, /Dubai|دبي/)
  // Every project has its own day here, because this test takes all doctors of one time.
  const [weekday, button] = projectNumber() ? [3, /Wednesday|الأربعاء/] : [0, /Sunday|الأحد/]
  await press(page, button as RegExp)
  const time = chat(page).getByRole('button', { name: /^\d+:\d\d/ }).first()
  await expect(time).toBeVisible()
  // Another patient holds every Dubai dentist time of the page through the API.
  const branch = await request.get('/api/v1/pms/slots?specialty_id=2&branch_id=1')
  const label = (await time.textContent())!.match(/\d+:\d\d/)![0]
  for (const slot of await branch.json()) {
    const [, day, hour, minute] = slot.start_local.match(/^(.*)T(\d\d):(\d\d)/)
    if (new Date(day).getUTCDay() !== weekday) continue // other tests use the other days
    if (`${Number(hour) % 12 || 12}:${minute}` !== label) continue
    const session_id = crypto.randomUUID()
    await request.post('/api/v1/pms/reserve', { data: { slot_id: slot.slot_id, session_id } })
  }
  await time.click()

  await expect(chat(page).getByText(t('slotTaken'))).toBeVisible()
  await expect(chat(page).getByRole('button', { name: /^\d+:\d\d/ }).first()).toBeVisible()
  await picture(page, '12-slot-taken')
})

test('an ended hold can be renewed, also after a refresh', async ({ page, request }) => {
  await page.clock.install()
  await holdTime(page)
  await picture(page, '13-hold')
  const session_id = await page.evaluate(() => sessionStorage.getItem('clinic-chat')!)
  await request.post('/e2e/end-hold', { params: { session_id } })
  await page.clock.fastForward('05:01')

  await expect(chat(page).getByText(t('expiredTitle'))).toBeVisible()
  await picture(page, '14-expired')
  await page.reload()
  await expect(chat(page).getByText(t('expiredTitle'))).toBeVisible()
  await press(page, t('renew'))
  await expect(chat(page).getByRole('timer')).toBeVisible()
  await expect(chat(page).getByRole('textbox')).toHaveAttribute('placeholder', t('typeName'))
})

test('a slow answer and a server that is offline', async ({ page }) => {
  await openChat(page)
  await type(page, words('this is a slow one', 'هذه رسالة slow بطيئة جداً'))
  await expect(chat(page).getByText(t('slow'))).toBeVisible()
  await picture(page, '15-slow', true)
  await expect(chat(page).getByText(t('slow'))).toBeHidden()

  await page.route('**/api/**', (route) => route.abort())
  await type(page, words('my tooth hurts', 'ضرسي يعورني'))
  await expect(chat(page).getByText(t('offlineTitle'))).toBeVisible()
  await picture(page, '16-offline')
  await page.unroute('**/api/**')
  await expect(chat(page).getByRole('button', { name: words('A few days', 'منذ أيام') })).toBeVisible()
  await expect(chat(page).getByText(t('offlineTitle'))).toBeHidden()
})

test('questions and the language switch', async ({ page }) => {
  await openChat(page)
  await press(page, t('faq'))
  await picture(page, '17-questions')
  await press(page, words('How can I pay?', 'ما هي طرق الدفع؟'))
  await expect(chat(page).getByRole('button', { name: t('book') })).toBeVisible()
  await press(page, t('book'))
  await expect(chat(page).getByRole('button', { name: /Dentistry|طب الأسنان/ })).toBeVisible()
  await press(page, t('switchTo'))

  await expect(chat(page)).toHaveAttribute('dir', words('rtl', 'ltr'))
  await expect(
    chat(page).getByRole('button', { name: words('طب الأسنان', 'Dentistry') }),
  ).toBeVisible()
  await expect(page.locator('html')).toHaveAttribute('dir', words('rtl', 'ltr'))
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(
    text('heroTitle', language === 'ar' ? 'en' : 'ar'),
  )
  await picture(page, '18-switched')
})

test('works with the keyboard', async ({ page }) => {
  await page.getByRole('button', { name: t('openChat') }).focus()
  await page.keyboard.press('Enter')
  await expect(chat(page)).toBeVisible()
  await chat(page).getByRole('textbox').focus()
  await page.keyboard.press('Escape')
  await expect(chat(page)).toBeHidden()
  await expect(page.getByRole('button', { name: t('openChat') })).toBeFocused()
})

test('the chat covers neither the demo banner nor the text of the page @all', async ({ page }) => {
  const isPhone = test.info().project.name.startsWith('mobile')
  test.skip(isPhone, 'on a phone the chat fills the whole screen')
  const banner = page.getByTestId('demo-banner')
  const launcher = page.getByRole('button', { name: t('openChat') })

  for (const [width, height] of [[1280, 590], [1366, 640], [1024, 600], [1920, 940]]) {
    await page.setViewportSize({ width, height })
    // The button is beside every text, so it can cover none of them while scrolling.
    const button = (await launcher.boundingBox())!
    const covered = await page.locator('main :is(h1, h2, h3, p, a, button)').evaluateAll(
      (items, box) =>
        items.filter((item) => {
          const { left, right } = item.getBoundingClientRect()
          return right > box.x && left < box.x + box.width
        }).length,
      button,
    )
    expect(covered, `texts under the button at ${width}`).toBe(0)

    await openChat(page)
    const bannerBox = (await banner.boundingBox())!
    const chatBox = (await chat(page).boundingBox())!
    expect(chatBox.y, `chat at ${width}`).toBeGreaterThanOrEqual(bannerBox.y + bannerBox.height)
    await picture(page, `20-open-${width}`)
    await press(page, t('closeChat'))
  }
})
