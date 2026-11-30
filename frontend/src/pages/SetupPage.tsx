import { useQuery } from '@tanstack/react-query'
import { useEffect, useState, type FormEvent } from 'react'
import { getReadyz, getStoredApiKey, setStoredApiKey } from '../api.ts'
import { CopyButton } from '../components/States.tsx'

export default function SetupPage() {
  const [apiKey, setApiKey] = useState(getStoredApiKey)
  const [savedNotice, setSavedNotice] = useState(false)

  useEffect(() => {
    document.title = 'Setup & Integrations — IncidentIQ'
  }, [])

  const readyz = useQuery({
    queryKey: ['readyz'],
    queryFn: ({ signal }) => getReadyz(signal),
    retry: false,
  })

  const origin = typeof window !== 'undefined' ? window.location.origin : 'http://localhost:8000'

  const ingestSnippet = `curl -X POST ${origin}/api/v1/logs/batch \\
  -H "Content-Type: application/json" \\
  -d '{
    "service": "checkout-api",
    "environment": "prod",
    "lines": [
      "ERROR OperationalError: connection pool exhausted status=503"
    ]
  }'`

  const deploySnippet = `curl -X POST ${origin}/api/v1/deployments \\
  -H "Content-Type: application/json" \\
  -d '{
    "service": "checkout-api",
    "environment": "prod",
    "version": "v2.14.0",
    "commit_sha": "a8f31c29f1a0e3b7d4c2",
    "repo_full_name": "your-org/checkout-api"
  }'`

  function handleSaveKey(e: FormEvent) {
    e.preventDefault()
    setStoredApiKey(apiKey)
    setSavedNotice(true)
    window.setTimeout(() => setSavedNotice(false), 2000)
  }

  return (
    <div className="iq-stack">
      <div className="iq-page-head" style={{ marginBottom: 4 }}>
        <div>
          <h1 className="iq-page-title">Setup &amp; Integrations</h1>
          <p className="iq-page-sub">
            Verify backend readiness, configure your browser API key, and connect log shippers or CI
            deploy hooks.
          </p>
        </div>
      </div>

      <div className="iq-workbench">
        {/* Left: Integration Snippets */}
        <div className="iq-stack">
          <section className="iq-card">
            <div className="iq-card-head">
              <h2 className="iq-card-title">1. Send Log Batches (REST API)</h2>
              <CopyButton text={ingestSnippet} />
            </div>
            <div className="iq-card-pad">
              <pre className="iq-code-block">{ingestSnippet}</pre>
            </div>
          </section>

          <section className="iq-card">
            <div className="iq-card-head">
              <h2 className="iq-card-title">2. Record Deployments from CI / GitHub Actions</h2>
              <CopyButton text={deploySnippet} />
            </div>
            <div className="iq-card-pad">
              <pre className="iq-code-block">{deploySnippet}</pre>
            </div>
          </section>
        </div>

        {/* Right: Health & Auth Config */}
        <aside className="iq-sticky-rail">
          <section className="iq-card">
            <div className="iq-card-head">
              <h2 className="iq-card-title">System Readiness (/readyz)</h2>
              <button
                type="button"
                className="iq-btn iq-btn-sm"
                onClick={() => readyz.refetch()}
                disabled={readyz.isFetching}
              >
                {readyz.isFetching ? 'Checking…' : 'Check'}
              </button>
            </div>
            <div className="iq-card-pad">
              <dl className="iq-meta-list">
                <div className="iq-meta-row">
                  <dt>Overall</dt>
                  <dd
                    className="mono"
                    style={{
                      color:
                        readyz.data?.status === 'ok' ? 'var(--ok-text)' : 'var(--crit-text)',
                    }}
                  >
                    {readyz.isLoading ? 'checking…' : readyz.data?.status ?? 'unreachable'}
                  </dd>
                </div>
                <div className="iq-meta-row">
                  <dt>PostgreSQL</dt>
                  <dd className="mono">{readyz.data?.checks.database ?? '—'}</dd>
                </div>
                <div className="iq-meta-row">
                  <dt>Alembic Head</dt>
                  <dd className="mono">{readyz.data?.checks.migrations ?? '—'}</dd>
                </div>
              </dl>
            </div>
          </section>

          <section className="iq-card">
            <div className="iq-card-head">
              <h2 className="iq-card-title">API Key (Browser Local)</h2>
            </div>
            <div className="iq-card-pad">
              <p style={{ margin: '0 0 10px', fontSize: 12.5, color: 'var(--text-muted)' }}>
                Stored only in this browser&apos;s <code className="mono">localStorage</code> and
                sent as <code className="mono">X-Api-Key</code> on API requests. Note: the backend
                does not enforce <code className="mono">X-Api-Key</code> yet (planned for a later version).
              </p>
              <form onSubmit={handleSaveKey} className="iq-stack" style={{ gap: 10 }}>
                <label htmlFor="api-key-input" className="sr-only">
                  API Key
                </label>
                <input
                  id="api-key-input"
                  type="password"
                  className="iq-input mono"
                  placeholder="Optional X-Api-Key…"
                  value={apiKey}
                  onChange={(e) => setApiKey(e.target.value)}
                />
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <button type="submit" className="iq-btn iq-btn-primary iq-btn-sm">
                    Save key
                  </button>
                  {savedNotice && (
                    <span style={{ fontSize: 12, color: 'var(--ok-text)', fontWeight: 500 }}>
                      Saved
                    </span>
                  )}
                </div>
              </form>
            </div>
          </section>
        </aside>
      </div>
    </div>
  )
}
