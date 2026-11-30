import React, { useCallback, useEffect, useRef, useState } from 'react'
import { createVoiceController, LANGUAGES, selectVoice } from '../kioskVoice'

const KEY = 'bt-kiosk-voice-v1'
function saved() {
  try {
    const value = JSON.parse(localStorage.getItem(KEY) || '{}')
    return { enabled: value.enabled !== false, language: LANGUAGES[value.language] ? value.language : 'en-IN' }
  } catch { return { enabled: true, language: 'en-IN' } }
}

export function useKioskVoice() {
  const [prefs, setPrefs] = useState(saved)
  const [status, setStatus] = useState('idle')
  const [voices, setVoices] = useState([])
  const controller = useRef(null)
  const current = useRef(prefs)

  useEffect(() => {
    const synth = window.speechSynthesis
    if (!synth || !window.SpeechSynthesisUtterance) { setStatus('unsupported'); return }
    const update = () => { try { setVoices(synth.getVoices() || []) } catch { setVoices([]) } }
    const c = createVoiceController({
      synth,
      makeUtterance: text => new window.SpeechSynthesisUtterance(text),
      report: setStatus,
    })
    controller.current = c
    c.configure(current.current)
    update()
    synth.addEventListener?.('voiceschanged', update)
    return () => {
      synth.removeEventListener?.('voiceschanged', update)
      c.stop()
      controller.current = null
    }
  }, [])

  const update = useCallback(next => {
    current.current = next
    controller.current?.configure(next)
    setPrefs(next)
    setStatus(next.enabled ? 'idle' : 'muted')
    try { localStorage.setItem(KEY, JSON.stringify(next)) } catch { /* storage optional */ }
  }, [])

  const say = useCallback((key, options) => controller.current?.speak(key, options) || false, [])
  const stop = useCallback(() => {
    controller.current?.stop()
    setStatus(current.current.enabled ? 'idle' : 'muted')
  }, [])
  const test = () => {
    if (!controller.current) { setStatus('unsupported'); return }
    if (!current.current.enabled) update({ ...current.current, enabled: true })
    say('test', { priority: true })
  }
  const available = !voices.length || !!selectVoice(voices, prefs.language)
  return { prefs, status, available, update, say, stop, test }
}

export default function KioskVoiceControls({ voice }) {
  const { prefs, status, available, update, test } = voice
  const description = !prefs.enabled ? 'Voice muted.'
    : status === 'unsupported' ? 'Speech is not supported in this browser.'
    : !available || status === 'missing' ? 'This language needs a compatible device voice.'
    : status === 'blocked' ? 'Press Test voice to enable browser audio.'
    : status === 'error' ? 'Voice unavailable. Check the speaker or try Test voice.'
    : status === 'playing' ? 'Speaking…'
    : status === 'ready' ? 'Voice guidance enabled.'
    : 'Press Test voice once after opening the kiosk.'
  return <div className="toolbar" style={{ marginBottom: '.8rem' }}>
    <label className="row" style={{ gap: '.4rem' }}>
      <input type="checkbox" checked={prefs.enabled} onChange={e => update({ ...prefs, enabled: e.target.checked })} /> Voice guidance
    </label>
    <select className="input" aria-label="Voice language" value={prefs.language} onChange={e => update({ ...prefs, language: e.target.value })}>
      {Object.entries(LANGUAGES).map(([code, label]) => <option value={code} key={code}>{label}</option>)}
    </select>
    <button type="button" className="btn ghost sm" onClick={test}>Test voice</button>
    <span className="muted-cell" role="status">{description}</span>
  </div>
}
