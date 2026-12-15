import { AlertTriangle, CheckCircle2, Info, Loader2, X, XCircle } from 'lucide-react'
import {
  type AnchorHTMLAttributes,
  type ButtonHTMLAttributes,
  type ComponentType,
  type ReactNode,
  useEffect,
  useRef,
} from 'react'
import { onLinkClick } from '../lib/router'

type IconType = ComponentType<{ className?: string; 'aria-hidden'?: boolean }>

export function cx(...classes: (string | false | null | undefined)[]): string {
  return classes.filter(Boolean).join(' ')
}

// --- Buttons and links ----------------------------------------------------------------

type Variant = 'primary' | 'secondary' | 'ghost' | 'danger'

const VARIANTS: Record<Variant, string> = {
  primary: 'bg-ink text-paper hover:bg-accent-hover',
  secondary: 'border border-ink/25 text-ink hover:border-ink hover:bg-panel',
  ghost: 'text-ink-soft hover:bg-sunken hover:text-ink',
  danger: 'border border-bypassed/40 text-bypassed hover:bg-bypassed-soft',
}

const SIZES = { sm: 'h-8 px-3.5 text-sm gap-1.5', md: 'h-10 px-5 text-sm gap-2', lg: 'h-12 px-6 text-base gap-2' }

const BASE =
  'inline-flex shrink-0 select-none items-center justify-center rounded-full font-medium transition-colors ' +
  'disabled:cursor-not-allowed disabled:opacity-45 active:translate-y-px'

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant
  size?: keyof typeof SIZES
  icon?: IconType
  busy?: boolean
}

export function Button({
  variant = 'secondary',
  size = 'md',
  icon: Icon,
  busy = false,
  className,
  children,
  disabled,
  type = 'button',
  ...props
}: ButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled || busy}
      className={cx(BASE, SIZES[size], VARIANTS[variant], className)}
      {...props}
    >
      {busy ? <Loader2 className="size-4 animate-spin" aria-hidden /> : Icon && <Icon className="size-4" aria-hidden />}
      {children}
    </button>
  )
}

interface LinkButtonProps extends AnchorHTMLAttributes<HTMLAnchorElement> {
  variant?: Variant
  size?: keyof typeof SIZES
  icon?: IconType
}

/** An in-app link that looks like a button. */
export function LinkButton({ variant = 'secondary', size = 'md', icon: Icon, className, children, ...props }: LinkButtonProps) {
  return (
    // href and children arrive through props; an <a href> is keyboard-operable on its own.
    // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions, jsx-a11y/anchor-has-content
    <a onClick={onLinkClick} className={cx(BASE, SIZES[size], VARIANTS[variant], className)} {...props}>
      {Icon && <Icon className="size-4" aria-hidden />}
      {children}
    </a>
  )
}

/** Plain in-app text link. */
export function AppLink({ className, ...props }: AnchorHTMLAttributes<HTMLAnchorElement>) {
  return (
    // href and children arrive through props; an <a href> is keyboard-operable on its own.
    // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions, jsx-a11y/anchor-has-content
    <a
      onClick={onLinkClick}
      className={cx('font-medium text-ink underline decoration-ink/30 underline-offset-4 hover:decoration-ink', className)}
      {...props}
    />
  )
}

// --- Small pieces ---------------------------------------------------------------------

export function Chip({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <span className={cx('inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium', className)}>
      {children}
    </span>
  )
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cx('animate-pulse rounded-md bg-sunken', className)} aria-hidden />
}

/** Inline code for commands a beginner may need to copy. */
export function Kbd({ children }: { children: ReactNode }) {
  return <code className="rounded bg-ink/[0.07] px-1.5 py-0.5 font-mono text-[0.85em] text-ink">{children}</code>
}

// --- Notice ---------------------------------------------------------------------------

