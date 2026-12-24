import { useEffect, useState } from 'react'

const REPEAT_MS = 10_000

let audio: AudioContext | null = null
const context = () => (audio ??= new AudioContext())

/** Chrome keeps the sound off until the first click or key on the page. */
export function unlockSound() {
  void context().resume()
}

/** Two short tones, made here so that no sound file is needed. */
function ring() {
  const { currentTime, destination } = context()
  for (const [delay, frequency] of [
    [0, 880],
    [0.25, 660],
    [0.5, 880],
  ]) {
    const start = currentTime + delay
    const tone = context().createOscillator()
    const volume = context().createGain()
    tone.frequency.value = frequency
    volume.gain.setValueAtTime(0.25, start)
    volume.gain.exponentialRampToValueAtTime(0.001, start + 0.22)
    tone.connect(volume).connect(destination)
    tone.start(start)
    tone.stop(start + 0.22)
  }
}

/** Rings at once and then every 10 seconds while `active`. Returns whether sound is allowed. */
export function useAlarm(active: boolean): boolean {
  const [allowed, setAllowed] = useState(() => context().state === 'running')

  useEffect(() => {
    const update = () => setAllowed(context().state === 'running')
    context().addEventListener('statechange', update)
    // Any click will do, so the button for it is only a hint.
    window.addEventListener('pointerdown', unlockSound)
    window.addEventListener('keydown', unlockSound)
    update()
    return () => {
      context().removeEventListener('statechange', update)
      window.removeEventListener('pointerdown', unlockSound)
      window.removeEventListener('keydown', unlockSound)
    }
  }, [])

  useEffect(() => {
    if (!active || !allowed) return
    ring()
    const timer = setInterval(ring, REPEAT_MS)
    return () => clearInterval(timer)
  }, [active, allowed])

  return allowed
}
