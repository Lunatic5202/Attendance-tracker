// Fixed, non-identifying messages only. Never speak employee names, phone
// numbers, attendance times, or untrusted server response text.
export const LANGUAGES = {
  'en-IN': 'English',
  'hi-IN': 'हिन्दी',
  'bn-IN': 'বাংলা',
}

const messages = {
  'en-IN': {
    ready: 'Please stand in front of the camera and look straight ahead.',
    closer: 'Please move a little closer to the camera.',
    light: 'Please move somewhere brighter so your face is clearly visible.',
    glare: 'Please move away from the bright light.',
    still: 'Please hold still and look straight at the camera.',
    move: 'Please move your head slightly and try again.',
    unknown: 'Your face could not be verified. Please look at the camera and try again.',
    wait: 'Please wait a few seconds. One person at a time.',
    checkin: 'Thank you. You are checked in. Have a great day.',
    checkout_prompt: 'Are you leaving? Press confirm check out and look at the camera. Otherwise, press stay checked in.',
    checkout: 'Thank you. You are checked out. See you next time.',
    cancelled: 'Check out cancelled. You are still checked in.',
    visit: 'Thank you. Your visit has been recorded.',
    early: 'You cannot check out yet. Please ask an administrator if you need help.',
    already: 'You are already checked in. Press check out when leaving.',
    not_in: 'You are not checked in. Please check in first.',
    field: 'Please press check in to record a visit.',
    camera: 'The camera is unavailable. Please ask a member of staff for help.',
    service: 'Attendance could not be confirmed. Please ask staff to check your status.',
    retry_checkout: 'Please face the camera and try confirming check out again.',
    phone_intro: 'Enter your registered phone number, then press check in or check out.',
    phone_retry: 'Please check your phone number and try again, or ask staff for help.',
    phone_number: 'Please enter your full registered phone number.',
    test: 'Voice guidance is working. Please look at the camera.',
  },
  'hi-IN': {
    ready: 'कृपया कैमरे के सामने खड़े होकर सीधे कैमरे की ओर देखें।',
    closer: 'कृपया कैमरे के थोड़ा और पास आएँ।',
    light: 'कृपया रोशनी वाली जगह पर खड़े हों, ताकि आपका चेहरा साफ दिखे।',
    glare: 'कृपया तेज़ रोशनी से थोड़ा दूर हो जाएँ।',
    still: 'कृपया स्थिर रहें और सीधे कैमरे की ओर देखें।',
    move: 'कृपया अपना सिर थोड़ा हिलाएँ और फिर कोशिश करें।',
    unknown: 'आपका चेहरा पहचाना नहीं जा सका। कृपया कैमरे की ओर देखकर फिर कोशिश करें।',
    wait: 'कृपया कुछ सेकंड रुकें। एक बार में एक व्यक्ति।',
    checkin: 'धन्यवाद। आपकी हाज़िरी दर्ज हो गई है। आपका दिन शुभ हो।',
    checkout_prompt: 'क्या आप जा रहे हैं? जाने के लिए चेक आउट की पुष्टि करें और कैमरे की ओर देखें। नहीं तो रुके रहने वाला बटन दबाएँ।',
    checkout: 'धन्यवाद। आपके जाने का समय दर्ज हो गया है। फिर मिलेंगे।',
    cancelled: 'चेक आउट रद्द हो गया है। आप अभी भी चेक इन हैं।',
    visit: 'धन्यवाद। आपकी विज़िट दर्ज हो गई है।',
    early: 'अभी चेक आउट नहीं कर सकते। मदद के लिए व्यवस्थापक से संपर्क करें।',
    already: 'आप पहले से चेक इन हैं। जाते समय चेक आउट दबाएँ।',
    not_in: 'आप चेक इन नहीं हैं। पहले चेक इन करें।',
    field: 'विज़िट दर्ज करने के लिए चेक इन दबाएँ।',
    camera: 'कैमरा काम नहीं कर रहा है। कृपया किसी कर्मचारी से मदद लें।',
    service: 'हाज़िरी की पुष्टि नहीं हो सकी। कृपया किसी कर्मचारी से अपनी स्थिति जाँच करवाएँ।',
    retry_checkout: 'कृपया कैमरे की ओर देखें और चेक आउट की पुष्टि फिर करें।',
    phone_intro: 'अपना पंजीकृत फ़ोन नंबर डालें और फिर चेक इन या चेक आउट दबाएँ।',
    phone_retry: 'कृपया फ़ोन नंबर जाँचकर फिर कोशिश करें या किसी कर्मचारी से मदद लें।',
    phone_number: 'कृपया अपना पूरा पंजीकृत फ़ोन नंबर डालें।',
    test: 'आवाज़ की सुविधा काम कर रही है। कृपया कैमरे की ओर देखें।',
  },
  'bn-IN': {
    ready: 'অনুগ্রহ করে ক্যামেরার সামনে দাঁড়িয়ে সোজা ক্যামেরার দিকে তাকান।',
    closer: 'অনুগ্রহ করে ক্যামেরার একটু কাছে আসুন।',
    light: 'অনুগ্রহ করে আলো আছে এমন জায়গায় দাঁড়ান, যাতে আপনার মুখ স্পষ্ট দেখা যায়।',
    glare: 'অনুগ্রহ করে তীব্র আলো থেকে একটু দূরে সরে আসুন।',
    still: 'অনুগ্রহ করে স্থির থাকুন এবং সোজা ক্যামেরার দিকে তাকান।',
    move: 'অনুগ্রহ করে মাথা একটু নাড়িয়ে আবার চেষ্টা করুন।',
    unknown: 'আপনার মুখ শনাক্ত করা যায়নি। ক্যামেরার দিকে তাকিয়ে আবার চেষ্টা করুন।',
    wait: 'অনুগ্রহ করে কয়েক সেকেন্ড অপেক্ষা করুন। একবারে একজন।',
    checkin: 'ধন্যবাদ। আপনার উপস্থিতি নথিভুক্ত হয়েছে। আপনার দিন ভালো কাটুক।',
    checkout_prompt: 'আপনি কি চলে যাচ্ছেন? চেক আউট নিশ্চিত করে ক্যামেরার দিকে তাকান। না হলে চেক ইন থাকার বোতাম চাপুন।',
    checkout: 'ধন্যবাদ। আপনার চলে যাওয়ার সময় নথিভুক্ত হয়েছে। আবার দেখা হবে।',
    cancelled: 'চেক আউট বাতিল হয়েছে। আপনার চেক ইন এখনও চালু আছে।',
    visit: 'ধন্যবাদ। আপনার আসার তথ্য নথিভুক্ত হয়েছে।',
    early: 'এখন চেক আউট করা যাবে না। সাহায্যের জন্য প্রশাসকের সঙ্গে যোগাযোগ করুন।',
    already: 'আপনি ইতিমধ্যে চেক ইন করেছেন। যাওয়ার সময় চেক আউট চাপুন।',
    not_in: 'আপনি চেক ইন করেননি। আগে চেক ইন করুন।',
    field: 'আসার তথ্য নথিভুক্ত করতে চেক ইন চাপুন।',
    camera: 'ক্যামেরা কাজ করছে না। অনুগ্রহ করে কোনো কর্মীর সাহায্য নিন।',
    service: 'উপস্থিতি নিশ্চিত করা যায়নি। অনুগ্রহ করে কোনো কর্মীকে আপনার উপস্থিতির অবস্থা যাচাই করতে বলুন।',
    retry_checkout: 'অনুগ্রহ করে ক্যামেরার দিকে তাকিয়ে আবার চেক আউট নিশ্চিত করার চেষ্টা করুন।',
    phone_intro: 'আপনার নিবন্ধিত ফোন নম্বর লিখে চেক ইন বা চেক আউট চাপুন।',
    phone_retry: 'অনুগ্রহ করে ফোন নম্বর পরীক্ষা করে আবার চেষ্টা করুন অথবা কোনো কর্মীর সাহায্য নিন।',
    phone_number: 'অনুগ্রহ করে আপনার সম্পূর্ণ নিবন্ধিত ফোন নম্বর লিখুন।',
    test: 'কণ্ঠ নির্দেশনা চালু আছে। অনুগ্রহ করে ক্যামেরার দিকে তাকান।',
  },
}

