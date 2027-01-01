import {
  useEffect,
  useId,
  useRef,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from 'react'
import { formatTime, type Tone } from '../format'

const BUTTONS = {
  primary: 'bg-accent text-on-accent border-transparent hover:opacity-90',
  secondary: 'bg-surface text-ink border-line hover:bg-sunken',
  danger: 'bg-surface text-bad border-bad hover:bg-sunken',
}

export function Button({
  kind = 'secondary',
  className = '',
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { kind?: keyof typeof BUTTONS }) {
  return (
    <button
      type="button"
      className={`rounded-md border px-3 py-1.5 text-sm font-medium disabled:cursor-not-allowed disabled:opacity-50 ${BUTTONS[kind]} ${className}`}
      {...props}
    />
  )
}

const CONTROL =
  'mt-1 block w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-sm text-ink placeholder:text-muted'

function Field({
  id,
  label,
  hint,
  children,
}: {
  id: string
  label: string
  hint?: ReactNode
  children: ReactNode
}) {
  return (
    <div>
      <label htmlFor={id} className="text-sm font-medium">
        {label}
      </label>
      {children}
      {hint && (
        <p id={`${id}-hint`} className="mt-1 text-xs text-muted">
          {hint}
        </p>
      )}
    </div>
  )
}

interface FieldProps {
  label: string
  hint?: ReactNode
}

export function Input({
  label,
  hint,
  ...props
}: InputHTMLAttributes<HTMLInputElement> & FieldProps) {
  const id = useId()
  return (
    <Field id={id} label={label} hint={hint}>
      <input
        id={id}
        className={CONTROL}
        aria-describedby={hint ? `${id}-hint` : undefined}
        {...props}
      />
    </Field>
  )
}

export function TextArea({
  label,
  hint,
  ...props
}: TextareaHTMLAttributes<HTMLTextAreaElement> & FieldProps) {
  const id = useId()
  return (
    <Field id={id} label={label} hint={hint}>
      <textarea
        id={id}
        rows={3}
        spellCheck={false}
        className={`${CONTROL} font-mono`}
        aria-describedby={hint ? `${id}-hint` : undefined}
        {...props}
      />
    </Field>
  )
}

export function Select({
  label,
  hint,
  options,
  ...props
}: SelectHTMLAttributes<HTMLSelectElement> &
  FieldProps & { options: readonly (readonly [value: string, text: string])[] }) {
  const id = useId()
  return (
    <Field id={id} label={label} hint={hint}>
      <select
        id={id}
        className={CONTROL}
        aria-describedby={hint ? `${id}-hint` : undefined}
        {...props}
      >
        {options.map(([value, text]) => (
          <option key={value} value={value}>
            {text}
          </option>
        ))}
      </select>
    </Field>
  )
}

const TONES: Record<Tone, { color: string; path: string }> = {
  good: { color: 'text-good', path: 'M3 8.5 6.5 12 13 4.5' },
  bad: { color: 'text-bad', path: 'M4 4l8 8M12 4l-8 8' },
  warn: { color: 'text-warn', path: 'M5.5 3v10M10.5 3v10' },
  neutral: { color: 'text-muted', path: 'M3.5 8h9' },
}

/** A status. The icon's shape and the text carry the meaning, so colour is never alone in it. */
export function Badge({ label: [text, tone] }: { label: readonly [string, Tone] }) {
  const { color, path } = TONES[tone]
  return (
    <span className="inline-flex items-center gap-1.5 text-sm font-medium whitespace-nowrap">
      <svg viewBox="0 0 16 16" aria-hidden="true" className={`size-3.5 shrink-0 ${color}`}>
        <path d={path} fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" />
      </svg>
      {text}
    </span>
  )
}

export function Page({
  title,
  intro,
  action,
  children,
}: {
  title: string
  intro?: string
  action?: ReactNode
  children: ReactNode
}) {
  return (
    <>
      <title>{`${title} · MCP Sentinel`}</title>
      <header className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
          {intro && <p className="mt-1 max-w-prose text-sm text-muted">{intro}</p>}
        </div>
        {action}
      </header>
      <div className="space-y-8">{children}</div>
    </>
  )
}

export function Section({
  title,
  action,
  children,
}: {
  title: string
  action?: ReactNode
  children: ReactNode
}) {
  return (
    <section>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-base font-semibold">{title}</h2>
        {action}
      </div>
      {children}
    </section>
  )
}

export const Card = ({ children }: { children: ReactNode }) => (
  <div className="rounded-lg border border-line bg-surface p-4">{children}</div>
)

export const Loading = () => (
  <p role="status" className="text-sm text-muted">
    Loading…
  </p>
)

export const Empty = ({ children }: { children: ReactNode }) => (
  <p className="rounded-lg border border-dashed border-line p-6 text-center text-sm text-muted">
    {children}
  </p>
)

/** An error, as text only. Nothing is shown when there is none. */
export function Problem({ error, retry }: { error: unknown; retry?: () => unknown }) {
  if (!error) return null
  return (
    <div role="alert" className="rounded-md border border-bad bg-surface p-3 text-sm">
      <p className="break-words whitespace-pre-line">
        {error instanceof Error ? error.message : 'Something went wrong.'}
      </p>
      {retry && (
        <Button className="mt-2" onClick={() => retry()}>
          Try again
        </Button>
      )}
    </div>
  )
}

interface Query<T> {
  data: T | undefined
  error: unknown
  refetch: () => unknown
}

/** Handles the loading and error states of a query, so that no page can forget one. */
export function Loaded<T>({
  query,
  children,
}: {
  query: Query<T>
  children: (data: T) => ReactNode
}) {
  return (
    <>
      {/* Keep showing what was loaded before, but say that it may be out of date. */}
      {query.error !== null && (
        <div className="mb-3">
          <Problem error={query.error} retry={query.refetch} />
        </div>
      )}
      {query.data !== undefined ? children(query.data) : query.error === null && <Loading />}
    </>
  )
}

/** Mount it to open it. Escape closes it unless `busy`. */
export function Dialog({
  title,
  busy = false,
  onClose,
  children,
}: {
  title: string
  busy?: boolean
  onClose: () => void
  children: ReactNode
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  useEffect(() => {
    if (!ref.current?.open) ref.current?.showModal()
  }, [])
  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault()
        if (!busy) onClose()
      }}
      // Browsers let a second Escape close it without asking. Do not stay open only in name.
      onClose={onClose}
      className="m-auto w-full max-w-xl rounded-xl border border-line bg-surface p-6 text-ink shadow-xl backdrop:bg-black/50"
    >
      <h2 id={titleId} className="mb-4 text-lg font-semibold">
        {title}
      </h2>
      {children}
    </dialog>
  )
}

