import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import type { Language } from '../i18n'
import { Icon } from '../icons'
import { AppointmentCard } from '../widget/AppointmentCard'
import { Lines } from '../widget/MessageList'
import {
  ApiError,
  finishChat,
  sendAgain,
  sendReply,
  takeChat,
  type ChatDetail,
  type Outcome,
  type TranscriptMessage,
} from './api'
import { ChannelLabel } from './ChannelLabel'
import { Confirm } from './Confirm'
import { isWord, reasonOf, timeOf, word } from './words'

interface Props {
  chat: ChatDetail | null
  waitingForChat: boolean
  staff: string
  language: Language
  drafts: Map<string, string>
  onChanged: () => Promise<void>
}

const FILLED =
  'h-10 rounded-xl bg-brand-600 px-4 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-50'
const OUTLINE =
  'h-9 rounded-xl border border-brand-200 bg-white px-3 text-sm font-semibold text-brand-700 hover:bg-brand-50 disabled:opacity-50'

/** The transcript, the reply box, and the buttons to take or finish a chat. */
export function ChatPanel(props: Props) {
  const { chat, waitingForChat, staff, language, drafts, onChanged } = props
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [question, setQuestion] = useState<Outcome | 'takeOver' | null>(null)

  if (!chat) {
    return (
      <section className="grid place-items-center p-6 text-center text-sm" aria-busy={waitingForChat}>
        {!waitingForChat && (
          <div>
            <Icon name="chat" className="mx-auto size-10 text-brand-500" />
            <p className="mt-2 text-base font-semibold">{word('chooseChat', language)}</p>
            <p className="text-ink-soft">{word('chooseChatText', language)}</p>
          </div>
        )}
      </section>
    )
  }

  const id = chat.session_id
  const waiting = chat.state === 'HUMAN_HANDOFF'
  const mine = waiting && chat.taken_by === staff
  const tooLate = chat.reply_until !== null && new Date(chat.reply_until).getTime() < Date.now()

  /** Returns whether it worked. Whatever happened, the screen then shows the newest state. */
  async function run(action: () => Promise<void>): Promise<boolean> {
    setBusy(true)
    setProblem(null)
    setQuestion(null)
    try {
      await action()
      return true
    } catch (error) {
      const { code, takenBy } = error instanceof ApiError ? error : new ApiError(0)
      setProblem(`${word(isWord(code) ? code : 'failed', language)} ${takenBy ?? ''}`.trim())
      return false
    } finally {
      await onChanged()
      setBusy(false)
    }
  }

  const finish = (outcome: Outcome) => run(() => finishChat(id, outcome, chat.last_alert_id))
  const ask = (outcome: Outcome) => (chat.emergency ? setQuestion(outcome) : void finish(outcome))

  return (
    <section className="flex min-h-0 flex-col" aria-label={word('chats', language)}>
      <header
        className={`flex min-h-12 shrink-0 items-center gap-2 border-b px-4 py-1.5 ${chat.emergency ? 'border-red-300 bg-red-100' : 'border-line bg-white'}`}
      >
        <div className="min-w-0 flex-1">
          <h2 className="flex items-center gap-2 font-semibold">
            <bdi className="truncate">{chat.patient.name ?? word('unknownPatient', language)}</bdi>
            <ChannelLabel channel={chat.channel} language={language} />
          </h2>
          <p className={`text-xs font-semibold ${chat.emergency ? 'text-red-800' : 'text-ink-soft'}`}>
            {word(chat.reason, language)}
          </p>
        </div>
        {mine && (
          <>
            <button
              type="button"
              disabled={busy}
              onClick={() => ask('returned_to_ai')}
              className={OUTLINE}
            >
              {word('giveBack', language)}
            </button>
            <button type="button" disabled={busy} onClick={() => ask('closed')} className={OUTLINE}>
              {word('close', language)}
            </button>
          </>
        )}
      </header>

      <Transcript
        messages={chat.messages}
        language={language}
        onSendAgain={mine && !tooLate && !busy ? (message) => run(() => sendAgain(id, message)) : null}
      />

      <footer className="shrink-0 border-t border-line bg-white px-4 py-2.5">
        {problem && (
          <p role="alert" className="mb-2 text-sm font-semibold text-red-700">
            {problem}
          </p>
        )}
        {mine && tooLate ? (
          <p className="py-1.5 text-sm font-medium text-amber-900">
            {word('windowClosed', language)}
          </p>
        ) : mine ? (
          <ReplyBox
            language={language}
            draft={drafts.get(id) ?? ''}
            busy={busy}
            onDraft={(text) => drafts.set(id, text)}
            onSend={(text) => run(() => sendReply(id, text))}
          />
        ) : waiting ? (
          <div className="flex items-center justify-between gap-3 text-sm">
            <p>
              {chat.taken_by ? (
                <>
                  <strong>
                    <bdi>{chat.taken_by}</bdi>
                  </strong>{' '}
                  {word('hasThisChat', language)}
                </>
              ) : (
                word('takeText', language)
              )}
            </p>
            {chat.taken_by ? (
              <button
                type="button"
                disabled={busy}
                onClick={() => setQuestion('takeOver')}
                className={OUTLINE}
              >
                {word('takeOver', language)}
              </button>
            ) : (
              <button
                type="button"
                disabled={busy}
                onClick={() => run(() => takeChat(id, null))}
                className={FILLED}
              >
                {word('take', language)}
              </button>
            )}
          </div>
        ) : (
          <p className="py-1.5 text-sm text-ink-soft">
            {word(chat.state === 'CLOSED' ? 'isClosed' : 'withAi', language)}
          </p>
        )}
      </footer>

      {question === 'takeOver' && (
        <Confirm
          title={word('takeOverTitle', language)}
          text={word('takeOverText', language)}
          action={word('takeOver', language)}
          cancel={word('cancel', language)}
          onConfirm={() => run(() => takeChat(id, chat.taken_by))}
          onCancel={() => setQuestion(null)}
        />
      )}
      {question && question !== 'takeOver' && (
        <Confirm
          danger
          title={word('endEmergencyTitle', language)}
          text={word('endEmergencyText', language)}
          action={word(question === 'closed' ? 'close' : 'giveBack', language)}
          cancel={word('cancel', language)}
          onConfirm={() => finish(question)}
          onCancel={() => setQuestion(null)}
        />
      )}
    </section>
  )
}

