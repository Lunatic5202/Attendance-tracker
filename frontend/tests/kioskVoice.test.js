import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createVoiceController, LANGUAGES, promptText, resultPrompt, selectVoice } from '../src/kioskVoice.js'

test('quality prompts are grounded in server feedback', () => {
  for (const [message, key] of [
    ['Face too small — move closer to the camera.', 'closer'],
    ['Too dark — improve the lighting and try again.', 'light'],
    ['Too bright — reduce glare and try again.', 'glare'],
    ['Blurry — hold still and try again.', 'still'],
  ]) assert.equal(resultPrompt({ action: 'LOW_QUALITY', message }), key)
  assert.equal(resultPrompt({ action: 'UNKNOWN', message: "Motion wasn't detected" }), 'move')
  assert.equal(resultPrompt({ action: 'NO_FACE' }), null)
  assert.equal(resultPrompt({ action: 'NO_FACE' }, { checkout: true }), 'retry_checkout')
  assert.equal(resultPrompt({ action: 'UNKNOWN', voiceKey: 'service' }), 'service')
})

test('all supported languages have fixed confirmation and correction prompts', () => {
  for (const locale of Object.keys(LANGUAGES)) {
    for (const key of ['checkin', 'checkout', 'checkout_prompt', 'cancelled', 'closer', 'light', 'still', 'service', 'phone_intro']) {
      assert.ok(promptText(key, locale))
      if (locale !== 'en-IN') assert.notEqual(promptText(key, locale), promptText(key, 'en-IN'))
    }
  }
  assert.equal(promptText('unknown-server-data', 'en-IN'), '')
})

test('prefer device voices and do not substitute an unrelated language', () => {
  const voices = [{lang:'en-IN',localService:false}, {lang:'en-GB',localService:true}, {lang:'hi-IN',localService:true}]
  assert.equal(selectVoice(voices, 'en-IN'), voices[1])
  assert.equal(selectVoice(voices, 'bn-IN'), null)
})

function fixture() {
  let time = 0
  const spoken = [], statuses = []
  let cancelled = 0
  const synth = { getVoices: () => [{lang:'en-IN',localService:true}], speak: u => spoken.push(u), cancel: () => cancelled++ }
  const c = createVoiceController({ synth, makeUtterance: text => ({text}), now: () => time, report: s => statuses.push(s) })
  return { c, spoken, statuses, tick: ms => time += ms, countCancels: () => cancelled }
}

test('guidance is throttled and successful attendance preempts stale instructions', () => {
  const {c, spoken, tick, countCancels} = fixture()
  assert.equal(c.speak('closer'), true)
  assert.equal(c.speak('light'), false)
  spoken[0].onend()
  tick(7000)
  assert.equal(c.speak('closer'), false)
  assert.equal(c.speak('light'), true)
  assert.equal(c.speak('checkin', {priority:true}), true)
  assert.equal(spoken.at(-1).text, promptText('checkin', 'en-IN'))
  assert.ok(countCancels() > 0)
  spoken.at(-1).onend()
  assert.equal(c.speak('checkin', {priority:true}), true) // next employee
})

test('muting cancels and browser failures do not throw', () => {
  const {c, spoken, statuses} = fixture()
  c.speak('ready')
  spoken[0].onerror({error:'not-allowed'})
  assert.equal(statuses.at(-1), 'blocked')
  c.configure({enabled:false,language:'en-IN'})
  assert.equal(c.speak('checkin', {priority:true}), false)
  c.configure({enabled:true,language:'bn-IN'})
  assert.equal(c.speak('test', {priority:true}), false)
  assert.equal(statuses.at(-1), 'missing')
})
