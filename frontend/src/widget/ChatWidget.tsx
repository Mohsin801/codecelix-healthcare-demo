import { useEffect, useRef, useState } from 'react'
import { directionOf, otherLanguage, text } from '../i18n'
import { Icon } from '../icons'
import type { Option } from './api'
import { Composer } from './Composer'
import { MessageList } from './MessageList'
import {
  EmergencyPanel,
  ExpiredPanel,
  FailedPanel,
  HandoffPanel,
  HoldTimer,
  OfflinePanel,
  Progress,
  useSecondsLeft,
} from './StatusPanels'
import type { Chat } from './useChat'

interface Props {
  chat: Chat
  open: boolean
  onOpenChange: (open: boolean) => void
}

/** The floating button and the chat window. */
export function ChatWidget({ chat, open, onOpenChange }: Props) {
  const { language, state, step } = chat
  const input = useRef<HTMLInputElement>(null)
  const launcher = useRef<HTMLButtonElement>(null)

  const secondsLeft = useSecondsLeft(chat.holdUntil)
  const expired = secondsLeft === 0 && !chat.busy
  const handedOff = state === 'HUMAN_HANDOFF'
  const handoff = chat.messages.findLast(
    ({ notice }) => notice === 'emergency' || notice === 'handoff',
  )
  const emergency = handedOff && handoff?.notice === 'emergency'

  useEffect(() => {
    // On a phone, focusing the box would open the keyboard over the buttons.
    if (open && window.matchMedia?.('(min-width: 640px)').matches) input.current?.focus()
  }, [open, chat.busy])

  // Staff may answer while the window is closed.
  const staffMessages = chat.messages.filter(({ sender }) => sender === 'staff').length
  const [seen, setSeen] = useState(0)
  useEffect(() => {
    if (open) setSeen(staffMessages)
  }, [open, staffMessages])
  const unread = Math.max(0, staffMessages - seen)

  function close() {
    onOpenChange(false)
    requestAnimationFrame(() => launcher.current?.focus())
  }

  const choose = (option: Option) => chat.send({ choice: option.value }, option.label)
  const press = (value: string, label: string) => choose({ value, label })
  const status = emergency
    ? 'emergencyTitle'
    : handedOff
      ? chat.staffJoined
        ? 'staffHere'
        : 'staffStatus'
      : chat.connection === 'offline'
        ? 'offlineStatus'
        : 'assistantStatus'

  if (!open) {
    return (
      <button
        ref={launcher}
        type="button"
        onClick={() => onOpenChange(true)}
        aria-label={text(unread ? 'openChatUnread' : 'openChat', language)}
        title={text(unread ? 'openChatUnread' : 'openChat', language)}
        // Round on most screens, so it fits in the empty margin beside the page and covers no text.
        className="fixed end-5 bottom-5 z-40 flex h-14 min-w-14 items-center justify-center gap-2.5 rounded-full bg-brand-600 font-semibold text-white shadow-panel transition-colors hover:bg-brand-700 min-[1600px]:px-6"
      >
        <Icon name="chat" className="size-7" />
        {unread > 0 && (
          <span
            data-testid="unread"
            className="absolute -end-1 -top-1 grid h-6 min-w-6 animate-rise place-items-center rounded-full border-2 border-white bg-red-600 px-1 text-xs font-bold"
          >
            {unread}
          </span>
        )}
        <span className="hidden min-[1600px]:inline">{text('openChat', language)}</span>
      </button>
    )
  }

  const next = otherLanguage(language)
  const headerButton =
    'grid h-11 min-w-11 place-items-center rounded-xl hover:bg-white/15 disabled:opacity-50'
  return (
    <div
      role="dialog"
      aria-label={text('assistant', language)}
      dir={directionOf(language)}
      lang={language}
      onKeyDown={(event) => event.key === 'Escape' && close()}
      // On larger screens the height leaves room for the demo banner at the top of the page.
      className="fixed inset-0 z-50 flex h-dvh animate-rise flex-col overflow-hidden bg-white sm:inset-auto sm:end-5 sm:bottom-3 sm:h-[min(44rem,calc(100dvh-4.75rem))] sm:w-[25.5rem] lg:h-[min(44rem,calc(100dvh-3.5rem))] sm:rounded-3xl sm:shadow-panel"
    >
      <header
        className={`flex items-center gap-1 py-3 ps-4 pe-2 text-white ${emergency ? 'bg-red-800' : 'bg-brand-600'}`}
      >
        <span className="me-2 hidden size-10 shrink-0 place-items-center rounded-2xl bg-white/15 min-[400px]:grid">
          <Icon name={handedOff ? 'person' : 'chat'} className="size-6" />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="truncate font-semibold">{text('assistant', language)}</h2>
          <p className="truncate text-xs text-white/90">{text(status, language)}</p>
        </div>
        <button
          type="button"
          lang={next}
          onClick={() => chat.switchLanguage(next)}
          className={`${headerButton} px-2 text-sm font-semibold`}
        >
          {text('switchTo', language)}
        </button>
        <button
          type="button"
          onClick={chat.startNewChat}
          aria-label={text('newChat', language)}
          title={text('newChat', language)}
          className={headerButton}
        >
          <Icon name="restart" />
        </button>
        <button
          type="button"
          onClick={close}
          aria-label={text('closeChat', language)}
          title={text('closeChat', language)}
          className={headerButton}
        >
          <Icon name="close" />
        </button>
      </header>

      {emergency && <EmergencyPanel country={handoff.country} language={language} />}
      {handedOff && !emergency && (
        <HandoffPanel language={language} staffJoined={chat.staffJoined} />
      )}
      {step && <Progress step={step} language={language} />}
      {secondsLeft !== null && secondsLeft > 0 && (
        <HoldTimer seconds={secondsLeft} language={language} />
      )}

      <MessageList
        chat={chat}
        welcomeOptions={[
          { value: 'action:book', label: text('book', language) },
          { value: 'action:symptoms', label: text('symptoms', language) },
          { value: 'action:faq', label: text('faq', language) },
          { value: 'action:staff', label: text('staff', language) },
        ]}
        hideOptions={expired || handedOff}
        onChoose={choose}
      >
        {expired && (
          <ExpiredPanel
            language={language}
            onRenew={() => press('hold:renew', text('renew', language))}
            onOther={() => press('hold:other', text('otherTime', language))}
          />
        )}
        {chat.connection === 'failed' && <FailedPanel language={language} onRetry={chat.retry} />}
        {chat.connection === 'offline' && <OfflinePanel language={language} />}
      </MessageList>

      <Composer
        chat={chat}
        input={input}
        onAskQuestion={() => press('action:faq', text('faq', language))}
      />
    </div>
  )
}
