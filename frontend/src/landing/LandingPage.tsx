import clinic from '../../../data/clinic.json'
import { otherLanguage, text, type Language, type TextKey } from '../i18n'
import { Icon, isIcon } from '../icons'

interface Props {
  language: Language
  onLanguageChange: (language: Language) => void
  onOpenChat: () => void
  onCall: () => void
}

const STEPS: [TextKey, TextKey][] = [
  ['how1', 'how1Text'],
  ['how2', 'how2Text'],
  ['how3', 'how3Text'],
]
// The wide margin from md on keeps the text clear of the floating chat button.
const WIDTH = 'mx-auto max-w-[84rem] px-5 md:px-24'

/** A simple page for the fake clinic, so the widget is shown where patients would meet it. */
export function LandingPage({ language, onLanguageChange, onOpenChat, onCall }: Props) {
  const t = (key: TextKey) => text(key, language)
  const name = (item: { name_en: string; name_ar: string }) =>
    language === 'ar' ? item.name_ar : item.name_en

  return (
    <>
      <p data-testid="demo-banner" className="bg-brand-900 px-5 py-2 text-center text-sm text-brand-50">{t('demoBar')}</p>
      <header className={`${WIDTH} flex items-center justify-between gap-4 py-4`}>
        <a href="/" className="flex items-center gap-2.5 text-lg font-bold">
          <img src="/favicon.svg" alt="" className="size-9" />
          {t('clinicName')}
        </a>
        <nav className="flex items-center gap-6 font-medium">
          <a href="#departments" className="hidden hover:text-brand-700 md:block">
            {t('departments')}
          </a>
          <a href="#branches" className="hidden hover:text-brand-700 md:block">
            {t('branches')}
          </a>
          <button
            type="button"
            lang={otherLanguage(language)}
            onClick={() => onLanguageChange(otherLanguage(language))}
            className="min-h-11 rounded-xl border border-line px-4 font-semibold text-brand-700 hover:bg-brand-50"
          >
            {t('switchTo')}
          </button>
        </nav>
      </header>

      <main>
        <section className="bg-sand">
          <div className={`${WIDTH} grid items-center gap-12 py-14 lg:grid-cols-[1.1fr_1fr] lg:py-20`}>
            <div>
              <h1 className="max-w-xl text-4xl leading-tight font-bold text-balance md:text-5xl md:leading-tight">
                {t('heroTitle')}
              </h1>
              <p className="mt-5 max-w-lg text-lg leading-relaxed text-ink-soft">{t('heroText')}</p>
              <div className="mt-8 flex flex-wrap gap-3">
                <button
                  type="button"
                  onClick={onOpenChat}
                  className="inline-flex min-h-13 items-center gap-2.5 rounded-2xl bg-brand-600 px-7 text-lg font-semibold text-white hover:bg-brand-700"
                >
                  <Icon name="chat" className="size-6" />
                  {t('startChat')}
                </button>
                <button
                  type="button"
                  onClick={onCall}
                  className="inline-flex min-h-13 items-center gap-2.5 rounded-2xl border border-brand-600 bg-white px-7 text-lg font-semibold text-brand-700 hover:bg-brand-50"
                >
                  <Icon name="phone" className="size-6" />
                  {t('callClinic')}
                </button>
              </div>
              <p className="mt-5 max-w-lg text-sm text-ink-soft">{t('notDoctor')}</p>
            </div>
            <HowItWorks language={language} />
          </div>
        </section>

        <section id="departments" className={`${WIDTH} py-16`}>
          <h2 className="text-3xl font-bold">{t('departments')}</h2>
          <p className="mt-2 text-ink-soft">{t('departmentsText')}</p>
          <ul className="mt-8 grid grid-cols-2 gap-x-6 gap-y-8 sm:grid-cols-3 lg:grid-cols-5">
            {clinic.specialties.map((item) => (
              <li key={item.code}>
                <span className="grid size-14 place-items-center rounded-2xl bg-brand-50 text-brand-600">
                  {isIcon(item.code) && <Icon name={item.code} className="size-8" />}
                </span>
                <h3 className="mt-3 text-lg font-semibold">{name(item)}</h3>
              </li>
            ))}
          </ul>
        </section>

        <section id="branches" className="bg-brand-900 text-white">
          <div className={`${WIDTH} py-16`}>
            <h2 className="text-3xl font-bold">{t('branches')}</h2>
            <p className="mt-2 text-brand-100">{t('hours')}</p>
            <ul className="mt-8 grid divide-y divide-white/15 border-y border-white/15 md:grid-cols-3 md:divide-x md:divide-y-0 rtl:md:divide-x-reverse">
              {clinic.branches.map((branch) => (
                <li key={branch.code} className="py-6 md:px-6 md:first:ps-0">
                  <h3 className="text-lg font-semibold">{name(branch)}</h3>
                  <a
                    href={branch.maps_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="mt-1 inline-flex min-h-11 items-center gap-1.5 text-brand-100 underline underline-offset-4 hover:text-white"
                  >
                    <Icon name="pin" />
                    {t('openMap')}
                  </a>
                </li>
              ))}
            </ul>
          </div>
        </section>
      </main>
      <footer className={`${WIDTH} pt-8 pb-28 text-sm text-ink-soft`}>{t('footer')}</footer>
    </>
  )
}

/** The three steps, drawn as a short chat. */
function HowItWorks({ language }: { language: Language }) {
  return (
    <div className="rounded-3xl bg-white p-6 shadow-card md:p-8">
      <h2 className="text-xl font-bold">{text('howTitle', language)}</h2>
      <ol className="mt-5 space-y-5">
        {STEPS.map(([title, details], index) => (
          <li key={title} className="flex gap-4">
            <span className="grid size-9 shrink-0 place-items-center rounded-full bg-brand-600 font-semibold text-white">
              {index + 1}
            </span>
            <div>
              <h3 className="font-semibold">{text(title, language)}</h3>
              <p className="mt-0.5 leading-relaxed text-ink-soft">{text(details, language)}</p>
            </div>
          </li>
        ))}
      </ol>
    </div>
  )
}