export function promptText(key, language) {
  return messages[language]?.[key] || messages['en-IN'][key] || ''
}

export function resultPrompt(result, { phone = false, checkout = false } = {}) {
  if (result.voiceKey === 'service') return 'service'
  const message = String(result.message || '').toLowerCase()
  switch (result.action) {
    case 'CHECK-IN': return 'checkin'
    case 'CHECK-OUT': return 'checkout'
    case 'VISIT': return 'visit'
    case 'WAIT':
    case 'RATE_LIMITED': return 'wait'
    case 'CHECKOUT_TOO_EARLY': return 'early'
    case 'ALREADY_CHECKED_IN': return 'already'
    case 'NOT_CHECKED_IN': return 'not_in'
    case 'FIELD_NO_CHECKOUT': return 'field'
    case 'SNAPSHOT_REQUIRED': return 'camera'
    case 'NO_FACE': return checkout ? 'retry_checkout' : null
    case 'LOW_QUALITY':
      if (message.includes('too small') || message.includes('closer')) return 'closer'
      if (message.includes('too dark')) return 'light'
      if (message.includes('too bright') || message.includes('glare')) return 'glare'
      if (message.includes('motion')) return 'move'
      return 'still'
    case 'UNKNOWN':
      if (message.includes('motion')) return 'move'
      if (message.includes('camera unavailable')) return 'camera'
      return phone ? 'phone_retry' : 'unknown'
    default: return null
  }
}

