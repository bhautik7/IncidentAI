import { useMutation } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { diagnose } from '../api.ts'
import { ErrorBox } from '../components/States.tsx'

// Same limits as DiagnoseIn in backend/app/incidents.py.
const MAX_CHARS = 200_000
const MAX_LINES = 5_000

const EXAMPLE = `2026-11-30 09:14:02 ERROR payment failed order=88123 status=502 upstream=10.0.4.17
2026-11-30 09:14:03 ERROR payment failed order=88124 status=502 upstream=10.0.4.17
2026-11-30 09:14:05 ERROR payment failed order=88130 status=502 upstream=10.0.4.18`

export default function DiagnosePage() {
  const navigate = useNavigate()
  const [service, setService] = useState('')
  const [text, setText] = useState('')

  const lineCount = text.split('\n').filter((l) => l.trim()).length
  const tooLong = text.length > MAX_CHARS
  const canSubmit = service.trim() !== '' && lineCount > 0 && !tooLong

  const m = useMutation({
    mutationFn: () => diagnose(service.trim(), text),
    // The detail page polls until the analysis arrives.
    onSuccess: (res) => navigate(`/incidents/${res.incident_id}`, { state: { created: res.created } }),
  })

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (canSubmit) m.mutate()
  }

  return (
    <section className="diagnose">
      <div className="page-head">
        <h1>Diagnose logs</h1>
        <p className="lede">
          Paste error lines from one service. The most common pattern becomes an incident, and the
          worker writes an analysis for it.
        </p>
      </div>
      <form onSubmit={onSubmit} className="diagnose__form">
        <label htmlFor="service">Service</label>
        <input
          id="service"
          value={service}
          onChange={(e) => setService(e.target.value)}
          placeholder="checkout-api"
          maxLength={100}
          required
        />
        <div className="label-row">
          <label htmlFor="logs">Log lines</label>
          <button type="button" className="link-btn" onClick={() => setText(EXAMPLE)}>
            Use example
          </button>
        </div>
        <textarea
          id="logs"
          className="mono"
          value={text}
          onChange={(e) => setText(e.target.value)}
          rows={14}
          spellCheck={false}
          placeholder="One log line on each line"
          required
        />
        <div className="form-foot">
          <span className={tooLong ? 'warn' : 'muted'}>
            {lineCount.toLocaleString()} lines, {text.length.toLocaleString()} of{' '}
            {MAX_CHARS.toLocaleString()} characters
            {lineCount > MAX_LINES && `. Only the first ${MAX_LINES.toLocaleString()} lines are used`}
          </span>
          <button className="btn btn--primary" type="submit" disabled={!canSubmit || m.isPending}>
            {m.isPending ? 'Sending' : 'Diagnose'}
          </button>
        </div>
        {m.isError && <ErrorBox error={m.error} />}
      </form>
    </section>
  )
}
