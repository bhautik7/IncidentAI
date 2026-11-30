import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState, type FormEvent } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'
import { getIncident, resolveIncident, type IncidentDetail } from '../api.ts'
import { ConfidenceMeter, Severity, StatusPill, Template } from '../components/Badges.tsx'
import { Empty, ErrorBox, isStatus, Loading } from '../components/States.tsx'
import { fullTime, ruleLabel, timeAgo } from '../format.ts'

const POLL_MS = 2_000
const POLL_CAP_MS = 180_000 // stop after 3 minutes; the user can check again
const MAX_NOTES = 5_000

export default function IncidentDetailPage() {
  const raw = useParams().id ?? ''
  const id = /^\d+$/.test(raw) ? Number(raw) : NaN
  if (!Number.isSafeInteger(id) || id <= 0) {
    return <Empty title={`"${raw}" is not a valid incident number.`} />
  }
  // key: a new id gets fresh state (poll timer, form text).
  return <Detail key={id} id={id} />
}

function Detail({ id }: { id: number }) {
  const location = useLocation()
  const fromDiagnose = location.state as { created?: boolean } | null
  const pollStart = useRef(Date.now())

  const q = useQuery({
    queryKey: ['incident', id],
    queryFn: () => getIncident(id),
    // Poll only while the worker has not written the analysis yet.
    refetchInterval: (query) => {
      const d = query.state.data
      if (!d || d.analysis || d.status !== 'open') return false
      return Date.now() - pollStart.current < POLL_CAP_MS ? POLL_MS : false
    },
  })

  if (q.isPending) return <Loading label={`Loading incident #${id}`} />
  if (q.isError) {
    if (isStatus(q.error, 404)) {
      return (
        <Empty title={`Incident #${id} does not exist.`}>
          <Link to="/">Go to the incident list</Link>
        </Empty>
      )
    }
    return <ErrorBox error={q.error} onRetry={() => q.refetch()} />
  }

  const inc = q.data
  const waiting = !inc.analysis && inc.status === 'open'
  const timedOut = waiting && Date.now() - pollStart.current >= POLL_CAP_MS

  return (
    <article className="detail">
      <Link to="/" className="back">
        Back to incidents
      </Link>

      {fromDiagnose && (
        <p className="notice">
          {fromDiagnose.created
            ? 'New incident made from your logs. The analysis starts now.'
            : 'Your logs match an open incident. This is that incident.'}
        </p>
      )}

      <header className="detail__head">
        <div className="detail__meta">
          <span className="detail__id">#{inc.id}</span>
          <StatusPill status={inc.status} />
          <Severity value={inc.severity} />
        </div>
        <h1>
          {inc.service} <span className="muted">in {inc.environment}</span>
        </h1>
        <dl className="facts">
          <div>
            <dt>Detected by</dt>
            <dd>{ruleLabel(inc.detection_rule)}</dd>
          </div>
          <div>
            <dt>Opened</dt>
            <dd title={fullTime(inc.created_at)}>{timeAgo(inc.created_at)}</dd>
          </div>
          {inc.exception_type && (
            <div>
              <dt>Exception</dt>
              <dd className="mono">{inc.exception_type}</dd>
            </div>
          )}
          {inc.http_status_code != null && (
            <div>
              <dt>HTTP status</dt>
              <dd className="mono">{inc.http_status_code}</dd>
            </div>
          )}
        </dl>
      </header>

      <section className="logline" aria-label="Error pattern">
        <h2>Error pattern</h2>
        <Template text={inc.message_template} />
        <p className="hint">Highlighted parts change between occurrences.</p>
      </section>

      <section className="analysis" aria-live="polite">
        <div className="analysis__head">
          <h2>AI analysis</h2>
          {inc.analysis && <ConfidenceMeter value={inc.analysis.confidence} />}
        </div>
        {inc.analysis ? (
          <AnalysisBody inc={inc} />
        ) : timedOut ? (
          <div className="state state--empty">
            <p>The analysis is not ready after 3 minutes. Make sure the worker runs.</p>
            <button
              className="btn btn--ghost"
              onClick={() => {
                pollStart.current = Date.now()
                q.refetch()
              }}
            >
              Check again
            </button>
          </div>
        ) : waiting ? (
          <Loading label="The worker is analyzing this incident. This page updates by itself." />
        ) : (
          <p className="muted">No analysis was made for this incident.</p>
        )}
      </section>

      <ResolveSection inc={inc} />
    </article>
  )
}

function AnalysisBody({ inc }: { inc: IncidentDetail }) {
  const a = inc.analysis!
  return (
    <>
      <p className="summary">{a.summary}</p>
      <h3>Probable cause</h3>
      <p>{a.probable_cause}</p>
      {a.suggested_actions.length > 0 && (
        <>
          <h3>Suggested actions</h3>
          {/* An ordered list: the model gives the steps in the order to try them. */}
          <ol className="actions">
            {a.suggested_actions.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ol>
        </>
      )}
      <p className="provenance">
        {a.llm_model}, prompt {a.prompt_version}, {timeAgo(a.created_at)}
      </p>
    </>
  )
}

function ResolveSection({ inc }: { inc: IncidentDetail }) {
  const qc = useQueryClient()
  const [notes, setNotes] = useState('')

  const m = useMutation({
    mutationFn: () => resolveIncident(inc.id, notes.trim()),
    onSuccess: (res) => {
      qc.setQueryData<IncidentDetail>(['incident', inc.id], (old) =>
        old && { ...old, status: res.status, resolved_at: res.resolved_at, resolution_notes: notes.trim() },
      )
      qc.invalidateQueries({ queryKey: ['incidents'] })
    },
    onError: (err) => {
      // 409: someone else resolved it first. Load the current state.
      if (isStatus(err, 409)) {
        qc.invalidateQueries({ queryKey: ['incident', inc.id] })
        qc.invalidateQueries({ queryKey: ['incidents'] })
      }
    },
  })

  if (inc.status === 'resolved') {
    return (
      <section className="resolve resolve--done">
        <h2>Resolved</h2>
        {inc.resolved_at && <p className="muted">{fullTime(inc.resolved_at)}</p>}
        {inc.resolution_notes && <p className="notes">{inc.resolution_notes}</p>}
        {m.isError && isStatus(m.error, 409) && (
          <p className="notice">Another person resolved this incident before you.</p>
        )}
      </section>
    )
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (notes.trim()) m.mutate()
  }

  return (
    <section className="resolve">
      <h2>Resolve this incident</h2>
      <form onSubmit={onSubmit}>
        <label htmlFor="notes">What did you do to correct it?</label>
        <textarea
          id="notes"
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          maxLength={MAX_NOTES}
          rows={4}
          placeholder="Rolled back deploy 4f2a1c. Error rate is normal again."
          required
        />
        <div className="form-foot">
          <span className="muted">
            {notes.length} / {MAX_NOTES}
          </span>
          <button className="btn btn--primary" type="submit" disabled={!notes.trim() || m.isPending}>
            {m.isPending ? 'Resolving' : 'Resolve incident'}
          </button>
        </div>
        {m.isError && !isStatus(m.error, 409) && <ErrorBox error={m.error} />}
      </form>
    </section>
  )
}
