import { useEffect, useRef, useState } from 'react'
import { otherLanguage, type Language } from '../i18n'
import { Icon } from '../icons'
import { unlockSound, useAlarm } from './alarm'
import { logOut, type OpenChat } from './api'
import { Appointments } from './Appointments'
import { ChatList } from './ChatList'
import { ChatPanel } from './ChatPanel'
import { PatientPanel } from './PatientPanel'
import { useChats } from './useChats'
import { word } from './words'

interface Props {
  staff: string
  language: Language
  onSwitchLanguage: () => void
  onLoggedOut: () => void
}

const RED_BAR =
  'shrink-0 border-b border-red-300 bg-red-100 px-4 py-1.5 text-sm font-semibold text-red-900'
const BAR_BUTTON = 'h-9 rounded-lg px-3 text-sm font-semibold hover:bg-white/15'

/** Fills the window exactly. Only the columns scroll, so the reply box is always in view. */
export function Dashboard({ staff, language, onSwitchLanguage, onLoggedOut }: Props) {
  const { list, detail, selected, online, updates, refresh, select } = useChats(onLoggedOut)
  const [tab, setTab] = useState<'chats' | 'appointments'>('chats')
  // Unsent text of each chat, so that it can never end up in the chat of another patient.
  const drafts = useRef(new Map<string, string>())

  const untaken = list.open.filter((chat) => chat.taken_by === null)
  // Also when a patient whose chat I have writes an emergency while I am looking at something else.
  const unseen = (chat: OpenChat) =>
    chat.taken_by === staff &&
    chat.needs_reply &&
    (chat.session_id !== selected || tab !== 'chats')
  const emergency = list.open.find(
    (chat) => chat.emergency && (chat.taken_by === null || unseen(chat)),
  )
  const soundAllowed = useAlarm(emergency !== undefined)

  useEffect(() => {
    const count = untaken.length ? `(${untaken.length}) ` : ''
    const alert = emergency ? `🔴 ${word('emergency', language)} · ` : ''
    document.title = `${count}${alert}${word('title', language)}`
  }, [untaken.length, emergency, language])

  async function leave() {
    await logOut().catch(() => {}) // without a server the login page is still the right place
    onLoggedOut()
  }

  function openEmergency() {
    setTab('chats')
    select(emergency!.session_id)
  }

  return (
    <div className="flex h-dvh flex-col overflow-hidden bg-sand">
      <header className="flex h-12 shrink-0 items-center gap-2 bg-brand-900 px-4 text-white">
        <h1 className="font-bold">{word('title', language)}</h1>
        <span className="me-2 hidden text-xs text-white/80 lg:inline">{word('demo', language)}</span>
        <nav className="flex gap-1">
          {(['chats', 'appointments'] as const).map((name) => (
            <button
              key={name}
              type="button"
              aria-current={tab === name ? 'page' : undefined}
              onClick={() => setTab(name)}
              className={`${BAR_BUTTON} ${tab === name ? 'bg-white/20' : ''}`}
            >
              {word(name, language)}
              {name === 'chats' && untaken.length > 0 && (
                <span className="ms-2 rounded-full bg-white px-2 py-0.5 text-xs text-brand-900">
                  {untaken.length}
                </span>
              )}
            </button>
          ))}
        </nav>
        <span className="flex-1" />
        {!soundAllowed && (
          <button
            type="button"
            onClick={unlockSound}
            className="flex h-9 items-center gap-1.5 rounded-lg bg-amber-300 px-3 text-sm font-semibold text-amber-950"
          >
            <Icon name="bell" className="size-4" />
            {word('soundOn', language)}
          </button>
        )}
        <span className="flex items-center gap-1 px-2 text-sm font-medium" data-testid="me">
          <Icon name="person" className="size-4" />
          <bdi>{staff}</bdi>
        </span>
        <button
          type="button"
          lang={otherLanguage(language)}
          onClick={onSwitchLanguage}
          className={BAR_BUTTON}
        >
          {word('switchTo', language)}
        </button>
        <button type="button" onClick={leave} className={BAR_BUTTON}>
          {word('logOut', language)}
        </button>
      </header>

      {!online && (
        <p role="alert" className="shrink-0 bg-amber-200 px-4 py-1.5 text-sm font-semibold text-amber-950">
          {word('noServer', language)}
        </p>
      )}
      {list.tunnel_down && (
        <p role="alert" className={RED_BAR}>
          {word('tunnelDown', language)}
        </p>
      )}
      {list.whatsapp_problem && (
        <p role="alert" className={RED_BAR}>
          {list.whatsapp_problem === '190'
            ? word('whatsappExpired', language)
            : `${word('whatsappBroken', language)} ${list.whatsapp_problem}`}
        </p>
      )}
      {emergency && (
        <div
          role="alert"
          className="flex shrink-0 items-center gap-3 bg-red-700 px-4 py-1.5 font-semibold text-white"
        >
          <Icon name="alert" className="size-6 animate-pulse" />
          <span>{word('emergencyWaiting', language)}</span>
          <button
            type="button"
            onClick={openEmergency}
            className="h-8 rounded-lg bg-white px-4 text-sm font-bold text-red-800"
          >
            {word('openIt', language)}
          </button>
        </div>
      )}

      {tab === 'appointments' ? (
        <Appointments language={language} updates={updates} />
      ) : (
        <main className="grid min-h-0 flex-1 grid-rows-[minmax(0,1fr)] grid-cols-[17rem_minmax(0,1fr)] xl:grid-cols-[18.75rem_minmax(0,1fr)_17.5rem]">
          <ChatList
            list={list}
            staff={staff}
            selected={selected}
            language={language}
            onSelect={select}
          />
          <ChatPanel
            key={selected}
            chat={detail}
            waitingForChat={selected !== null}
            staff={staff}
            language={language}
            drafts={drafts.current}
            onChanged={refresh}
          />
          <PatientPanel chat={detail} language={language} />
        </main>
      )}
    </div>
  )
}
