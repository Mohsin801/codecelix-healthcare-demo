import { useEffect, useState } from 'react'
import { directionOf, type Language } from './i18n'
import { LandingPage } from './landing/LandingPage'
import { CallPanel } from './voice/CallPanel'
import { useCall } from './voice/useCall'
import { ChatWidget } from './widget/ChatWidget'
import { useChat } from './widget/useChat'

const LANGUAGE_KEY = 'clinic-language'
const OPEN_KEY = 'clinic-chat-open' // so an open chat is still open after a refresh

function firstLanguage(): Language {
  const saved = localStorage.getItem(LANGUAGE_KEY)
  if (saved === 'ar' || saved === 'en') return saved
  return navigator.language.toLowerCase().startsWith('ar') ? 'ar' : 'en'
}

export function App() {
  // One language for the page and the chat, so they always change together.
  const chat = useChat(firstLanguage)
  const call = useCall()
  const { language } = chat
  const [chatOpen, setChatOpen] = useState(() => sessionStorage.getItem(OPEN_KEY) === 'yes')

  useEffect(() => {
    localStorage.setItem(LANGUAGE_KEY, language)
    document.documentElement.lang = language
    document.documentElement.dir = directionOf(language)
  }, [language])

  function openChat(open: boolean) {
    sessionStorage.setItem(OPEN_KEY, open ? 'yes' : 'no')
    setChatOpen(open)
  }

  return (
    <>
      <LandingPage
        language={language}
        onLanguageChange={chat.switchLanguage}
        onOpenChat={() => openChat(true)}
        onCall={() => {
          openChat(false)
          void call.start(language)
        }}
      />
      <ChatWidget chat={chat} open={chatOpen} onOpenChange={openChat} />
      <CallPanel
        call={call}
        language={language}
        onChat={(callId) => {
          if (callId) chat.continueChat(callId)
          call.close()
          openChat(true)
        }}
      />
    </>
  )
}
