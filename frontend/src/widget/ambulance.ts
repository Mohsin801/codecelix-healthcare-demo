import type { Language } from '../i18n'

/**
 * The same numbers as AMBULANCE in backend/app/agents/replies.py, where the sources are listed.
 * They are repeated here on purpose: the widget must show them when the server is offline.
 */
export const AMBULANCE: Record<string, { number: string; country: Record<Language, string> }> = {
  AE: { number: '998', country: { en: 'UAE', ar: 'الإمارات' } },
  SA: { number: '997', country: { en: 'Saudi Arabia', ar: 'السعودية' } },
  QA: { number: '999', country: { en: 'Qatar', ar: 'قطر' } },
}

/** The number of the patient's country, or all of them when it is unknown. */
export function ambulanceFor(country: string | null) {
  const known = country && AMBULANCE[country]
  return known ? [known] : Object.values(AMBULANCE)
}