export function DialogButtons({ children }: { children: ReactNode }) {
  return <div className="mt-6 flex flex-wrap justify-end gap-2">{children}</div>
}

/** Ask before doing something that is hard to undo. */
export function Confirm({
  title,
  action,
  pending,
  error,
  onConfirm,
  onClose,
  children,
}: {
  title: string
  action: string
  pending: boolean
  error: unknown
  onConfirm: () => void
  onClose: () => void
  children: ReactNode
}) {
  return (
    <Dialog title={title} busy={pending} onClose={onClose}>
      <div className="space-y-4 text-sm">
        {children}
        <Problem error={error} />
      </div>
      <DialogButtons>
        <Button onClick={onClose} disabled={pending}>
          Cancel
        </Button>
        <Button kind="danger" onClick={onConfirm} disabled={pending}>
          {pending ? 'Working…' : action}
        </Button>
      </DialogButtons>
    </Dialog>
  )
}

export const Time = ({ iso }: { iso: string }) => <time dateTime={iso}>{formatTime(iso)}</time>

/** Labelled facts about one thing. Entries without a value are left out. */
export function Facts({ items }: { items: readonly (readonly [string, ReactNode])[] }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
      {items
        .filter(([, value]) => value !== null && value !== undefined && value !== '')
        .map(([name, value]) => (
          <div key={name} className="contents">
            <dt className="text-muted">{name}</dt>
            <dd className="min-w-0 break-words">{value}</dd>
          </div>
        ))}
    </dl>
  )
}

export function Table({ head, children }: { head: readonly string[]; children: ReactNode }) {
  return (
    // Focusable, so that the keyboard can scroll it on a narrow screen.
    <div
      tabIndex={0}
      role="region"
      aria-label="Table"
      className="overflow-x-auto rounded-lg border border-line bg-surface"
    >
      <table className="w-full text-left text-sm">
        <thead className="border-b border-line text-xs text-muted">
          <tr>
            {head.map((title) => (
              <th key={title} scope="col" className="px-4 py-2.5 font-medium whitespace-nowrap">
                {title}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-line [&_td]:px-4 [&_td]:py-2.5">{children}</tbody>
      </table>
    </div>
  )
}
