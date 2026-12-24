import { Icon, isIcon } from '../icons'
import type { Option } from './api'

interface Props {
  options: Option[]
  disabled: boolean
  onChoose: (option: Option) => void
}

const BASE =
  'min-h-11 rounded-xl border px-3.5 py-2 text-sm font-medium transition-colors disabled:opacity-50'
const OUTLINE = `${BASE} border-brand-200 bg-white text-brand-700 hover:border-brand-500 hover:bg-brand-50`
const FILLED = `${BASE} border-brand-600 bg-brand-600 text-white hover:bg-brand-700`
const QUIET = `${BASE} border-transparent bg-transparent text-ink-soft underline underline-offset-4 hover:text-ink`

/** The buttons of the last reply. Days and times are a grid, departments have an icon. */
export function OptionButtons({ options, disabled, onChoose }: Props) {
  if (options.length === 0) return null
  const kind = options[0].value.split(':')[0]
  const isQuiet = ({ value }: Option) =>
    value.startsWith('page:') || value === 'action:back' || value === 'confirm:cancel'

  function button(option: Option, className: string) {
    const [type, code] = option.value.split(':')
    const icon = type === 'specialty' && isIcon(code) ? code : null
    return (
      <button
        key={option.value}
        type="button"
        disabled={disabled}
        onClick={() => onChoose(option)}
        className={icon ? `${className} flex items-center gap-2.5 text-start` : className}
      >
        {icon && <Icon name={icon} className="size-6 shrink-0 text-brand-500" />}
        {option.label}
      </button>
    )
  }

  const main = options.filter((option) => !isQuiet(option))
  const quiet = options.filter(isQuiet)
  const layout =
    kind === 'day' || kind === 'slot'
      ? 'grid grid-cols-3 gap-2 [&>button]:px-1'
      : kind === 'specialty'
        ? 'grid grid-cols-2 gap-2'
        : kind === 'faq' || kind === 'branch'
          ? 'grid gap-2 [&>button]:text-start'
          : 'flex flex-wrap gap-2'

  return (
    <div className="animate-rise space-y-1">
      <div className={layout}>
        {main.map((option) => button(option, option.value === 'confirm:yes' ? FILLED : OUTLINE))}
      </div>
      {quiet.length > 0 && <div className="flex flex-wrap">{quiet.map((o) => button(o, QUIET))}</div>}
    </div>
  )
}
