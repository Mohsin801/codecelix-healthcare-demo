const TRY_AGAIN_MS = 3_000

/**
 * Listens for "something changed" signals. Calls onChange once after every (re)connection too, so
 * nothing that happened in between is missed. Returns a function that stops listening.
 */
export function listen(url: string, onChange: () => void, onLost?: () => void): () => void {
  let source: EventSource
  let timer: ReturnType<typeof setTimeout> | undefined

  function connect() {
    source = new EventSource(url)
    source.onmessage = onChange
    source.onerror = () => {
      onLost?.()
      // After a dropped connection the browser tries again by itself. After an error page it stops.
      if (source.readyState === EventSource.CLOSED) timer = setTimeout(connect, TRY_AGAIN_MS)
    }
  }

  connect()
  return () => {
    clearTimeout(timer)
    source.close()
  }
}

/** Runs one refresh at a time. Signals that arrive meanwhile lead to a single extra run. */
export function oneAtATime(work: () => Promise<void>): () => Promise<void> {
  let running = false
  let again = false
  return async () => {
    again = true
    if (running) return
    running = true
    try {
      while (again) {
        again = false
        await work()
      }
    } finally {
      running = false
    }
  }
}
