import { useQuery } from '@tanstack/react-query'
import { Link, NavLink, Route, Routes } from 'react-router-dom'
import { getReadyz } from './api.ts'
import { Empty } from './components/States.tsx'
import DiagnosePage from './pages/DiagnosePage.tsx'
import IncidentDetailPage from './pages/IncidentDetailPage.tsx'
import IncidentListPage from './pages/IncidentListPage.tsx'
import SetupPage from './pages/SetupPage.tsx'
import { useTheme } from './theme.ts'

export default function App() {
  const { theme, toggleTheme } = useTheme()
  const health = useQuery({
    queryKey: ['readyz'],
    queryFn: ({ signal }) => getReadyz(signal),
    refetchInterval: 30_000,
    retry: false,
  })

  const isHealthy = health.data?.status === 'ok'
  const healthKnown = health.data !== undefined

  return (
    <div className="iq-shell">
      <a href="#main-content" className="skip-link">
        Skip to content
      </a>

      <header className="iq-header">
        <div className="iq-header-inner">
          <div className="iq-header-left">
            <Link to="/" className="iq-brand">
              <span className="iq-brand-mark" aria-hidden="true">
                <svg viewBox="0 0 24 24" width="15" height="15" fill="none">
                  <path
                    d="M3 13h4.5l2.5-6 3.5 10 2.5-5.5H21"
                    stroke="currentColor"
                    strokeWidth="2.4"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>
              </span>
              IncidentIQ
            </Link>

            <nav className="iq-nav" aria-label="Primary">
              <NavLink to="/" end>
                Incidents
              </NavLink>
              <NavLink to="/diagnose">Diagnose</NavLink>
              <NavLink to="/setup">Setup</NavLink>
            </nav>
          </div>

          <div className="iq-header-right">
            <Link
              to="/setup"
              className="iq-health-pill"
              data-ok={healthKnown ? String(isHealthy) : undefined}
              title="System readiness status"
            >
              <span className="iq-dot" aria-hidden="true" />
              {!healthKnown ? 'Checking…' : isHealthy ? 'API & DB Healthy' : 'API Degraded'}
            </Link>

            <Link to="/diagnose" className="iq-btn iq-btn-primary iq-btn-sm">
              + Diagnose Logs
            </Link>

            <button
              type="button"
              className="iq-theme-btn"
              onClick={toggleTheme}
              aria-label={theme === 'light' ? 'Switch to dark theme' : 'Switch to light theme'}
              title={theme === 'light' ? 'Switch to Obsidian Dark' : 'Switch to Crisp Light'}
            >
              {theme === 'light' ? (
                <svg viewBox="0 0 24 24" width="16" height="16" fill="none" aria-hidden="true">
                  <path
                    d="M20.354 15.354A9 9 0 0 1 8.646 3.646 9.003 9.003 0 0 0 12 21a9.003 9.003 0 0 0 8.354-5.646Z"
                    stroke="currentColor"
                    strokeWidth="1.9"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>
              ) : (
                <svg viewBox="0 0 24 24" width="16" height="16" fill="none" aria-hidden="true">
                  <circle cx="12" cy="12" r="4" stroke="currentColor" strokeWidth="1.9" />
                  <path
                    d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32 1.41 1.41M2 12h2m16 0h2M4.93 19.07l1.41-1.41m11.32-11.32 1.41-1.41"
                    stroke="currentColor"
                    strokeWidth="1.9"
                    strokeLinecap="round"
                  />
                </svg>
              )}
            </button>
          </div>
        </div>
      </header>

      <main id="main-content" className="iq-main">
        <Routes>
          <Route path="/" element={<IncidentListPage />} />
          <Route path="/incidents/:id" element={<IncidentDetailPage />} />
          <Route path="/diagnose" element={<DiagnosePage />} />
          <Route path="/setup" element={<SetupPage />} />
          <Route
            path="*"
            element={
              <div className="iq-card">
                <Empty
                  title="Page not found"
                  hint="The route you requested does not exist."
                  action={
                    <Link to="/" className="iq-btn iq-btn-primary">
                      Back to Incidents
                    </Link>
                  }
                />
              </div>
            }
          />
        </Routes>
      </main>
    </div>
  )
}