export function selectVoice(voices, language) {
  const lang = language.toLowerCase()
  const base = lang.split('-')[0]
  const available = voices.filter(v => (v.lang || '').toLowerCase().replaceAll('_', '-').split('-')[0] === base)
  const exact = available.filter(v => v.lang.toLowerCase().replaceAll('_', '-') === lang)
  return exact.find(v => v.localService) || available.find(v => v.localService) || exact[0] || available[0] || null
}

export function createVoiceController({ synth, makeUtterance, now = Date.now, report = () => {} }) {
  let enabled = true
  let language = 'en-IN'
  let lastGuidance = -Infinity
  const lastByKey = new Map()
  let sequence = 0
  let active = false
  let lastUtterance = null
  const stop = () => {
    sequence++
    active = false
    lastUtterance = null
    try { synth?.cancel() } catch { /* optional audio */ }
  }

  function configure(next) {
    if (next.enabled !== enabled || next.language !== language) {
      stop()
      lastByKey.clear()
      lastGuidance = -Infinity
    }
    enabled = next.enabled
    language = LANGUAGES[next.language] ? next.language : 'en-IN'
  }

  function speak(key, { priority = false } = {}) {
    if (!enabled || !synth || !makeUtterance || !promptText(key, language)) return false
    const timestamp = now()
    // Never build up a queue of stale directions during continuous scanning.
    if (!priority && (active || timestamp - lastGuidance < 6500 ||
      timestamp - (lastByKey.get(key) ?? -Infinity) < 18000)) return false
    try {
      const voices = synth.getVoices() || []
      const voice = selectVoice(voices, language)
      if (voices.length && !voice) {
        report('missing')
        return false
      }
      if (priority) stop()
      const id = ++sequence
      const utterance = makeUtterance(promptText(key, language))
      lastUtterance = utterance
      utterance.lang = language
      if (voice) utterance.voice = voice
      utterance.rate = 0.88
      utterance.volume = 1
      utterance.onstart = () => { if (sequence === id) report('playing') }
      utterance.onend = () => { if (sequence === id) { active = false; lastUtterance = null; report('ready') } }
      utterance.onerror = event => {
        if (sequence !== id) return
        active = false
        lastUtterance = null
        report(event.error === 'not-allowed' ? 'blocked' : 'error')
      }
      active = true
      lastGuidance = timestamp
      lastByKey.set(key, timestamp)
      synth.speak(lastUtterance)
      return true
    } catch {
      active = false
      lastUtterance = null
      report('error')
      return false
    }
  }

  return { configure, speak, stop }
}
