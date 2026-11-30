import React, { useEffect, useState } from 'react'
import { api, fmtTime, today } from '../api'

const hours = value => {
  const mins = Math.round(Number(value || 0) * 60)
  return Math.floor(mins / 60) + 'h ' + String(mins % 60).padStart(2, '0') + 'm'
}

export default function Reports() {
  const [start, setStart] = useState(today().slice(0, 7) + '-01')
  const [end, setEnd] = useState(today())
  const [employee, setEmployee] = useState('')
  const [department, setDepartment] = useState('')
  const [people, setPeople] = useState([])
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [revision, refresh] = useState(0)
  const filters = { start, end, ...(employee ? { employee_id: employee } : {}), ...(department ? { department } : {}) }
  useEffect(() => { api.employees().then(setPeople).catch(() => setError('Employee filters could not load.')) }, [])
  useEffect(() => {
    let cancelled = false
    setData(null)
    setError('')
    if (!start || !end || start > end) { setLoading(false); setError('Choose a valid date range.'); return }
    setLoading(true)
    api.rangeReport({ start, end, ...(employee ? { employee_id: employee } : {}), ...(department ? { department } : {}) })
      .then(res => { if (!cancelled) setData(res) })
      .catch(err => { if (!cancelled) setError(err.message || 'Report unavailable') })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [start, end, employee, department, revision])
  const departments = [...new Set(people.map(p => p.department).filter(Boolean))].sort()
  const sum = key => (data?.employees || []).reduce((total, p) => total + Number(p[key] || 0), 0)
  function chooseMonth(month) {
    if (!month) return
    const [year, m] = month.split('-').map(Number)
    setStart(month + '-01')
    setEnd(month + '-' + new Date(Date.UTC(year, m, 0)).getUTCDate())
  }
  return <div className="page">
    <div className="page-head"><div><span className="kicker plain">Workforce analytics</span><h1>Attendance <b>Reports</b></h1><p className="sub">Review recorded hours, sessions and field visits. Unrecorded days are not automatically absences.</p></div>
      {data && !loading && <a className="btn" href={api.reportExportUrl(filters)}>Export Excel</a>}</div>
    <div className="toolbar">
      <label>Month <input className="input" type="month" aria-label="Choose month" value={start.slice(0, 7)} onChange={e => chooseMonth(e.target.value)} /></label>
      <label>From <input className="input" type="date" value={start} onChange={e => setStart(e.target.value)} /></label>
      <label>To <input className="input" type="date" value={end} onChange={e => setEnd(e.target.value)} /></label>
      <select className="input" aria-label="Department" value={department} onChange={e => { setDepartment(e.target.value); setEmployee('') }}><option value="">All departments</option>{departments.map(d => <option key={d}>{d}</option>)}</select>
      <select className="input" aria-label="Employee" value={employee} onChange={e => setEmployee(e.target.value)}><option value="">All employees</option>{people.filter(p => !department || p.department === department).map(p => <option key={p.id} value={p.id}>{p.name} · {p.id}</option>)}</select>
      <button type="button" className="btn ghost sm" onClick={() => refresh(n => n + 1)}>Refresh</button>
    </div>
    {error && <div className="card" role="alert">{error}</div>}
    {loading && <div className="empty">Loading report…</div>}
    {data && !loading && <>
      <div className="grid cols-4" style={{ marginTop: '1rem' }}>
        {[['Recorded employee-days', sum('recorded_days')], ['Verified hours', hours(sum('worked_hours'))], ['Credited hours', hours(sum('credited_hours'))], ['Missing checkouts', sum('missing_checkouts')], ['Late arrivals', sum('late_days')], ['Field visits', sum('visits')]].map(([label, value]) => <div className="card stat" key={label}><span className="kicker plain">{label}</span><div className="num">{value}</div></div>)}
      </div>
      <h2 className="section-title">Daily calendar</h2>
      <div className="card">
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7, minmax(0, 1fr))', gap: '.35rem' }}>
          {data.days.map(d => <div key={d.date} style={{ border: '1px solid var(--line)', borderRadius: '8px', padding: '.45rem', background: d.open ? 'var(--paper)' : 'transparent' }}>
            <strong>{d.date.slice(5)}</strong><div className="muted-cell" style={{ fontSize: '.68rem' }}>{d.arrivals} in · {d.late} late</div><div style={{ fontSize: '.7rem' }}>{hours(d.hours)}</div>
            {!!d.visits && <div style={{ fontSize: '.7rem' }}>{d.visits} visits</div>}{!!d.open && <span className="badge warn">{d.open} open</span>}{!!d.missing_checkouts && <div className="badge warn">{d.missing_checkouts} missing</div>}
          </div>)}
        </div>
      </div>
      <h2 className="section-title">Employee totals</h2>
      <div className="tablewrap"><table className="data"><thead><tr><th>Employee</th><th>Department</th><th>Recorded days</th><th>Late</th><th>Verified</th><th>Provisional</th><th>Credited</th><th>Between sessions</th><th>Open</th><th>Missing checkout</th><th>Visits</th></tr></thead><tbody>
        {data.employees.map(p => <tr key={p.employee_id}><td><button className="btn ghost sm" onClick={() => setEmployee(p.employee_id)}>{p.name}</button></td><td>{p.department}</td><td>{p.category === 'field' ? '—' : p.recorded_days}</td><td>{p.category === 'field' ? '—' : p.late_days}</td><td>{p.category === 'field' ? '—' : hours(p.worked_hours)}</td><td>{p.category === 'field' ? '—' : hours(p.provisional_hours)}</td><td>{p.category === 'field' ? '—' : hours(p.credited_hours)}</td><td>{p.category === 'field' ? '—' : hours(p.between_session_hours)}</td><td>{p.open_sessions}</td><td>{p.missing_checkouts}</td><td>{p.visits}</td></tr>)}
      </tbody></table></div>
      <h2 className="section-title">Session details</h2>
      <div className="tablewrap"><table className="data"><thead><tr><th>Date</th><th>Employee</th><th>Sessions</th><th>Verified hours</th><th>Credited hours</th><th>Between sessions</th><th>Arrival / review</th></tr></thead><tbody>
        {data.attendance.map(r => <tr key={r.id}><td>{r.date}</td><td>{r.name}</td><td>{r.sessions.map((s, i) => <div className="mono" key={i}>{fmtTime(s.check_in)} → {s.check_out ? (s.check_out_date && s.check_out_date !== r.date ? s.check_out_date + ' ' : '') + fmtTime(s.check_out) : r.missing_checkout ? 'MISSING CHECKOUT' : 'OPEN'}</div>)}</td><td>{hours(r.hours)}</td><td>{hours(r.credited_hours)}{r.missing_checkout && <div className="badge warn">Provisional</div>}</td><td>{hours(r.between_session_hours)}</td><td>{r.status}</td></tr>)}
      </tbody></table></div>
      <h2 className="section-title">Field visits</h2>
      <div className="tablewrap"><table className="data"><thead><tr><th>Date</th><th>Employee</th><th>Department</th><th>Time</th><th>Source</th></tr></thead><tbody>{data.visits.map(v => <tr key={v.id}><td>{v.date}</td><td>{v.name}</td><td>{v.department}</td><td>{fmtTime(v.visited_at)}</td><td>{v.source}</td></tr>)}</tbody></table></div>
      <p className="muted-cell">Verified hours exclude unfinished sessions. Past missing checkouts receive a provisional daily minimum of {data.missing_checkout_min_hours} hours when enabled; actual checkout remains blank until HR verifies it. Time between sessions is an observed gap, not approved break time. Overnight hours belong to the check-in date. Excel clock values use UTC; the browser displays local time.</p>
    </>}
  </div>
}
