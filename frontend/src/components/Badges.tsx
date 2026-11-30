import type { IncidentStatus } from '../api.ts'
import { normalizeConfidence, normalizeSeverity, severityLabel } from '../format.ts'

export function SeverityBadge({ severity }: { severity: string }) {
  const norm = normalizeSeverity(severity)
  return (
    <span className="iq-badge" data-sev={norm}>
      <span className="iq-dot" aria-hidden="true" />
      {severityLabel(severity)}
    </span>
  )
}

export function StatusBadge({ status }: { status: IncidentStatus }) {
  return (
    <span className="iq-status" data-status={status}>
      <span className="iq-dot" aria-hidden="true" />
      {status === 'open' ? 'Open' : 'Resolved'}
    </span>
  )
}

export function ConfidenceMeter({ confidence }: { confidence: string }) {
  const level = normalizeConfidence(confidence)
  const label = level.charAt(0).toUpperCase() + level.slice(1)
  return (
    <span className="iq-conf" data-level={level} title={`AI confidence: ${label}`}>
      <span className="iq-conf-bars" aria-hidden="true">
        <span />
        <span />
        <span />
      </span>
      <span>Confidence: {label}</span>
    </span>
  )
}
