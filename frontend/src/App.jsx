import React, { useCallback, useEffect, useState } from 'react'
import { api } from './api'
import Home from './pages/Home'
import Dashboard from './pages/Dashboard'
import Scan from './pages/Scan'
import PhoneCheckin from './pages/PhoneCheckin'
import Employees from './pages/Employees'
import AttendancePage from './pages/AttendancePage'
import Reports from './pages/Reports'
import Review from './pages/Review'
import AdminLogin from './components/AdminLogin'
import ErrorBoundary from './components/ErrorBoundary'
import WakeUpGuard from './components/WakeUpGuard'
import { Toasts, toast } from './components/Toast'

// `public` tabs are the kiosk; the rest need an administrator session.
const NAV = [
  { to: 'dashboard', label: 'Overview' },
  { to: 'scan', label: 'Live Scan', public: true },
  { to: 'phone', label: 'Phone Check-In', public: true },
  { to: 'employees', label: 'Employees' },
  { to: 'attendance', label: 'Records' },
  { to: 'reports', label: 'Reports' },
  { to: 'review', label: 'HR Review' },
]

function readRoute() {
  return window.location.hash.replace(/^#\/?/, '') || 'scan'
}

export function useRoute() {
  const [route, setRoute] = useState(readRoute())
  useEffect(() => {
    const on = () => setRoute(readRoute())
    window.addEventListener('hashchange', on)
    return () => window.removeEventListener('hashchange', on)
  }, [])
  return route
}

export function navigate(to) {
  window.location.hash = `/${to}`
}

function Clock() {
  const [now, setNow] = useState(new Date())
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 1000)
    return () => clearInterval(t)
  }, [])
  const date = now.toLocaleDateString('en-IN', { weekday: 'short', day: '2-digit', month: 'short', year: 'numeric' })
  const time = now.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: true })
  return (
    <span className="time-chip">{date} · {time}</span>
  )
}

export default function App() {
  const route = useRoute()
  const [engine, setEngine] = useState(null)
  const [admin, setAdmin] = useState(null)

  useEffect(() => {
    api
      .health()
      .then((h) => setEngine(h.face_engine))
      .catch(() => setEngine('offline'))
  }, [])

  const adminRoute = route.startsWith('dashboard') || route.startsWith('employees') || route.startsWith('attendance') || route.startsWith('reports') || route.startsWith('review')

  const verifySession = useCallback(() => {
    api.adminSession().then(() => setAdmin(true)).catch(() => setAdmin(false))
  }, [])
  useEffect(() => { verifySession() }, [verifySession])
  useEffect(() => { if (adminRoute) verifySession() }, [adminRoute, verifySession])

  function logout() {
    api.adminLogout().then(() => { setAdmin(false); navigate('scan') }).catch(() => { setAdmin(false); navigate('scan') })
  }

  let page
  if (route.startsWith('dashboard')) page = <Dashboard />
  else if (route.startsWith('scan') || route === 'home') page = <Scan admin={!!admin} />
  else if (route.startsWith('phone')) page = <PhoneCheckin />
  else if (route.startsWith('employees')) page = <Employees />
  else if (route.startsWith('attendance')) page = <AttendancePage />
  else if (route.startsWith('reports')) page = <Reports />
  else if (route.startsWith('review')) page = <Review />
  else page = <Scan admin={!!admin} />

  if (adminRoute) {
    page = admin === null ? <div className="empty">Checking administrator session…</div> : admin ? page : <AdminLogin onLogin={() => setAdmin(true)} />
  }

  const nav = admin ? NAV : NAV.filter((item) => item.public)

  return (
    <div className="app fade-in">
      <header className="topbar">
        <a className="logo" href="#/scan" onClick={() => navigate('scan')}>
          <span className="logo-mark">BT</span>
          <span className="logo-type">
            <b>BT Projects</b>
            <span>Attendance System</span>
          </span>
        </a>
        <div className="top-actions">
          <Clock />
          <button className="btn sm" onClick={() => navigate('scan')}>Scan Now</button>
          {admin ? (
            <button className="btn sm ghost" onClick={logout}>Admin · Logout</button>
          ) : (
            <button className="btn sm ghost" onClick={() => navigate('dashboard')}>Admin Login</button>
          )}
          <span className="series-tag">
            Engine <b data-engine>{engine ?? '…'}</b>
          </span>
        </div>
      </header>

      <div className="shell">
        <aside className="sidebar">
          <span className="side-label">{admin ? 'Operations / Admin' : 'Kiosk / Employee Scan'}</span>
          <nav className="nav">
            {nav.map((item, i) => (
              <a
                key={item.to}
                className={`navlink ${route.startsWith(item.to) ? 'active' : ''}`}
                href={`#/${item.to}`}
              >
                <span className="num">{String(i + 1).padStart(2, '0')}</span>
                {item.label}
              </a>
            ))}
          </nav>
          <div className="sidebar-foot">
            {admin ? (
              <>
                console <b>·</b> restricted to admins <br />
                data <b>·</b> encrypted at rest
              </>
            ) : (
              <>
                kiosk <b>·</b> face scan or phone number <br />
                enrollment <b>·</b> admin-gated
              </>
            )}
          </div>
        </aside>

        <main className="content">
          <ErrorBoundary>{page}</ErrorBoundary>
        </main>
      </div>

      <footer className="page-foot">
        <div className="foot-inner">
          <div>
            <span className="logo-mark">BT</span>
            <div className="logo-type" style={{ marginTop: '0.6rem', color: '#fff' }}>
              <b style={{ color: '#fff' }}>BT Projects</b>
              <span>Private Limited</span>
            </div>
          </div>
          <div className="mono" style={{ textAlign: 'right', lineHeight: 1.9 }}>
            face-attendance / kiosk-ready <b>·</b> fastapi + opencv<br />
            © {new Date().getFullYear()} BT Projects Pvt. Ltd.
          </div>
        </div>
      </footer>

      <Toasts />
    </div>
  )
}
