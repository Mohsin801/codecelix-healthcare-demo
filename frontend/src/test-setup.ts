import { cleanup } from '@testing-library/react'
import { afterEach, beforeEach, vi } from 'vitest'

// jsdom does not implement scrolling.
Element.prototype.scrollTo = () => {}
// Nor the browser's own dialogs.
HTMLDialogElement.prototype.showModal = function () {
  this.open = true
}

/** jsdom has no EventSource. A test sends a signal with FakeEventSource.signal(). */
export class FakeEventSource {
  static readonly CLOSED = 2
  static open: FakeEventSource[] = []
  static signal() {
    for (const source of FakeEventSource.open) source.onmessage?.()
  }

  readyState = 1
  onmessage: (() => void) | null = null
  onerror: (() => void) | null = null

  constructor(readonly url: string) {
    FakeEventSource.open.push(this)
  }
  close() {
    this.readyState = FakeEventSource.CLOSED
    FakeEventSource.open = FakeEventSource.open.filter((source) => source !== this)
  }
  /** The server answered with an error page. */
  fail() {
    this.close()
    this.onerror?.()
  }
}

beforeEach(() => {
  FakeEventSource.open = []
  vi.stubGlobal('EventSource', FakeEventSource)
  sessionStorage.clear()
  localStorage.clear()
})
afterEach(cleanup)