const NEAR_THE_END_PX = 120

interface TranscriptProps {
  messages: TranscriptMessage[]
  language: Language
  /** Empty while this person may not send in this chat. */
  onSendAgain: ((messageId: number) => void) | null
}

function Transcript({ messages, language, onSendAgain }: TranscriptProps) {
  const box = useRef<HTMLDivElement>(null)
  const atEnd = useRef(true)

  useEffect(() => {
    // Someone who is reading older messages stays where they are.
    if (atEnd.current) box.current?.scrollTo({ top: box.current.scrollHeight })
  }, [messages.length])

  return (
    <div
      ref={box}
      role="log"
      tabIndex={0}
      onScroll={({ currentTarget: { scrollHeight, scrollTop, clientHeight } }) => {
        atEnd.current = scrollHeight - scrollTop - clientHeight < NEAR_THE_END_PX
      }}
      className="min-h-0 flex-1 space-y-2.5 overflow-y-auto px-4 py-3"
    >
      {messages.map((message) => (
        <Bubble
          key={message.id}
          message={message}
          language={language}
          onSendAgain={onSendAgain}
        />
      ))}
    </div>
  )
}

const LOOKS = {
  patient: 'me-auto border border-line bg-white',
  ai: 'ms-auto border border-brand-200 bg-brand-50',
  staff: 'ms-auto bg-brand-700 text-white',
}

type BubbleProps = Omit<TranscriptProps, 'messages'> & { message: TranscriptMessage }

/** The patient on one side, the clinic on the other: AI replies light, staff replies dark. */
function Bubble({ message, language, onSendAgain }: BubbleProps) {
  const { sender, card } = message
  const text = card ? message.text.replace(card.replaces, '').trim() : message.text
  const name =
    sender === 'staff' ? message.staff_name : word(sender === 'ai' ? 'ai' : 'patient', language)
  return (
    <div className={`w-fit max-w-[80%] rounded-2xl px-3.5 py-2 text-sm ${LOOKS[sender]}`}>
      <p
        className={`mb-0.5 flex gap-2 text-xs ${sender === 'staff' ? 'text-white/90' : 'text-ink-soft'}`}
      >
        <strong className="font-semibold">
          <bdi>{name}</bdi>
        </strong>
        <time dateTime={message.created_at}>{timeOf(message.created_at, language)}</time>
      </p>
      {text && <Lines>{text}</Lines>}
      {card && (
        <div className="mt-2 text-ink">
          <AppointmentCard card={card} language={language} />
        </div>
      )}
      {message.delivery === 'failed' ? (
        <p className="mt-1.5 flex flex-wrap items-center gap-2 rounded-lg bg-red-100 px-2 py-1 text-xs font-semibold text-red-900">
          <span>
            {word('delivery_failed', language)}: {reasonOf(message.delivery_error, language)}
          </span>
          {onSendAgain && (
            <button type="button" onClick={() => onSendAgain(message.id)} className="underline">
              {word('sendAgain', language)}
            </button>
          )}
        </p>
      ) : (
        message.delivery && (
          <p className={`text-end text-xs ${sender === 'staff' ? 'text-white/90' : 'text-ink-soft'}`}>
            {word(`delivery_${message.delivery}`, language)}
          </p>
        )
      )}
    </div>
  )
}

function ReplyBox(props: {
  language: Language
  draft: string
  busy: boolean
  onDraft: (text: string) => void
  onSend: (text: string) => Promise<boolean>
}) {
  const { language, busy, onDraft, onSend } = props
  const [draft, setDraft] = useState(props.draft)
  const input = useRef<HTMLTextAreaElement>(null)

  useEffect(() => input.current?.focus(), [])

  function change(text: string) {
    setDraft(text)
    onDraft(text)
  }

  async function send() {
    const text = draft.trim()
    if (!text || busy) return
    if (await onSend(text)) change('') // otherwise the text stays, to try again
    input.current?.focus()
  }

  function onKeyDown(event: KeyboardEvent) {
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return
    event.preventDefault()
    void send()
  }

  return (
    <div className="flex items-end gap-2">
      <textarea
        ref={input}
        value={draft}
        onChange={(event) => change(event.target.value)}
        onKeyDown={onKeyDown}
        readOnly={busy}
        dir="auto"
        rows={2}
        maxLength={1000}
        placeholder={word('typeReply', language)}
        aria-label={word('typeReply', language)}
        className="min-w-0 flex-1 resize-none rounded-xl border border-line bg-sand px-3 py-2 text-sm placeholder:text-ink-soft"
      />
      <button type="button" onClick={send} disabled={busy || !draft.trim()} className={FILLED}>
        {word('send', language)}
      </button>
    </div>
  )
}
