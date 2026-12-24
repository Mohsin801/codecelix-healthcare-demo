import { useState, type FormEvent, type RefObject } from 'react'
import { text, type TextKey } from '../i18n'
import { Icon } from '../icons'
import type { Step } from './api'
import type { Chat } from './useChat'

const PLACEHOLDERS: Partial<Record<Step, TextKey>> = {
  name: 'typeName',
  phone: 'typePhone',
  national_id: 'typeId',
}

interface Props {
  chat: Chat
  input: RefObject<HTMLInputElement | null>
  onAskQuestion: () => void
}

export function Composer({ chat, input, onAskQuestion }: Props) {
  const [draft, setDraft] = useState('')
  const { language, step, busy, state } = chat
  const placeholder =
    step === 'insurance_number'
      ? 'DEMO-12345678'
      : text((step && PLACEHOLDERS[step]) || 'typeMessage', language)

  function submit(event: FormEvent) {
    event.preventDefault()
    const message = draft.trim()
    if (!message || busy) return // while offline the draft stays in the box
    chat.send({ text: message }, message)
    setDraft('')
  }

  return (
    <form
      onSubmit={submit}
      className="border-t border-line bg-white px-3 pt-3 pb-[max(0.5rem,env(safe-area-inset-bottom))]"
    >
      <div className="flex items-center gap-2">
        {state === 'AI_ACTIVE' && (
          <button
            type="button"
            onClick={onAskQuestion}
            disabled={busy}
            aria-label={text('faq', language)}
            title={text('faq', language)}
            className="grid size-11 shrink-0 place-items-center rounded-full text-brand-700 hover:bg-brand-50 disabled:opacity-50"
          >
            <Icon name="question" className="size-7" strokeWidth={2} />
          </button>
        )}
        <input
          ref={input}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          dir="auto"
          maxLength={1000}
          autoComplete="off"
          enterKeyHint="send"
          placeholder={placeholder}
          aria-label={placeholder}
          className="h-11 min-w-0 flex-1 rounded-full border border-line bg-sand px-4 text-base placeholder:text-ink-soft"
        />
        <button
          type="submit"
          disabled={busy || !draft.trim()}
          aria-label={text('send', language)}
          className="grid size-11 shrink-0 place-items-center rounded-full bg-brand-600 text-white hover:bg-brand-700 disabled:bg-line disabled:text-ink-soft"
        >
          <Icon name="send" className="rtl:-scale-x-100" strokeWidth={2.2} />
        </button>
      </div>
      <p className="mt-1.5 text-center text-xs text-ink-soft">{text('privacy', language)}</p>
    </form>
  )
}
