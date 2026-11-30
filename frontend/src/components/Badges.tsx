import type { IncidentStatus } from '../api.ts'

export function StatusPill({ status }: { status: IncidentStatus }) {
  return <span className={`pill pill--${status}`}>{status === 'open' ? 'Open' : 'Resolved'}</span>
}

export function Severity({ value }: { value: string }) {
  const key = value.toLowerCase()
  return (
    <span className={`sev sev--${key}`}>
      <span className="sev__mark" aria-hidden="true" />
      {key.charAt(0).toUpperCase() + key.slice(1)}
    </span>
  )
}

const LEVELS = ['low', 'medium', 'high']

// Three segments. The count of lit segments shows the level, so color is not the only signal.
export function ConfidenceMeter({ value }: { value: string }) {
  const key = value.toLowerCase()
  const lit = LEVELS.indexOf(key) + 1
  return (
    <span className={`conf conf--${key}`} aria-label={`Confidence: ${value}`}>
      <span className="conf__bars" aria-hidden="true">
        {LEVELS.map((l, i) => (
          <span key={l} className={i < lit ? 'on' : ''} />
        ))}
      </span>
      {value} confidence
    </span>
  )
}

// Show the normalizer placeholders ({NUM}, {UUID}, ...) as slots, so the reader
// sees which parts of the line change between occurrences.
export function Template({ text }: { text: string }) {
  const parts = text.split(/(\{[A-Z_]+\})/g)
  return (
    <code className="template">
      {parts.map((p, i) =>
        /^\{[A-Z_]+\}$/.test(p) ? (
          <span key={i} className="slot">
            {p.slice(1, -1)}
          </span>
        ) : (
          p
        ),
      )}
    </code>
  )
}
