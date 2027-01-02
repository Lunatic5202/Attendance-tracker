const app = document.querySelector('#app')
const statuses = ['To do','In progress','Done']
const pages = {overview:'Home', attendance:'Attendance', tasks:'My tasks', todos:'My to-dos', slips:'Salary slips', notices:'Notices', documents:'Documents', people:'People', details:'My details', admin:'HR workspace'}
const sharedPages = ['notices','documents','people']
const adminTabs = {staff:'Staff', tasks:'Tasks', slips:'Salary slips', notices:'Notices', documents:'Documents', activity:'Activity'}
const linkCategories = ['Forms','Policies','Projects','Microsoft 365','Other']
const microsoftLinks = [['Outlook mail','https://outlook.office.com/mail/'],['Teams','https://teams.microsoft.com/'],['OneDrive','https://www.office.com/launch/onedrive']]
const paths = {
  overview:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  attendance:'M4 5h16v16H4z M4 9h16 M8 3v4 M16 3v4 M8 13h3 M8 17h5',
  tasks:'M5 4h14v16H5z M8 9l2 2 4-4 M8 15h7',
  todos:'M4 6l2 2 3-4 M11 7h9 M4 13l2 2 3-4 M11 14h9 M11 20h9',
  slips:'M6 3h9l4 4v14H6z M14 3v5h5 M9 12h7 M9 16h7',
  admin:'M4 19v-2a4 4 0 014-4h4a4 4 0 014 4v2 M10 10a3 3 0 100-6 3 3 0 000 6 M18 7a3 3 0 010 6 M20 15a3 3 0 012 3v1',
  notices:'M4 10v4h3l8 5V5l-8 5z M18 9a4 4 0 010 6',
  documents:'M3 6h6l2 2h10v11H3z',
  people:'M9 11a3.5 3.5 0 100-7 3.5 3.5 0 000 7 M3 20v-1a6 6 0 0112 0v1 M16 4.5a3.5 3.5 0 010 6 M18 14.5a6 6 0 013 4.5v1',
  details:'M12 12a4 4 0 100-8 4 4 0 000 8 M4 21v-1a8 8 0 0116 0v1',
  menu:'M4 7h16 M4 12h16 M4 17h16',
  open:'M14 4h6v6 M20 4l-9 9 M18 14v6H4V6h6',
  clock:'M12 3a9 9 0 100 18 9 9 0 000-18 M12 7v5l3 2',
  plus:'M12 5v14 M5 12h14',
  trash:'M4 7h16 M9 7V4h6v3 M7 7l1 13h8l1-13 M10 10v7 M14 10v7'
}
const icon = name => `<svg class="ico" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`
const e = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const indianDate = new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'})
function day(offset=0) {
  const parts = Object.fromEntries(indianDate.formatToParts(new Date()).map(({type,value})=>[type,value]))
  const date = new Date(Date.UTC(parts.year, parts.month-1, parts.day, 12))
  date.setUTCDate(date.getUTCDate() + offset)
  return date.toISOString().slice(0,10)
}
const dateLabel = (key, options={day:'numeric',month:'short'}) => key
  ? new Intl.DateTimeFormat('en-IN',{...options,timeZone:'UTC'}).format(new Date(key+'T12:00:00Z')) : '—'
const money = cents => new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR',maximumFractionDigits:cents%100 ? 2 : 0}).format(cents/100)
// The tracker stores clock times in UTC; staff read them in Indian time (UTC+05:30).
const time = value => {
  if (!value) return '—'
  const match = String(value).match(/(?:T|\s|^)(\d{2}):(\d{2})/)
  if (!match) return e(value)
  const minutes = (Number(match[1])*60 + Number(match[2]) + 330) % 1440
  const hour = Math.floor(minutes/60)
  return (hour % 12 || 12) + ':' + String(minutes%60).padStart(2,'0') + (hour < 12 ? ' AM' : ' PM')
}
const hoursLabel = hours => {
  const minutes = Math.round(Number(hours || 0)*60)
  return `${Math.floor(minutes/60)}h ${String(minutes%60).padStart(2,'0')}m`
}
const daysLate = due => Math.round((Date.parse(day()) - Date.parse(due))/86400000)
const plural = (count, word) => `${count} ${word}${count===1?'':'s'}`
const periodLabel = period => dateLabel(period+'-01',{month:'long',year:'numeric'})
const state = {profile:null,tasks:[],todos:[],slips:[],attendance:null,details:null,announcements:[],links:[],people:[],search:'',menu:false,adminEmployees:[],adminCandidates:[],adminTasks:[],adminAudit:[],code:'',month:day().slice(0,7),loadErrors:{}}
const dateLong = {weekday:'long',day:'numeric',month:'long',year:'numeric'}
const link = (page, text) => `<a class="text-link" href="#${page}">${text}</a>`
const empty = text => `<div class="empty">${e(text)}</div>`
const badge = value => `<span class="pill ${({Late:'late',Pending:'late',Suspended:'overdue','In progress':'progress'})[value] || (String(value).startsWith('Late by') ? 'overdue' : '')}">${e(value)}</span>`

