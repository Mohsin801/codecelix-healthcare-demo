import VapiModule from '@vapi-ai/web'

/** The parts of Vapi's SDK that we use. */
export interface Phone {
  on(event: string, listener: (value?: unknown) => void): unknown
  start(assistantId: string): Promise<{ id?: string } | null>
  stop(): Promise<void>
  setMuted(muted: boolean): void
}

type Constructor = new (publicKey: string) => Phone

/**
 * This file is loaded only when somebody presses "Call the clinic", because the SDK is larger than
 * the rest of the website. The browser tests replace it with a fake one (see e2e/voice.spec.ts).
 */
export function createPhone(publicKey: string): Phone {
  // The package is in an older format, so its class can be one level deeper.
  const inner = (VapiModule as unknown as { default?: Constructor }).default
  return new (inner ?? (VapiModule as unknown as Constructor))(publicKey)
}
