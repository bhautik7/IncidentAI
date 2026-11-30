import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError, getIncident, resolveIncident, type IncidentDetail } from '../api.ts'
import { ConfidenceMeter, SeverityBadge, StatusBadge } from '../components/Badges.tsx'
import { CopyButton, DetailSkeleton, ErrorBox } from '../components/States.tsx'
import { fullTime, ruleLabel, timeAgo } from '../format.ts'

const POLL_MS = 2_000
const POLL_CAP_MS = 180_000

const QUICK_NOTES = [
  'Rolled back release to previous healthy commit',
  'Fixed configuration / environment variable',
  'Increased connection pool / rate-limit backoff',
  'Transient upstream outage — recovered',
]

function TemplateWithPills({ template }: { template: string }) {
  const parts = template.split(/(\{[A-Z0-9_]+\})/g)
  return (
    <pre className="iq-code-block">
      {parts.map((part, idx) =>
        /^\{[A-Z0-9_]+\}$/.test(part) ? (
          <span key={idx} className="iq-token-pill">
            {part}
          </span>
        ) : (
          <span key={idx}>{part}</span>
        ),
      )}
    </pre>
  )
}

export default function IncidentDetailPage() {
  const { id: rawId } = useParams()
  const id = Number(rawId)
  const validId = Number.isInteger(id) && id > 0

  const [timedOutKey, setTimedOutKey] = useState<string | null>(null)
  const [pollEpoch, setPollEpoch] = useState(0)
  const [checkedSteps, setCheckedSteps] = useState<Record<number, boolean>>({})
  const resolveTextareaRef = useRef<HTMLTextAreaElement | null>(null)

  const pollKey = `${id}:${pollEpoch}`
  const timedOut = timedOutKey === pollKey

  const q = useQuery({
    queryKey: ['incident', id],
    queryFn: ({ signal }) => getIncident(id, signal),
    enabled: validId,
    refetchInterval: (query) => {
      const inc = query.state.data
      if (!inc || inc.analysis !== null || timedOut) return false
      return POLL_MS
    },
  })

  const waitingForAnalysis = Boolean(q.data && q.data.analysis === null)

  // Stop polling after POLL_CAP_MS. State (not a ref) makes the page re-render.
  useEffect(() => {
    if (!waitingForAnalysis) return
    const timer = window.setTimeout(() => setTimedOutKey(pollKey), POLL_CAP_MS)
    return () => window.clearTimeout(timer)
  }, [waitingForAnalysis, pollKey])

  useEffect(() => {
    if (q.data) {
      document.title = `#${q.data.id} ${q.data.service} — IncidentIQ`
    } else {
      document.title = 'Incident Detail — IncidentIQ'
    }
  }, [q.data])

  if (!validId) {
    return (
      <div className="iq-stack">
        <ErrorBox message="Invalid incident ID." />
        <div>
          <Link to="/" className="iq-btn">
            &larr; Back to Incidents
          </Link>
        </div>
      </div>
    )
  }

  if (q.isLoading) return <DetailSkeleton />

  if (q.isError) {
    return (
      <div className="iq-stack">
        <ErrorBox message={q.error.message} onRetry={() => q.refetch()} />
        <div>
          <Link to="/" className="iq-btn">
            &larr; Back to Incidents
          </Link>
        </div>
      </div>
    )
  }

  const inc = q.data
  if (!inc) return null

  return (
    <div className="iq-stack">
      {/* Sticky Breadcrumb & Action Header */}
      <div className="iq-page-head" style={{ marginBottom: 4 }}>
        <div>
          <div style={{ marginBottom: 6 }}>
            <Link
              to="/"
              style={{ fontSize: 12.5, color: 'var(--text-muted)', fontWeight: 500 }}
            >
              &larr; Back to Incidents
            </Link>
          </div>
          <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 10 }}>
            <h1 className="iq-page-title mono">#{inc.id}</h1>
            <span style={{ fontSize: 18, fontWeight: 700 }}>{inc.service}</span>
            <span className="iq-env-chip">{inc.environment}</span>
            <SeverityBadge severity={inc.severity} />
            <StatusBadge status={inc.status} />
          </div>
          <p className="iq-page-sub">
            Triggered by <strong>{ruleLabel(inc.detection_rule)}</strong> &middot; detected{' '}
            {timeAgo(inc.created_at)} ({fullTime(inc.created_at)})
          </p>
        </div>

        <div className="iq-toolbar-group">
          <button
            type="button"
            className="iq-btn iq-btn-sm"
            onClick={() => q.refetch()}
            disabled={q.isFetching}
          >
            {q.isFetching ? 'Refreshing…' : 'Refresh'}
          </button>
          {inc.status === 'open' && (
            <button
              type="button"
              className="iq-btn iq-btn-success iq-btn-sm"
              onClick={() => {
                resolveTextareaRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' })
                resolveTextareaRef.current?.focus()
              }}
            >
              Resolve Incident
            </button>
          )}
        </div>
      </div>

      {/* 2-Column Investigation Workbench */}
      <div className="iq-workbench">
        {/* Left Primary Evidence Column */}
        <div className="iq-stack">
          {/* AI Root-Cause Analysis */}
          <section className="iq-card" aria-labelledby="analysis-heading">
            <div className="iq-card-head">
              <h2 id="analysis-heading" className="iq-card-title">
                AI Root-Cause Diagnosis
              </h2>
              {inc.analysis && <ConfidenceMeter confidence={inc.analysis.confidence} />}
            </div>

            <div className="iq-card-pad iq-stack">
              {inc.analysis ? (
                <>
                  <div>
                    <div
                      style={{
                        fontSize: 11.5,
                        fontWeight: 600,
                        textTransform: 'uppercase',
                        letterSpacing: '0.04em',
                        color: 'var(--text-muted)',
                        marginBottom: 4,
                      }}
                    >
                      Executive Summary
                    </div>
                    <p style={{ margin: 0, fontSize: 14, color: 'var(--text)', lineHeight: 1.6 }}>
                      {inc.analysis.summary}
                    </p>
                  </div>

                  <div
                    style={{
                      padding: '12px 14px',
                      borderRadius: 'var(--radius-md)',
                      background: 'var(--surface-subtle)',
                      border: '1px solid var(--border)',
                    }}
                  >
                    <div
                      style={{
                        fontSize: 11.5,
                        fontWeight: 600,
                        textTransform: 'uppercase',
                        letterSpacing: '0.04em',
                        color: 'var(--accent-text)',
                        marginBottom: 4,
                      }}
                    >
                      Probable Cause
                    </div>
                    <p
                      style={{
                        margin: 0,
                        fontSize: 13.5,
                        color: 'var(--text-secondary)',
                        lineHeight: 1.55,
                      }}
                    >
                      {inc.analysis.probable_cause}
                    </p>
                  </div>

                  {inc.analysis.suggested_actions.length > 0 && (
                    <div>
                      <div
                        style={{
                          fontSize: 11.5,
                          fontWeight: 600,
                          textTransform: 'uppercase',
                          letterSpacing: '0.04em',
                          color: 'var(--text-muted)',
                          marginBottom: 8,
                        }}
                      >
                        Suggested Actions
                      </div>
                      <ul className="iq-action-list">
                        {inc.analysis.suggested_actions.map((step, idx) => (
                          <li
                            key={idx}
                            className="iq-action-item"
                            data-checked={checkedSteps[idx] ? 'true' : undefined}
                          >
                            <input
                              type="checkbox"
                              id={`step-${idx}`}
                              checked={Boolean(checkedSteps[idx])}
                              onChange={() =>
                                setCheckedSteps((prev) => ({ ...prev, [idx]: !prev[idx] }))
                              }
                            />
                            <label htmlFor={`step-${idx}`} style={{ cursor: 'pointer', flex: 1 }}>
                              <span>{step}</span>
                            </label>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  <div
                    style={{
                      display: 'flex',
                      flexWrap: 'wrap',
                      gap: 14,
                      fontSize: 11.5,
                      color: 'var(--text-muted)',
                      paddingTop: 6,
                      borderTop: '1px solid var(--border)',
                    }}
                    className="mono"
                  >
                    <span>model: {inc.analysis.llm_model}</span>
                    <span>prompt: {inc.analysis.prompt_version}</span>
                    <span>analyzed: {fullTime(inc.analysis.created_at)}</span>
                  </div>
                </>
              ) : timedOut ? (
                <div className="iq-stack">
                  <p style={{ margin: 0, color: 'var(--text-secondary)' }}>
                    Analysis is still pending after 3 minutes. Verify the background worker is
                    running, then check again.
                  </p>
                  <div>
                    <button
                      type="button"
                      className="iq-btn iq-btn-primary iq-btn-sm"
                      onClick={() => {
                        setTimedOutKey(null)
                        setPollEpoch((n) => n + 1)
                        q.refetch()
                      }}
                    >
                      Check again
                    </button>
                  </div>
                </div>
              ) : (
                <div role="status" className="iq-stack">
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <span
                      className="iq-dot"
                      style={{ color: 'var(--accent)' }}
                      aria-hidden="true"
                    />
                    <strong>Running background analysis…</strong>
                  </div>
                  <p style={{ margin: 0, fontSize: 13, color: 'var(--text-muted)' }}>
                    Gathering recent deployments, commit diffs, and similar resolved incidents via
                    pgvector. This view updates automatically every 2 seconds.
                  </p>
                  <div className="iq-skeleton" style={{ width: '90%' }} />
                  <div className="iq-skeleton" style={{ width: '70%' }} />
                </div>
              )}
            </div>
          </section>

          {/* Normalized Error Pattern */}
          <section className="iq-card" aria-labelledby="pattern-heading">
            <div className="iq-card-head">
              <h2 id="pattern-heading" className="iq-card-title">
                Normalized Error Pattern (Secrets Masked)
              </h2>
              <CopyButton text={inc.message_template} label="Copy pattern" />
            </div>
            <div className="iq-card-pad">
              <TemplateWithPills template={inc.message_template} />
            </div>
          </section>
        </div>

        {/* Right Sticky Rail: Metadata & Quick Resolve */}
        <aside className="iq-sticky-rail">
          <section className="iq-card" aria-labelledby="meta-heading">
            <div className="iq-card-head">
              <h2 id="meta-heading" className="iq-card-title">
                Incident Details
              </h2>
            </div>
            <div className="iq-card-pad">
              <dl className="iq-meta-list">
                <div className="iq-meta-row">
                  <dt>Service</dt>
                  <dd className="mono">{inc.service}</dd>
                </div>
                <div className="iq-meta-row">
                  <dt>Environment</dt>
                  <dd className="mono">{inc.environment}</dd>
                </div>
                <div className="iq-meta-row">
                  <dt>Detection Rule</dt>
                  <dd>{ruleLabel(inc.detection_rule)}</dd>
                </div>
                {inc.exception_type && (
                  <div className="iq-meta-row">
                    <dt>Exception</dt>
                    <dd className="mono">{inc.exception_type}</dd>
                  </div>
                )}
                {inc.http_status_code !== null && (
                  <div className="iq-meta-row">
                    <dt>HTTP Status</dt>
                    <dd className="mono">{inc.http_status_code}</dd>
                  </div>
                )}
                <div className="iq-meta-row">
                  <dt>Opened</dt>
                  <dd className="mono">{fullTime(inc.created_at)}</dd>
                </div>
                {inc.resolved_at && (
                  <div className="iq-meta-row">
                    <dt>Resolved</dt>
                    <dd className="mono">{fullTime(inc.resolved_at)}</dd>
                  </div>
                )}
              </dl>
            </div>
          </section>

          <ResolvePanel inc={inc} textareaRef={resolveTextareaRef} />
        </aside>
      </div>
    </div>
  )
}

function ResolvePanel({
  inc,
  textareaRef,
}: {
  inc: IncidentDetail
  textareaRef: React.RefObject<HTMLTextAreaElement | null>
}) {
  const [notes, setNotes] = useState('')
  const queryClient = useQueryClient()

  const mutation = useMutation({
    mutationFn: (resolutionNotes: string) => resolveIncident(inc.id, resolutionNotes),
    onSuccess: (res, submittedNotes) => {
      queryClient.setQueryData<IncidentDetail>(['incident', inc.id], (old) =>
        old
          ? {
              ...old,
              status: res.status,
              resolved_at: res.resolved_at,
              resolution_notes: submittedNotes,
            }
          : old,
      )
      queryClient.invalidateQueries({ queryKey: ['incidents'] })
      setNotes('')
    },
    onError: (err) => {
      if (err instanceof ApiError && err.status === 409) {
        queryClient.invalidateQueries({ queryKey: ['incident', inc.id] })
        queryClient.invalidateQueries({ queryKey: ['incidents'] })
      }
    },
  })

  if (inc.status === 'resolved') {
    return (
      <section className="iq-card" aria-labelledby="resolution-heading">
        <div className="iq-card-head">
          <h2 id="resolution-heading" className="iq-card-title">
            Resolution Notes
          </h2>
          <StatusBadge status="resolved" />
        </div>
        <div className="iq-card-pad">
          <p
            style={{
              margin: 0,
              fontSize: 13,
              color: 'var(--text-secondary)',
              whiteSpace: 'pre-wrap',
              lineHeight: 1.55,
            }}
          >
            {inc.resolution_notes || 'No resolution notes recorded.'}
          </p>
        </div>
      </section>
    )
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault()
    const trimmed = notes.trim()
    if (!trimmed) return
    mutation.mutate(trimmed)
  }

  return (
    <section className="iq-card" aria-labelledby="resolve-heading">
      <div className="iq-card-head">
        <h2 id="resolve-heading" className="iq-card-title">
          Resolve &amp; Save Fix
        </h2>
      </div>
      <div className="iq-card-pad">
        <p style={{ margin: '0 0 10px', fontSize: 12.5, color: 'var(--text-muted)' }}>
          Resolution notes are stored so future similar outages surface this fix via pgvector.
        </p>

        <div className="iq-quick-chips" aria-label="Quick resolution templates">
          {QUICK_NOTES.map((tpl) => (
            <button
              key={tpl}
              type="button"
              className="iq-chip"
              onClick={() => setNotes((prev) => (prev.trim() ? `${prev}\n${tpl}` : tpl))}
            >
              + {tpl.split(' ').slice(0, 3).join(' ')}…
            </button>
          ))}
        </div>

        <form onSubmit={handleSubmit} className="iq-stack" style={{ gap: 10 }}>
          <label htmlFor="resolve-notes" className="sr-only">
            Resolution notes
          </label>
          <textarea
            ref={textareaRef}
            id="resolve-notes"
            className="iq-textarea"
            rows={4}
            maxLength={5000}
            placeholder="Describe what fixed the outage (e.g. rolled back v2.14.0, raised DB pool_size to 20)…"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />

          {mutation.isError && <ErrorBox message={mutation.error.message} />}

          <button
            type="submit"
            className="iq-btn iq-btn-success"
            disabled={!notes.trim() || mutation.isPending}
            aria-busy={mutation.isPending}
          >
            {mutation.isPending ? 'Resolving…' : 'Mark Resolved'}
          </button>
        </form>
      </div>
    </section>
  )
}
