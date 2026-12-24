import { useState } from 'react'
import type { Language } from '../i18n'
import { word } from './words'

/** Hidden until staff need it, because others may see the screen. Give it a key for each patient. */
export function PhoneNumber({ phone, language }: { phone: string; language: Language }) {
  const [shown, setShown] = useState(false)
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap">
      <bdi dir="ltr">{shown ? phone : `•••${phone.slice(-4)}`}</bdi>
      <button
        type="button"
        onClick={() => setShown(!shown)}
        aria-label={`${word(shown ? 'hide' : 'show', language)}: ${word('phone', language)}`}
        className="font-semibold text-brand-700 underline"
      >
        {word(shown ? 'hide' : 'show', language)}
      </button>
    </span>
  )
}
