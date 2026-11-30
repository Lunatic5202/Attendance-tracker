import React, { useEffect, useState } from 'react'
import { api, fmtTime } from '../api'

export default function Review() {
  const [live, setLive] = useState(null)
  const [audit, setAudit] = useState([])
  const [selected, setSelected] = useState(null)
  const [checkout, setCheckout] = useState('')
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [version, refresh] = useState(0)

  useEffect(() => {
    let cancelled = false
    Promise.all([api.liveSessions(), api.corrections()])
      .then(([sessions, history]) => { if (!cancelled) { setLive(sessions); setAudit(history); setError('') } })
      .catch(err => { if (!cancelled) { setError(err.message || 'Review data unavailable'); setLive(null) } })
    return () => { cancelled = true }
  }, [version])

  function choose(row) {
    setSelected(row); setReason(''); setCheckout(''); setMessage(''); setError('')
  }

  async function submit(e) {
    e.preventDefault()
    if (busy || !selected || !checkout || reason.trim().length < 5) return
    setBusy(true); setError(''); setMessage('')
    try {
      const instant = new Date(checkout)
      if (!Number.isFinite(instant.getTime()) || instant > new Date()) throw new Error('Enter a valid checkout time that is not in the future.')
      await api.correctCheckout({
        employee_id: selected.employee_id, date: selected.date, attendance_id: selected.attendance_id,
        expected_check_in: selected.check_in, expected_session_count: selected.session_count,
        checkout_at: instant.toISOString(), reason: reason.trim(),
      })
      setMessage('Checkout correction recorded. Audit history saved.')
      setSelected(null); setLive(null); refresh(n => n + 1)
    } catch (err) { setError(err.message || 'Correction could not be confirmed. Refresh before retrying.') }
    finally { setBusy(false) }
  }

  return <div className="page">
    <div className="page-head"><div><span className="kicker plain">Restricted operations</span><h1>Attendance <b>Review</b></h1><p className="sub">Resolve missing checkouts only after verifying the actual departure time. Missing checkout credit is provisional. Correcting the departure replaces it with verified hours.</p></div><button className="btn ghost sm" disabled={busy} onClick={() => refresh(n => n + 1)}>Refresh</button></div>
    {error && <div className="card" role="alert">{error}</div>}
    {message && <div className="card" role="status">{message}</div>}
    <h2 className="section-title">Open sessions</h2>
    {!live ? <div className="empty">Review data unavailable or loading.</div> : !live.sessions.length ? <div className="empty">No open sessions.</div> :
      <div className="tablewrap"><table className="data"><thead><tr><th>Employee</th><th>Started</th><th>Elapsed</th><th>Status</th><th>Action</th></tr></thead><tbody>
        {live.sessions.map(row => <tr key={row.attendance_id}><td>{row.name} · {row.employee_id}</td><td>{row.date} · {fmtTime(row.check_in)}</td><td>{row.missing_checkout ? '—' : Math.round(row.elapsed_hours * 60) + ' min'}</td><td>{row.missing_checkout ? 'Missing checkout · ' + row.credited_hours + 'h credited (provisional)' : row.review_needed ? 'Review needed' : 'Open'}</td><td><button className="btn ghost sm" disabled={busy} onClick={() => choose(row)}>Correct checkout</button></td></tr>)}
      </tbody></table></div>}
    {selected && <form className="card" style={{ marginTop: '1rem' }} onSubmit={submit}>
      <h2>Correct checkout · {selected.name}</h2>
      <p>Session started {selected.date} at {fmtTime(selected.check_in)}. This change records the actual departure time and an audit entry.</p>
      <div className="toolbar"><label>Actual departure (device local time) <input type="datetime-local" className="input" required value={checkout} disabled={busy} onChange={e => setCheckout(e.target.value)} /></label></div>
      <label>Reason (required)<textarea className="input" required minLength={5} maxLength={500} value={reason} disabled={busy} onChange={e => setReason(e.target.value)} style={{ display: 'block', width: '100%', minHeight: '80px' }} /></label>
      <div className="row" style={{ marginTop: '1rem' }}><button className="btn bolt" type="submit" disabled={busy || !checkout || reason.trim().length < 5}>{busy ? 'Recording…' : 'Save verified correction'}</button><button className="btn ghost" type="button" disabled={busy} onClick={() => setSelected(null)}>Cancel</button></div>
    </form>}
    <h2 className="section-title">Latest correction audit · up to 100 entries</h2>
    <div className="tablewrap"><table className="data"><thead><tr><th>Recorded at</th><th>Employee ID</th><th>Attendance date</th><th>Actor</th><th>Reason</th></tr></thead><tbody>{audit.map(item => <tr key={item.id}><td>{new Date(item.occurred_at).toLocaleString()}</td><td>{item.employee_id}</td><td>{item.date}</td><td>{item.actor}</td><td>{item.reason}</td></tr>)}</tbody></table></div>
    <p className="muted-cell">Tracker administrators currently share a credential; this records the admin role, not an individually verified HR identity. Before/after values are retained encrypted on the server.</p>
  </div>
}
