import React, { useEffect, useState } from 'react'
import { api, fmtTime, today } from '../api'
import { navigate } from '../App'
import { toast } from '../components/Toast'

export default function Dashboard() {
  const [stats, setStats] = useState(null)
  const [rows, setRows] = useState([])
  const [date, setDate] = useState(today())
  const [loading, setLoading] = useState(true)
  const [msync, setMsync] = useState(null)
  const [syncing, setSyncing] = useState(false)
  const [error, setError] = useState('')
  const [updated, setUpdated] = useState(null)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('all')
  const [health, setHealth] = useState(null)
  const [visits, setVisits] = useState([])
  const [week, setWeek] = useState([])
  const [live, setLive] = useState(null)

  useEffect(() => {
    let cancelled = false
    let busy = false
    setLoading(true)
    setStats(null)
    setRows([])
    setVisits([])
    setWeek([])
    setUpdated(null)
    setLive(null)
    async function load() {
      if (busy || !date) return
      busy = true
      try {
        const [nextStats, nextRows, nextVisits] = await Promise.all([api.stats(date), api.attendance(date), api.visits(date)])
        if (cancelled) return
        setStats(nextStats)
        setRows(nextRows)
        setVisits(nextVisits)
        setUpdated(new Date())
        setError('')
      } catch (err) {
        if (!cancelled) setError(err.message || 'Could not refresh attendance')
      } finally {
        busy = false
        if (!cancelled) setLoading(false)
      }
      api.diagnostics().then(h => { if (!cancelled) setHealth(h) }).catch(() => { if (!cancelled) setHealth(null) })
      api.excelStatus().then(data => { if (!cancelled) setMsync(data) }).catch(() => { if (!cancelled) setMsync(null) })
      api.liveSessions().then(data => { if (!cancelled) setLive(data) }).catch(() => { if (!cancelled) setLive(null) })
    }
    load()
    const timer = setInterval(() => { if (!document.hidden) load() }, 15000)
    if (!date) { setLoading(false); return () => { cancelled = true; clearInterval(timer) } }
    const days = Array.from({ length: 7 }, (_, i) => {
      const day = new Date(date + 'T12:00:00Z')
      day.setUTCDate(day.getUTCDate() - 6 + i)
      return day.toISOString().slice(0, 10)
    })
    Promise.all(days.map(day => api.stats(day))).then(data => { if (!cancelled) setWeek(data) }).catch(() => {})
    return () => { cancelled = true; clearInterval(timer) }
  }, [date])


  function runSync(kind) {
    setSyncing(true)
    const call = kind === 'excel' ? api.excelSync() : api.backupNow()
    call
      .then((res) => {
        const msg = kind === 'excel'
          ? `Excel updated — ${res.attendance_rows ?? 0} attendance rows`
          : `Encrypted backup saved — ${res.filename}`
        toast(msg, { ok: true })
        api.excelStatus().then(setMsync).catch(() => setMsync(null))
      })
      .catch((err) => toast(err.message || 'Sync failed'))
      .finally(() => setSyncing(false))
  }

  const maxDept = stats ? Math.max(1, ...Object.values(stats.departments || {})) : 1
  const visibleRows = rows.filter(r => {
    const match = [r.name, r.employee_id, r.department].some(v => String(v || '').toLowerCase().includes(query.toLowerCase()))
    return match && (filter === 'all' || (filter === 'active' && !r.check_out && !r.missing_checkout) || (filter === 'out' && r.check_out) || (filter === 'late' && r.status === 'Late') || (filter === 'missing' && r.missing_checkout))
  })
  const activity = [...rows.flatMap(r => (r.sessions || []).flatMap(s => [
    { name: r.name, time: s.check_in, action: 'Check-in' },
    ...(s.check_out && (!s.check_out_date || s.check_out_date === date) ? [{ name: r.name, time: s.check_out, action: 'Check-out' }] : [])
  ])), ...visits.map(v => ({ name: v.name, time: v.visited_at, action: 'Field visit' }))]
    .sort((a, b) => fmtTimeSort(b.time) - fmtTimeSort(a.time)).slice(0, 8)
  function fmtTimeSort(value) {
    if (!value) return -1
    // The office is in India; order by office-local clock, not UTC midnight.
    const [h, m, s = 0] = value.split(':').map(Number)
    return (h * 3600 + m * 60 + s + 19800) % 86400
  }

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <span className="kicker plain">Operations Overview / {date}</span>
          <div className="sub">{updated ? `Last updated ${updated.toLocaleTimeString()} · refresh every 15s` : "Waiting for data"}</div>
          <h1>Attendance <b>Dashboard</b></h1>
        </div>
        <div className="row">
          <input
            type="date"
            className="input"
            value={date}
            onChange={(e) => { if (e.target.value) setDate(e.target.value) }}
          />
          <button className="btn ghost sm" onClick={() => navigate('scan')}>Live Scan →</button>
        </div>
      </div>

      {error && <div className="card" role="alert">Unable to refresh: {error}. {stats ? 'Showing last successful data.' : 'No verified data available.'}</div>}
      {loading && !stats ? (
        <div className="empty">Loading snapshot…</div>
      ) : !stats ? null : (
        <>
          <div className="grid cols-5">
            <div className="card stat">
              <span className="kicker plain">Present</span>
              <div className="num">{stats?.present_today ?? 0}</div>
              <span className="hint">office arrivals · {date}</span>
            </div>
            <div className="card stat">
              <span className="kicker plain">Checked Out</span>
              <div className="num">{stats?.checked_out_today ?? 0}</div>
              <span className="hint">complete attendance</span>
            </div>
            <div className="card stat">
              <span className="kicker plain">Late Arrivals</span>
              <div className="num">{stats?.late_today ?? 0}</div>
              <span className="hint">after {stats.late_at || "configured threshold"}</span>
            </div>
            <div className="card stat">
              <span className="kicker plain">Avg. Hours</span>
              <div className="num">{stats?.avg_hours ? <>{stats.avg_hours}<small>h</small></> : '0'}</div>
              <span className="hint">verified hours per arrival · credited avg {stats.avg_credited_hours}h</span>
            </div>
            <div className="card stat">
              <span className="kicker plain">Field Visits</span>
              <div className="num">{stats?.field_visits_today ?? 0}</div>
              <span className="hint">{stats?.field_staff_seen_today ?? 0} crew seen today</span>
            </div>
          </div>

          <div className="sec-head" style={{ marginTop: '1.8rem' }}><h2>Live office sessions</h2><div className="row"><button className="btn ghost sm" onClick={() => navigate('review')}>HR Review →</button><button className="btn ghost sm" onClick={() => navigate('reports')}>Reports →</button></div></div>
          <div className="card">
            {!live ? <p role="status">Live sessions unavailable.</p> : <>
              <p><strong>{live.employees} currently checked in</strong> · {live.review_count} sessions need review · {live.missing_checkout_count} missing checkouts</p>
              <p className="muted-cell">Past-day missing checkouts receive provisional credit without a fabricated departure. HR can verify the actual time.</p>
              {live.sessions.length > 0 && <div className="tablewrap"><table className="data"><thead><tr><th>Employee</th><th>Department</th><th>Started</th><th>Open for</th><th>Status</th></tr></thead><tbody>
                {live.sessions.map(s => <tr key={s.employee_id + s.date}><td>{s.name}</td><td>{s.department}</td><td>{s.date} · {fmtTime(s.check_in)}</td><td>{s.missing_checkout ? '—' : Math.round(s.elapsed_hours * 60) + ' min'}</td><td>{s.missing_checkout ? <span className="badge warn">Missing checkout · {s.credited_hours}h credited</span> : s.review_needed ? <span className="badge warn">Review</span> : <span className="badge ok">Open</span>}</td></tr>)}
              </tbody></table></div>}
            </>}
          </div>
          <div className="grid cols-3" style={{ marginTop: '1rem' }}>
            <div className="card stat"><span className="kicker plain">Open Sessions</span><div className="num">{stats.currently_checked_in}</div><span className="hint">for selected date</span></div>
            <div className="card stat"><span className="kicker plain">No Record</span><div className="num">{stats.not_recorded}</div><span className="hint">active office roster · not necessarily absent</span></div>
            <div className="card stat"><span className="kicker plain">Office Roster</span><div className="num">{stats.office_employees}</div><span className="hint">current active employees</span></div>
          </div>
          <div className="sec-head" style={{ marginTop: '1.8rem' }}><h2>Seven-day Attendance</h2></div>
          <div className="card">
            {week.length ? week.map(day => <div key={day.date} style={{ marginBottom: '.7rem' }}>
              <div className="row" style={{ justifyContent: 'space-between' }}><span>{day.date}</span><span>{day.present_today} arrivals · {day.late_today} late</span></div>
              <div className="bar-track"><div className="bar-fill" style={{ width: Math.min(100, day.present_today / Math.max(1, day.office_employees) * 100) + '%' }} /></div>
            </div>) : <div className="empty">Weekly data unavailable.</div>}
          </div>
          <div className="sec-head" style={{ marginTop: '1.8rem' }}><h2>Recent Activity</h2></div>
          <div className="card">
            {activity.length ? activity.map((event, i) => <div className="row" key={i} style={{ justifyContent: 'space-between', padding: '.45rem 0' }}><strong>{event.name}</strong><span>{event.action}</span><span className="mono">{fmtTime(event.time)}</span></div>) : <div className="empty">No activity.</div>}
          </div>
          <div className="sec-head" style={{ marginTop: '1.8rem' }}>
            <span className="idx">VIEW 01</span>
            <h2>Department Strength</h2>
          </div>
          <div className="card">
            {Object.keys(stats?.departments || {}).length === 0 ? (
              <div className="empty">No departments yet — register an employee.</div>
            ) : (
              Object.entries(stats.departments).map(([dep, count]) => (
                <div key={dep} style={{ marginBottom: '0.9rem' }}>
                  <div className="row" style={{ justifyContent: 'space-between', marginBottom: '0.3rem' }}>
                    <div style={{ fontSize: '0.92rem', fontWeight: 700 }}>{dep}</div>
                    <div className="mono" style={{ fontSize: '0.72rem', color: 'var(--muted)' }}>{count}</div>
                  </div>
                  <div className="bar-track">
                    <div
                      className={`bar-fill ${dep === 'Operations' ? 'hot' : ''}`}
                      style={{ width: `${Math.max(6, (count / maxDept) * 100)}%` }}
                    />
                  </div>
                </div>
              ))
            )}
          </div>

          <div className="sec-head" style={{ marginTop: '2rem' }}>
            <span className="idx">VIEW 02</span>
            <h2>Attendance Records</h2>
          </div>
          <div className="toolbar">
            <input className="input" placeholder="Search employee or department" aria-label="Search employee or department" value={query} onChange={e => setQuery(e.target.value)} />
            <select className="input" aria-label="Filter attendance" value={filter} onChange={e => setFilter(e.target.value)}>
              <option value="all">All records</option><option value="active">Open sessions</option><option value="missing">Missing checkout</option><option value="out">Checked out</option><option value="late">Late arrivals</option>
            </select>
          </div>
          {visibleRows.length === 0 ? (
            <div className="empty">No scans recorded for {date}.</div>
          ) : (
            <div className="tablewrap">
              <table className="data">
                <thead>
                  <tr>
                    <th>Employee</th>
                    <th>Dept</th>
                    <th>Check-In</th>
                    <th>Check-Out</th>
                    <th>Verified / credited hours</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleRows.map((r) => (
                    <tr key={r.id}>
                      <td>
                        <div className="strong-cell">{r.name}</div>
                        <div className="id-cell" style={{ marginTop: '0.2rem' }}>{r.employee_id}</div>
                      </td>
                      <td className="muted-cell">{r.department}</td>
                      <td className="mono">{fmtTime(r.check_in)}</td>
                      <td className="mono">{r.check_out ? fmtTime(r.check_out) : r.missing_checkout ? 'Missing checkout' : 'Open session'}</td>
                      <td className="mono strong-cell">{r.hours_fmt || '0h'}{r.missing_checkout && <div className="badge warn">{r.credited_hours_fmt} credited · review</div>}</td>
                      <td>
                        <span className={`badge ${r.status === 'Late' ? 'warn' : 'ok'}`}>{r.status}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="sec-head" style={{ marginTop: '2rem' }}>
            <span className="idx">VIEW 03</span>
            <h2>Excel & Backup Sync</h2>
          </div>
          <div className="card">
            <div className="row" style={{ justifyContent: 'space-between', alignItems: 'center', gap: '1rem', flexWrap: 'wrap' }}>
              <div>
                {msync?.configured ? (
                  <>
                    <div className="strong-cell">Microsoft OneDrive configured</div>
                    <div className="muted-cell" style={{ marginTop: '0.2rem' }}>
                      daily sync {msync.sync_time?.slice(0, 5)} UTC · {msync.folder}/{msync.filename}
                    </div>
                  </>
                ) : (
                  <>
                    <div className="strong-cell">{msync ? 'Microsoft sync not configured' : 'Microsoft sync status unavailable'}</div>
                    <div className="muted-cell" style={{ marginTop: '0.2rem' }}>
                      Set MS_CLIENT_ID / MS_CLIENT_SECRET / MS_TENANT_ID / MS_DRIVE_UPN to push the
                      attendance workbook to Excel and encrypted backups to OneDrive.
                    </div>
                  </>
                )}
              </div>
              <div className="row">
                <button className="btn sm" disabled={syncing || !msync?.configured} onClick={() => runSync('excel')}>
                  Sync to Excel
                </button>
                <button className="btn sm ghost" disabled={syncing || !msync?.configured} onClick={() => runSync('backup')}>
                  Encrypted Backup
                </button>
              </div>
            </div>
          </div>

          {msync?.configured && <div className="grid cols-2" style={{ marginTop: '1rem' }}>
            {['excel', 'backup'].map(kind => {
              const result = msync.runs?.[kind]
              const lastSuccess = result?.last_success_at
              const overdue = lastSuccess && Date.now() - new Date(lastSuccess).getTime() > 48 * 3600000
              const interrupted = result?.status === 'running' && Date.now() - new Date(result.started_at).getTime() > 30 * 60000
              return <div className="card" key={kind}>
                <strong>{kind === 'excel' ? 'Excel sync' : 'Encrypted backup'}</strong>
                <p>Last result: {interrupted ? 'Running for over 30 minutes — review' : result?.status || 'No recorded attempt'}</p>
                <p className="muted-cell">Last success: {lastSuccess ? new Date(lastSuccess).toLocaleString() : 'Not recorded'}</p>
                <p className="muted-cell">Scheduled: {msync[kind + '_enabled'] ? 'enabled' : 'disabled'}</p>
                {overdue && <span className="badge warn">Last success over 48h ago</span>}
              </div>
            })}
          </div>}
          <div className="sec-head" style={{ marginTop: '2rem' }}><h2>System Health</h2></div>
          <div className="card">
            {health ? <div className="row" style={{ flexWrap: 'wrap', gap: '1rem' }}><span>API responding</span><span>Database: {health.database} · {health.database_ok ? 'responding' : 'unreachable'}</span><span>Face engine: {health.recognition_available ? health.face_engine + ' / ' + (health.face_detector || 'unknown detector') : 'unavailable'}</span><span>Encryption: {health.encryption}</span><span>Admin auth: {health.admin_auth ? 'enabled' : 'not configured'}</span></div> : <div role="status">Health endpoint unavailable.</div>}
            <p className="muted-cell">Camera readiness is checked locally on the kiosk. Backup results are shown above; success does not prove that a restore has been tested.</p>
          </div>
          <div className="row" style={{ marginTop: '1.6rem' }}>
            <button className="btn" onClick={() => navigate('scan')}>Open Live Scan →</button>
            <button className="btn ghost" onClick={() => navigate('employees')}>Manage Employees</button>
          </div>
        </>
      )}
    </div>
  )
}