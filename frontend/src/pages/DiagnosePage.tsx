import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { diagnose } from '../api.ts'
import { ErrorBox } from '../components/States.tsx'

const EXAMPLE_SERVICE = 'checkout-api'
const EXAMPLE_LOGS = [
  '2026-11-29T14:21:02Z ERROR checkout-api OperationalError: connection pool exhausted (timeout=30s) user_id=98124 status=503',
  '2026-11-29T14:21:03Z ERROR checkout-api OperationalError: connection pool exhausted (timeout=30s) user_id=44102 status=503',
  '2026-11-29T14:21:04Z ERROR checkout-api OperationalError: connection pool exhausted (timeout=30s) user_id=77219 status=503',
  '2026-11-29T14:21:05Z ERROR checkout-api OperationalError: connection pool exhausted (timeout=30s) user_id=10931 status=503',
  '2026-11-29T14:21:06Z ERROR checkout-api OperationalError: connection pool exhausted (timeout=30s) user_id=55820 status=503',
].join('\n')

export default function DiagnosePage() {
  const [service, setService] = useState('')
  const [text, setText] = useState('')
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  useEffect(() => {
    document.title = 'Diagnose Logs — IncidentIQ'
  }, [])

  const mutation = useMutation({
    mutationFn: () => diagnose(service.trim(), text),
    onSuccess: (res) => {
      // Clear the incidents cache so the list shows the new incident at once.
      queryClient.invalidateQueries({ queryKey: ['incidents'] })
      navigate(`/incidents/${res.incident_id}`)
    },
  })

  const lineCount = text.trim() ? text.trim().split(/\r?\n/).length : 0
  const canSubmit = service.trim() !== '' && text.trim() !== '' && !mutation.isPending

  function handleLoadExample() {
    if (!service.trim()) setService(EXAMPLE_SERVICE)
    setText(EXAMPLE_LOGS)
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault()
    if (!canSubmit) return
    mutation.mutate()
  }

  return (
    <div>
      <div className="iq-page-head">
        <div>
          <h1 className="iq-page-title">Diagnose Logs</h1>
          <p className="iq-page-sub">
            Paste a burst of raw application logs to mask secrets, extract the dominant pattern, and
            run AI root-cause analysis on demand.
          </p>
        </div>
      </div>

      <div className="iq-workbench">
        <form onSubmit={handleSubmit} className="iq-card iq-card-pad iq-stack">
          <div>
            <label
              htmlFor="diag-service"
              style={{ display: 'block', fontSize: 12.5, fontWeight: 600, marginBottom: 6 }}
            >
              Service Name
            </label>
            <input
              id="diag-service"
              className="iq-input"
              placeholder="e.g. checkout-api, auth-service"
              maxLength={100}
              value={service}
              onChange={(e) => setService(e.target.value)}
            />
          </div>

          <div>
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                marginBottom: 6,
              }}
            >
              <label htmlFor="diag-logs" style={{ fontSize: 12.5, fontWeight: 600 }}>
                Raw Log Lines
              </label>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <span className="mono" style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                  {lineCount} {lineCount === 1 ? 'line' : 'lines'}
                </span>
                <button
                  type="button"
                  className="iq-btn iq-btn-sm"
                  onClick={handleLoadExample}
                >
                  Use example
                </button>
                {text && (
                  <button
                    type="button"
                    className="iq-btn iq-btn-ghost iq-btn-sm"
                    onClick={() => setText('')}
                  >
                    Clear
                  </button>
                )}
              </div>
            </div>

            <textarea
              id="diag-logs"
              className="iq-textarea mono"
              rows={12}
              placeholder="Paste stack traces or error log lines here…"
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
          </div>

          {mutation.isError && <ErrorBox message={mutation.error.message} />}

          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
            <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
              Routed to <code className="iq-env-chip">environment=diagnose</code> — never pollutes
              production metrics.
            </span>
            <button
              type="submit"
              className="iq-btn iq-btn-primary"
              disabled={!canSubmit}
              aria-busy={mutation.isPending}
            >
              {mutation.isPending ? 'Analyzing…' : 'Diagnose Incident'}
            </button>
          </div>
        </form>

        <aside className="iq-sticky-rail">
          <div className="iq-card iq-card-pad iq-stack" style={{ gap: 10 }}>
            <h2 className="iq-card-title">How On-Demand Diagnose Works</h2>
            <ol
              style={{
                margin: 0,
                paddingLeft: 18,
                fontSize: 12.5,
                color: 'var(--text-secondary)',
                display: 'grid',
                gap: 8,
              }}
            >
              <li>
                <strong>Secret Masking:</strong> JWTs, Bearer tokens, AWS keys, and passwords are
                stripped before storage.
              </li>
              <li>
                <strong>Pattern Collapse:</strong> Dynamic IDs, UUIDs, and timestamps are normalized
                while preserving HTTP status codes.
              </li>
              <li>
                <strong>Evidence &amp; AI Narration:</strong> The worker correlates recent deploys
                and past resolved fixes via pgvector, then generates a structured root-cause report.
              </li>
            </ol>
          </div>
        </aside>
      </div>
    </div>
  )
}
