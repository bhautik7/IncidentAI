import { NavLink, Route, Routes } from 'react-router-dom'
import { Empty } from './components/States.tsx'
import DiagnosePage from './pages/DiagnosePage.tsx'
import IncidentDetailPage from './pages/IncidentDetailPage.tsx'
import IncidentListPage from './pages/IncidentListPage.tsx'

export default function App() {
  return (
    <div className="shell">
      <header className="topbar">
        <NavLink to="/" className="brand">
          <svg viewBox="0 0 32 32" width="22" height="22" aria-hidden="true">
            <path
              d="M3 18h7l3-8 4 13 3-7h9"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.6"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
          incidentAI
        </NavLink>
        <nav className="nav">
          <NavLink to="/" end>
            Incidents
          </NavLink>
          <NavLink to="/diagnose">Diagnose logs</NavLink>
        </nav>
      </header>
      <main className="main">
        <Routes>
          <Route path="/" element={<IncidentListPage />} />
          <Route path="/incidents/:id" element={<IncidentDetailPage />} />
          <Route path="/diagnose" element={<DiagnosePage />} />
          <Route path="*" element={<Empty title="This page does not exist." />} />
        </Routes>
      </main>
    </div>
  )
}
