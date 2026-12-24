import type { Language } from '../i18n'
import type { Channel } from './api'
import { word } from './words'

/** Website chats have no label, because they are the normal case. */
export function ChannelLabel({ channel, language }: { channel: Channel; language: Language }) {
  if (channel === 'web') return null
  return (
    <span className={`shrink-0 rounded-full px-2 py-0.5 text-xs font-semibold text-white ${channel === 'voice' ? 'bg-indigo-800' : 'bg-emerald-800'}`}>
      {word(channel, language)}
    </span>
  )
}
