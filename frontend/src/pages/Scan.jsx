import React, { useCallback, useEffect, useRef, useState } from 'react'
import { api, fmtTime } from '../api'
import { navigate } from '../App'
import CameraCapture from '../components/CameraCapture'
import { toast } from '../components/Toast'
import KioskVoiceControls, { useKioskVoice } from '../components/KioskVoice'
import { promptText, resultPrompt } from '../kioskVoice'

const actions = {
  'CHECK-IN': { label: 'Check-In', cls: 'in', icon: '→' },
  RECORDING: { label: 'Recording Attendance', cls: 'warn', icon: '◎' },
  RATE_LIMITED: { label: 'Scan Paused', cls: 'warn', icon: '⏱' },
  NO_FACE: { label: 'Ready for Next Person', cls: 'idle', icon: '◎' },
  'CHECK-OUT': { label: 'Check-Out', cls: 'out', icon: '→' },
  CHECKOUT_PENDING: { label: 'Confirm Check-Out', cls: 'warn', icon: '?' },
  CHECKOUT_CANCELLED: { label: 'Still Checked In', cls: 'idle', icon: '◎' },
  VISIT: { label: 'Visit Logged', cls: 'in', icon: '→' },
  UNKNOWN: { label: 'Unknown Face', cls: 'idle', icon: '?' },
  LOW_QUALITY: { label: 'Adjust Camera', cls: 'warn', icon: '◎' },
  DUPLICATE_SCAN: { label: 'Duplicate Rejected', cls: 'idle', icon: '!' },
  CHECKOUT_TOO_EARLY: { label: 'Check-Out Held', cls: 'warn', icon: '⏱' },
  WAIT: { label: 'One At A Time', cls: 'warn', icon: '⏱' },
  DEMO_NEEDS_EMPLOYEE: { label: 'Pick Employee', cls: 'idle', icon: '!' },
  ALREADY_CHECKED_IN: { label: 'Already Checked In', cls: 'warn', icon: '!' },
  NOT_CHECKED_IN: { label: 'Check In First', cls: 'warn', icon: '!' },
  FIELD_NO_CHECKOUT: { label: 'No Check-Out Needed', cls: 'idle', icon: '!' },
}

const star = () => new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: true })

const IDLE_SLEEP_MS = 30 * 1000
const CONFIRM_MS = 5200
const CHECKOUT_PROMPT_MS = 15000