const NOTICE_TONES = {
  info: { icon: Info, bar: 'border-ink/40', iconColor: 'text-ink-soft' },
  warn: { icon: AlertTriangle, bar: 'border-alarm', iconColor: 'text-alarm' },
  error: { icon: XCircle, bar: 'border-bypassed', iconColor: 'text-bypassed' },
  success: { icon: CheckCircle2, bar: 'border-defended', iconColor: 'text-defended' },
}

export function Notice({
  tone = 'info',
  title,
  children,
  action,
  className,
}: {
  tone?: keyof typeof NOTICE_TONES
  title: string
  children?: ReactNode
  action?: ReactNode
  className?: string
}) {
  const { icon: Icon, bar, iconColor } = NOTICE_TONES[tone]
  return (
    <div
      role={tone === 'error' ? 'alert' : 'status'}
      className={cx('flex flex-col gap-3 border-l-2 bg-panel/80 py-3 pl-4 pr-3 sm:flex-row sm:items-center', bar, className)}
    >
      <Icon className={cx('size-5 shrink-0', iconColor)} aria-hidden />
      <div className="min-w-0 flex-1 text-sm">
        <p className="font-semibold text-ink">{title}</p>
        {children && <div className="mt-0.5 text-ink-soft">{children}</div>}
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  )
}

export function EmptyState({
  icon: Icon,
  title,
  children,
  action,
}: {
  icon: IconType
  title: string
  children?: ReactNode
  action?: ReactNode
}) {
  return (
    <div className="border-y border-line py-12">
      <Icon className="size-6 text-muted" aria-hidden />
      <h3 className="mt-4 text-xl font-semibold tracking-tight">{title}</h3>
      {children && <p className="mt-1.5 max-w-xl text-ink-soft">{children}</p>}
      {action && <div className="mt-6 flex flex-wrap gap-3">{action}</div>}
    </div>
  )
}

// --- Dialog (native <dialog>: focus trap, Esc to close, backdrop) ---------------------

export function Dialog({
  open,
  onClose,
  title,
  description,
  children,
  side = false,
}: {
  open: boolean
  onClose: () => void
  title: string
  description?: string
  children: ReactNode
  /** Slide-over panel on wide screens instead of a centred modal. */
  side?: boolean
}) {
  const ref = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (open && !dialog.open) dialog.showModal()
    if (!open && dialog.open) dialog.close()
  }, [open])

  return (
    // Clicking the backdrop closes the dialog; Esc already does that for keyboard users.
    // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-noninteractive-element-interactions
    <dialog
      ref={ref}
      onClose={onClose}
      onClick={(event) => {
        if (event.target === ref.current) onClose() // click on backdrop
      }}
      aria-labelledby="dialog-title"
      className={cx(
        'm-0 max-h-none max-w-none overflow-hidden bg-transparent p-0 text-ink',
        side
          ? 'ml-auto h-dvh w-full sm:w-[min(680px,94vw)]'
          : 'fixed inset-0 m-auto h-fit w-[min(520px,calc(100vw-2rem))]',
      )}
    >
      {open && (
        <div
          className={cx(
            'flex flex-col bg-panel shadow-[0_24px_60px_-20px_rgb(24_37_43/0.45)]',
            side ? 'drawer-in h-full border-l border-line' : 'max-h-[85dvh] rounded-xl border border-line',
          )}
        >
          <header className="flex items-start justify-between gap-4 border-b border-line px-6 py-5">
            <div className="min-w-0">
              <h2 id="dialog-title" className="text-xl font-semibold tracking-tight">
                {title}
              </h2>
              {description && <p className="mt-0.5 text-sm text-muted">{description}</p>}
            </div>
            <Button variant="ghost" size="sm" icon={X} onClick={onClose} aria-label="Close" className="-mr-2 px-2" />
          </header>
          <div className="min-h-0 flex-1 overflow-y-auto px-6 py-6">{children}</div>
        </div>
      )}
    </dialog>
  )
}
