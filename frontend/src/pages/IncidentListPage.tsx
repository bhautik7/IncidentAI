import { useInfiniteQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { listIncidents, type IncidentStatus, type ListFilters } from '../api.ts'
import { SeverityBadge, StatusBadge } from '../components/Badges.tsx'
import { Empty, ErrorBox, TableSkeleton } from '../components/States.tsx'
import { fullTime, normalizeSeverity, ruleLabel, timeAgo } from '../format.ts'

const STATUS_OPTIONS: { value: IncidentStatus | ''; label: string }[] = [
  { value: '', label: 'All' },
  { value: 'open', label: 'Open' },
  { value: 'resolved', label: 'Resolved' },
]

const ENV_OPTIONS = [
  { value: '', label: 'All environments' },
  { value: 'prod', label: 'prod' },
  { value: 'staging', label: 'staging' },
  { value: 'diagnose', label: 'diagnose' },
]

export default function IncidentListPage() {
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()

  const statusParam = params.get('status')
  const filters: ListFilters = {
    status: statusParam === 'open' || statusParam === 'resolved' ? statusParam : undefined,
    service: params.get('service') || undefined,
    environment: params.get('environment') || undefined,
  }

  const [autoRefresh, setAutoRefresh] = useState(true)
  const [focusIdx, setFocusIdx] = useState(-1)

  useEffect(() => {
    document.title = 'Incidents — IncidentIQ'
  }, [])

  const q = useInfiniteQuery({
    queryKey: ['incidents', filters],
    queryFn: ({ pageParam, signal }) => listIncidents(filters, pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
    refetchInterval: autoRefresh ? 15_000 : false,
  })

  const items = useMemo(() => q.data?.pages.flatMap((p) => p.items) ?? [], [q.data])

  // Keyboard triage: j/k to move row focus, Enter to open incident.
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      const target = e.target as HTMLElement | null
      if (
        target &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT' ||
          target.tagName === 'BUTTON' ||
          target.tagName === 'A' ||
          target.isContentEditable)
      ) {
        return
      }
      if (items.length === 0) return
      if (e.key === 'j') {
        e.preventDefault()
        setFocusIdx((i) => Math.min(items.length - 1, i < 0 ? 0 : i + 1))
      } else if (e.key === 'k') {
        e.preventDefault()
        setFocusIdx((i) => Math.max(0, i <= 0 ? 0 : i - 1))
      } else if (e.key === 'Enter' && focusIdx >= 0 && items[focusIdx]) {
        e.preventDefault()
        navigate(`/incidents/${items[focusIdx].id}`)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [items, focusIdx, navigate])

  const kpis = useMemo(() => {
    let open = 0
    let criticalOpen = 0
    let resolved = 0
    for (const item of items) {
      if (item.status === 'open') {
        open += 1
        if (normalizeSeverity(item.severity) === 'critical') criticalOpen += 1
      } else {
        resolved += 1
      }
    }
    return { open, criticalOpen, resolved, total: items.length }
  }, [items])

  function updateParam(key: string, value: string) {
    const next = new URLSearchParams(params)
    if (value.trim()) next.set(key, value.trim())
    else next.delete(key)
    setParams(next)
    setFocusIdx(-1)
  }

  function handleServiceSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const value = String(new FormData(e.currentTarget).get('service') ?? '')
    updateParam('service', value)
  }

  function clearAllFilters() {
    setParams(new URLSearchParams())
    setFocusIdx(-1)
  }

  const hasFilters = Boolean(filters.status || filters.service || filters.environment)

  return (
    <div>
      <div className="iq-page-head">
        <div>
          <h1 className="iq-page-title">Incidents</h1>
          <p className="iq-page-sub">
            Deduplicated production incidents ranked newest first. Press <kbd className="mono">j</kbd>/
            <kbd className="mono">k</kbd> to navigate, <kbd className="mono">Enter</kbd> to inspect.
          </p>
        </div>

        <div className="iq-toolbar-group">
          <button
            type="button"
            className="iq-btn iq-btn-sm"
            aria-pressed={autoRefresh}
            onClick={() => setAutoRefresh((v) => !v)}
          >
            <span
              className="iq-dot"
              style={{ color: autoRefresh ? 'var(--ok-text)' : 'var(--text-muted)' }}
              aria-hidden="true"
            />
            {autoRefresh ? 'Live (15s)' : 'Auto-refresh off'}
          </button>
          <button
            type="button"
            className="iq-btn iq-btn-sm"
            onClick={() => q.refetch()}
            disabled={q.isFetching}
            aria-busy={q.isFetching}
          >
            {q.isFetching ? 'Refreshing…' : 'Refresh'}
          </button>
        </div>
      </div>

      {/* KPI Strip */}
      <div className="iq-kpi-grid" aria-label="Incident summary metrics">
        <div className="iq-kpi">
          <div className="iq-kpi-label">Critical Open (loaded)</div>
          <div
            className="iq-kpi-value mono"
            data-tone={kpis.criticalOpen > 0 ? 'critical' : undefined}
          >
            {kpis.criticalOpen}
          </div>
        </div>
        <div className="iq-kpi">
          <div className="iq-kpi-label">Open (loaded)</div>
          <div className="iq-kpi-value mono">{kpis.open}</div>
        </div>
        <div className="iq-kpi">
          <div className="iq-kpi-label">Resolved (loaded)</div>
          <div className="iq-kpi-value mono" data-tone="ok">
            {kpis.resolved}
          </div>
        </div>
        <div className="iq-kpi">
          <div className="iq-kpi-label">Showing (loaded)</div>
          <div className="iq-kpi-value mono">
            {kpis.total}
            {q.hasNextPage ? '+' : ''}
          </div>
        </div>
      </div>

      {/* Queue Card */}
      <section className="iq-card" aria-labelledby="incidents-table-caption">
        <div className="iq-toolbar">
          <div className="iq-toolbar-group">
            <div className="iq-segmented" role="group" aria-label="Filter by status">
              {STATUS_OPTIONS.map((opt) => (
                <button
                  key={opt.label}
                  type="button"
                  aria-pressed={(filters.status ?? '') === opt.value}
                  onClick={() => updateParam('status', opt.value)}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <label className="sr-only" htmlFor="env-filter">
              Environment
            </label>
            <select
              id="env-filter"
              className="iq-select"
              style={{ width: 'auto', minWidth: 148 }}
              value={filters.environment ?? ''}
              onChange={(e) => updateParam('environment', e.target.value)}
            >
              {ENV_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          <form onSubmit={handleServiceSubmit} className="iq-toolbar-group">
            <label className="sr-only" htmlFor="service-filter">
              Filter by service name
            </label>
            <input
              key={filters.service ?? ''}
              id="service-filter"
              name="service"
              className="iq-input"
              style={{ width: 200 }}
              placeholder="Filter service (exact)…"
              defaultValue={filters.service ?? ''}
            />
            <button type="submit" className="iq-btn iq-btn-sm">
              Apply
            </button>
            {hasFilters && (
              <button
                type="button"
                className="iq-btn iq-btn-ghost iq-btn-sm"
                onClick={clearAllFilters}
              >
                Clear
              </button>
            )}
          </form>
        </div>

        {q.isLoading ? (
          <TableSkeleton rows={6} />
        ) : q.isError && items.length === 0 ? (
          <div className="iq-card-pad">
            <ErrorBox message={q.error.message} onRetry={() => q.refetch()} />
          </div>
        ) : items.length === 0 ? (
          <Empty
            title={hasFilters ? 'No matching incidents' : 'No incidents yet'}
            hint={
              hasFilters
                ? 'Try clearing one of your active filters to see more incidents.'
                : 'Send logs to /api/v1/logs/batch or paste a log burst on the Diagnose page to trigger your first incident.'
            }
            action={
              hasFilters ? (
                <button type="button" className="iq-btn" onClick={clearAllFilters}>
                  Clear filters
                </button>
              ) : (
                <Link to="/diagnose" className="iq-btn iq-btn-primary">
                  Diagnose logs
                </Link>
              )
            }
          />
        ) : (
          <>
            <div
              tabIndex={0}
              role="region"
              aria-labelledby="incidents-table-caption"
              className="iq-table-wrapper"
            >
              <table className="iq-table">
                <caption id="incidents-table-caption" className="sr-only">
                  Incident queue
                </caption>
                <thead>
                  <tr>
                    <th scope="col">ID</th>
                    <th scope="col">Service &amp; Environment</th>
                    <th scope="col">Detection Rule</th>
                    <th scope="col">Severity</th>
                    <th scope="col">Status</th>
                    <th scope="col" style={{ textAlign: 'right' }}>
                      Detected
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((inc, idx) => (
                    <tr
                      key={inc.id}
                      data-focused={idx === focusIdx ? 'true' : undefined}
                      onClick={() => navigate(`/incidents/${inc.id}`)}
                      style={{ cursor: 'pointer' }}
                    >
                      <th scope="row" className="mono">
                        <Link
                          to={`/incidents/${inc.id}`}
                          className="iq-row-link"
                          onClick={(e) => e.stopPropagation()}
                        >
                          #{inc.id}
                        </Link>
                      </th>
                      <td>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                          <span style={{ fontWeight: 600 }}>{inc.service}</span>
                          <span className="iq-env-chip">{inc.environment}</span>
                        </div>
                      </td>
                      <td style={{ color: 'var(--text-secondary)' }}>
                        {ruleLabel(inc.detection_rule)}
                      </td>
                      <td>
                        <SeverityBadge severity={inc.severity} />
                      </td>
                      <td>
                        <StatusBadge status={inc.status} />
                      </td>
                      <td style={{ textAlign: 'right' }}>
                        <div className="mono" style={{ fontSize: 12.5 }}>
                          {timeAgo(inc.created_at)}
                        </div>
                        <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                          {fullTime(inc.created_at)}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {q.hasNextPage && (
              <div
                className="iq-card-pad"
                style={{
                  borderTop: '1px solid var(--border)',
                  display: 'flex',
                  justifyContent: 'center',
                }}
              >
                {q.isFetchNextPageError ? (
                  <ErrorBox
                    message={q.error?.message ?? 'Could not load more incidents.'}
                    onRetry={() => q.fetchNextPage()}
                  />
                ) : (
                  <button
                    type="button"
                    className="iq-btn"
                    onClick={() => q.fetchNextPage()}
                    disabled={q.isFetchingNextPage}
                    aria-busy={q.isFetchingNextPage}
                  >
                    {q.isFetchingNextPage ? 'Loading more…' : 'Load more incidents'}
                  </button>
                )}
              </div>
            )}
          </>
        )}
      </section>
    </div>
  )
}
