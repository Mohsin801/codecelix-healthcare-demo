import { useEffect, useRef } from 'react'

interface Props {
  title: string
  text: string
  action: string
  cancel: string
  danger?: boolean
  onConfirm: () => void
  onCancel: () => void
}

/** Asks before something that is hard to undo. The browser's own dialog traps focus and Escape. */
export function Confirm({ title, text, action, cancel, danger, onConfirm, onCancel }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => dialog.current?.showModal(), [])
  const button = 'h-11 rounded-xl px-4 text-sm font-semibold'
  return (
    <dialog
      ref={dialog}
      aria-label={title}
      onClose={onCancel}
      className="m-auto w-96 rounded-2xl bg-white p-5 text-ink shadow-panel backdrop:bg-ink/50"
    >
      <h2 className="text-lg font-bold">{title}</h2>
      <p className="mt-1 text-sm text-ink-soft">{text}</p>
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" onClick={onCancel} className={`${button} border border-line`}>
          {cancel}
        </button>
        <button
          type="button"
          onClick={onConfirm}
          className={`${button} text-white ${danger ? 'bg-red-700 hover:bg-red-800' : 'bg-brand-600 hover:bg-brand-700'}`}
        >
          {action}
        </button>
      </div>
    </dialog>
  )
}
