import { useState, type ReactNode } from 'react'

export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="iq-alert" role="alert">
      <span>{message}</span>
      {onRetry && (
        <button type="button" className="iq-btn iq-btn-sm" onClick={onRetry}>
          Retry
        </button>
      )}
    </div>
  )
}

export function Empty({
  title,
  hint,
  action,
}: {
  title: string
  hint?: string
  action?: ReactNode
}) {
  return (
    <div className="iq-empty">
      <h3>{title}</h3>
      {hint && <p>{hint}</p>}
      {action}
    </div>
  )
}

export function TableSkeleton({ rows = 6 }: { rows?: number }) {
  return (
    <div className="iq-card-pad iq-stack" aria-busy="true" aria-label="Loading incidents">
      {Array.from({ length: rows }).map((_, i) => (
        <div
          key={i}
          style={{
            display: 'grid',
            gridTemplateColumns: '72px 1.6fr 1fr 90px 90px 100px',
            gap: 12,
            alignItems: 'center',
          }}
        >
          <div className="iq-skeleton" />
          <div className="iq-skeleton" />
          <div className="iq-skeleton" />
          <div className="iq-skeleton" />
          <div className="iq-skeleton" />
          <div className="iq-skeleton" />
        </div>
      ))}
    </div>
  )
}

export function DetailSkeleton() {
  return (
    <div className="iq-workbench" aria-busy="true" aria-label="Loading incident detail">
      <div className="iq-stack">
        <div className="iq-card iq-card-pad iq-stack">
          <div className="iq-skeleton" style={{ width: '40%', height: 18 }} />
          <div className="iq-skeleton" style={{ width: '95%' }} />
          <div className="iq-skeleton" style={{ width: '82%' }} />
        </div>
        <div className="iq-card iq-card-pad iq-stack">
          <div className="iq-skeleton" style={{ width: '30%', height: 16 }} />
          <div className="iq-skeleton" style={{ width: '100%', height: 54 }} />
        </div>
      </div>
      <div className="iq-card iq-card-pad iq-stack">
        <div className="iq-skeleton" style={{ width: '50%', height: 16 }} />
        <div className="iq-skeleton" style={{ width: '100%' }} />
        <div className="iq-skeleton" style={{ width: '100%' }} />
        <div className="iq-skeleton" style={{ width: '80%' }} />
      </div>
    </div>
  )
}

export function CopyButton({ text, label = 'Copy' }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false)

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1800)
    } catch {
      // Clipboard API unavailable in non-secure contexts
    }
  }

  return (
    <button type="button" className="iq-btn iq-btn-sm" onClick={handleCopy}>
      {copied ? 'Copied' : label}
    </button>
  )
}
