import type { Language } from '../i18n'
import { Icon } from '../icons'
import type { ChatList as Chats, EndedChat, OpenChat } from './api'
import { ChannelLabel } from './ChannelLabel'
import { timeOf, waitingTime, word } from './words'

interface Props {
  list: Chats
  staff: string
  selected: string | null
  language: Language
  onSelect: (id: string) => void
}

export function ChatList({ list, staff, selected, language, onSelect }: Props) {
  return (
    <section
      aria-label={word('waitingTitle', language)}
      className="overflow-y-auto border-e border-line bg-white"
    >
      <h2 className="sticky top-0 z-10 border-b border-line bg-white px-4 py-2 text-sm font-semibold">
        {word('waitingTitle', language)}
      </h2>
      {list.open.length === 0 && (
        <div className="px-4 py-8 text-center text-sm">
          <p className="font-semibold">{word('nobodyWaits', language)}</p>
          <p className="text-ink-soft">{word('nobodyWaitsText', language)}</p>
        </div>
      )}
      <ul data-testid="open-chats">
        {list.open.map((chat) => (
          <li key={chat.session_id}>
            <OpenLine
              chat={chat}
              mine={chat.taken_by === staff}
              current={chat.session_id === selected}
              language={language}
              onSelect={onSelect}
            />
          </li>
        ))}
      </ul>
      {list.ended.length > 0 && (
        <details className="border-t border-line" data-testid="ended-chats">
          <summary className="cursor-pointer px-4 py-2.5 text-sm font-semibold text-ink-soft">
            {word('endedTitle', language)} ({list.ended.length})
          </summary>
          <ul>
            {list.ended.map((chat) => (
              <li key={chat.session_id}>
                <EndedLine
                  chat={chat}
                  current={chat.session_id === selected}
                  language={language}
                  onSelect={onSelect}
                />
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  )
}

interface LineProps {
  current: boolean
  language: Language
  onSelect: (id: string) => void
}

function OpenLine(props: LineProps & { chat: OpenChat; mine: boolean }) {
  const { chat, mine, current, language, onSelect } = props
  const look = chat.emergency
    ? `border-s-red-700 ${current ? 'bg-red-200' : 'bg-red-100 hover:bg-red-200'}`
    : current
      ? 'border-s-brand-600 bg-brand-100'
      : 'border-s-transparent hover:bg-brand-50'
  return (
    <button
      type="button"
      aria-current={current || undefined}
      onClick={() => onSelect(chat.session_id)}
      className={`block w-full border-s-4 border-b border-b-line px-3 py-2.5 text-start text-sm ${look}`}
    >
      <span className="flex items-center justify-between gap-2">
        <strong className="truncate font-semibold">
          <bdi>{chat.patient_name ?? word('unknownPatient', language)}</bdi>
        </strong>
        <span className="flex shrink-0 items-center gap-1 text-xs tabular-nums">
          <Icon name="clock" className="size-3.5" />
          {waitingTime(chat.waiting_seconds, language)}
        </span>
      </span>
      <span
        className={`flex items-center gap-1 text-xs font-semibold ${chat.emergency ? 'text-red-800' : 'text-brand-700'}`}
      >
        {chat.emergency && <Icon name="alert" className="size-4" />}
        {word(chat.reason, language)}
      </span>
      {chat.last_text && (
        <span dir="auto" className="mt-0.5 block truncate text-ink-soft">
          {chat.last_text}
        </span>
      )}
      <span className="mt-1 flex items-center gap-2 text-xs">
        <ChannelLabel channel={chat.channel} language={language} />
        {chat.taken_by ? (
          <span className="flex items-center gap-1 rounded-full bg-white/80 px-2 py-0.5 font-medium">
            <Icon name="person" className="size-3.5" />
            <bdi>{mine ? word('you', language) : chat.taken_by}</bdi>
          </span>
        ) : (
          <span className="rounded-full bg-amber-200 px-2 py-0.5 font-semibold text-amber-950">
            {word('waiting', language)}
          </span>
        )}
        {mine && chat.needs_reply && (
          <span className="rounded-full bg-brand-600 px-2 py-0.5 font-semibold text-white">
            {word('newMessage', language)}
          </span>
        )}
      </span>
    </button>
  )
}

function EndedLine({ chat, current, language, onSelect }: LineProps & { chat: EndedChat }) {
  return (
    <button
      type="button"
      aria-current={current || undefined}
      onClick={() => onSelect(chat.session_id)}
      className={`block w-full border-b border-line px-4 py-2 text-start text-xs ${current ? 'bg-brand-100' : 'hover:bg-brand-50'}`}
    >
      <span className="flex justify-between gap-2">
        <bdi className="truncate text-sm font-medium">
          {chat.patient_name ?? word('unknownPatient', language)}
        </bdi>
        <span className="shrink-0">{timeOf(chat.closed_at, language)}</span>
      </span>
      <span className="text-ink-soft">
        {chat.outcome && word(chat.outcome, language)}
        {chat.closed_by && (
          <>
            {' · '}
            <bdi>{chat.closed_by}</bdi>
          </>
        )}
      </span>
      {!chat.answered && (
        <span className="mx-2 font-semibold text-amber-800">{word('unanswered', language)}</span>
      )}
      <ChannelLabel channel={chat.channel} language={language} />
    </button>
  )
}
