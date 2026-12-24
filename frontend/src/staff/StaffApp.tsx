import { useCallback, useEffect, useState } from 'react'
import { directionOf, otherLanguage, type Language } from '../i18n'
import { ApiError, whoAmI } from './api'
import { Dashboard } from './Dashboard'
import { Login } from './Login'
import { word } from './words'

const LANGUAGE_KEY = 'staff-language'
const TRY_AGAIN_MS = 3_000

export function StaffApp() {
  const [language, setLanguage] = useState<Language>(() =>
    localStorage.getItem(LANGUAGE_KEY) === 'ar' ? 'ar' : 'en',
  )
  // undefined: not known yet. null: nobody is logged in.
  const [staff, setStaff] = useState<string | null | undefined>(undefined)
  const [offline, setOffline] = useState(false)

  useEffect(() => {
    localStorage.setItem(LANGUAGE_KEY, language)
    document.documentElement.lang = language
    document.documentElement.dir = directionOf(language)
    document.title = word('title', language)
  }, [language])

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined
    let stopped = false
    async function check() {
      try {
        const { name } = await whoAmI()
        if (!stopped) setStaff(name)
      } catch (error) {
        if (stopped) return
        if (error instanceof ApiError && error.status === 401) return setStaff(null)
        setOffline(true)
        timer = setTimeout(check, TRY_AGAIN_MS)
      }
    }
    void check()
    return () => {
      stopped = true
      clearTimeout(timer)
    }
  }, [])

  const leave = useCallback(() => setStaff(null), [])
  const switchLanguage = () => setLanguage(otherLanguage(language))

  if (staff === undefined) {
    return offline ? (
      <p role="alert" className="p-6 text-center font-medium">
        {word('noServer', language)}
      </p>
    ) : null
  }
  if (staff === null) {
    return <Login language={language} onSwitchLanguage={switchLanguage} onLogin={setStaff} />
  }
  return (
    <Dashboard
      staff={staff}
      language={language}
      onSwitchLanguage={switchLanguage}
      onLoggedOut={leave}
    />
  )
}
