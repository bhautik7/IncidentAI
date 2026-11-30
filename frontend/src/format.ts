import type { ConfidenceLevel, SeverityLevel } from './api.ts'

const rtf = new Intl.RelativeTimeFormat('en', { numeric: 'auto' })
const STEPS: [Intl.RelativeTimeFormatUnit, number][] = [
  ['day', 86_400],
  ['hour', 3_600],
  ['minute', 60],
]

export function timeAgo(iso: string, now = Date.now()): string {
  const ts = new Date(iso).getTime()
  if (Number.isNaN(ts)) return '—'
  const secs = Math.round((ts - now) / 1000)
  for (const [unit, size] of STEPS) {
    if (Math.abs(secs) >= size) return rtf.format(Math.round(secs / size), unit)
  }
  return 'just now'
}

export function fullTime(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return '—'
  return d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

export function ruleLabel(rule: string): string {
  const s = rule.replaceAll('_', ' ')
  return s.charAt(0).toUpperCase() + s.slice(1)
}

export function normalizeSeverity(raw: string): SeverityLevel {
  const lower = raw.trim().toLowerCase()
  if (lower === 'critical') return 'critical'
  if (lower === 'high') return 'high'
  if (lower === 'medium') return 'medium'
  return 'low'
}

export function severityLabel(raw: string): string {
  const norm = normalizeSeverity(raw)
  return norm.charAt(0).toUpperCase() + norm.slice(1)
}

export function normalizeConfidence(raw: string): ConfidenceLevel {
  const lower = raw.trim().toLowerCase()
  if (lower === 'high') return 'high'
  if (lower === 'medium') return 'medium'
  return 'low'
}
