const app = document.querySelector('#app')
const statuses = ['To do','In progress','Done']
const pages = {overview:'Overview', attendance:'Attendance', tasks:'Task tracker', todos:'My to-dos', slips:'Salary slips', admin:'HR workspace'}
const paths = {
  overview:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  attendance:'M4 5h16v16H4z M4 9h16 M8 3v4 M16 3v4 M8 13h3 M8 17h5',
  tasks:'M5 4h14v16H5z M8 9l2 2 4-4 M8 15h7',
  todos:'M4 6l2 2 3-4 M11 7h9 M4 13l2 2 3-4 M11 14h9 M11 20h9',
  slips:'M6 3h9l4 4v14H6z M14 3v5h5 M9 12h7 M9 16h7',
  admin:'M4 19v-2a4 4 0 014-4h4a4 4 0 014 4v2 M10 10a3 3 0 100-6 3 3 0 000 6 M18 7a3 3 0 010 6 M20 15a3 3 0 012 3v1',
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
const time = value => {
  if (!value) return '—'
  const match = String(value).match(/(?:T|\s|^)(\d{2}):(\d{2})/)
  if (!match) return e(value)
  const hour = Number(match[1])
  return (hour % 12 || 12) + ':' + match[2] + (hour < 12 ? ' AM' : ' PM')
}
const periodLabel = period => dateLabel(period+'-01',{month:'long',year:'numeric'})
const state = {profile:null,tasks:[],todos:[],slips:[],attendance:null,attendanceError:'',adminEmployees:[],adminTasks:[],adminAudit:[],code:'',month:day().slice(0,7),loadErrors:{}}
const dateLong = {weekday:'long',day:'numeric',month:'long',year:'numeric'}
const link = (page, text) => `<a class="text-link" href="#${page}">${text}</a>`
const empty = text => `<div class="empty">${e(text)}</div>`
const badge = value => `<span class="pill ${({Late:'late',High:'high','In progress':'progress'})[value] || ''}">${e(value)}</span>`

async function request(path, method='GET', body) {
  const response = await fetch('/portal/api/'+path, {method,headers:body ? {'content-type':'application/json'} : {}, body:body ? JSON.stringify(body) : undefined})
  const data = await response.json()
  if (!response.ok) throw Object.assign(new Error(data.detail || 'Request failed.'), {status:response.status})
  return data
}
async function loadResources() {
  const keys = ['tasks','todos','slips','attendance']
  await Promise.all(keys.map(async key => {
    try {
      state[key] = await request(key)
      delete state.loadErrors[key]
    } catch (error) {
      state.loadErrors[key] = error.message
    }
  }))
}
async function loadAdmin() {
  const keys = {adminEmployees:'employees',adminTasks:'tasks',adminAudit:'audit'}
  await Promise.all(Object.entries(keys).map(async ([key,path]) => {
    try {
      state[key] = await request('admin/'+path)
      delete state.loadErrors[key]
    } catch (error) {
      state.loadErrors[key] = error.message
    }
  }))
}
function alertFor(key) {
  return state.loadErrors[key] ? `<p class="alert">${e(state.loadErrors[key])}</p>` : ''
}
function render() {
  const raw = location.hash.slice(1)
  const canAdmin = state.profile?.admin
  const employee = state.profile?.employee
  const slip = raw.startsWith('slip/') ? state.slips.find(s => s.period === raw.slice(5)) : null
  const section = slip ? 'slips' : Object.hasOwn(pages,raw) ? raw : !employee && canAdmin ? 'admin' : 'overview'
  const selected = section === 'admin' && !canAdmin ? 'overview' : section
  const accessible = [...(employee ? Object.keys(pages).filter(p=>p!=='admin') : []), ...(canAdmin ? ['admin', ...(!employee ? ['overview'] : [])] : [])]
  const name = employee?.name || (canAdmin ? 'HR administrator' : 'Employee')
  const initials = name.split(/\s+/).slice(0,2).map(n=>n[0]).join('')
  const top = state.profile
    ? '<button class="secondary" type="button" data-sign-out>Sign out</button>'
    : state.setupPending ? '' : '<a class="text-link" href="/portal/login">Sign in</a>'
  const content = slip && employee ? payslip(slip, employee)
    : selected === 'admin' ? adminPage() : !employee ? gate() : ({
      overview:()=>overview(employee),attendance:attendancePage,tasks:tasksPage,todos:todosPage,slips:slipsPage
    })[selected]()
  app.innerHTML = `<div class="shell">
    <aside><div class="brand"><span class="mark">BT</span><div><strong>BT Projects</strong><small>Employee portal</small></div></div>
    ${accessible.length ? '<p class="nav-label">Workspace</p>' : ''}
    <nav aria-label="Workspace">${accessible.map(page=>`<a class="nav ${selected===page?'active':''}" ${selected===page?'aria-current="page"':''} href="#${page}">${icon(page)}${pages[page]}</a>`).join('')}</nav>
    <div class="profile"><div class="avatar">${e(initials)}</div><div class="fill"><strong>${e(name)}</strong><small>${e(employee?.dept || (canAdmin ? 'Human resources' : 'BT Projects'))}</small></div></div></aside>
    <main><div class="topbar"><span>${employee||canAdmin?pages[selected]:'Employee portal'}</span><div class="top-right"><small>${dateLabel(day(),dateLong)}</small>${top}</div></div>
    <div class="content">${content}</div></main></div>`
}
const heading = (title, summary) => `<header class="section-title"><h1>${title}</h1><p>${summary}</p></header>`
const card = (title, summary, content, action='', classes='') => `<section class="card ${classes}"><div class="card-head"><div><h2>${title}</h2>${summary?`<p>${summary}</p>`:''}</div>${action}</div>${content}</section>`
function gate() {
  if (state.profile?.suspended) return heading('Account access suspended','Contact BT Projects HR to restore access.')
  const signIn = '<a class="btn" href="/portal/login">Sign in with Microsoft</a>'
  const form = '<form class="stack" data-form="activate"><label class="field">Invitation code<input name="code" required maxlength="48" autocomplete="off" spellcheck="false"></label><button class="btn">Activate account</button></form>'
  return `<section class="hero"><div><div class="eyebrow">BT Projects</div><h1>Your employee workspace</h1><p>View attendance, pick up assigned work and access your salary slips.</p></div></section>
  <div class="gate">${card(state.profile?'Activate your employee account':'Access your employee account','',
    `${state.meError ? `<p class="alert">${e(state.meError)}</p>` : ''}
      <p>${state.profile?`Signed in as <strong>${e(state.profile.email)}</strong>. Enter the invitation code issued by HR for this email.`:'Sign in with your @btprojects.co.in work account, then enter the invitation code from HR.'}</p>
      ${state.profile?form:state.setupPending?'':signIn}`)}
  </div>`
}
function stat(label,value,detail,glyph) {
  return `<div class="stat"><div class="stat-top"><span class="stat-icon">${icon(glyph)}</span>${label}</div><strong>${e(value)}</strong><small>${e(detail)}</small></div>`
}
function overview(employee) {
  const rows = state.attendance?.office || []
  const visits = state.attendance?.visits || []
  const field = employee.category === 'field'
  const today = rows.find(r=>r.date===day())
  const todayVisits = visits.filter(r=>r.date===day())
  const due = state.tasks.filter(t=>t.status!=='Done')
  const todoOpen = state.todos.filter(t=>!t.done).length
  const error = Boolean(state.loadErrors.attendance)
  const attendanceStat = field ? stat('Visits today',error?'Unavailable':todayVisits.length,'Recorded site visits','attendance')
    : stat('Today’s attendance',error?'Unavailable':today?(today.check_out?'Checked out':'Checked in'):'No check-in',today?.check_in?'In at '+time(today.check_in):'Office tracker','attendance')
  const secondStat = field ? stat('Visits this month',error?'—':visits.filter(r=>r.date.startsWith(day().slice(0,7))).length,'Recent tracker records','clock')
    : stat('Hours this week',error?'—':weekHours(rows)+' h','Completed sessions','clock')
  return `<section class="hero"><div><div class="eyebrow">${e(employee.dept || 'Employee workspace')}</div><h1>Welcome back, ${e(employee.name.split(/\s+/)[0])}.</h1><p>Here’s your attendance and work at a glance.</p></div><span class="hero-date">${icon('attendance')}${dateLabel(day(),dateLong)}</span></section>
  <div class="stats">${attendanceStat}${secondStat}${stat('Assigned tasks',state.loadErrors.tasks?'—':due.length,'Open assignments','tasks')}${stat('Personal to-dos',state.loadErrors.todos?'—':todoOpen,state.loadErrors.todos?'':state.todos.length-todoOpen+' complete','todos')}</div>
  <div class="split">
    ${card(field?'Recent site visits':'Attendance this week',field?'From the attendance tracker':'Recorded hours for the past seven days',alertFor('attendance') || (field ? visitTable(visits.slice(0,5)) : chart(rows)+officeTable(rows.slice(0,4))),link('attendance','View attendance'))}
    ${card('Assigned tasks','Your upcoming work',alertFor('tasks') || taskRows(due.slice(0,3)),link('tasks','All tasks'))}
    ${card('Personal to-dos','Visible only to you',alertFor('todos') || (todoRows(state.todos.slice(0,4))+todoForm()),link('todos','All to-dos'))}
    ${card('Latest salary slip','Published by HR',alertFor('slips') || slipRows(state.slips.slice(0,1)),link('slips','All salary slips'))}
  </div>`
}
function weekHours(rows) {
  return rows.filter(r=>r.date>=day(-6)&&r.date<=day()).reduce((total,r)=>total+(Number(r.hours)||0),0).toFixed(1)
}
function chart(rows) {
  return '<div class="chart" aria-label="Hours by day">'+Array.from({length:7},(_,i)=>{
    const key = day(i-6)
    const hours = Number(rows.find(r=>r.date===key)?.hours || 0)
    const height = Math.min(61,Math.max(0,Math.round(hours/10*61)))
    return `<div class="chart-col" title="${dateLabel(key)} · ${hours} hours"><svg class="bar-track" width="100%" height="61" role="img" aria-label="${dateLabel(key)}, ${hours} hours"><rect x="0" y="${61-height}" width="100%" height="${height}" fill="#6aa88e" rx="4"/></svg><span>${dateLabel(key,{weekday:'short'})}</span></div>`
  }).join('')+'</div>'
}
function table(labels, rows) {
  return `<div class="table-scroll"><table><thead><tr>${labels.map(label=>`<th scope="col">${label}</th>`).join('')}</tr></thead><tbody>${rows.map(cells=>`<tr>${cells.map(cell=>`<td>${cell}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`
}
function officeTable(rows, details=false) {
  if (!rows.length) return empty('No office attendance recorded in this view.')
  const headers = ['Date','Check-in','Check-out','Status']
  if (details) headers.splice(3,0,'Verified hours','Credited hours','Sessions')
  return table(headers, rows.map(r=>{
    const cells = [dateLabel(r.date),time(r.check_in),time(r.check_out),badge(r.status)+(r.missing_checkout?' · Missing checkout (review)':'')]
    if (details) cells.splice(3,0,r.hours==null?'—':Number(r.hours).toFixed(2),
      Number(r.credited_hours ?? r.hours ?? 0).toFixed(2)+(r.missing_checkout?' (provisional)':''),
      r.sessions?.length ? `<details><summary>${r.sessions.length} recorded</summary>${r.sessions.map(s=>`<div>${time(s.check_in)} – ${time(s.check_out)}</div>`).join('')}</details>` : '—')
    return cells
  }))
}
function visitTable(rows) {
  return rows.length ? table(['Date','Visit time','Method'],rows.map(r=>[dateLabel(r.date),time(r.visited_at),e(r.source || 'Tracker')])) : empty('No site visits recorded in this view.')
}
function attendancePage() {
  const employee = state.profile.employee
  const office = state.attendance?.office || []
  const visits = state.attendance?.visits || []
  const months = [...new Set([day().slice(0,7),...office.map(r=>r.date.slice(0,7)),...visits.map(r=>r.date.slice(0,7))])].sort().reverse()
  const select = `<label class="field">Month<select id="attendance-month">${months.map(m=>`<option value="${e(m)}" ${m===state.month?'selected':''}>${periodLabel(m)}</option>`).join('')}</select></label>`
  const filter = rows => rows.filter(r=>r.date.startsWith(state.month))
  return heading('Attendance','Check-ins, check-outs and site visits from the BT Projects tracker.')+
    (alertFor('attendance') || [
      employee.category !== 'field' || office.length ? card('Office attendance','Recent tracker records',officeTable(filter(office),true),select) : '',
      employee.category === 'field' || visits.length ? card('Site visits','Recent tracker records',visitTable(filter(visits)),employee.category==='field'&&!office.length?select:'') : ''
    ].join(''))
}
function taskRows(rows, details=false) {
  return rows.length ? rows.map(t=>`<div class="task"><div class="fill"><strong>${e(t.title)}</strong><small>Due ${dateLabel(t.due)} · ${e(t.priority)} priority</small>
    ${details&&t.description?`<p class="subtle">${e(t.description)}</p>`:''}</div>
    ${details?`<select aria-label="Status for ${e(t.title)}" data-task="${e(t.id)}">${statuses.map(s=>`<option ${s===t.status?'selected':''}>${s}</option>`).join('')}</select>`:badge(t.status)}</div>`).join('') : empty('No tasks in this view.')
}
function tasksPage() {
  return heading('Task tracker','Review work assigned by HR and update its status.') +
    (alertFor('tasks') || statuses.map(status=>card(status,'',taskRows(state.tasks.filter(t=>t.status===status),true))).join(''))
}
function todoRows(todos) {
  return todos.length ? todos.map(t=>`<div class="todo"><label class="fill ${t.done?'done':''}"><input type="checkbox" data-todo="${e(t.id)}" ${t.done?'checked':''}><span>${e(t.title)}</span></label>
    <button type="button" class="icon-btn" aria-label="Delete ${e(t.title)}" data-remove="${e(t.id)}">${icon('trash')}</button></div>`).join('') : empty('Add a to-do to get started.')
}
const todoForm = () => `<form class="inline" data-form="todo"><input name="title" aria-label="New to-do" placeholder="Add a to-do" maxlength="160" required><button class="btn">${icon('plus')} Add</button></form>`
const todosPage = () => heading('My to-dos','Your private checklist.')+card('My checklist','',alertFor('todos') || (todoRows(state.todos)+todoForm()))
function slipRows(rows) {
  return rows.length ? rows.map(s=>`<div class="slip"><div class="stat-icon">${icon('slips')}</div><div class="fill"><strong>${periodLabel(s.period)}</strong><small>Net pay ${money(s.earnings-s.deductions)}</small></div>${link('slip/'+s.period,'Open slip')}</div>`).join('') : empty('HR hasn’t published a salary slip for you yet.')
}
const slipsPage = () => heading('Salary slips','Open, print or save your monthly salary slips as PDFs.')+card('Published slips','',alertFor('slips') || slipRows(state.slips))
function payslip(slip, employee) {
  return `<div class="no-print">${link('slips','All salary slips')}</div><section class="card slip-sheet">
    <div class="slip-head"><div><p class="subtle">BT Projects</p><h1 class="sheet-title">Salary slip</h1></div><button class="secondary no-print" data-print>Print / save PDF</button></div>
    <strong>${periodLabel(slip.period)}</strong><p class="subtle">${e(employee.name)} · ${e(employee.employee_id)} · ${e(employee.dept)}</p><dl>
    <dt>Gross earnings</dt><dd>${money(slip.earnings)}</dd><dt>Deductions</dt><dd>${money(slip.deductions)}</dd>
    <dt><strong>Net pay</strong></dt><dd><strong>${money(slip.earnings-slip.deductions)}</strong></dd></dl>
    ${slip.notes?`<p class="subtle slip-notes">${e(slip.notes)}</p>`:''}</section>`
}
function adminPage() {
  const select = `<label class="field">Employee<select name="employee_id" required><option value="">Select employee</option>${state.adminEmployees.map(p=>`<option value="${e(p.employee_id)}">${e(p.name)} · ${e(p.employee_id)}</option>`).join('')}</select></label>`
  const roster = state.adminEmployees.length ? table(['Name','Tracker ID','Account','Access'],state.adminEmployees.map(p=>[e(p.name),e(p.employee_id),badge(p.suspended?'Suspended':p.linked?'Active':'Pending'),
    `<button class="secondary" data-access="${e(p.employee_id)}" data-suspend="${p.suspended?'no':'yes'}">${p.suspended?'Restore':'Suspend'}</button>`])) : empty('No employees added.')
  const invites = `<form data-form="invite" class="stack"><label class="field">Tracker employee ID<input required name="employee_id" maxlength="60" placeholder="Enter tracker ID"></label><label class="field">Company email<input required type="email" name="email" maxlength="254" placeholder="name@btprojects.co.in"></label><button class="btn">Create invitation</button></form>
  ${state.code?`<p class="alert">Share this single-use code with the employee. It expires in seven days.<br><strong class="code">${e(state.code)}</strong> <button class="secondary" type="button" data-copy>Copy code</button></p>`:''}`
  const assign = `<form data-form="assign" class="stack">${select}<label class="field">Task title<input required name="title" maxlength="140"></label><label class="field">Description<textarea name="description" maxlength="2000"></textarea></label><label class="field">Due date<input required type="date" name="due"></label><label class="field">Priority<select name="priority"><option>Normal</option><option>High</option><option>Low</option></select></label><button class="btn">Assign task</button></form>`
  const publish = `<form data-form="publish" class="stack">${select}<label class="field">Pay month<input required type="month" name="period"></label><label class="field">Gross earnings (₹)<input required type="number" min="0" max="1000000000" step="0.01" name="earnings"></label><label class="field">Deductions (₹)<input required type="number" min="0" step="0.01" name="deductions" value="0"></label><label class="field">Payroll notes<textarea name="notes" maxlength="2000"></textarea></label><button class="btn">Publish salary slip</button></form>`
  const work = state.adminTasks.length ? table(['Task','Employee','Due','Status'],state.adminTasks.map(t=>[e(t.title),e(t.assignee),dateLabel(t.due),badge(t.status)])) : empty('No assigned tasks yet.')
  const actions = {invite_issued:'Invitation issued', slip_published:'Salary slip published', access_suspended:'Access suspended', access_restored:'Access restored'}
  const auditTime = new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',dateStyle:'medium',timeStyle:'short'})
  const audit = state.adminAudit.length ? table(['Time (IST)','HR account','Action','Tracker ID'],state.adminAudit.map(item=>[e(auditTime.format(item.occurred_at*1000)),e(item.actor_email),e(actions[item.action] || item.action),e(item.employee_id)])) : empty('No HR activity recorded yet.')

  return heading('HR workspace','Link employee accounts, assign work and publish salary slips.')+
    (!state.profile.trackerConfigured ? '<p class="alert">Attendance connection setup is required before employee invitations can be issued.</p>' : '')+
    `<div class="split">${card('Invite an employee','Use the ID from the attendance tracker.',invites)}
    ${card('Employees','Portal account status',alertFor('adminEmployees') || roster)}
    ${card('Assign a task','',assign)}${card('Publish a salary slip','Enter finalized payroll amounts for the pay month.',publish)}
    ${card('Assigned work','Track progress across employees',alertFor('adminTasks') || work,'','wide')}
    ${card('HR activity','Latest 50 invites, salary slips and access changes',alertFor('adminAudit') || audit,'','wide')}</div>`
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
  if (target.dataset.task) {
    const item = state.tasks.find(t=>t.id===target.dataset.task)
    await request('tasks/'+item.id,'PATCH',{status:target.value})
    item.status=target.value
    notify('Task status updated.')
  }
  if (target.dataset.todo) {
    const item = state.todos.find(t=>t.id===target.dataset.todo)
    await request('todos/'+item.id,'PATCH',{done:target.checked})
    item.done=Number(target.checked)
  }
}
app.addEventListener('change', async ({target})=>{
  if (target.id !== 'attendance-month' && !target.dataset.task && !target.dataset.todo) return
  target.disabled=true
  try {await handleChange(target)} catch (error) {notify(error.message)}
  render()
})
app.addEventListener('click',async event=>{
  const button = event.target.closest('button')
  if (!button) return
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
      await loadResources()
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
    if (kind==='publish') {
      const cents=value=>Math.round(Number(value)*100)
      await request('admin/slips','POST',{...fields,earnings:cents(fields.earnings),deductions:cents(fields.deductions)})
      await loadAdmin()
      if (state.profile.employee) state.slips=await request('slips')
      notify('Salary slip published.')
    }
    render()
  } catch (error) {notify(error.message);button.disabled=false}
})
window.addEventListener('hashchange',()=>{state.code='';render();window.scrollTo(0,0)})
const signInCode = new URL(location.href).searchParams.get('signin')
const signInMessages = {
  setup:'Company sign-in is awaiting Microsoft setup.',
  company:'Use an active Microsoft work account with a @btprojects.co.in email address.',
  failed:'Microsoft sign-in could not be completed. Try again.'
}
state.meError = Object.hasOwn(signInMessages,signInCode) ? signInMessages[signInCode] : ''
app.innerHTML='<main class="content"><p role="status">Loading employee portal…</p></main>'
try {
  state.profile=await request('me')
  render()
  if (state.profile.admin) await loadAdmin()
  if (state.profile.employee) await loadResources()
} catch (error) {
  state.setupPending=error.status===503
  if (error.status!==401) state.meError=error.message
}
render()
