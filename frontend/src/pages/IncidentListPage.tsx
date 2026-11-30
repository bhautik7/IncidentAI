import { useInfiniteQuery } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { listIncidents, type IncidentStatus, type ListFilters } from '../api.ts'
import { Severity, StatusPill } from '../components/Badges.tsx'
import { Empty, ErrorBox, Loading } from '../components/States.tsx'
import { fullTime, ruleLabel, timeAgo } from '../format.ts'

const STATUS_TABS: { value: IncidentStatus | undefined; label: string }[] = [
  { value: undefined, label: 'All' },
  { value: 'open', label: 'Open' },
  { value: 'resolved', label: 'Resolved' },
]

export default function IncidentListPage() {
  // Filters live in the URL, so a filtered view can be shared or reloaded.
  const [params, setParams] = useSearchParams()
  const statusParam = params.get('status')
  const filters: ListFilters = {
    service: params.get('service') ?? undefined,
    status: statusParam === 'open' || statusParam === 'resolved' ? statusParam : undefined,
  }
  const [serviceDraft, setServiceDraft] = useState(filters.service ?? '')

  const q = useInfiniteQuery({
    queryKey: ['incidents', filters],
    queryFn: ({ pageParam }) => listIncidents(filters, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor, // null stops "Load more"
  })

  function setFilter(key: keyof ListFilters, value: string | undefined) {
    const next = new URLSearchParams(params)
    if (value) next.set(key, value)
    else next.delete(key)
    setParams(next)
  }

  function onServiceSubmit(e: FormEvent) {
    e.preventDefault()
    setFilter('service', serviceDraft.trim() || undefined)
  }

  const items = q.data?.pages.flatMap((p) => p.items) ?? []
  const hasFilter = Boolean(filters.service || filters.status)

  return (
    <section>
      <div className="page-head">
        <h1>Incidents</h1>
        <p className="lede">Newest first. Open an incident to read the AI analysis and resolve it.</p>
      </div>

      <div className="filters">
        <form className="search" onSubmit={onServiceSubmit} role="search">
          <label htmlFor="svc" className="sr-only">
            Service name
          </label>
          <input
            id="svc"
            value={serviceDraft}
            onChange={(e) => setServiceDraft(e.target.value)}
            placeholder="Filter by service, e.g. checkout-api"
            maxLength={100}
          />
          <button className="btn btn--ghost" type="submit">
            Apply
          </button>
        </form>
        <div className="tabs" role="group" aria-label="Status">
          {STATUS_TABS.map((t) => (
            <button
              key={t.label}
              aria-pressed={filters.status === t.value}
              onClick={() => setFilter('status', t.value)}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {q.isPending ? (
        <Loading label="Loading incidents" />
      ) : !q.data ? (
        // Error and no data yet. A failed "Load more" keeps the loaded rows (see below).
        <ErrorBox error={q.error} onRetry={() => q.refetch()} />
      ) : items.length === 0 ? (
        hasFilter ? (
          <Empty title="No incidents match these filters.">
            <button
              className="btn btn--ghost"
              onClick={() => {
                setServiceDraft('')
                setParams(new URLSearchParams())
              }}
            >
              Clear filters
            </button>
          </Empty>
        ) : (
          <Empty title="No incidents yet.">
            <p>
              Incidents appear when the worker finds an error pattern. To test now,{' '}
              <Link to="/diagnose">paste some logs</Link>.
            </p>
          </Empty>
        )
      ) : (
        <>
          <ol className="incident-list">
            {items.map((it) => (
              <li key={it.id} className={`row row--${it.severity.toLowerCase()} row--${it.status}`}>
                <Link to={`/incidents/${it.id}`} className="row__link">
                  <span className="row__id">#{it.id}</span>
                  <span className="row__main">
                    <span className="row__service">{it.service}</span>
                    <span className="row__env">{it.environment}</span>
                  </span>
                  <span className="row__rule">{ruleLabel(it.detection_rule)}</span>
                  <Severity value={it.severity} />
                  <StatusPill status={it.status} />
                  <time className="row__time" dateTime={it.created_at} title={fullTime(it.created_at)}>
                    {timeAgo(it.created_at)}
                  </time>
                </Link>
              </li>
            ))}
          </ol>
          <div className="list-foot">
            {q.isFetchNextPageError ? null : q.hasNextPage ? (
              <button className="btn btn--ghost" onClick={() => q.fetchNextPage()} disabled={q.isFetchingNextPage}>
                {q.isFetchingNextPage ? 'Loading' : 'Load more'}
              </button>
            ) : (
              <span className="muted">End of list. {items.length} shown.</span>
            )}
            {q.isFetchNextPageError && <ErrorBox error={q.error} onRetry={() => q.fetchNextPage()} />}
          </div>
        </>
      )}
    </section>
  )
}
