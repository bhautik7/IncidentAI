import type { ReactNode } from 'react'
import { ApiError } from '../api.ts'

export function Loading({ label = 'Loading' }: { label?: string }) {
  return (
    <div className="state" role="status">
      <span className="pulse" aria-hidden="true" />
      {label}
    </div>
  )
}

export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const msg = error instanceof Error ? error.message : 'Unknown error'
  return (
    <div className="state state--error" role="alert">
      <p>{msg}</p>
      {onRetry && (
        <button className="btn btn--ghost" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  )
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="state state--empty">
      <p className="state__title">{title}</p>
      {children}
    </div>
  )
}

export function isStatus(err: unknown, status: number): boolean {
  return err instanceof ApiError && err.status === status
}
