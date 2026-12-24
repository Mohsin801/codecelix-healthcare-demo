import { useEffect, useRef, type ReactNode } from 'react'
import { text, type Language, type TextKey } from '../i18n'
import { Icon, type IconName } from '../icons'
import type { Notice, Option } from './api'
import { AppointmentCard } from './AppointmentCard'
import { OptionButtons } from './OptionButtons'
import type { Chat, UiMessage } from './useChat'

interface Props {
  chat: Chat
  welcomeOptions: Option[]
  hideOptions: boolean
  onChoose: (option: Option) => void
  children: ReactNode // status panels that belong at the end of the chat
}

export function MessageList({ chat, welcomeOptions, hideOptions, onChoose, children }: Props) {
  const { messages, language, connection, busy } = chat
  const list = useRef<HTMLDivElement>(null)
  const last = messages.at(-1)
  const options = last ? (last.sender === 'patient' ? [] : last.options) : welcomeOptions
  const waiting = connection === 'sending' || connection === 'slow'

  useEffect(() => {
    const box = list.current
    if (!box) return
    // Go to the end, but keep the start of a long reply in view, such as the booking reference.
    // The summary is different: there the confirm button at the end matters most.
    const showEnd = last?.sender === 'patient' || last?.card?.kind === 'summary'
    const newest = showEnd ? null : box.querySelector<HTMLElement>('[data-newest]')
    const end = box.scrollHeight - box.clientHeight
    box.scrollTo({ top: newest ? Math.min(end, newest.offsetTop - box.offsetTop - 12) : end })
  }, [messages, last, connection, hideOptions])

  return (
    <div
      ref={list}
      role="log"
      aria-label={text('messages', language)}
      tabIndex={0}
      className="flex-1 scroll-smooth space-y-3 overflow-y-auto overscroll-contain bg-sand px-4 py-4"
    >
      <Bubble mine={false}>
        <Lines>{text('welcome', language)}</Lines>
      </Bubble>
      {messages.map((message) => (
        <div
          key={message.key}
          data-newest={message === last || undefined}
          className="space-y-3 empty:hidden"
        >
          <Message message={message} language={language} />
        </div>
      ))}
      {waiting && <Typing language={language} slow={connection === 'slow'} />}
      {!hideOptions && !waiting && (
        <OptionButtons options={options} disabled={busy} onChoose={onChoose} />
      )}
      {children}
    </div>
  )
}

function Message({ message, language }: { message: UiMessage; language: Language }) {
  const { card, notice } = message
  const words = card ? message.text.replace(card.replaces, '').trim() : message.text
  return (
    <>
      {notice && <NoticeLabel notice={notice} language={language} />}
      {words && (
        <Bubble mine={message.sender === 'patient'}>
          {message.sender === 'staff' && (
            <p className="flex items-center gap-1 text-xs font-semibold text-brand-700">
              <Icon name="person" className="size-4" />
              {text('clinicStaff', language)}
            </p>
          )}
          <Lines>{words}</Lines>
        </Bubble>
      )}
      {card && <AppointmentCard card={card} language={language} />}
    </>
  )
}

function Bubble({ mine, children }: { mine: boolean; children: ReactNode }) {
  const look = mine
    ? 'ms-auto rounded-ee-md bg-brand-600 text-white'
    : 'me-auto rounded-es-md border border-line bg-white'
  return (
    <div
      className={`w-fit max-w-[85%] animate-rise rounded-2xl px-4 py-2.5 text-[0.9375rem] leading-relaxed ${look}`}
    >
      {children}
    </div>
  )
}

/** Each line gets its own direction, because one chat can mix Arabic and English. */
export function Lines({ children }: { children: string }) {
  return children.split('\n').map((line, index) => (
    <p key={index} dir="auto" className="break-words">
      {line.split(/(https?:\/\/\S+)/).map((part, position) =>
        position % 2 ? (
          <a
            key={position}
            href={part}
            target="_blank"
            rel="noopener noreferrer"
            className="font-medium text-brand-700 underline underline-offset-4"
          >
            {/[\u0600-\u06ff]/.test(line) ? text('openMap', 'ar') : text('openMap', 'en')}
          </a>
        ) : (
          part
        ),
      )}
    </p>
  ))
}

const NOTICES: Partial<Record<Notice, { label: TextKey; icon: IconName; look: string }>> = {
  slot_taken: { label: 'slotTaken', icon: 'alert', look: 'bg-amber-100 text-amber-900' },
  insurance_active: { label: 'policyActive', icon: 'check', look: 'bg-brand-100 text-brand-900' },
  insurance_inactive: {
    label: 'policyInactive',
    icon: 'alert',
    look: 'bg-amber-100 text-amber-900',
  },
}

function NoticeLabel({ notice, language }: { notice: Notice; language: Language }) {
  const found = NOTICES[notice]
  if (!found) return null // emergency and handoff have their own panel
  return (
    <p
      className={`flex w-fit animate-rise items-center gap-2 rounded-full px-3 py-1.5 text-sm font-semibold ${found.look}`}
    >
      <Icon name={found.icon} className="size-4" />
      {text(found.label, language)}
    </p>
  )
}

function Typing({ language, slow }: { language: Language; slow: boolean }) {
  return (
    <div className="flex items-center gap-3 text-sm text-ink-soft" role="status" data-testid="typing">
      <span className="flex gap-1 rounded-2xl rounded-es-md border border-line bg-white px-4 py-3.5">
        {[0, 0.15, 0.3].map((delay) => (
          <span
            key={delay}
            className="size-2 animate-dot rounded-full bg-brand-500"
            style={{ animationDelay: `${delay}s` }}
          />
        ))}
      </span>
      <span className={slow ? '' : 'sr-only'}>{text(slow ? 'slow' : 'typing', language)}</span>
    </div>
  )
}