async function request(path, method='GET', body) {
  const response = await fetch('/portal/api/'+path, {method,headers:body ? {'content-type':'application/json'} : {}, body:body ? JSON.stringify(body) : undefined})
  let data
  try {
    data = await response.json()
  } catch {
    throw Object.assign(new Error('The portal is not answering. Please wait a minute and try again.'), {status:response.status})
  }
  if (response.status === 401 && state.profile) {
    state.profile = null
    state.meError = 'You have been signed out. Please sign in again.'
  }
  if (!response.ok) throw Object.assign(new Error(data.detail || 'Request failed.'), {status:response.status})
  return data
}
async function load(keys) {
  await Promise.all(Object.entries(keys).map(async ([key,path]) => {
    try {
      state[key] = await request(path)
      delete state.loadErrors[key]
    } catch (error) {
      state.loadErrors[key] = error.message
    }
  }))
}
const loadShared = () => load({announcements:'announcements',links:'links',people:'people'})
const loadResources = () => load({tasks:'tasks',todos:'todos',slips:'slips',attendance:'attendance',details:'details'})
const loadAdmin = () => load({adminEmployees:'admin/employees',adminCandidates:'admin/candidates',adminTasks:'admin/tasks',adminAudit:'admin/audit'})
function alertFor(key) {
  return state.loadErrors[key] ? `<p class="alert">${e(state.loadErrors[key])}</p>` : ''
}
function render() {
  const raw = location.hash.slice(1)
  const [root, sub] = raw.split('/')
  const canAdmin = state.profile?.admin
  const employee = state.profile?.employee
  const slip = root === 'slip' ? state.slips.find(s => s.period === sub) : null
  const section = slip ? 'slips' : Object.hasOwn(pages,root) ? root : !employee && canAdmin ? 'admin' : 'overview'
  const accessible = [
    ...(employee ? ['overview','attendance','tasks','todos','slips'] : []),
    ...(employee || canAdmin ? sharedPages : []),
    ...(employee ? ['details'] : []),
    ...(canAdmin ? ['admin'] : []),
    ...(canAdmin && !employee && !state.profile.suspended ? ['overview'] : [])
  ]
  const selected = accessible.includes(section) ? section : 'overview'
  const label = page => page === 'overview' && !employee ? 'Link my own account' : pages[page]
  const name = employee?.name || (canAdmin ? 'HR administrator' : 'Employee')
  const initials = name.split(/\s+/).slice(0,2).map(n=>n[0]).join('').toUpperCase()
  const top = state.profile
    ? '<button class="secondary" type="button" data-sign-out>Sign out</button>'
    : state.setupPending ? '' : '<a class="text-link" href="/portal/login">Sign in</a>'
  const content = slip && employee ? payslip(slip, employee)
    : accessible.length && selected !== 'overview' ? ({
      admin:()=>adminPage(sub),attendance:attendancePage,tasks:tasksPage,todos:todosPage,slips:slipsPage,
      notices:noticesPage,documents:documentsPage,people:peoplePage,details:detailsPage
    })[selected]() : employee ? overview(employee) : gate()
  app.innerHTML = `<div class="shell">
    <aside><div class="brand"><span class="mark" aria-hidden="true">BT</span><div class="fill"><strong>BT Projects</strong><small>Staff portal</small></div>
    ${accessible.length ? `<button class="secondary menu-btn" type="button" data-menu aria-expanded="${state.menu}" aria-controls="menu">${icon('menu')} Menu</button>` : ''}</div>
    <nav id="menu" aria-label="Pages" class="${state.menu?'open':''}">${accessible.map(page=>`<a class="nav ${selected===page?'active':''}" ${selected===page?'aria-current="page"':''} href="#${page}">${icon(page)}${label(page)}</a>`).join('')}${state.profile?'<button class="secondary" type="button" data-sign-out>Sign out</button>':''}</nav>
    ${state.profile ? `<div class="profile"><div class="avatar" aria-hidden="true">${e(initials)}</div><div class="fill"><strong>${e(name)}</strong><small>${e(employee?.dept || (canAdmin ? 'Human resources' : 'BT Projects'))}</small></div></div>` : ''}</aside>
    <main tabindex="-1"><div class="topbar"><span>${employee||canAdmin?label(selected):'Staff portal'}</span><div class="top-right"><small>${dateLabel(day(),dateLong)}</small>${top}</div></div>
    <div class="content">${content}</div></main></div>`
}
const heading = (title, summary) => `<header class="section-title"><h1>${title}</h1><p>${summary}</p></header>`
const card = (title, summary, content, action='', classes='') => `<section class="card ${classes}"><div class="card-head"><div><h2>${title}</h2>${summary?`<p>${summary}</p>`:''}</div>${action}</div>${content}</section>`
function gate() {
  // The phone layout has no top bar, and no menu until the account is linked.
  const signOut = state.profile && !state.profile.admin ? '<button class="secondary phone-only" type="button" data-sign-out>Sign out</button>' : ''
  if (state.profile?.suspended) return heading('Account access suspended','Contact BT Projects HR to restore access.')+signOut
  const signIn = '<a class="btn big" href="/portal/login">Sign in with Microsoft</a>'
  const form = '<form class="stack" data-form="activate"><label class="field">Invitation code<input name="code" required maxlength="48" autocomplete="off" spellcheck="false"></label><button class="btn big">Link my account</button></form>'
  return `<div class="gate">${card(state.profile?'Enter your invitation code':'Sign in to the staff portal','',
    `${state.meError ? `<p class="alert">${e(state.meError)}</p>` : ''}
      <p>${state.profile?`You are signed in as <strong>${e(state.profile.email)}</strong>. HR gives you the code. You only need it once.`:'Use your @btprojects.co.in work email. The first time, you also need the invitation code from HR.'}</p>
      ${state.profile?form:state.setupPending?'':signIn}`)}${signOut}
  </div>`
}

