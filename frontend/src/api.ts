// Types copy the Pydantic models in backend/app/incidents.py.
// Change both files together.

export type IncidentStatus = 'open' | 'resolved'

export interface IncidentSummary {
  id: number
  service: string
  environment: string
  status: IncidentStatus
  severity: string // "low" (diagnose), "Medium", "High", "Critical"
  detection_rule: string
  created_at: string
  resolved_at: string | null
}

export interface IncidentPage {
  items: IncidentSummary[]
  next_cursor: string | null // null = last page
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

export interface ListFilters {
  service?: string
  status?: IncidentStatus
}

export class ApiError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

// FastAPI sends {"detail": "text"} or, for 422, {"detail": [{loc, msg}, ...]}.
function detailText(body: unknown, fallback: string): string {
  const detail = (body as { detail?: unknown } | null)?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail
      .map((d: { loc?: unknown[]; msg?: string }) => {
        const field = d.loc?.filter((p) => p !== 'body').join('.')
        return field ? `${field}: ${d.msg}` : d.msg
      })
      .join('; ')
  }
  return fallback
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(path, {
      ...init,
      headers: { Accept: 'application/json', ...(init?.body ? { 'Content-Type': 'application/json' } : {}) },
    })
  } catch {
    throw new ApiError(0, 'Cannot reach the API. Make sure the backend runs on port 8000.')
  }
  const body = await res.json().catch(() => null)
  if (!res.ok) throw new ApiError(res.status, detailText(body, `Request failed (HTTP ${res.status})`))
  return body as T
}

export const PAGE_SIZE = 20

export function listIncidents(filters: ListFilters, cursor: string | null): Promise<IncidentPage> {
  const q = new URLSearchParams({ limit: String(PAGE_SIZE) })
  if (filters.service) q.set('service', filters.service)
  if (filters.status) q.set('status', filters.status)
  if (cursor) q.set('cursor', cursor)
  return request(`/api/v1/incidents?${q}`)
}

export function getIncident(id: number): Promise<IncidentDetail> {
  return request(`/api/v1/incidents/${id}`)
}

export function resolveIncident(id: number, resolution_notes: string): Promise<ResolveResult> {
  return request(`/api/v1/incidents/${id}/resolve`, {
    method: 'POST',
    body: JSON.stringify({ resolution_notes }),
  })
}

export function diagnose(service: string, text: string): Promise<DiagnoseResult> {
  return request('/api/v1/diagnose', { method: 'POST', body: JSON.stringify({ service, text }) })
}
