// Types mirror backend/app/incidents.py and backend/app/health.py.

export type IncidentStatus = 'open' | 'resolved'
export type SeverityLevel = 'low' | 'medium' | 'high' | 'critical'
export type ConfidenceLevel = 'low' | 'medium' | 'high'

export interface IncidentSummary {
  id: number
  service: string
  environment: string
  status: IncidentStatus
  severity: string // backend may return "low", "Medium", "High", "Critical"
  detection_rule: string
  created_at: string
  resolved_at: string | null
}

export interface IncidentPage {
  items: IncidentSummary[]
  next_cursor: string | null
}

export interface Analysis {
  summary: string
  probable_cause: string
  suggested_actions: string[]
  confidence: string // "Low" | "Medium" | "High"
  llm_model: string
  prompt_version: string
  created_at: string
}

export interface IncidentDetail extends IncidentSummary {
  message_template: string
  exception_type: string | null
  http_status_code: number | null
  resolution_notes: string | null
  analysis: Analysis | null
}

export interface DiagnoseResult {
  incident_id: number
  created: boolean
}

export interface ResolveResult {
  id: number
  status: IncidentStatus
  resolved_at: string
}

export interface ReadyzResult {
  status: 'ok' | 'error'
  checks: {
    database: string
    migrations: string
  }
}

export interface ListFilters {
  service?: string
  environment?: string
  status?: IncidentStatus
}

const API_KEY_STORAGE = 'incidentiq-api-key'

export function getStoredApiKey(): string {
  try {
    return localStorage.getItem(API_KEY_STORAGE) ?? ''
  } catch {
    return ''
  }
}

export function setStoredApiKey(key: string): void {
  try {
    const trimmed = key.trim()
    if (trimmed) localStorage.setItem(API_KEY_STORAGE, trimmed)
    else localStorage.removeItem(API_KEY_STORAGE)
  } catch {
    // Ignore storage write errors.
  }
}

export class ApiError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

function detailText(body: unknown, fallback: string): string {
  const detail = (body as { detail?: unknown } | null)?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail
      .map((d: { loc?: unknown[]; msg?: string }) => {
        const field = d.loc?.filter((p) => p !== 'body').join('.')
        return field ? `${field}: ${d.msg}` : d.msg
      })
      .filter(Boolean)
      .join('; ')
  }
  return fallback
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  if (!headers.has('Accept')) headers.set('Accept', 'application/json')
  if (init?.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  const apiKey = getStoredApiKey()
  if (apiKey && !headers.has('X-Api-Key')) {
    headers.set('X-Api-Key', apiKey)
  }

  let res: Response
  try {
    res = await fetch(path, { ...init, headers })
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw err
    }
    throw new ApiError(0, 'Unable to reach the IncidentIQ API. Check your network or server status.')
  }

  const body = await res.json().catch(() => null)
  if (!res.ok) {
    throw new ApiError(res.status, detailText(body, `Request failed (HTTP ${res.status})`))
  }
  if (body === null) {
    throw new ApiError(res.status, 'Server returned an unexpected empty or non-JSON response.')
  }
  return body as T
}

export const PAGE_SIZE = 20

export function listIncidents(
  filters: ListFilters,
  cursor: string | null,
  signal?: AbortSignal,
): Promise<IncidentPage> {
  const q = new URLSearchParams({ limit: String(PAGE_SIZE) })
  if (filters.service) q.set('service', filters.service)
  if (filters.environment) q.set('environment', filters.environment)
  if (filters.status) q.set('status', filters.status)
  if (cursor) q.set('cursor', cursor)
  return request(`/api/v1/incidents?${q}`, { signal })
}

export function getIncident(id: number, signal?: AbortSignal): Promise<IncidentDetail> {
  return request(`/api/v1/incidents/${id}`, { signal })
}

export function resolveIncident(id: number, resolution_notes: string): Promise<ResolveResult> {
  return request(`/api/v1/incidents/${id}/resolve`, {
    method: 'POST',
    body: JSON.stringify({ resolution_notes }),
  })
}

export function diagnose(service: string, text: string): Promise<DiagnoseResult> {
  return request('/api/v1/diagnose', {
    method: 'POST',
    body: JSON.stringify({ service, text }),
  })
}

export async function getReadyz(signal?: AbortSignal): Promise<ReadyzResult> {
  try {
    const res = await fetch('/readyz', {
      headers: { Accept: 'application/json' },
      signal,
    })
    const body = (await res.json().catch(() => null)) as ReadyzResult | null
    if (body && typeof body.status === 'string' && body.checks) {
      return body
    }
    return { status: 'error', checks: { database: 'error', migrations: 'skipped' } }
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err
    return { status: 'error', checks: { database: 'unreachable', migrations: 'skipped' } }
  }
}