export default function Scan() {
  const [scanning, setScanning] = useState(true)
  const voice = useKioskVoice()
  const { say, stop } = voice
  const [guidance, setGuidance] = useState('ready')
  const lastMotion = useRef(0)
  const [asleep, setAsleep] = useState(false)
  const [camError, setCamError] = useState(null)
  const [camReady, setCamReady] = useState(false)
  const [last, setLast] = useState(null)
  const [confirmation, setConfirmation] = useState(null)
  const [checkoutBusy, setCheckoutBusy] = useState(false)
  const [phoneAllowed, setPhoneAllowed] = useState(true)
  const [log, setLog] = useState([
    { t: 'SYS', s: 'attendance relay online — awaiting camera frames…', tone: '' },
  ])
  const lock = useRef(false)
  const confirmationRef = useRef(null)
  const scanningRef = useRef(true)
  const recordedFaces = useRef(new Set())
  const retryAt = useRef(0)
  const noFaceStreakRef = useRef(0)
  const waitingForMotion = useRef(false)
  const confirmationTimer = useRef(null)
  const audioContextRef = useRef(null)
  const logBox = useRef(null)
  const asleepRef = useRef(false)
  const lastActivity = useRef(Date.now())
  const camRef = useRef(null)

  useEffect(() => {
    asleepRef.current = asleep
  }, [asleep])

  useEffect(() => {
    if (camError && scanning) {
      setGuidance('camera')
      say('camera')
    }
  }, [camError, scanning, say])

  // Hide the phone fallback when an administrator has switched it off.
  useEffect(() => {
    api.health().then((h) => setPhoneAllowed(h.phone_fallback !== false)).catch(() => {})
  }, [])

  const poke = useCallback(() => {
    lastActivity.current = Date.now()
  }, [])

  const onMotion = useCallback(() => {
    waitingForMotion.current = false
    lastMotion.current = Date.now()
    poke()
    if (asleepRef.current) setAsleep(false)
  }, [poke])

  useEffect(() => {
    const t = setInterval(() => {
      if (asleepRef.current || confirmationRef.current || lock.current) return
      if (Date.now() - lastActivity.current >= IDLE_SLEEP_MS) setAsleep(true)
    }, 3000)
    return () => clearInterval(t)
  }, [])

  useEffect(() => {
    if (logBox.current) logBox.current.scrollTop = logBox.current.scrollHeight
  }, [log])

  useEffect(() => () => {
    clearTimeout(confirmationTimer.current)
    confirmationRef.current = null
    audioContextRef.current?.close().catch(() => {})
  }, [])

  const pushLog = (t, s, tone = '') =>
    setLog((cur) => [...cur.slice(-29), { t, s, tone }])

  // One action per employee while the camera is occupied. Require two clear
  // bursts before rearming so a missed detection cannot end a new session.
  const runScan = useCallback(async (frames) => {
    if (!scanningRef.current || lock.current || asleepRef.current || confirmationRef.current
        || waitingForMotion.current || Date.now() < retryAt.current || !frames?.length) return
    lock.current = true
    const activityAtCapture = lastActivity.current
    let recordingEmployee
    try {
      const result = await api.scan(frames)
      if (result.action === 'NO_FACE') {
        noFaceStreakRef.current += 1
        if (noFaceStreakRef.current >= 2) {
          recordedFaces.current.clear()
          waitingForMotion.current = lastActivity.current === activityAtCapture
          setGuidance('ready')
        }
        // Empty frames alone must never cause announcements in an empty office.
        if (recordedFaces.current.size === 0 && lastMotion.current && Date.now() - lastMotion.current < 3500
          && noFaceStreakRef.current === 1) {
          setGuidance('ready')
          say('ready')
        }
        handleResult(result)
        return
      }

      noFaceStreakRef.current = 0
      if (result.action !== 'DETECTED') {
        handleResult(result)
        return
      }
      const employeeId = result.employee?.id
      const nextAction = result.suggested_action
      if (!employeeId || !['check-in', 'check-out'].includes(nextAction)
          || recordedFaces.current.has(employeeId) || !scanningRef.current) return

      // One prompt or recording per camera encounter, even if checkout is
      // cancelled. Rearm only after the existing clear-camera guard.
      recordedFaces.current.add(employeeId)
      if (nextAction === 'check-out') {
        setLast({ action: 'CHECKOUT_PENDING', employee: result.employee, time: star(),
          message: 'Check-out requires confirmation.' })
        setGuidance('checkout_prompt')
        say('checkout_prompt', { priority: true })
        openConfirmation({
          kind: 'checkout-prompt',
          employee: result.employee,
          checkedInSince: result.checked_in_since,
        })
        return
      }

      // Entry (and field visits) remains touchless. Use the server's explicit
      // action and expected identity; never toggle on a stale recognition.
      recordingEmployee = employeeId
      setLast({ action: 'RECORDING', employee: result.employee, time: star() })
      handleResult(await api.scan(frames, 'check-in', employeeId))
    } catch (error) {
      noFaceStreakRef.current = 0
      const result = error.data?.action ? error.data : { action: 'UNKNOWN', message: error.message, voiceKey: 'service' }
      if (error.status === 429) {
        retryAt.current = Date.now() + 1000 * (error.retryAfter || 5)
        // A 429 always precedes any write. It is safe to try this face again.
        if (recordingEmployee) recordedFaces.current.delete(recordingEmployee)
      }
      handleResult(result)
    } finally {
      lock.current = false
    }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  function closeConfirmation() {
    const current = confirmationRef.current
    // Once explicitly submitted, do not pretend a request can be cancelled.
    if (current?.kind === 'checkout-prompt' && lock.current) return
    clearTimeout(confirmationTimer.current)
    confirmationRef.current = null
    setConfirmation(null)
    if (current?.kind === 'checkout-prompt') {
      setLast({ action: 'CHECKOUT_CANCELLED', employee: current.employee, time: star(),
        message: 'No check-out recorded. Step away and return to scan again.' })
      setGuidance('cancelled')
      say('cancelled', { priority: true })
      pushLog('SCAN', 'Check-out cancelled — no attendance change')
    }
  }

  async function confirmCheckout() {
    const prompt = confirmationRef.current
    if (prompt?.kind !== 'checkout-prompt' || lock.current || !scanningRef.current) return
    lock.current = true
    setCheckoutBusy(true)
    stop()
    clearTimeout(confirmationTimer.current)
    let result
    try {
      // Reverify the face present NOW, not the frames captured before the
      // dialog. The backend also checks that it is the expected employee.
      const frames = await camRef.current?.captureBurst(3)
      if (confirmationRef.current !== prompt) return
      if (!scanningRef.current || !frames?.length) {
        result = { action: 'UNKNOWN', message: 'Camera unavailable or paused. No check-out recorded.' }
      } else {
        result = await api.scan(frames, 'check-out', prompt.employee.id)
      }
    } catch (error) {
      if (error.status === 429) retryAt.current = Date.now() + 1000 * (error.retryAfter || 5)
      result = error.data?.action ? error.data : { action: 'UNKNOWN', message: error.message, voiceKey: 'service' }
    } finally {
      lock.current = false
      setCheckoutBusy(false)
    }
    if (confirmationRef.current !== prompt) return
    confirmationRef.current = null
    setConfirmation(null)
    handleResult(result, { checkout: true })
    if (result.action !== 'CHECK-OUT' && result.action !== 'WAIT' && result.action !== 'LOW_QUALITY'
        && result.action !== 'CHECKOUT_TOO_EARLY') {
      toast(result.message || 'Check-out not confirmed. Please scan again.')
    }
  }

  useEffect(() => {
    if (!confirmation) return undefined
    const onKey = (e) => { if (e.key === 'Escape') closeConfirmation() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [confirmation]) // eslint-disable-line react-hooks/exhaustive-deps

  function playConfirmationTone(kind, late = false) {
    if (typeof window === 'undefined') return
    const AudioContext = window.AudioContext || window.webkitAudioContext
    if (!AudioContext) return

    try {
      const context = audioContextRef.current || new AudioContext()
      audioContextRef.current = context
      const start = context.currentTime + 0.02
      const notes = late
        ? [{ frequency: 392, at: 0, length: .14 }, { frequency: 330, at: .12, length: .2 }]
        : kind === 'check-out'
          ? [{ frequency: 440, at: 0, length: .14 }, { frequency: 659.25, at: .11, length: .22 }]
          : [{ frequency: 523.25, at: 0, length: .14 }, { frequency: 659.25, at: .1, length: .14 }, { frequency: 783.99, at: .2, length: .25 }]

      notes.forEach(({ frequency, at, length }) => {
        const oscillator = context.createOscillator()
        const gain = context.createGain()
        oscillator.type = late ? 'sine' : 'triangle'
        oscillator.frequency.setValueAtTime(frequency, start + at)
        gain.gain.setValueAtTime(0.0001, start + at)
        gain.gain.exponentialRampToValueAtTime(late ? 0.035 : 0.045, start + at + 0.012)
        gain.gain.exponentialRampToValueAtTime(0.0001, start + at + length)
        oscillator.connect(gain)
        gain.connect(context.destination)
        oscillator.start(start + at)
        oscillator.stop(start + at + length + 0.03)
      })
      if (context.state === 'suspended') context.resume().catch(() => {})
    } catch {
      // Audio is an enhancement; a browser policy should never interrupt scanning.
    }
  }

  function openConfirmation(data) {
    clearTimeout(confirmationTimer.current)
    confirmationRef.current = data
    setConfirmation(data)
    // Keep the familiar chime even if the browser blocks speech.
    if (data.kind !== 'checkout-prompt') playConfirmationTone(data.kind, data.late)
    confirmationTimer.current = setTimeout(closeConfirmation,
      data.kind === 'checkout-prompt' ? CHECKOUT_PROMPT_MS : CONFIRM_MS)
  }

  // The phone-number fallback now lives on its own tab (#/phone).
  function openPhone() {
    navigate('phone')
  }

  function handleResult(res, opts = {}) {
    const action = res.action || 'UNKNOWN'
    const now = star()
    setLast({ action, employee: res.employee, attendance: res.attendance, message: res.message, time: now })
    if (res.employee) poke()
    const key = resultPrompt(res, opts)
    const priority = ['CHECK-IN', 'CHECK-OUT', 'VISIT'].includes(action) || opts.checkout
    if (key) setGuidance(key)
    // A static burst may come from an empty room, and network failures can
    // occur while nobody is present. Speak those only after recent motion.
    const presence = lastMotion.current && Date.now() - lastMotion.current < 15000
    if (key && (priority || !['move', 'service'].includes(key) || presence)) say(key, { priority })

    if (action === 'CHECK-IN') {
      // Keep entry completely touchless: tone, result card and toast only.
      playConfirmationTone('check-in', res.attendance?.status === 'Late')
      pushLog('SCAN', `${res.employee?.name} — CHECK-IN @${now}`, 'ok-line')
      toast(`${res.employee?.name} checked in · ${now}`, { ok: true })
    } else if (action === 'VISIT') {
      // Face scans keep their toast; the phone fallback gets the welcome dialog too.
      if (opts.phone) openConfirmation({ kind: 'visit', employee: res.employee, time: now, phone: true })
      else playConfirmationTone('check-in')
      pushLog('SCAN', `${res.employee?.name} — VISIT @${now}`, 'ok-line')
      toast(`${res.employee?.name} visit logged · ${now}`, { ok: true })
    } else if (action === 'CHECK-OUT') {
      const hrs = res.attendance?.hours_fmt || '—'
      openConfirmation({
        kind: 'check-out',
        employee: res.employee,
        time: now,
        hours: res.session_hours_fmt || hrs,
        total: hrs,
        sessions: res.session_count || 1,
        phone: opts.phone,
      })
      pushLog('SCAN', `${res.employee?.name} — CHECK-OUT @${now} (${hrs})`, 'ok-line')
      toast(`${res.employee?.name} checked out · ${hrs}`, { ok: true })
    } else if (action === 'WAIT') {
      pushLog('VERIFY', `check-in buffer — wait ${res.retry_after ?? '?'}s`, 'err-line')
      toast(`One at a time — wait ${res.retry_after ?? '?'}s`)
    } else if (action === 'DUPLICATE_SCAN') {
      pushLog('SCAN', 'duplicate rejected — day already closed', 'err-line')
    } else if (action === 'CHECKOUT_TOO_EARLY') {
      const unlocks = res.unlocks_at ? ` unlocks at ${fmtTime(res.unlocks_at)}` : ''
      pushLog('VERIFY', `${res.employee?.name || 'Employee'} held — check-out${unlocks}`, 'err-line')
      toast(`Check-out held${unlocks}`)
    } else if (action === 'UNKNOWN') {
      pushLog('VERIFY', res.message || 'face did not match any template', 'err-line')
    } else if (action === 'LOW_QUALITY') {
      pushLog('VERIFY', res.message || 'image quality too low', 'err-line')
      toast(res.message || 'Poor image quality — try again')
    } else if (action === 'ALREADY_CHECKED_IN' || action === 'NOT_CHECKED_IN' || action === 'FIELD_NO_CHECKOUT') {
      pushLog('VERIFY', `${res.employee?.name || 'Employee'} — ${res.message}`, 'err-line')
      toast(res.message)
    } else if (action === 'DEMO_NEEDS_EMPLOYEE') {
      pushLog('VERIFY', 'camera/demo mode — use simulate below', 'err-line')
    }
  }

  const meta = actions[last?.action] || actions.UNKNOWN
  const greeting = confirmation
    ? new Date().getHours() < 12 ? 'Good morning' : new Date().getHours() < 17 ? 'Good afternoon' : 'Good evening'
    : ''

  return (
    <div className="page scan-page">
      <div className="page-head">
        <div>
          <span className="kicker plain">Kiosk // Live Attendance</span>
          <h1>Smart <b>Sign In</b></h1>
          <div className="sub">Look at the camera to check in automatically. When leaving, confirm check-out on screen.</div>
        </div>
        <label className="row" style={{ gap: '0.5rem', cursor: 'pointer' }}>
          <input type="checkbox" checked={scanning} onChange={(e) => {
            scanningRef.current = e.target.checked
            waitingForMotion.current = false
            if (e.target.checked) onMotion()
            else stop()
            setScanning(e.target.checked)
          }} />
          <span className="mono" style={{ fontSize: '0.7rem', letterSpacing: '0.14em', color: 'var(--muted)' }}>
            AUTO-SCAN
          </span>
        </label>
      </div>

      <KioskVoiceControls voice={voice} />
      <div className="card tight" style={{ marginBottom: '.8rem', fontSize: '1.08rem', fontWeight: 700 }} aria-live="polite">
        {promptText(guidance, voice.prefs.language)}
      </div>
      <div className="scan-grid">
        <div className="cam-col">
          <CameraCapture
            ref={camRef}
            active={scanning || asleep}
            watch={scanning || asleep}
            motionThreshold={0.05}
            onMotion={onMotion}
            onError={setCamError}
            onReady={setCamReady}
            onBurst={scanning ? runScan : undefined}
            burst={3}
          />
          <div className="cam-caption">
            <span>{scanning ? (camReady ? 'SMART SIGN IN ACTIVE' : camError ? 'CAMERA UNAVAILABLE' : 'STARTING CAMERA') : 'AUTO-SCAN PAUSED'}</span>
            <span className="mono">{scanning ? (camReady ? 'CAM 01 · LIVE' : 'CAM 01 · OFFLINE') : 'CAM 01 · PAUSED'}</span>
          </div>

          {phoneAllowed && (
            <div className="phone-fallback">
              <button type="button" className="phone-toggle big-action" onClick={openPhone}>
                <span className="pt-icon" aria-hidden="true">☎</span>
                <span className="pt-text">
                  <b>Can’t scan?</b>
                  <span>Press here to use your phone number</span>
                </span>
              </button>
            </div>
          )}
        </div>

        <div className="result-panel">
          <div className={`result-card ${meta.cls}`}>
            <div className="rc-top">
              <span className="rc-flag">{meta.label}</span>
              <span className="rc-time">{last ? last.time : star()}</span>
            </div>

            {last?.employee ? (
              <div className="rc-body">
                <div className="rc-avatar">{last.employee.name.trim().charAt(0).toUpperCase()}</div>
                <div className="rc-main">
                  <div className="rc-name">{last.employee.name}</div>
                  <div className="rc-meta mono">
                    {last.employee.id} / {last.employee.department} · {last.employee.role || 'staff'}
                  </div>
                </div>
                <div className="rc-status">
                  <span className={`flag ${meta.cls}`}><span className="dot" /></span>
                </div>
              </div>
            ) : (
              <div className="rc-body">
                <div className="rc-avatar ghost">{meta.icon}</div>
                <div className="rc-main">
                  <div className="rc-name dim">{last ? last.message || meta.label : 'No scan yet'}</div>
                  <div className="rc-meta mono">look into the camera to record</div>
                </div>
              </div>
            )}

            {last?.message && last.action !== 'CHECK-IN' && last.action !== 'CHECK-OUT' && (
              <div className="rc-note">{last.message}</div>
            )}

            {last?.attendance && (
              <div className="rc-strip">
                <div>
                  <span className="st-label">Check-In</span>
                  <span className="st-val mono">{fmtTime(last.attendance.check_in)}</span>
                </div>
                <div>
                  <span className="st-label">Check-Out</span>
                  <span className="st-val mono">{fmtTime(last.attendance.check_out)}</span>
                </div>
                <div>
                  <span className="st-label">Worked</span>
                  <span className="st-val mono hot">{last.attendance.hours_fmt || '—'}</span>
                </div>
              </div>
            )}
          </div>

          <div className="result-log" ref={logBox}>
            {log.map((l, i) => (
              <div key={i} className={l.tone}>
                <span className="lg-t">{l.t}</span>
                <span className="lg-s">{l.s}</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="card tight kiosk-note" style={{ marginTop: '0.65rem' }}>
        <span className="series-tag">Secure kiosk</span>
        <span className="mono" style={{ fontSize: '0.66rem', color: 'var(--muted)', letterSpacing: '0.1em' }}>
          Office staff check in automatically and confirm check-out before leaving. Field staff log a visit. Only enrolled faces can record attendance.
        </span>
      </div>

      {confirmation?.kind === 'checkout-prompt' && (
        <div className="confirmation-backdrop" role="dialog" aria-modal="true" aria-labelledby="checkout-title" aria-describedby="checkout-desc" onMouseDown={(e) => e.target === e.currentTarget && closeConfirmation()}>
          <div className="confirmation-dialog check-out" aria-busy={checkoutBusy}>
            <button type="button" className="confirmation-close" onClick={closeConfirmation} disabled={checkoutBusy} aria-label="Cancel check-out">×</button>
            <div className="confirmation-kicker">Currently checked in</div>
            <h2 id="checkout-title">Leaving, <b>{confirmation.employee?.name?.split(' ')[0] || 'there'}</b>?</h2>
            <p className="confirmation-message" id="checkout-desc">
              {promptText('checkout_prompt', voice.prefs.language)}
            </p>
            {confirmation.checkedInSince && (
              <div className="confirmation-facts">
                <div><span>Checked in at</span><b>{fmtTime(confirmation.checkedInSince)}</b></div>
              </div>
            )}
            <div className="row" style={{ flexWrap: 'wrap', justifyContent: 'center', gap: '.75rem' }}>
              <button type="button" autoFocus className="btn ghost confirmation-button" onClick={closeConfirmation} disabled={checkoutBusy}>{voice.prefs.language === 'hi-IN' ? 'चेक इन रहें' : voice.prefs.language === 'bn-IN' ? 'চেক ইন থাকুন' : 'Stay checked in'}</button>
              <button type="button" className="btn bolt confirmation-button" onClick={confirmCheckout} disabled={checkoutBusy}>{checkoutBusy ? 'Verifying…' : voice.prefs.language === 'hi-IN' ? 'चेक आउट की पुष्टि करें' : voice.prefs.language === 'bn-IN' ? 'চেক আউট নিশ্চিত করুন' : 'Confirm check-out'}</button>
            </div>
            {!checkoutBusy && <div className="confirmation-timer" aria-hidden="true" style={{ '--confirm-ms': `${CHECKOUT_PROMPT_MS}ms` }}><span /></div>}
            <div className="confirmation-auto-close">{checkoutBusy ? 'Verifying face and recording…' : 'Cancels automatically after 15 seconds · Esc to cancel'}</div>
          </div>
        </div>
      )}

      {confirmation && confirmation.kind !== 'checkout-prompt' && (
        <div className={`confirmation-backdrop ${confirmation.late ? 'late' : ''}`} role="dialog" aria-modal="true" aria-labelledby="confirmation-title" aria-describedby="confirmation-desc" onMouseDown={(e) => e.target === e.currentTarget && closeConfirmation()}>
          <div className={`confirmation-dialog ${confirmation.kind} ${confirmation.late ? 'is-late' : ''}`}>
            <button className="confirmation-close" onClick={closeConfirmation} aria-label="Close confirmation">×</button>
            <div className="confirmation-icon" aria-hidden="true">
              <svg viewBox="0 0 52 52" focusable="false">
                <circle className="confirmation-circle" cx="26" cy="26" r="23" />
                <path className="confirmation-check" d="M14 27.5 22 35l16-18" />
              </svg>
            </div>
            <div className="confirmation-kicker">{confirmation.late ? 'Late arrival noted' : confirmation.kind === 'check-in' ? 'Attendance recorded' : confirmation.kind === 'visit' ? 'Visit recorded' : 'Checked out'}</div>
            <h2 id="confirmation-title">
              {confirmation.late ? 'Welcome in' : greeting}, <b>{confirmation.employee?.name?.split(' ')[0] || 'there'}</b>
            </h2>
            <p className="confirmation-message" id="confirmation-desc">
              {confirmation.late
                ? 'Your check-in was recorded and marked as a late arrival.'
                : confirmation.kind === 'check-in'
                  ? 'Your check-in was recorded. Have a great day!'
                  : confirmation.kind === 'visit'
                    ? 'Your visit was logged. Thanks for stopping by!'
                    : 'Your check-out was recorded. See you next time!'}
            </p>
            <div className="confirmation-facts">
              <div><span>{confirmation.kind === 'check-out' ? 'Out at' : confirmation.kind === 'visit' ? 'Visit at' : 'In at'}</span><b>{confirmation.time}</b></div>
              {confirmation.kind === 'check-in' && (
                <div><span>Status</span><b className={confirmation.late ? 'bad' : ''}>{confirmation.late ? 'Late' : 'On time'}</b></div>
              )}
              {confirmation.kind === 'check-out' && (
                <div><span>This session</span><b>{confirmation.hours}</b></div>
              )}
              {confirmation.kind === 'check-out' && confirmation.sessions > 1 && (
                <div><span>Today</span><b>{confirmation.total}</b></div>
              )}
            </div>
            {confirmation.phone && <div className="phone-note">Verified with your phone number</div>}
            <button autoFocus className={`btn confirmation-button ${confirmation.late ? 'bolt' : ''}`} onClick={closeConfirmation}>Continue</button>
            <div className="confirmation-timer" aria-hidden="true" style={{ '--confirm-ms': `${CONFIRM_MS}ms` }}><span /></div>
            <div className="confirmation-auto-close">closes automatically · Esc to dismiss</div>
          </div>
        </div>
      )}

      {asleep && (
        <div className="kiosk-standby" onClick={() => { poke(); setAsleep(false) }} role="button" tabIndex={0} onKeyDown={() => { poke(); setAsleep(false) }}>
          <div className="ks-radar">
            <span className="ks-ring r1" />
            <span className="ks-ring r2" />
            <span className="ks-ring r3" />
            <span className="ks-dot" />
          </div>
          <div className="ks-gate">
            <div className="ks-kicker">TOUCHLESS KIOSK · STANDBY</div>
            <h1>Tap or Wave to <b>Wake</b></h1>
            <p className="ks-sub mono">
              motion near the camera reopens live scan
              {camError ? <span style={{ color: 'var(--bolt)' }}> · camera unavailable ({camError})</span> : null}
            </p>
          </div>
        </div>
      )}
    </div>
  )
}
