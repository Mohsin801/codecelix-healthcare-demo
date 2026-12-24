import type { Language } from '../i18n'

/** Mirrors VoiceConfig in backend/app/api/voice.py. */
export interface VoiceConfig {
  available: boolean
  public_key: string | null
  assistants: Partial<Record<Language, string>>
  max_seconds: number
}

/** Null when no call is possible: no keys, no public address, or our server is off. */
export async function loadVoiceConfig(): Promise<VoiceConfig | null> {
  try {
    const response = await fetch('/api/v1/voice/config', { signal: AbortSignal.timeout(5_000) })
    const config: VoiceConfig = await response.json()
    return response.ok && config.available ? config : null
  } catch {
    return null
  }
}

/** Frees the time that the caller was holding. Without it the hold ends after 5 minutes. */
export function reportEnd(callId: string): void {
  const url = `/api/v1/voice/calls/${callId}/end`
  void fetch(url, { method: 'POST', keepalive: true }).catch(() => {})
}