// Home
function todayMessage(employee) {
  if (state.loadErrors.attendance) return ['Attendance is not available right now.','Your check-in is still safe on the office tracker.']
  if (!state.attendance) return ['Checking your attendance…','']
  if (employee.category === 'field') {
    const visits = state.attendance.visits.filter(r=>r.date===day())
    return visits.length ? [`${plural(visits.length,'site visit')} recorded today.`,`Last one at ${time(visits[0].visited_at)}.`]
      : ['No site visits recorded today.','Scan your face at the kiosk when you reach.']
  }
  const today = state.attendance.office.find(r=>r.date===day())
  if (!today?.check_in) return ['You have not checked in today.','Use the kiosk at the office to check in.']
  const late = today.status === 'Late' ? ' This was marked late.' : ''
  if (today.check_out) return [`You checked out at ${time(today.check_out)}.`,`In at ${time(today.check_in)}, ${hoursLabel(today.hours)} worked today.${late}`]
  return [`You checked in at ${time(today.check_in)}.`,`Remember to check out when you leave.${late}`]
}
const tile = (page, glyph, title, detail, alert=false) => `<a class="tile" href="#${page}"><span class="tile-icon">${icon(glyph)}</span><span class="fill"><strong>${title}</strong><small class="${alert?'warn':''}">${e(detail)}</small></span></a>`
function overview(employee) {
  const hour = Number(new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Kolkata',hour:'2-digit',hourCycle:'h23'}).format(new Date()))
  const [status, detail] = todayMessage(employee)
  const open = state.tasks.filter(t=>t.status!=='Done')
  const late = open.filter(t=>daysLate(t.due)>0).length
  const todos = state.todos.filter(t=>!t.done).length
  const rows = state.attendance?.office || []
  const visits = state.attendance?.visits || []
  const month = day().slice(0,7)
  const field = employee.category === 'field'
  const notice = state.announcements[0]
  const quick = state.links.filter(l=>l.quick)
  const known = (key, text) => state.loadErrors[key] ? 'Not available right now' : text
  return `<section class="hero"><p>${hour<12?'Good morning':hour<17?'Good afternoon':'Good evening'}, ${e(employee.name.split(/\s+/)[0])}</p><h1>${status}</h1><p>${detail}</p></section>
  ${notice ? `<section class="notice-strip" aria-label="Latest notice">${icon('notices')}<div class="fill"><strong>${e(notice.title)}</strong><p>${e(notice.body)}</p></div>${link('notices','All notices')}</section>` : ''}
  <div class="tiles">
    ${tile('tasks','tasks','My tasks',known('tasks',late?`${open.length} open, ${late} late`:open.length?`${open.length} open`:'Nothing to do'),late>0)}
    ${tile('attendance','attendance','Attendance',known('attendance',field?`${plural(visits.filter(r=>r.date.startsWith(month)).length,'visit')} this month`:`${plural(rows.filter(r=>r.date.startsWith(month)).length,'day')} this month`))}
    ${tile('slips','slips','Salary slips',known('slips',state.slips[0]?`Latest: ${periodLabel(state.slips[0].period)}`:'None published yet'))}
    ${tile('documents','documents','Documents',known('links',state.links.length?plural(state.links.length,'form and file').replace('form and files','forms and files'):'Outlook, Teams and OneDrive'))}
    ${tile('people','people','People','Find a colleague’s email')}
    ${tile('todos','todos','My to-dos',known('todos',todos?`${todos} left`:'All clear'))}
  </div>
  <div class="split">
    ${card('What to do next','',alertFor('tasks') || taskRows(open.slice(0,4)),link('tasks','All my tasks'))}
    ${card(field?'Recent site visits':'My last seven days','',alertFor('attendance') || (field ? visitTable(visits.slice(0,5)) : chart(rows)),link('attendance','Full attendance'))}
    ${quick.length ? card('Quick links','Chosen by HR',linkRows(quick),link('documents','All documents'),'wide') : ''}
  </div>`
}
function chart(rows) {
  return '<div class="chart" role="list" aria-label="Hours worked each day">'+Array.from({length:7},(_,i)=>{
    const key = day(i-6)
    const row = rows.find(r=>r.date===key)
    const hours = Number(row?.hours || 0)
    const height = Math.min(90,Math.max(0,Math.round(hours/10*90)))
    const text = hours ? hoursLabel(hours) : row?.missing_checkout ? 'Not out' : row?.check_in && key===day() ? 'In now' : '–'
    return `<div class="chart-col" role="listitem"><small>${text}</small><svg width="100%" height="90" aria-hidden="true"><rect class="bar-track" width="100%" height="90" rx="5"/><rect class="bar" y="${90-height}" width="100%" height="${height}" rx="5"/></svg><span>${dateLabel(key,{weekday:'short'})}</span></div>`
  }).join('')+'</div>'
}

// Attendance
function table(labels, rows) {
  return `<div class="table-scroll"><table><thead><tr>${labels.map(label=>`<th scope="col">${label}</th>`).join('')}</tr></thead><tbody>${rows.map(cells=>`<tr>${cells.map(cell=>`<td>${cell}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`
}
function officeTable(rows) {
  if (!rows.length) return empty('No attendance recorded in this month.')
  return table(['Date','In','Out','Hours'], rows.map(r=>{
    const notes = [
      r.status && r.status !== 'Present' ? badge(r.status) : '',
      r.missing_checkout ? '<span class="pill late">No check-out</span>' : '',
      r.sessions?.length > 1 ? `<details><summary>${r.sessions.length} visits to office</summary>${r.sessions.map(s=>`<div>${time(s.check_in)} to ${time(s.check_out)}</div>`).join('')}</details>` : ''
    ].join(' ')
    const hours = r.missing_checkout ? `${hoursLabel(r.credited_hours)}<small>for now, HR will check</small>` : r.check_out ? hoursLabel(r.hours) : '—'
    return [`${dateLabel(r.date,{weekday:'short',day:'numeric',month:'short'})}${notes.trim()?`<div class="notes">${notes}</div>`:''}`,time(r.check_in),time(r.check_out),hours]
  }))
}
function visitTable(rows) {
  return rows.length ? table(['Date','Time','How'],rows.map(r=>[dateLabel(r.date,{weekday:'short',day:'numeric',month:'short'}),time(r.visited_at),({face:'Face scan',phone:'Phone number',manual:'Added by office'})[r.source] || e(r.source || 'Tracker')])) : empty('No site visits recorded in this month.')
}
const fact = (value, label, warn=false) => `<div class="fact"><strong class="${warn?'warn':''}">${e(value)}</strong><span>${label}</span></div>`
function attendancePage() {
  const employee = state.profile.employee
  const office = state.attendance?.office || []
  const visits = state.attendance?.visits || []
  const months = [...new Set([day().slice(0,7),...office.map(r=>r.date.slice(0,7)),...visits.map(r=>r.date.slice(0,7))])].sort().reverse()
  const select = `<label class="field inline-field">Month<select id="attendance-month">${months.map(m=>`<option value="${e(m)}" ${m===state.month?'selected':''}>${periodLabel(m)}</option>`).join('')}</select></label>`
  const inMonth = rows => rows.filter(r=>r.date.startsWith(state.month))
  // The tracker sends the latest 60 records, so the oldest month can be cut short.
  const partial = rows => rows.length >= 60 && rows.at(-1).date.startsWith(state.month)
  const cut = '<p class="alert">Only the latest part of this month is shown. Ask HR for the full month.</p>'
  const mine = inMonth(office)
  const late = mine.filter(r=>r.status==='Late').length
  const missing = mine.filter(r=>r.missing_checkout).length
  const facts = partial(office) ? cut : `<div class="facts">${fact(mine.length,mine.length===1?'day present':'days present')}${fact(late,late===1?'late day':'late days',late>0)}${fact(hoursLabel(mine.reduce((sum,r)=>sum+Number(r.credited_hours ?? r.hours ?? 0),0)),'worked')}${missing?fact(missing,missing===1?'missing check-out':'missing check-outs',true):''}</div>`
  const showOffice = employee.category !== 'field' || office.length
  return heading('Attendance','From the office tracker, in Indian time. If something looks wrong, tell HR.')+
    (alertFor('attendance') || [
      showOffice ? card(periodLabel(state.month),'',facts+officeTable(mine),select) : '',
      employee.category === 'field' || visits.length ? card('Site visits','',(partial(visits)?cut:`<div class="facts">${fact(inMonth(visits).length,inMonth(visits).length===1?'visit':'visits')}</div>`)+visitTable(inMonth(visits)),showOffice?'':select) : ''
    ].join(''))
}

// Tasks and to-dos
const dueLabel = task => {
  const late = daysLate(task.due)
  return task.status === 'Done' ? `Was due ${dateLabel(task.due)}` : late > 0 ? '' : late === 0 ? 'Due today' : late === -1 ? 'Due tomorrow' : `Due ${dateLabel(task.due,{weekday:'short',day:'numeric',month:'short'})}`
}
function taskRows(rows, details=false) {
  const action = (task, status, text, style='secondary') => `<button type="button" class="${style}" data-task="${e(task.id)}" data-status="${status}" aria-label="${text}: ${e(task.title)}">${text}</button>`
  return rows.length ? rows.map(t=>`<div class="task"><div class="fill"><strong>${e(t.title)}</strong>
    <small>${[t.status!=='Done'&&daysLate(t.due)>0?badge('Late by '+plural(daysLate(t.due),'day')):'',dueLabel(t),t.priority==='High'&&t.status!=='Done'?'<b>Important</b>':'',t.status==='In progress'?badge('In progress'):''].filter(Boolean).join(' ')}</small>
    ${details&&t.description?`<p class="subtle">${e(t.description)}</p>`:''}</div>
    ${details?`<div class="actions">${t.status==='Done'?action(t,'To do','Not done yet'):(t.status==='To do'?action(t,'In progress','Start'):'')+action(t,'Done','Mark done','btn')}</div>`:''}</div>`).join('') : empty('No tasks waiting for you.')
}
function tasksPage() {
  const open = state.tasks.filter(t=>t.status!=='Done')
  const done = state.tasks.filter(t=>t.status==='Done')
  return heading('My tasks','Work given to you by HR. Press a button to update it.') +
    (alertFor('tasks') || card('To do',open.length?`${open.length} open, the earliest first`:'',taskRows(open,true))+
      (done.length ? card('Finished','',`<details><summary>Show ${plural(done.length,'finished task')}</summary>${taskRows(done,true)}</details>`) : ''))
}
function todoRows(todos) {
  return todos.length ? todos.map(t=>`<div class="todo"><label class="fill ${t.done?'done':''}"><input type="checkbox" data-todo="${e(t.id)}" ${t.done?'checked':''}><span>${e(t.title)}</span></label>
    <button type="button" class="icon-btn" aria-label="Delete ${e(t.title)}" data-remove="${e(t.id)}">${icon('trash')}</button></div>`).join('') : empty('Nothing here yet. Add your first one below.')
}
const todoForm = () => `<form class="inline" data-form="todo"><input name="title" aria-label="New to-do" placeholder="Write a reminder" maxlength="160" required><button class="btn">${icon('plus')} Add</button></form>`
const todosPage = () => heading('My to-dos','Your own reminders. Nobody else can see them.')+card('My list','',alertFor('todos') || (todoRows(state.todos)+todoForm()))

// Salary slips
function slipRows(rows) {
  return rows.length ? rows.map(s=>`<div class="slip"><span class="tile-icon">${icon('slips')}</span><div class="fill"><strong>${periodLabel(s.period)}</strong><small>Take-home ${money(s.earnings-s.deductions)}</small></div><a class="secondary" href="#slip/${e(s.period)}">Open</a></div>`).join('') : empty('HR hasn’t published a salary slip for you yet.')
}
const slipsPage = () => heading('Salary slips','Only you can see these. Open one to print it or save it as a PDF.')+card('My slips','',alertFor('slips') || slipRows(state.slips))
function payslip(slip, employee) {
  return `<div class="no-print">${link('slips','Back to all salary slips')}</div><section class="card slip-sheet">
    <div class="slip-head"><div><p class="subtle">BT Projects</p><h1 class="sheet-title">Salary slip</h1></div><button class="secondary no-print" data-print>Print / save PDF</button></div>
    <strong>${periodLabel(slip.period)}</strong><p class="subtle">${e(employee.name)} · ${e(employee.employee_id)} · ${e(employee.dept)}</p><dl>
    <dt>Gross earnings</dt><dd>${money(slip.earnings)}</dd><dt>Deductions</dt><dd>${money(slip.deductions)}</dd>
    <dt><strong>Net pay</strong></dt><dd><strong>${money(slip.earnings-slip.deductions)}</strong></dd></dl>
    ${slip.notes?`<p class="subtle slip-notes">${e(slip.notes)}</p>`:''}</section>`
}

// Shared pages
const postedOn = seconds => new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'long',year:'numeric'}).format(seconds*1000)
const noticeRows = (rows, manage=false) => rows.length ? rows.map(n=>`<article class="notice"><div class="fill"><h3>${n.pinned?'<span class="pill">Pinned</span> ':''}${e(n.title)}</h3><p>${e(n.body)}</p><small>${postedOn(n.created_at)}</small></div>
  ${manage?`<button type="button" class="secondary" data-delete="announcements/${e(n.id)}" data-name="${e(n.title)}">Remove</button>`:''}</article>`).join('') : empty('No notices right now.')
const noticesPage = () => heading('Notices','News and instructions from the office.')+card('All notices','',alertFor('announcements') || noticeRows(state.announcements))
const openLink = (title, url) => `<a class="doc" href="${e(url)}" target="_blank" rel="noopener noreferrer"><span class="fill">${e(title)}</span>${icon('open')}</a>`
const linkRows = rows => `<div class="docs">${rows.map(l=>openLink(l.title,l.url)).join('')}</div>`
function documentsPage() {
  const groups = linkCategories.map(name=>[name,state.links.filter(l=>l.category===name)]).filter(([name,rows])=>rows.length && name!=='Microsoft 365')
  const microsoft = state.links.filter(l=>l.category==='Microsoft 365')
  return heading('Documents','Forms, rules and project folders. Each one opens in a new tab.')+alertFor('links')+
    `<div class="split even">${groups.map(([name,rows])=>card(name,'',linkRows(rows))).join('')}
    ${card('Microsoft 365','Use your work email if it asks you to sign in',`<div class="docs">${microsoftLinks.map(([title,url])=>openLink(title,url)).join('')}${microsoft.map(l=>openLink(l.title,l.url)).join('')}</div>`)}</div>
    ${!groups.length && !state.loadErrors.links ? empty('HR has not added any company documents yet.') : ''}`
}
function peopleRows() {
  const words = state.search.trim().toLowerCase().split(/\s+/).filter(Boolean)
  const found = state.people.filter(p=>words.every(word=>[p.name,p.dept,p.role].join(' ').toLowerCase().includes(word)))
  return found.length ? found.map(p=>`<div class="person"><div class="avatar" aria-hidden="true">${e(p.name.split(/\s+/).slice(0,2).map(n=>n[0]).join('').toUpperCase())}</div><div class="fill"><strong>${e(p.name)}</strong><small>${e([p.role,p.dept].filter(Boolean).join(', '))}</small></div>
    ${p.email?`<a class="text-link" href="mailto:${e(p.email)}">${e(p.email)}</a>`:'<small>Not on the portal yet</small>'}</div>`).join('') : empty(words.length?'Nobody matches that. Try a shorter name.':'No staff listed yet.')
}
const peoplePage = () => heading('People','Everyone at BT Projects and how to reach them.')+card('Find a colleague','',alertFor('people') || `<input type="search" id="people-search" aria-label="Search by name, department or job" placeholder="Type a name, department or job" value="${e(state.search)}"><div id="people-list">${peopleRows()}</div>`)
function detailsPage() {
  const d = state.details || {}
  const row = (name, value) => `<dt>${name}</dt><dd>${e(value || 'Not recorded')}</dd>`
  return heading('My details','What the office has on record for you. If something is wrong, tell HR.')+
    card('About me','',alertFor('details') || `<dl class="details">${row('Name',d.name)}${row('Staff ID',d.employee_id)}${row('Department',d.dept)}${row('Job',d.role)}${row('Work email',d.email)}${row('Phone for check-in',d.phone_ending?`Number ending ${d.phone_ending}`:'')}</dl>`)
}

// HR workspace
function lastMonth() {
  const [year, month] = day().split('-').map(Number)
  return month === 1 ? `${year-1}-12` : `${year}-${String(month-1).padStart(2,'0')}`
}
function adminPage(sub) {
  const tab = Object.hasOwn(adminTabs,sub || '') ? sub : 'staff'
  const active = state.adminEmployees.filter(p=>p.linked && !p.suspended)
  const open = state.adminTasks.filter(t=>t.status!=='Done')
  const late = open.filter(t=>daysLate(t.due)>0).length
  const period = lastMonth()
  const paid = active.filter(p=>p.last_slip>=period).length
  const summary = state.loadErrors.adminEmployees || state.loadErrors.adminTasks ? '' : `<div class="facts card">${fact(active.length+' of '+(active.length+state.adminCandidates.length),'staff on the portal')}${fact(open.length,'open tasks')}${fact(late,'late tasks',late>0)}${fact(paid+' of '+active.length,`got a slip for ${dateLabel(period+'-01',{month:'long'})}`,paid<active.length)}</div>`
  return heading('HR workspace','Add staff, give work, and publish salary slips and notices.')+
    (!state.profile.trackerConfigured ? '<p class="alert">Attendance connection setup is required before employee invitations can be issued.</p>' : '')+summary+
    `<div class="tabs" role="navigation" aria-label="HR sections">${Object.entries(adminTabs).map(([key,label])=>`<a href="#admin/${key}" ${key===tab?'aria-current="page"':''}>${label}</a>`).join('')}</div>`+
    `<div class="split">${({staff:adminStaff,tasks:adminWork,slips:adminSlips,notices:adminNotices,documents:adminDocuments,activity:adminActivity})[tab]()}</div>`
}
const employeeSelect = () => `<label class="field">Employee<select name="employee_id" required><option value="">Choose a person</option>${state.adminEmployees.map(p=>`<option value="${e(p.employee_id)}">${e(p.name)} · ${e(p.employee_id)}</option>`).join('')}</select></label>`
function adminStaff() {
  const roster = state.adminEmployees.length ? state.adminEmployees.map(p=>`<div class="slip"><div class="fill"><strong>${e(p.name)}</strong><small>${e(p.employee_id)}</small></div>${badge(p.suspended?'Suspended':p.linked?'Active':'Pending')}
    <button type="button" class="secondary" data-access="${e(p.employee_id)}" data-suspend="${p.suspended?'no':'yes'}" aria-label="${p.suspended?'Restore':'Suspend'} ${e(p.name)}">${p.suspended?'Restore':'Suspend'}</button></div>`).join('') : empty('No employees added.')
  const invites = state.adminCandidates.length ? `<form data-form="invite" class="stack"><label class="field">Employee<select required name="employee_id"><option value="">Choose a person</option>${state.adminCandidates.map(p=>`<option value="${e(p.employee_id)}">${e(p.name)} · ${e(p.employee_id)}</option>`).join('')}</select></label><label class="field">Company email<input required type="email" name="email" maxlength="254" placeholder="name@btprojects.co.in"></label><button class="btn">Create invitation</button></form>`
    : empty('Everyone in the attendance tracker is already on the portal.')
  return card('Employees','Who can use the portal',alertFor('adminEmployees') || roster)+
    card('Invite an employee','They must be in the attendance tracker first',(alertFor('adminCandidates') || invites)+
      (state.code?`<p class="alert">Give this code to the employee. It works once and expires in seven days.<br><strong class="code">${e(state.code)}</strong> <button class="secondary" type="button" data-copy>Copy code</button></p>`:''))
}
function adminWork() {
  const assign = `<form data-form="assign" class="stack">${employeeSelect()}<label class="field">What needs doing<input required name="title" maxlength="140"></label><label class="field">More details (optional)<textarea name="description" maxlength="2000"></textarea></label><label class="field">Due date<input required type="date" name="due"></label><label class="field">Priority<select name="priority"><option>Normal</option><option>High</option><option>Low</option></select></label><button class="btn">Give task</button></form>`
  const sorted = [...state.adminTasks].sort((a,b)=>(a.status==='Done')-(b.status==='Done') || a.due.localeCompare(b.due))
  const work = sorted.length ? table(['Task','Due','Status'],sorted.map(t=>[`<span class="wrap">${e(t.title)}</span><small>${e(t.assignee)}</small>`,dateLabel(t.due),badge(t.status!=='Done'&&daysLate(t.due)>0?'Late by '+plural(daysLate(t.due),'day'):t.status)])) : empty('No tasks given yet.')
  return card('Work given to staff','Late tasks come first',alertFor('adminTasks') || work)+card('Give someone a task','',assign)
}
function adminSlips() {
  const publish = `<form data-form="publish" class="stack">${employeeSelect()}<label class="field">Pay month<input required type="month" name="period" placeholder="2026-12"></label><label class="field">Gross earnings (₹)<input required type="number" min="0" max="1000000000" step="0.01" name="earnings"></label><label class="field">Deductions (₹)<input required type="number" min="0" step="0.01" name="deductions" value="0"></label><label class="field">Notes (optional)<textarea name="notes" maxlength="2000"></textarea></label><button class="btn">Check and publish</button></form>`
  const latest = state.adminEmployees.length ? table(['Name','Latest slip'],state.adminEmployees.map(p=>[e(p.name),p.last_slip?periodLabel(p.last_slip):'None yet'])) : empty('No employees added.')
  return card('Publish a salary slip','The employee sees it straight away, and it can’t be changed after that',publish)+card('Latest slip for each person','Amounts stay private to the employee',alertFor('adminEmployees') || latest)
}
function adminNotices() {
  const form = '<form data-form="announcement" class="stack"><label class="field">Title<input required name="title" maxlength="120"></label><label class="field">Message<textarea required name="body" maxlength="2000" rows="5"></textarea></label><label class="check"><input type="checkbox" name="pinned"> Keep it at the top</label><button class="btn">Post notice</button></form>'
  return card('Notices now showing','Every member of staff can see these',alertFor('announcements') || noticeRows(state.announcements,true))+card('Post a notice','',form)
}
function adminDocuments() {
  const form = `<form data-form="link" class="stack"><label class="field">Name staff will see<input required name="title" maxlength="120" placeholder="Leave form"></label><label class="field">Type<select name="category">${linkCategories.map(c=>`<option>${c}</option>`).join('')}</select></label><label class="field">Link<input required type="url" name="url" maxlength="1000" placeholder="https://"></label><label class="check"><input type="checkbox" name="quick"> Show on everyone’s home page</label><button class="btn">Add document</button></form>`
  const rows = state.links.length ? state.links.map(l=>`<div class="slip"><div class="fill"><strong>${e(l.title)}</strong><small>${e(l.category)}${l.quick?', on the home page':''}</small></div><button type="button" class="secondary" data-delete="links/${e(l.id)}" data-name="${e(l.title)}">Remove</button></div>`).join('') : empty('No documents added yet.')
  return card('Documents on the portal','The files stay in SharePoint or OneDrive, and so do the rules on who can open them',alertFor('links') || rows)+card('Add a document','In SharePoint or OneDrive, press Share, then Copy link',form)
}
function adminActivity() {
  const actions = {invite_issued:'Invitation issued', slip_published:'Salary slip published', access_suspended:'Access suspended', access_restored:'Access restored', notice_posted:'Notice posted', notice_removed:'Notice removed', link_added:'Document added', link_removed:'Document removed'}
  const auditTime = new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',dateStyle:'medium',timeStyle:'short'})
  const names = Object.fromEntries(state.adminEmployees.map(p=>[p.employee_id,p.name]))
  const audit = state.adminAudit.length ? table(['When','What','Who for','Done by'],state.adminAudit.map(item=>[e(auditTime.format(item.occurred_at*1000)),e(actions[item.action] || item.action),e(item.employee_id ? names[item.employee_id] || item.employee_id : 'All staff'),e(item.actor_email)])) : empty('No HR activity recorded yet.')
  return card('HR activity','The latest 50 changes',alertFor('adminAudit') || audit,'','wide')
}
let noticeTimer
function notify(message) {
  const node = document.querySelector('#notice')
  node.textContent = message
  clearTimeout(noticeTimer)
  noticeTimer = setTimeout(()=>node.textContent='',4400)
}
async function handleChange(target) {
  if (target.id === 'attendance-month') {state.month=target.value;render();return}
  if (target.dataset.todo) {
    const item = state.todos.find(t=>t.id===target.dataset.todo)
    await request('todos/'+item.id,'PATCH',{done:target.checked})
    item.done=Number(target.checked)
  }
}
app.addEventListener('change', async ({target})=>{
  if (target.id !== 'attendance-month' && !target.dataset.todo) return
  target.disabled=true
  try {await handleChange(target)} catch (error) {notify(error.message)}
  render()
})
app.addEventListener('input',({target})=>{
  if (target.id !== 'people-search') return
  state.search = target.value
  document.querySelector('#people-list').innerHTML = peopleRows()
})
app.addEventListener('click',async event=>{
  const button = event.target.closest('button')
  if (!button) return
  if (button.hasAttribute('data-menu')) {
    state.menu = !state.menu
    document.querySelector('#menu').classList.toggle('open',state.menu)
    button.setAttribute('aria-expanded',state.menu)
    return
  }
  if (button.dataset.task) {
    const item = state.tasks.find(t=>t.id===button.dataset.task)
    button.disabled = true
    try {
      await request('tasks/'+item.id,'PATCH',{status:button.dataset.status})
      item.status = button.dataset.status
      notify({'Done':'Marked as done.','In progress':'Started. HR can see you are on it.'}[item.status] || 'Moved back to your tasks.')
    } catch (error) {notify(error.message)}
    render()
    return
  }
  if (button.dataset.delete) {
    if (!confirm(`Remove “${button.dataset.name}” for all staff?`)) return
    button.disabled = true
    try {
      await request('admin/'+button.dataset.delete,'DELETE')
      await Promise.all([loadShared(),loadAdmin()])
      notify('Removed.')
    } catch (error) {notify(error.message)}
    render()
    return
  }
  if (button.hasAttribute('data-sign-out')) {
    button.disabled = true
    try {
      await request('logout','POST',{})
      location.replace('/portal/')
    } catch (error) {
      notify(error.message)
      button.disabled = false
    }
    return
  }
  if (button.hasAttribute('data-print')) {window.print();return}
  if (button.hasAttribute('data-copy')) {
    try {await navigator.clipboard.writeText(state.code);notify('Invitation code copied.')} catch {notify('Select the invitation code to copy it.')}
  }
  if (button.dataset.access) {
    const suspended = button.dataset.suspend === 'yes'
    if (suspended && !confirm('Suspend this employee’s portal access? Any unused invitation will be revoked.')) return
    button.disabled = true
    try {
      await request('admin/access','PATCH',{employee_id:button.dataset.access,suspended})
      state.code = ''
      state.profile = await request('me')
      await loadAdmin()
      notify(suspended ? 'Employee access suspended.' : 'Employee access restored.')
      render()
    } catch (error) {
      notify(error.message)
      button.disabled = false
    }
  }
  if (button.dataset.remove) {
    button.disabled=true
    try {
      await request('todos/'+button.dataset.remove,'DELETE')
      state.todos=state.todos.filter(t=>t.id!==button.dataset.remove)
    } catch (error) {notify(error.message)}
    render()
  }
})
app.addEventListener('submit',async event=>{
  const form = event.target
  const kind = form.dataset.form
  if (!kind) return
  event.preventDefault()
  const fields = Object.fromEntries(new FormData(form))
  const button = form.querySelector('button')
  button.disabled=true
  try {
    if (kind==='todo') {
      const title = fields.title.trim()
      if (!title) throw new Error('Enter a to-do.')
      await request('todos','POST',{title})
      state.todos=await request('todos')
    }
    if (kind==='activate') {
      await request('activate','POST',fields)
      state.profile=await request('me')
      await Promise.all([loadResources(),loadShared()])
      location.hash='overview'
    }
    if (kind==='invite') {
      const response=await request('admin/invite','POST',fields)
      state.code=response.code
      await loadAdmin()
      notify('Invitation created.')
    }
    if (kind==='assign') {
      await request('admin/tasks','POST',fields)
      await loadAdmin()
      if (state.profile.employee) state.tasks=await request('tasks')
      notify('Task assigned.')
    }
    if (kind==='announcement' || kind==='link') {
      const flag = kind==='link' ? 'quick' : 'pinned'
      await request(kind==='link'?'admin/links':'admin/announcements','POST',{...fields,[flag]:fields[flag]==='on'})
      await Promise.all([loadShared(),loadAdmin()])
      notify(kind==='link'?'Document added.':'Notice posted. All staff can see it now.')
    }
    if (kind==='publish') {
      const cents=value=>Math.round(Number(value)*100)
      const person = form.elements.employee_id.selectedOptions[0].textContent
      const net = cents(fields.earnings)-cents(fields.deductions)
      if (net<0) throw new Error('Deductions are more than the earnings. Please check the amounts.')
      if (!confirm(`Publish this salary slip?\n\n${person}\n${periodLabel(fields.period)}\nNet pay ${money(net)}\n\nIt can’t be changed after this.`)) {button.disabled=false;return}
      await request('admin/slips','POST',{...fields,earnings:cents(fields.earnings),deductions:cents(fields.deductions)})
      await loadAdmin()
      if (state.profile.employee) state.slips=await request('slips')
      notify('Salary slip published.')
    }
    render()
  } catch (error) {notify(error.message);button.disabled=false}
})
window.addEventListener('hashchange',()=>{
  state.code=''
  state.search=''
  state.menu=false
  render()
  window.scrollTo(0,0)
  document.querySelector('main').focus({preventScroll:true})
})
const signInCode = new URL(location.href).searchParams.get('signin')
const signInMessages = {
  setup:'Company sign-in is awaiting Microsoft setup.',
  company:'Use an active Microsoft work account with a @btprojects.co.in email address.',
  failed:'Microsoft sign-in did not finish. Please try again.'
}
state.meError = Object.hasOwn(signInMessages,signInCode) ? signInMessages[signInCode] : ''
app.innerHTML='<main class="content"><p role="status">Opening the staff portal…</p></main>'
try {
  state.profile=await request('me')
  render()
  await Promise.all([
    state.profile.admin && loadAdmin(),
    state.profile.employee && loadResources(),
    (state.profile.admin || state.profile.employee) && loadShared()
  ])
} catch (error) {
  state.setupPending=error.status===503
  if (error.status!==401) state.meError=error.message
}
render()
