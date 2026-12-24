import { useState, type FormEvent } from 'react'
import { otherLanguage, type Language } from '../i18n'
import { unlockSound } from './alarm'
import { ApiError, logIn } from './api'
import { word, type WordKey } from './words'

interface Props {
  language: Language
  onSwitchLanguage: () => void
  onLogin: (name: string) => void
}

const INPUT = 'mt-1 h-11 w-full rounded-xl border border-line bg-sand px-3 text-base'

export function Login({ language, onSwitchLanguage, onLogin }: Props) {
  const [problem, setProblem] = useState<WordKey | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    unlockSound() // this click also allows the emergency sound
    const form = new FormData(event.currentTarget)
    setBusy(true)
    setProblem(null)
    try {
      const { name } = await logIn(String(form.get('name')), String(form.get('password')))
      onLogin(name)
    } catch (error) {
      const status = error instanceof ApiError ? error.status : 0
      setProblem(status === 401 ? 'wrongLogin' : status === 429 ? 'blocked' : 'failed')
      setBusy(false)
    }
  }

  return (
    <main className="grid min-h-dvh place-items-center bg-sand p-4">
      <form onSubmit={submit} className="w-full max-w-sm rounded-3xl bg-white p-6 shadow-card">
        <div className="flex items-center justify-between">
          <h1 className="text-xl font-bold text-brand-900">{word('title', language)}</h1>
          <button
            type="button"
            lang={otherLanguage(language)}
            onClick={onSwitchLanguage}
            className="min-h-11 rounded-xl px-2 text-sm font-semibold text-brand-700 hover:bg-brand-50"
          >
            {word('switchTo', language)}
          </button>
        </div>
        <p className="text-sm text-ink-soft">{word('demo', language)}</p>
        <label className="mt-4 block text-sm font-medium">
          {word('name', language)}
          <input name="name" required autoFocus autoComplete="username" dir="auto" className={INPUT} />
        </label>
        <label className="mt-3 block text-sm font-medium">
          {word('password', language)}
          <input
            name="password"
            type="password"
            required
            autoComplete="current-password"
            dir="ltr"
            className={INPUT}
          />
        </label>
        {problem && (
          <p role="alert" className="mt-3 text-sm font-medium text-red-700">
            {word(problem, language)}
          </p>
        )}
        <button
          type="submit"
          disabled={busy}
          className="mt-5 h-11 w-full rounded-xl bg-brand-600 font-semibold text-white hover:bg-brand-700 disabled:opacity-60"
        >
          {word('logIn', language)}
        </button>
      </form>
    </main>
  )
}
