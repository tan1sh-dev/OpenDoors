import { apiRequest, clearSession, getChatSessionId, getStoredUser, getToken, setSession } from './api.js';

const state = {
  user: getStoredUser(),
  view: 'landing', // landing | workspace
  dashTab: 'overview',
  opportunities: [],
  focusedOpportunityId: null,
  filters: {
    q: '',
    category: 'all',
    year: '',
    mode: 'all',
    sort: 'recommended',
    beginner_only: false,
    urgent_only: false,
  },
  aiSessionId: getChatSessionId(),
  aiContextOppId: null,
};

const CATEGORY_META = [
  { name: 'Hackathon', label: 'Hackathons' },
  { name: 'Workshop', label: 'Workshops' },
  { name: 'Bootcamp', label: 'Bootcamps' },
  { name: 'Competition', label: 'Competitions' },
  { name: 'Internship', label: 'Internships' },
  { name: 'Research', label: 'Research' },
  { name: 'Volunteering', label: 'Volunteering' },
  { name: 'Seminar', label: 'Seminars' },
];

/* Small inline icon set (stroke icons, inherit currentColor). */
const ICONS = {
  pin: '<path d="M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21Z"/><circle cx="12" cy="9.5" r="2.5"/>',
  users: '<path d="M15 20v-1.5a3.5 3.5 0 0 0-3.5-3.5h-4A3.5 3.5 0 0 0 4 18.5V20"/><circle cx="9.5" cy="8" r="3.5"/><path d="M20 20v-1.5a3.5 3.5 0 0 0-2.6-3.4M15.5 4.6a3.5 3.5 0 0 1 0 6.8"/>',
  award: '<circle cx="12" cy="9" r="5.5"/><path d="M8.6 13.6 7.5 21l4.5-2.4 4.5 2.4-1.1-7.4"/>',
  star: '<path d="m12 3.5 2.6 5.3 5.9.9-4.3 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z"/>',
  bookmark: '<path d="M6.5 3.5h11v17l-5.5-3.8-5.5 3.8z"/>',
  check: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
  external: '<path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
  calendar: '<rect x="3.5" y="5" width="17" height="15.5" rx="2"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
  link: '<path d="M10 14a4.5 4.5 0 0 0 6.4 0l3-3a4.5 4.5 0 0 0-6.4-6.4l-1 1"/><path d="M14 10a4.5 4.5 0 0 0-6.4 0l-3 3a4.5 4.5 0 0 0 6.4 6.4l1-1"/>',
  chat: '<path d="M12 3.5a8.5 8.5 0 0 0-7.4 12.7L3.5 20.5l4.4-1.1A8.5 8.5 0 1 0 12 3.5Z"/>',
};

function icon(name, { filled = false } = {}) {
  return `<svg class="icon" viewBox="0 0 24 24" fill="${filled ? 'currentColor' : 'none'}" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ''}</svg>`;
}

/** Events and deadlines are in India time, whatever the visitor's device is set to. */
const IST = 'Asia/Kolkata';

/** "Closes soon" is the one thing the yellow highlight means. */
const SOON_DAYS = 5;

function isSoon(days) {
  return typeof days === 'number' && days >= 0 && days <= SOON_DAYS;
}

function deadlineText(days) {
  if (typeof days !== 'number') return '';
  if (days < 0) return 'Registration closed';
  if (days === 0) return 'Closes today';
  if (days === 1) return 'Closes tomorrow';
  return `${days} days left`;
}

function yearsText(years) {
  const ys = [...(years || [])].sort();
  if (!ys.length || ys.length === 4) return 'All years';
  const ord = (y) => ['1st', '2nd', '3rd', '4th'][y - 1] || `${y}th`;
  return ys.length === 1 ? `${ord(ys[0])} years` : `${ys.slice(0, -1).map(ord).join(', ')} and ${ord(ys[ys.length - 1])} years`;
}

/** The tear-off date tab on cards and the board (decorative: the date is also written out). */
function dateStub(iso, soon = false) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '<div class="date-stub" aria-hidden="true"></div>';
  const month = d.toLocaleDateString('en-IN', { month: 'short', timeZone: IST });
  const day = d.toLocaleDateString('en-IN', { day: 'numeric', timeZone: IST });
  return `<div class="date-stub ${soon ? 'is-soon' : ''}" aria-hidden="true"><span class="stub-month">${esc(month)}</span><span class="stub-day">${day}</span></div>`;
}

function emptyState(title, text, action = '') {
  return `<div class="empty-state"><strong>${esc(title)}</strong><p>${esc(text)}</p>${action}</div>`;
}

function esc(val) {
  return String(val ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

/** Only http(s) links are ever rendered as hrefs (blocks javascript:/data: URLs). */
function safeUrl(url) {
  try {
    const u = new URL(String(url || ''), window.location.origin);
    return u.protocol === 'http:' || u.protocol === 'https:' ? u.href : '';
  } catch {
    return '';
  }
}

/**
 * Accessible confirm / input dialog built on <dialog> (focus trap + Esc handled natively).
 * Resolves to true (confirm), the entered string (input), or null when cancelled.
 */
let uiDialogReturnTarget = null;

function uiDialog({ title, message = '', confirmLabel = 'OK', danger = false, input = null }) {
  const dlg = document.getElementById('app-dialog');
  const field = document.getElementById('app-dialog-field');
  const inputEl = document.getElementById('app-dialog-input');
  const okBtn = document.getElementById('app-dialog-ok');
  const cancelBtn = document.getElementById('app-dialog-cancel');
  const returnFocus = document.activeElement;
  uiDialogReturnTarget = returnFocus;

  document.getElementById('app-dialog-title').textContent = title;
  document.getElementById('app-dialog-message').textContent = message;
  okBtn.textContent = confirmLabel;
  okBtn.className = `btn btn-sm ${danger ? 'btn-danger' : 'btn-primary'}`;
  field.hidden = !input;
  if (input) {
    document.getElementById('app-dialog-input-label').textContent = input.label || '';
    inputEl.type = input.type || 'text';
    inputEl.value = input.value || '';
    inputEl.placeholder = input.placeholder || '';
    inputEl.maxLength = input.maxLength || 200;
    inputEl.required = Boolean(input.required);
  }

  // Resolve from the form's own submit/cancel events rather than the dialog 'close' event,
  // which is not dispatched reliably in every browser/embedding.
  const form = document.getElementById('app-dialog-form');
  return new Promise((resolve) => {
    let done = false;
    const finish = (value) => {
      if (done) return;
      done = true;
      form.removeEventListener('submit', onSubmit);
      dlg.removeEventListener('cancel', onEscape);
      dlg.removeEventListener('close', onClosedElsewhere);
      cancelBtn.removeEventListener('click', onCancelClick);
      if (dlg.open) dlg.close();
      returnFocus?.focus?.();
      setTimeout(() => { uiDialogReturnTarget = null; }, 0);
      resolve(value);
    };
    const onSubmit = (e) => {
      e.preventDefault();
      if (input?.required && !inputEl.value.trim()) {
        inputEl.focus();
        return;
      }
      finish(input ? inputEl.value.trim() : true);
    };
    const onEscape = (e) => {
      e.preventDefault();
      finish(null);
    };
    const onCancelClick = () => finish(null);
    const onClosedElsewhere = () => finish(null);
    form.addEventListener('submit', onSubmit);
    dlg.addEventListener('cancel', onEscape);
    dlg.addEventListener('close', onClosedElsewhere);
    cancelBtn.addEventListener('click', onCancelClick);
    dlg.showModal();
    (input ? inputEl : cancelBtn).focus();
  });
}

/**
 * Show a server/validation error on the form: the field named in the message (e.g.
 * "password: ...") gets aria-invalid + a described-by message and receives focus.
 */
function showFormError(form, err, fieldMap = {}) {
  form.querySelectorAll('[aria-invalid="true"]').forEach((el) => {
    el.removeAttribute('aria-invalid');
    el.removeAttribute('aria-describedby');
  });
  form.querySelectorAll('.field-error').forEach((el) => el.remove());

  const msg = err?.message || String(err);
  let firstInvalid = null;
  msg.split('; ').forEach((part) => {
    const m = part.match(/^([a-z_]+):\s*(.*)$/);
    const el = m && fieldMap[m[1]] ? document.getElementById(fieldMap[m[1]]) : null;
    if (!el) return;
    const errId = `${el.id}-error`;
    const note = document.createElement('div');
    note.className = 'field-error';
    note.id = errId;
    note.textContent = m[2];
    el.setAttribute('aria-invalid', 'true');
    el.setAttribute('aria-describedby', errId);
    el.insertAdjacentElement('afterend', note);
    firstInvalid = firstInvalid || el;
  });
  if (firstInvalid) firstInvalid.focus();
  showToast(msg.replace(/(^|; )[a-z_]+: /g, '$1'));
}

const STATUS_LABELS = {
  published: 'Live',
  archived: 'Closed',
  pending: 'Awaiting review',
  removed: 'Removed by admin',
};

function formatDate(iso) {
  if (!iso) return 'TBA';
  return new Date(iso).toLocaleDateString('en-IN', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    timeZone: IST,
  });
}

/** "8:05 pm IST", or nothing when the source gave only a date. */
function eventTime(opp, iso) {
  if (!opp.time_known || !iso) return '';
  return `${new Date(iso).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit', hour12: true, timeZone: IST })} IST`;
}

function formatWhen(opp, iso) {
  const time = eventTime(opp, iso);
  return time ? `${formatDate(iso)}, ${time}` : formatDate(iso);
}

function simpleMarkdown(text) {
  const safe = esc(text || '');
  return safe
    .replace(/^### (.+)$/gm, '<strong class="md-h">$1</strong>')
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/\*(.+?)\*/g, '<em>$1</em>')
    .replace(/^- (.+)$/gm, '<div class="md-li">$1</div>')
    .replace(/\n/g, '<br/>');
}

function showToast(msg) {
  const el = document.getElementById('toast');
  if (!el) return;
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.classList.remove('show'), 3200);
}

/* ==========================================================================
   Navigation & View Switching
   ========================================================================== */
function updateNavbar() {
  const navbar = document.getElementById('navbar');
  const navActions = document.getElementById('nav-actions');
  const mobileAuthSlot = document.getElementById('mobile-auth-slot');

  navbar.classList.toggle('scrolled', state.view === 'workspace' || window.scrollY > 8);

  if (state.user) {
    const dashLabel =
      state.user.role === 'admin'
        ? 'Admin console'
        : state.user.role === 'organiser'
          ? 'Club studio'
          : 'My dashboard';

    navActions.innerHTML = `
      <button class="btn btn-quiet btn-sm" id="nav-dash-btn">${esc(dashLabel)}</button>
      <button class="btn btn-outline-light btn-sm" id="nav-logout-btn">Sign out</button>
    `;
    mobileAuthSlot.innerHTML = `
      <button class="btn btn-primary" id="m-dash-btn" style="flex:1;">${esc(dashLabel)}</button>
      <button class="btn btn-outline-light" id="m-logout-btn" style="flex:1;">Sign out</button>
    `;

    document.getElementById('nav-dash-btn')?.addEventListener('click', () => openWorkspace());
    document.getElementById('nav-logout-btn')?.addEventListener('click', logoutUser);
    document.getElementById('m-dash-btn')?.addEventListener('click', () => {
      closeMobileDrawer();
      openWorkspace();
    });
    document.getElementById('m-logout-btn')?.addEventListener('click', () => {
      closeMobileDrawer();
      logoutUser();
    });
  } else {
    navActions.innerHTML = `
      <button class="btn btn-quiet btn-sm" id="nav-login-btn">Sign in</button>
      <button class="btn btn-primary btn-sm" id="nav-getstarted-btn">Create account</button>
    `;
    mobileAuthSlot.innerHTML = `
      <button class="btn btn-outline-light" id="mobile-login-btn" style="flex:1;">Sign in</button>
      <button class="btn btn-primary" id="mobile-getstarted-btn" style="flex:1;">Create account</button>
    `;
    document.getElementById('nav-login-btn')?.addEventListener('click', () => openAuthModal('login'));
    document.getElementById('nav-getstarted-btn')?.addEventListener('click', () => openAuthModal('register-student'));
    document.getElementById('mobile-login-btn')?.addEventListener('click', () => {
      closeMobileDrawer();
      openAuthModal('login');
    });
    document.getElementById('mobile-getstarted-btn')?.addEventListener('click', () => {
      closeMobileDrawer();
      openAuthModal('register-student');
    });
  }
}

function closeMobileDrawer() {
  document.getElementById('mobile-drawer')?.classList.remove('open');
  document.getElementById('hamburger-btn')?.setAttribute('aria-expanded', 'false');
}

const DASH_ROUTE = /^#\/dashboard(?:\/([a-z]+))?$/;
const STUDENT_TABS = ['overview', 'registrations', 'saved', 'deadlines', 'notifications', 'profile'];

function dashRoute() {
  return state.dashTab === 'overview' ? '#/dashboard' : `#/dashboard/${state.dashTab}`;
}

/** Only students have tabs; anything else in the address falls back to the first one. */
function validTab(tab) {
  return state.user?.role === 'student' && STUDENT_TABS.includes(tab) ? tab : 'overview';
}

function pushDashRoute() {
  if (window.location.hash !== dashRoute()) history.pushState(null, '', dashRoute());
}

const pageUrl = () => window.location.pathname + window.location.search;

/** Drop a dashboard address without leaving a Back entry (signing out, expired session). */
function clearDashRoute() {
  if (DASH_ROUTE.test(window.location.hash)) history.replaceState(null, '', pageUrl());
}

function showPublicView(scrollToId = null) {
  state.view = 'landing';
  if (DASH_ROUTE.test(window.location.hash)) history.pushState(null, '', pageUrl());
  document.getElementById('view-public').style.display = 'block';
  document.getElementById('view-workspace').style.display = 'none';
  updateNavbar();
  if (scrollToId) {
    setTimeout(() => {
      document.getElementById(scrollToId)?.scrollIntoView({ behavior: 'smooth' });
    }, 50);
  }
}

async function openWorkspace(tab = null, { fromRoute = false } = {}) {
  if (!state.user) {
    openAuthModal('login');
    return;
  }
  state.view = 'workspace';
  state.dashTab = validTab(tab);
  if (!fromRoute) pushDashRoute();

  document.getElementById('view-public').style.display = 'none';
  document.getElementById('view-workspace').style.display = 'block';
  updateNavbar();
  window.scrollTo({ top: 0, behavior: 'smooth' });

  if (state.user.role === 'student') await renderStudentDashboard();
  else if (state.user.role === 'organiser') await renderOrganiserDashboard();
  else await renderAdminDashboard();
}

function logoutUser() {
  clearSession();
  state.user = null;
  state.aiSessionId = getChatSessionId();
  state.aiContextOppId = null;
  clearDashRoute();
  showPublicView('landing');
  loadOpportunities();
  loadChatHistory();
  showToast('Signed out.');
}

/* ==========================================================================
   Opportunity Cards & Explorer
   ========================================================================== */
function saveButton(opp) {
  const saved = Boolean(opp.is_saved);
  return `<button type="button" class="icon-btn js-save-opp ${saved ? 'saved' : ''}" data-id="${opp.id}" aria-pressed="${saved}" aria-label="Save ${esc(opp.title)}">${icon('bookmark', { filled: saved })}</button>`;
}

function hostOf(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, '');
  } catch {
    return 'their site';
  }
}

function deadlineNote(opp) {
  if (isSoon(opp.days_left)) return `<span class="mark-soon">${deadlineText(opp.days_left)}</span>`;
  if (typeof opp.days_left === 'number' && opp.days_left < 0) return 'Registration closed';
  return `Register by ${formatDate(opp.deadline)}`;
}

function renderOpportunityCard(opp) {
  const soon = isSoon(opp.days_left);
  const where = opp.mode === 'Online' ? 'Online' : opp.venue;
  const seats = opp.max_participants ? ` of ${opp.max_participants}` : '';
  const match = state.user?.role === 'student' && typeof opp.match_percent === 'number'
    ? `<span class="badge badge-match" title="How well this fits your profile">${opp.match_percent}% match</span>`
    : '';

  return `
    <article class="opp-card" data-opp-id="${opp.id}">
      ${dateStub(opp.deadline, soon)}
      <div class="opp-body">
        <div class="opp-club">
          <span>${esc(opp.club_name)}</span>
          <span class="badge">${esc(opp.category)}</span>
          ${opp.beginner_friendly ? '<span class="badge badge-green">Beginner friendly</span>' : ''}
        </div>
        <h3 class="opp-title"><button type="button" class="opp-open js-view-opp" data-id="${opp.id}">${esc(opp.title)}</button></h3>
        <p class="opp-desc">${esc(opp.description)}</p>
        <div class="opp-meta">
          <span>${icon('calendar')}${formatWhen(opp, opp.event_date)}</span>
          <span>${icon('pin')}${esc(where)}</span>
          ${opp.is_external
            ? `<span>${icon('external')}Register on the organiser's site</span>`
            : `<span>${icon('users')}${opp.registrations_count || 0}${seats} registered</span>`}
          ${opp.feedback_count > 0 ? `<span>${icon('star')}${opp.avg_rating} from ${opp.feedback_count} review${opp.feedback_count === 1 ? '' : 's'}</span>` : ''}
        </div>
        <div class="opp-foot">
          <span class="deadline-note">${deadlineNote(opp)}</span>
          <span class="opp-foot-right">
            ${opp.is_registered ? `<span class="badge badge-green">${icon('check')}Registered</span>` : ''}
            ${match}
            ${saveButton(opp)}
          </span>
        </div>
      </div>
    </article>
  `;
}

function attachCardEvents(container) {
  container.querySelectorAll('.js-view-opp').forEach((btn) => {
    btn.addEventListener('click', () => openOpportunityModal(Number(btn.dataset.id)));
  });
  container.querySelectorAll('.js-save-opp').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const id = Number(btn.dataset.id);
      if (!state.user || state.user.role !== 'student') {
        showToast('Sign in as a student to save opportunities.');
        openAuthModal('login');
        return;
      }
      const wasSaved = btn.classList.contains('saved');
      try {
        await apiRequest(`/api/opportunities/${id}/save`, { method: wasSaved ? 'DELETE' : 'POST' });
        // Keep every copy of this card (board, featured, results) in step.
        document.querySelectorAll(`.js-save-opp[data-id="${id}"]`).forEach((b) => {
          b.classList.toggle('saved', !wasSaved);
          b.setAttribute('aria-pressed', String(!wasSaved));
          b.innerHTML = icon('bookmark', { filled: !wasSaved });
        });
        showToast(wasSaved ? 'Removed from saved.' : 'Saved. You can find it under Saved in your dashboard.');
      } catch (err) {
        showToast(err.message);
      }
    });
  });
}

function applyCategory(cat) {
  state.filters.category = cat;
  document.getElementById('filter-category').value = cat;
  loadOpportunities();
  document.getElementById('explore-section')?.scrollIntoView({ behavior: 'smooth' });
}

async function loadStatsAndCategories() {
  try {
    const stats = await apiRequest('/api/opportunities/stats');
    document.getElementById('stat-opps').textContent = stats.active_opportunities;
    document.getElementById('stat-clubs').textContent = stats.verified_clubs;
    document.getElementById('stat-urgent').textContent = stats.urgent_deadlines;

    const catGrid = document.getElementById('category-grid');
    catGrid.innerHTML = CATEGORY_META
      .filter((cat) => (stats.categories?.[cat.name] || 0) > 0)
      .map((cat) => `<button type="button" class="toggle-chip js-cat-filter" data-cat="${esc(cat.name)}">${esc(cat.label)} <span class="chip-count">${stats.categories[cat.name]}</span></button>`)
      .join('');
    catGrid.querySelectorAll('.js-cat-filter').forEach((btn) => {
      btn.addEventListener('click', () => applyCategory(btn.dataset.cat));
    });
  } catch (err) {
    console.error(err);
  }
}

async function loadClosingBoard() {
  const list = document.getElementById('board-list');
  if (!list) return;
  try {
    const data = await apiRequest('/api/opportunities?sort=deadline');
    const items = (data.items || []).filter((o) => o.days_left >= 0).slice(0, 6);
    if (!items.length) {
      list.innerHTML = '<li class="board-empty">Nothing is closing soon. New listings show up here as clubs post them.</li>';
      return;
    }
    list.innerHTML = items.map((o) => `
      <li class="board-row">
        <button type="button" class="js-view-opp" data-id="${o.id}">
          ${dateStub(o.deadline, isSoon(o.days_left))}
          <span style="min-width:0;"><strong>${esc(o.title)}</strong><span class="board-club">${esc(o.club_name)}</span></span>
          <span class="board-left">${isSoon(o.days_left) ? `<span class="mark-soon">${deadlineText(o.days_left)}</span>` : deadlineText(o.days_left)}</span>
        </button>
      </li>
    `).join('');
    attachCardEvents(list);
    // The page's one orchestrated moment: rows arrive in deadline order, on first load only.
    if (!loadClosingBoard.done) {
      loadClosingBoard.done = true;
      list.classList.add('animate');
      setTimeout(() => list.classList.remove('animate'), 1200);
    }
  } catch {
    list.innerHTML = '<li class="board-empty">Deadlines could not be loaded. Refresh the page to try again.</li>';
  }
}

let latestSearch = 0;

async function loadOpportunities() {
  const search = ++latestSearch;
  const params = new URLSearchParams();
  if (state.filters.q) params.set('q', state.filters.q);
  if (state.filters.category !== 'all') params.set('category', state.filters.category);
  if (state.filters.year) params.set('year', state.filters.year);
  if (state.filters.mode !== 'all') params.set('mode', state.filters.mode);
  if (state.filters.beginner_only) params.set('beginner_only', 'true');
  if (state.filters.urgent_only) params.set('urgent_only', 'true');
  params.set('sort', state.filters.sort);

  try {
    const data = await apiRequest(`/api/opportunities?${params.toString()}`);
    if (search !== latestSearch) return; // a newer search has started; its results win
    state.opportunities = data.items || [];

    const exploreGrid = document.getElementById('explore-opp-grid');
    const countEl = document.getElementById('explore-count');
    const n = state.opportunities.length;
    countEl.textContent = n === 0
      ? 'No matches'
      : data.total > n
        ? `Showing ${n} of ${data.total} opportunities`
        : `${n} opportunit${n === 1 ? 'y' : 'ies'}`;

    if (n === 0) {
      exploreGrid.innerHTML = `<div style="grid-column:1/-1;">${emptyState(
        'Nothing matches these filters',
        'Clear a filter or two, or ask the assistant what is coming up for your year.',
        '<button type="button" class="btn btn-primary btn-sm" id="empty-reset-btn">Clear filters</button>'
      )}</div>`;
      document.getElementById('empty-reset-btn')?.addEventListener('click', resetFilters);
    } else {
      exploreGrid.innerHTML = state.opportunities.map(renderOpportunityCard).join('');
      attachCardEvents(exploreGrid);
    }

    const featuredData = await apiRequest('/api/opportunities?featured_only=true&sort=recommended');
    if (search !== latestSearch) return;
    const featured = (featuredData.items || []).slice(0, 3);
    document.getElementById('featured-section').hidden = featured.length === 0;
    const featGrid = document.getElementById('featured-opp-grid');
    featGrid.innerHTML = featured.map(renderOpportunityCard).join('');
    attachCardEvents(featGrid);
  } catch (err) {
    if (search !== latestSearch) return;
    console.error('Failed loading opportunities', err);
    document.getElementById('explore-count').textContent = 'Could not load opportunities';
    document.getElementById('explore-opp-grid').innerHTML = `<div style="grid-column:1/-1;">${emptyState(
      'Opportunities could not be loaded',
      err.message,
      '<button type="button" class="btn btn-primary btn-sm" id="explore-retry-btn">Try again</button>'
    )}</div>`;
    document.getElementById('explore-retry-btn').addEventListener('click', loadOpportunities);
  }
  loadClosingBoard();
}

function setToggle(id, on) {
  const el = document.getElementById(id);
  el.classList.toggle('active', on);
  el.setAttribute('aria-pressed', String(on));
}

function resetFilters() {
  state.filters = {
    q: '',
    category: 'all',
    year: '',
    mode: 'all',
    sort: 'recommended',
    beginner_only: false,
    urgent_only: false,
  };
  document.getElementById('filter-q').value = '';
  document.getElementById('hero-q').value = '';
  document.getElementById('filter-category').value = 'all';
  document.getElementById('filter-year').value = '';
  document.getElementById('filter-mode').value = 'all';
  document.getElementById('filter-sort').value = 'recommended';
  setToggle('chip-beginner', false);
  setToggle('chip-urgent', false);
  loadOpportunities();
}

/* ==========================================================================
   Opportunity Detail Modal (Prep Roadmap + Teammates + ICS + AI Explain)
   ========================================================================== */
let modalReturnFocus = null;

function openModal(html, label = 'Details') {
  const backdrop = document.getElementById('modal-backdrop');
  const panel = document.getElementById('modal-panel');
  if (!backdrop.classList.contains('open')) modalReturnFocus = document.activeElement;
  panel.innerHTML = html;
  panel.setAttribute('aria-label', label);
  backdrop.classList.add('open');
  // Keep focus inside the dialog: the first heading-adjacent control, else the panel.
  const focusTarget = panel.querySelector('[data-autofocus]') || panel;
  focusTarget.focus({ preventScroll: true });
}

function hideModal() {
  state.focusedOpportunityId = null;
  document.getElementById('modal-backdrop').classList.remove('open');
  const target = modalReturnFocus;
  modalReturnFocus = null;
  if (target && document.body.contains(target)) target.focus({ preventScroll: true });
}

const OPP_ROUTE = /^#\/opportunity\/(\d+)$/;

function closeModal() {
  hideModal();
  // Closing an event view removes its deep link from the address bar.
  if (OPP_ROUTE.test(window.location.hash)) {
    if (state.routePushed) {
      state.routePushed = false;
      history.back();
    } else {
      history.replaceState(null, '', state.view === 'workspace' ? dashRoute() : pageUrl());
    }
  }
}

/** Hash routing so events and dashboard tabs have URLs that survive a refresh and Back/Forward. */
function applyRoute() {
  const m = window.location.hash.match(OPP_ROUTE);
  if (m) {
    openOpportunityModal(Number(m[1]), 'overview', { fromRoute: true });
    return;
  }
  if (state.focusedOpportunityId) hideModal();
  const dash = window.location.hash.match(DASH_ROUTE);
  if (dash) {
    const tab = validTab(dash[1]);
    if (state.view !== 'workspace' || state.dashTab !== tab) openWorkspace(tab, { fromRoute: true });
  } else if (state.view === 'workspace') {
    showPublicView();
  }
}

async function openOpportunityModal(oppId, modalTab = 'overview', { fromRoute = false } = {}) {
  try {
    const opp = await apiRequest(`/api/opportunities/${oppId}`);
    state.focusedOpportunityId = opp.id;
    const route = `#/opportunity/${opp.id}`;
    if (!fromRoute && window.location.hash !== route) {
      history.pushState(null, '', route);
      state.routePushed = true;
    }

    const roadmap = opp.prep_roadmap || { steps: [], missing_skills: [] };
    const teammates = opp.teammate_posts || [];
    const feedbacks = opp.feedbacks || [];
    const discussions = opp.discussions || [];
    const aiSum = opp.discussion_ai_summary || { summary: '', key_points: [], sentiment: '', engine: '' };
    const soon = opp.registration_open && isSoon(opp.days_left);
    const seatsLeft = opp.max_participants ? Math.max(0, opp.max_participants - (opp.registrations_count || 0)) : null;

    const reasonsHtml = (opp.match_reasons || []).map((r) => `<li>${esc(r)}</li>`).join('');
    const starsStr = (rating) => '★'.repeat(rating) + '☆'.repeat(5 - rating);
    const who = (p) => (p.user_role === 'organiser' ? 'Organiser' : `Year ${p.year_of_study}, ${esc(p.department)}`);

    const outsideUrl = opp.is_external ? safeUrl(opp.external_url) : '';
    const registerControl = opp.is_external
      ? (!opp.registration_open
        ? '<button class="btn" disabled>Registration closed</button>'
        : outsideUrl
          ? `<a class="btn btn-primary" href="${esc(outsideUrl)}" target="_blank" rel="noopener noreferrer">${icon('external')}Register on ${esc(hostOf(outsideUrl))}<span class="sr-only"> (opens in a new tab)</span></a>`
          : '')
      : opp.is_registered
      ? `<span class="badge badge-green">${icon('check')}You're registered</span><button class="btn btn-outline-light" id="modal-cancel-reg">Cancel registration</button>`
      : !opp.registration_open
        ? '<button class="btn" disabled>Registration closed</button>'
        : opp.is_full
          ? '<button class="btn" disabled>No seats left</button>'
          : '<button class="btn btn-primary" id="modal-reg-btn">Register</button>';

    openModal(`
      <div class="detail-head">
        <div>
          <div class="detail-kicker">
            <span>${esc(opp.club_name)}</span>
            <span class="badge">${esc(opp.category)}</span>
            <span class="badge">${esc(opp.difficulty)}</span>
            ${opp.beginner_friendly ? '<span class="badge badge-green">Beginner friendly</span>' : ''}
            ${state.user?.role === 'student' ? `<span class="badge badge-match">${opp.match_percent}% match</span>` : ''}
          </div>
          <h2 class="detail-title" id="opp-modal-title">${esc(opp.title)}</h2>
        </div>
        <button class="icon-btn" id="modal-close-x" aria-label="Close" data-autofocus>&times;</button>
      </div>
      ${opp.status !== 'published' ? `<div class="notice-banner">Only you can see this listing. Status: <strong>${esc(STATUS_LABELS[opp.status] || opp.status)}</strong>.</div>` : ''}

      <dl class="fact-grid">
        <div class="fact ${soon ? 'is-soon' : ''}"><dt>Register by</dt><dd>${formatWhen(opp, opp.deadline)}<span class="small" style="display:block; font-weight:400;">${opp.registration_open ? deadlineText(opp.days_left) : 'Closed'}</span></dd></div>
        <div class="fact"><dt>${opp.time_known ? 'Starts' : 'Event date'}</dt><dd>${formatWhen(opp, opp.event_date)}</dd></div>
        <div class="fact"><dt>Where</dt><dd>${esc(opp.venue)}<span class="small" style="display:block; font-weight:400;">${esc(opp.mode === 'Offline' ? (opp.is_external ? 'In person' : 'On campus') : opp.mode)}</span></dd></div>
        <div class="fact"><dt>Open to</dt><dd>${opp.is_external ? "See the organiser's rules" : yearsText(opp.eligible_years)}</dd></div>
        <div class="fact"><dt>Fee</dt><dd>${esc(opp.fee || 'Free')}</dd></div>
        ${opp.is_external
          ? `<div class="fact"><dt>Listed from</dt><dd>${esc(outsideUrl ? hostOf(outsideUrl) : opp.club_name)}</dd></div>`
          : `<div class="fact"><dt>Activity points</dt><dd>${opp.activity_points || 0}</dd></div>`}
      </dl>

      ${opp.is_external
        ? `<div class="seats-line">Run by ${esc(opp.club_name)}, not an RVCE club. Dates come from their site; check there before you plan around them.</div>`
        : `<div class="seats-line">${opp.registrations_count || 0} registered${seatsLeft !== null ? `, ${seatsLeft} of ${opp.max_participants} seats left` : ''}</div>`}
      <div class="detail-actions" style="border-top:none; margin-top:0; padding-top:8px;">
        ${registerControl}
        ${opp.status === 'published' ? `<a class="btn btn-outline-light" href="/api/opportunities/${opp.id}/ics" download>${icon('calendar')}Add to calendar</a>` : ''}
        <button class="btn btn-outline-light" id="modal-ask-ai">${icon('chat')}Ask the assistant</button>
        <button class="btn btn-quiet" id="modal-copy-link">${icon('link')}Copy link</button>
        ${!opp.is_external && safeUrl(opp.registration_link) ? `<a class="btn btn-quiet" href="${esc(safeUrl(opp.registration_link))}" target="_blank" rel="noopener noreferrer">${icon('external')}Club's page<span class="sr-only"> (opens in a new tab)</span></a>` : ''}
      </div>

      <div class="dash-tabs" style="margin:22px 0 18px;">
        <button class="dash-tab ${modalTab === 'overview' ? 'active' : ''}" data-mtab="overview">Details</button>
        <button class="dash-tab ${modalTab === 'discussion' ? 'active' : ''}" data-mtab="discussion">Questions (${discussions.length})</button>
        ${opp.is_external ? '' : `<button class="dash-tab ${modalTab === 'feedback' ? 'active' : ''}" data-mtab="feedback">Reviews (${feedbacks.length})</button>`}
        <button class="dash-tab ${modalTab === 'teammates' ? 'active' : ''}" data-mtab="teammates">Find teammates (${teammates.length})</button>
      </div>

      <div id="modal-tab-overview" style="display:${modalTab === 'overview' ? 'block' : 'none'};">
        <div class="detail-block"><h3>About this event</h3><p>${esc(opp.description)}</p></div>
        <div class="detail-block"><h3>Who can join</h3><p>${esc(opp.eligibility)}</p></div>
        ${(opp.required_skills || []).length ? `<div class="detail-block"><h3>Skills you'll use</h3><div class="skill-tags">${opp.required_skills.map((s) => `<span class="skill-tag">${esc(s)}</span>`).join('')}</div></div>` : ''}
        ${reasonsHtml ? `
          <div class="fit-panel">
            <h3>${state.user?.role === 'student' ? 'How this fits you' : 'At a glance'}</h3>
            <ul>${reasonsHtml}</ul>
            ${roadmap.steps.length ? `<div class="fit-plan"><h3>How to prepare</h3><ol>${roadmap.steps.map((s) => `<li>${esc(s)}</li>`).join('')}</ol></div>` : ''}
          </div>
        ` : ''}
      </div>

      <div id="modal-tab-discussion" style="display:${modalTab === 'discussion' ? 'block' : 'none'};">
        ${discussions.length ? `
        <section class="summary-panel">
          <div class="summary-panel-head">
            <h3>Summary so far</h3>
            <span style="display:flex; gap:8px; align-items:center;">
              ${aiSum.sentiment ? `<span class="badge">${esc(aiSum.sentiment)}</span>` : ''}
              <button type="button" class="btn btn-quiet btn-sm" id="refresh-disc-summary-btn">Refresh</button>
            </span>
          </div>
          <p id="disc-ai-summary-text" class="small" style="margin:0 0 6px;">${esc(aiSum.summary)}</p>
          <ul id="disc-ai-summary-points" class="small muted" style="margin:0 0 0 18px; padding:0;">
            ${(aiSum.key_points || []).map((kp) => `<li>${esc(kp)}</li>`).join('')}
          </ul>
        </section>` : ''}

        <div class="thread">
          ${discussions.length
            ? discussions.map((d) => `
              <div class="post ${d.user_role === 'organiser' ? 'is-organiser' : ''} ${d.parent_id ? 'is-reply' : ''}">
                <div class="post-head">
                  <span><strong>${esc(d.user_name)}</strong> <span class="badge ${d.user_role === 'organiser' ? 'badge-green' : ''}">${who(d)}</span></span>
                  <span class="post-when">${formatDate(d.created_at)}${d.can_delete ? `<button type="button" class="mini-action js-del-disc" data-id="${d.id}" aria-label="Delete message from ${esc(d.user_name)}">Delete</button>` : ''}</span>
                </div>
                <div class="post-body">${esc(d.message)}</div>
              </div>
            `).join('')
            : emptyState('No questions yet', 'Ask about teams, prerequisites or the venue. The organisers see every question.')}
        </div>

        ${state.user ? `
          <form id="discussion-post-form" class="inline-form">
            <label class="sr-only" for="disc-msg-input">Your question or message</label>
            <input type="text" id="disc-msg-input" class="input-ctrl" minlength="2" maxlength="1000" placeholder="Ask a question or share an update" required />
            <button type="submit" class="btn btn-primary">Post</button>
          </form>
        ` : '<button type="button" class="btn btn-outline-light" id="disc-login-prompt">Sign in to ask a question</button>'}
      </div>

      <div id="modal-tab-feedback" style="display:${modalTab === 'feedback' ? 'block' : 'none'};">
        <div class="rating-summary">
          <div>
            <div class="rating-num">${opp.avg_rating ? `${opp.avg_rating}<span class="small muted" style="font-weight:400;"> out of 5</span>` : 'No ratings yet'}</div>
            <div class="small muted">${feedbacks.length} review${feedbacks.length === 1 ? '' : 's'} from registered students</div>
          </div>
        </div>

        ${state.user?.role === 'student' && !opp.is_registered ? '<p class="small muted">Register for this event to rate and review it.</p>' : ''}
        ${state.user?.role === 'student' && opp.is_registered && !opp.event_started ? '<p class="small muted">You can review this event once it has started.</p>' : ''}
        ${state.user?.role === 'student' && opp.is_registered && opp.event_started ? `
          <form id="feedback-form" class="compose">
            <div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:10px; flex-wrap:wrap; gap:8px;">
              <h3 style="font-size:1rem;">Your review</h3>
              <div id="star-picker" role="group" aria-label="Rating" style="display:flex; gap:2px;">
                ${[1, 2, 3, 4, 5].map((n) => `<button type="button" class="star-btn" data-star="${n}" aria-label="${n} star${n > 1 ? 's' : ''}" aria-pressed="${n === 5}">★</button>`).join('')}
              </div>
              <input type="hidden" id="fb-rating-val" value="5" />
            </div>
            <div class="inline-form">
              <label class="sr-only" for="fb-comment-input">Your review</label>
              <input type="text" id="fb-comment-input" class="input-ctrl" minlength="3" maxlength="1000" placeholder="How were the mentors, difficulty and organisation?" required />
              <button type="submit" class="btn btn-primary">Post review</button>
            </div>
          </form>
        ` : (!state.user || state.user.role !== 'student' ? '<p class="small muted">Students who registered can rate and review this event.</p>' : '')}

        <div class="thread">
          ${feedbacks.length
            ? feedbacks.map((f) => `
              <div class="post">
                <div class="post-head">
                  <span><strong>${esc(f.user_name)}</strong> <span class="badge">Year ${f.year_of_study}, ${esc(f.department)}</span></span>
                  <span class="post-when">
                    <span class="stars" role="img" aria-label="${f.rating} out of 5 stars">${starsStr(f.rating)}</span>
                    ${f.can_delete ? `<button type="button" class="mini-action js-del-fb" data-id="${f.id}" aria-label="Delete review by ${esc(f.user_name)}">Delete</button>` : ''}
                  </span>
                </div>
                <div class="post-body"><p>${esc(f.comment)}</p></div>
              </div>
            `).join('')
            : emptyState('No reviews yet', 'Reviews appear here after students who attended share how it went.')}
        </div>
      </div>

      <div id="modal-tab-teammates" style="display:${modalTab === 'teammates' ? 'block' : 'none'};">
        <div class="thread">
          ${teammates.length
            ? teammates.map((t) => `
              <div class="post">
                <div class="post-head">
                  <span><strong>${esc(t.student_name)}</strong> <span class="badge">Year ${t.year_of_study}, ${esc(t.department)}</span></span>
                  ${t.can_delete ? `<button type="button" class="mini-action js-del-tm" data-id="${t.id}" aria-label="Delete teammate post by ${esc(t.student_name)}">Delete</button>` : ''}
                </div>
                <div class="post-body">
                  <p>${esc(t.message)}</p>
                  <p class="small muted" style="margin-top:4px;">Looking for: ${esc((t.looking_for_skills || []).join(', ') || 'anyone')}</p>
                </div>
              </div>
            `).join('')
            : emptyState('No one is looking yet', 'Post what your team needs and other students can reach out in the questions tab.')}
        </div>
        ${state.user?.role === 'student' ? `
          <form id="teammate-post-form" class="inline-form">
            <label class="sr-only" for="tm-skills">Skills you need</label>
            <input type="text" id="tm-skills" class="input-ctrl" placeholder="Skills you need, e.g. UI design, Python" />
            <label class="sr-only" for="tm-msg">About you and your team</label>
            <input type="text" id="tm-msg" class="input-ctrl" style="flex:2;" minlength="5" maxlength="500" placeholder="About you and your team" required />
            <button class="btn btn-primary" type="submit">Post</button>
          </form>
        ` : ''}
      </div>
    `, `Opportunity: ${opp.title}`);

    document.getElementById('modal-close-x')?.addEventListener('click', closeModal);

    document.getElementById('modal-copy-link')?.addEventListener('click', async () => {
      const link = `${window.location.origin}${window.location.pathname}#/opportunity/${opp.id}`;
      try {
        await navigator.clipboard.writeText(link);
        showToast('Link copied to clipboard.');
      } catch {
        await uiDialog({ title: 'Share this opportunity', message: link, confirmLabel: 'Done' });
      }
    });

    const bindDelete = (selector, pathFor, what, tab) => {
      document.querySelectorAll(selector).forEach((btn) => {
        btn.addEventListener('click', async () => {
          const ok = await uiDialog({ title: `Delete ${what}?`, message: 'This cannot be undone.', confirmLabel: 'Delete', danger: true });
          if (!ok) return;
          try {
            await apiRequest(pathFor(btn.dataset.id), { method: 'DELETE' });
            showToast(`Deleted ${what}.`);
            openOpportunityModal(opp.id, tab, { fromRoute: true });
          } catch (err) {
            showToast(err.message);
          }
        });
      });
    };
    bindDelete('.js-del-disc', (id) => `/api/opportunities/${opp.id}/discussions/${id}`, 'message', 'discussion');
    bindDelete('.js-del-fb', (id) => `/api/opportunities/${opp.id}/feedback/${id}`, 'review', 'feedback');
    bindDelete('.js-del-tm', (id) => `/api/opportunities/${opp.id}/teammates/${id}`, 'teammate post', 'teammates');
    document.querySelectorAll('[data-mtab]').forEach((tabBtn) => {
      tabBtn.addEventListener('click', () => openOpportunityModal(opp.id, tabBtn.dataset.mtab, { fromRoute: true }));
    });

    document.getElementById('modal-ask-ai')?.addEventListener('click', () => {
      state.aiContextOppId = opp.id;
      const chip = document.getElementById('ai-context-chip');
      chip.textContent = `Asking about ${opp.title.length > 24 ? `${opp.title.slice(0, 24)}…` : opp.title} (clear)`;
      chip.setAttribute('aria-label', `Clear event context (${opp.title})`);
      chip.hidden = false;
      closeModal();
      openAIDrawer();
      sendAIMessage('Explain the eligibility requirements of this opportunity.');
    });

    document.getElementById('refresh-disc-summary-btn')?.addEventListener('click', async () => {
      try {
        const res = await apiRequest(`/api/opportunities/${opp.id}/discussions/summary`);
        document.getElementById('disc-ai-summary-text').textContent = res.summary;
        document.getElementById('disc-ai-summary-points').innerHTML = (res.key_points || [])
          .map((kp) => `<li style="margin-bottom:3px;">${esc(kp)}</li>`)
          .join('');
        showToast('Summary refreshed.');
      } catch (err) {
        showToast(err.message);
      }
    });

    document.getElementById('discussion-post-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const message = document.getElementById('disc-msg-input').value.trim();
      if (!message) return;
      try {
        await apiRequest(`/api/opportunities/${opp.id}/discussions`, {
          method: 'POST',
          body: JSON.stringify({ message }),
        });
        showToast('Posted.');
        openOpportunityModal(opp.id, 'discussion', { fromRoute: true });
      } catch (err) {
        showToast(err.message);
      }
    });

    document.getElementById('disc-login-prompt')?.addEventListener('click', () => {
      closeModal();
      openAuthModal('login');
    });

    // Interactive Star Picker for Feedback
    const starBtns = document.querySelectorAll('#star-picker .star-btn');
    starBtns.forEach((btn) => {
      btn.addEventListener('click', () => {
        const val = Number(btn.dataset.star);
        document.getElementById('fb-rating-val').value = String(val);
        starBtns.forEach((sb) => {
          sb.dataset.off = String(Number(sb.dataset.star) > val);
          sb.setAttribute('aria-pressed', String(Number(sb.dataset.star) === val));
        });
      });
    });

    document.getElementById('feedback-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const rating = Number(document.getElementById('fb-rating-val').value) || 5;
      const comment = document.getElementById('fb-comment-input').value.trim();
      try {
        await apiRequest(`/api/opportunities/${opp.id}/feedback`, {
          method: 'POST',
          body: JSON.stringify({ rating, comment }),
        });
        showToast('Review posted.');
        await openOpportunityModal(opp.id, 'feedback', { fromRoute: true });
        loadOpportunities();
      } catch (err) {
        showToast(err.message);
      }
    });

    document.getElementById('modal-reg-btn')?.addEventListener('click', async () => {
      if (!state.user || state.user.role !== 'student') {
        closeModal();
        openAuthModal('login');
        showToast('Please sign in with a Student account to register.');
        return;
      }
      const teamName = await uiDialog({
        title: `Register for ${opp.title}`,
        message: 'Registering as a team? Add your team name, or leave it blank to register solo.',
        confirmLabel: 'Register',
        input: { label: 'Team name (optional)', placeholder: 'e.g. Byte Busters', maxLength: 120 },
      });
      if (teamName === null) return;
      try {
        await apiRequest(`/api/opportunities/${opp.id}/register`, {
          method: 'POST',
          body: JSON.stringify({ team_name: teamName, notes: '' }),
        });
        showToast(`You're registered for ${opp.title}.`);
        await openOpportunityModal(opp.id, 'overview', { fromRoute: true });
        loadOpportunities();
      } catch (err) {
        showToast(err.message);
      }
    });

    document.getElementById('modal-cancel-reg')?.addEventListener('click', async () => {
      const ok = await uiDialog({ title: 'Cancel your registration?', message: 'Your seat may go to someone else.', confirmLabel: 'Cancel registration', danger: true });
      if (!ok) return;
      try {
        await apiRequest(`/api/opportunities/${opp.id}/register`, { method: 'DELETE' });
        showToast('Registration cancelled.');
        await openOpportunityModal(opp.id, 'overview', { fromRoute: true });
        loadOpportunities();
      } catch (err) {
        showToast(err.message);
      }
    });

    document.getElementById('teammate-post-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const skills = document.getElementById('tm-skills').value.split(',').map((s) => s.trim()).filter(Boolean);
      const message = document.getElementById('tm-msg').value.trim();
      try {
        await apiRequest(`/api/opportunities/${opp.id}/teammates`, {
          method: 'POST',
          body: JSON.stringify({ looking_for_skills: skills, message }),
        });
        showToast('Posted.');
        openOpportunityModal(opp.id, 'teammates', { fromRoute: true });
      } catch (err) {
        showToast(err.message);
      }
    });
  } catch (err) {
    showToast(err.status === 404 ? 'That opportunity is no longer available.' : err.message);
    if (fromRoute) closeModal();
  }
}

/* ==========================================================================
   Authentication Modal (Login, Student Register, Organiser Register, Demo Logins)
   ========================================================================== */
async function openAuthModal(mode = 'login') {
  let demoData = { students: [], organisers: [], admin: [] };
  try {
    demoData = await apiRequest('/api/auth/demo-accounts');
  } catch {}

  const demoGroups = [
    ['Students', demoData.students],
    ['Clubs', demoData.organisers],
    ['Admin', demoData.admin],
  ].filter(([, list]) => list && list.length);
  const demoButtonsHtml = demoGroups.map(([group, list]) => list.map((d) =>
    `<button type="button" class="toggle-chip js-demo-login" data-email="${esc(d.email)}" data-pass="${esc(d.password)}"><span class="chip-count">${esc(group === 'Students' ? 'Student' : group === 'Clubs' ? 'Club' : 'Admin')}</span> ${esc(d.label)}</button>`
  ).join('')).join('');

  const heading = mode === 'login' ? 'Sign in' : mode === 'register-student' ? 'Create a student account' : 'Register your club';
  openModal(`
    <div class="detail-head" style="margin-bottom:18px;">
      <h2 class="detail-title" style="font-size:1.6rem;">${heading}</h2>
      <button class="icon-btn" id="auth-close-x" aria-label="Close" data-autofocus>&times;</button>
    </div>

    <div class="dash-tabs" style="margin-bottom:20px;">
      <button class="dash-tab ${mode === 'login' ? 'active' : ''}" data-auth-tab="login">Sign in</button>
      <button class="dash-tab ${mode === 'register-student' ? 'active' : ''}" data-auth-tab="register-student">Student account</button>
      <button class="dash-tab ${mode === 'register-organiser' ? 'active' : ''}" data-auth-tab="register-organiser">Club account</button>
    </div>

    <div id="auth-form-container"></div>

    ${demoButtonsHtml ? `
    <div class="demo-logins">
      <h3>Try a demo account</h3>
      <p>Demo mode is on, so these sample accounts sign in with one click.</p>
      <div class="chips">${demoButtonsHtml}</div>
    </div>` : ''}
  `, 'Sign in or create an account');

  document.getElementById('auth-close-x')?.addEventListener('click', closeModal);
  document.querySelectorAll('[data-auth-tab]').forEach((tab) => {
    tab.addEventListener('click', () => openAuthModal(tab.dataset.authTab));
  });

  document.querySelectorAll('.js-demo-login').forEach((btn) => {
    btn.addEventListener('click', async () => {
      await performLogin(btn.dataset.email, btn.dataset.pass);
    });
  });

  const container = document.getElementById('auth-form-container');
  if (mode === 'login') {
    container.innerHTML = `
      <form id="login-form" style="display:flex; flex-direction:column; gap:14px;">
        <label class="field">Email<input type="email" id="login-email" class="input-ctrl" autocomplete="username" placeholder="name.cs26@rvce.edu.in" required /></label>
        <label class="field">Password<input type="password" id="login-password" class="input-ctrl" autocomplete="current-password" required /></label>
        <button type="submit" class="btn btn-primary">Sign in</button>
        <p class="small muted" style="margin:0;">Forgot your password? Ask a platform admin to reset it.</p>
      </form>
    `;
    document.getElementById('login-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      await performLogin(
        document.getElementById('login-email').value,
        document.getElementById('login-password').value,
        e.target
      );
    });
  } else if (mode === 'register-student') {
    container.innerHTML = `
      <form id="reg-student-form" class="auth-grid">
        <label class="field">Full name<input type="text" id="rs-name" class="input-ctrl" autocomplete="name" minlength="2" maxlength="120" required /></label>
        <label class="field">College email<input type="email" id="rs-email" class="input-ctrl" autocomplete="email" placeholder="name.cs26@rvce.edu.in" required /></label>
        <label class="field">Password<span class="hint">At least 8 characters, with a capital letter and a number</span><input type="password" id="rs-pass" class="input-ctrl" autocomplete="new-password" minlength="8" maxlength="72" required /></label>
        <label class="field">USN <span class="hint">Optional</span><input type="text" id="rs-usn" class="input-ctrl" maxlength="32" placeholder="1RV26CS001" /></label>
        <label class="field">Department
          <select id="rs-dept" class="select-ctrl">
            <option value="CSE">CSE</option><option value="ISE">ISE</option><option value="AI&ML">AI&amp;ML</option>
            <option value="ECE">ECE</option><option value="ME">ME</option><option value="EEE">EEE</option>
          </select>
        </label>
        <label class="field">Year
          <select id="rs-year" class="select-ctrl">
            <option value="1">1st year</option><option value="2">2nd year</option>
            <option value="3">3rd year</option><option value="4">4th year</option>
          </select>
        </label>
        <label class="field">Experience
          <select id="rs-exp" class="select-ctrl">
            <option value="Beginner">Beginner</option><option value="Intermediate">Intermediate</option><option value="Advanced">Advanced</option>
          </select>
        </label>
        <label class="field">Skills <span class="hint">Separate with commas</span><input type="text" id="rs-skills" class="input-ctrl" placeholder="Python, HTML, Git" /></label>
        <label class="field span-2">Interests <span class="hint">Separate with commas</span><input type="text" id="rs-interests" class="input-ctrl" placeholder="AI, hackathons, robotics" /></label>
        <label class="span-2 small" style="display:flex; align-items:flex-start; gap:10px;">
          <input type="checkbox" id="rs-consent" checked style="margin-top:2px;" /> Use my profile to recommend opportunities. You can turn this off later.
        </label>
        <button type="submit" class="btn btn-primary span-2">Create account</button>
      </form>
    `;
    document.getElementById('reg-student-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        const res = await apiRequest('/api/auth/register/student', {
          method: 'POST',
          body: JSON.stringify({
            name: document.getElementById('rs-name').value,
            email: document.getElementById('rs-email').value,
            password: document.getElementById('rs-pass').value,
            usn: document.getElementById('rs-usn').value,
            department: document.getElementById('rs-dept').value,
            year_of_study: Number(document.getElementById('rs-year').value),
            experience_level: document.getElementById('rs-exp').value,
            skills: document.getElementById('rs-skills').value.split(',').map((s) => s.trim()).filter(Boolean),
            interests: document.getElementById('rs-interests').value.split(',').map((s) => s.trim()).filter(Boolean),
            preferred_categories: ['Hackathon', 'Workshop', 'Bootcamp'],
            ai_profile_consent: document.getElementById('rs-consent').checked,
          }),
        });
        handleAuthSuccess(res);
      } catch (err) {
        showFormError(e.target, err, { name: 'rs-name', email: 'rs-email', password: 'rs-pass', usn: 'rs-usn', skills: 'rs-skills', interests: 'rs-interests' });
      }
    });
  } else {
    container.innerHTML = `
      <form id="reg-org-form" class="auth-grid">
        <label class="field">Coordinator name<input type="text" id="ro-name" class="input-ctrl" autocomplete="name" minlength="2" maxlength="120" required /></label>
        <label class="field">Club email<input type="email" id="ro-email" class="input-ctrl" autocomplete="email" required /></label>
        <label class="field">Club name<input type="text" id="ro-club" class="input-ctrl" minlength="2" maxlength="120" placeholder="DSC RVCE" required /></label>
        <label class="field">Password<span class="hint">8+ characters, a capital and a number</span><input type="password" id="ro-pass" class="input-ctrl" autocomplete="new-password" minlength="8" maxlength="72" required /></label>
        <label class="field span-2">What your club does <span class="hint">Optional</span><textarea id="ro-desc" class="textarea-ctrl" maxlength="2000" rows="3"></textarea></label>
        <p class="small muted span-2" style="margin:0;">An admin checks new clubs before they can publish. You can prepare listings in the meantime.</p>
        <button type="submit" class="btn btn-primary span-2">Register club</button>
      </form>
    `;
    document.getElementById('reg-org-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        const res = await apiRequest('/api/auth/register/organiser', {
          method: 'POST',
          body: JSON.stringify({
            name: document.getElementById('ro-name').value,
            email: document.getElementById('ro-email').value,
            password: document.getElementById('ro-pass').value,
            club_name: document.getElementById('ro-club').value,
            club_description: document.getElementById('ro-desc').value,
          }),
        });
        handleAuthSuccess(res);
      } catch (err) {
        showFormError(e.target, err, { name: 'ro-name', email: 'ro-email', password: 'ro-pass', club_name: 'ro-club', club_description: 'ro-desc' });
      }
    });
  }
}

async function performLogin(email, password, form = null) {
  try {
    const res = await apiRequest('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    });
    handleAuthSuccess(res);
  } catch (err) {
    if (form) showFormError(form, err, { email: 'login-email', password: 'login-password' });
    else showToast(err.message);
  }
}

function handleAuthSuccess(res) {
  setSession(res.access_token, res.user);
  state.user = res.user;
  state.aiSessionId = getChatSessionId();
  document.getElementById('ai-consent-toggle').checked = Boolean(res.user.ai_profile_consent);
  closeModal();
  updateNavbar();
  loadOpportunities();
  loadChatHistory();
  showToast(`Welcome, ${res.user.name}!`);
  openWorkspace(window.location.hash.match(DASH_ROUTE)?.[1]);
}

/* ==========================================================================
   Shared account panel (all roles) and notifications panel
   ========================================================================== */
function accountPanelHtml() {
  const canDelete = state.user?.role !== 'admin';
  return `
    <div class="panel-card">
      <h3 style="margin-bottom:4px;">Account and security</h3>
      <p class="small muted" style="margin:0 0 14px;">Signed in as ${esc(state.user?.email || '')}. Changing your password signs you out everywhere else.</p>
      <form id="pw-form" style="display:grid; grid-template-columns:1fr 1fr auto; gap:12px; align-items:end;" novalidate>
        <label class="field">Current password<input type="password" id="pw-current" class="input-ctrl" autocomplete="current-password" required /></label>
        <label class="field">New password<input type="password" id="pw-new" class="input-ctrl" autocomplete="new-password" minlength="8" maxlength="72" required /></label>
        <button type="submit" class="btn btn-primary">Change password</button>
      </form>
      ${canDelete ? `
        <div style="margin-top:20px; padding-top:16px; border-top:1px solid var(--line); display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap;">
          <span class="small muted" style="max-width:60ch;">Deleting your account removes your registrations, posts and reviews${state.user?.role === 'organiser' ? ', and all of your club\'s listings' : ''}. This cannot be undone.</span>
          <button type="button" class="btn btn-danger" id="delete-account-btn">Delete account</button>
        </div>` : ''}
    </div>
  `;
}

function bindAccountPanel() {
  document.getElementById('pw-form')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const current = document.getElementById('pw-current');
    const next = document.getElementById('pw-new');
    if (!current.value || !next.value) {
      showFormError(e.target, new Error(!current.value ? 'current_password: Enter your current password.' : 'new_password: Enter a new password.'), { current_password: 'pw-current', new_password: 'pw-new' });
      return;
    }
    try {
      const res = await apiRequest('/api/auth/change-password', {
        method: 'POST',
        body: JSON.stringify({ current_password: current.value, new_password: next.value }),
      });
      setSession(res.access_token, res.user);
      state.user = res.user;
      e.target.reset();
      showToast('Password changed. Other sessions have been signed out.');
    } catch (err) {
      const msg = /current password/i.test(err.message) ? `current_password: ${err.message}` : err.message;
      showFormError(e.target, new Error(msg), { current_password: 'pw-current', new_password: 'pw-new' });
    }
  });

  document.getElementById('delete-account-btn')?.addEventListener('click', async () => {
    const password = await uiDialog({
      title: 'Delete your account?',
      message: 'This permanently removes your account and everything linked to it. It cannot be undone.',
      confirmLabel: 'Delete forever',
      danger: true,
      input: { label: 'Confirm with your password', type: 'password', required: true, maxLength: 200 },
    });
    if (!password) return;
    try {
      await apiRequest('/api/auth/account', { method: 'DELETE', body: JSON.stringify({ password }) });
      logoutUser();
      showToast('Your account has been deleted.');
    } catch (err) {
      showToast(err.message);
    }
  });
}

async function notificationsPanelHtml() {
  try {
    const data = await apiRequest('/api/notifications');
    const items = data.items || [];
    return `
      <div class="panel-card" id="notif-panel">
        <div style="display:flex; justify-content:space-between; align-items:center; gap:10px; margin-bottom:6px;">
          <h3>Notifications ${data.unread ? `<span class="badge badge-green">${data.unread} new</span>` : ''}</h3>
          ${data.unread ? '<button type="button" class="btn btn-quiet btn-sm" id="notif-read-all">Mark all as read</button>' : ''}
        </div>
        ${items.length ? items.slice(0, 8).map((n) => `
          <div class="list-row ${n.is_read ? '' : 'unread'}">
            <span>${esc(n.title)}</span>
            <div class="small muted" style="font-weight:400;">${esc(n.message)} <span style="white-space:nowrap;">${formatDate(n.created_at)}</span></div>
          </div>
        `).join('') : `<p class="small muted" style="margin:0;">${esc(
          state.user?.role === 'organiser'
            ? 'Nothing yet. Questions from students and updates about your club appear here.'
            : state.user?.role === 'admin'
              ? 'Nothing needs your attention.'
              : 'Nothing yet. You will hear here when an event you joined changes.'
        )}</p>`}
      </div>
    `;
  } catch {
    return '';
  }
}

function bindNotificationsPanel(rerender) {
  document.getElementById('notif-read-all')?.addEventListener('click', async () => {
    try {
      await apiRequest('/api/notifications/read-all', { method: 'POST' });
      rerender();
    } catch (err) {
      showToast(err.message);
    }
  });
}

/* ==========================================================================
   Student Dashboard
   ========================================================================== */
async function renderStudentDashboard() {
  const root = document.getElementById('workspace-root');
  root.innerHTML = `<div class="panel-card">Loading your personalised Open Doors dashboard...</div>`;
  try {
    const data = await apiRequest('/api/student/dashboard');
    const u = state.user;

    const firstName = esc((u.name || '').split(' ')[0]);
    const unread = data.summary.unread_notifications;
    root.innerHTML = `
      <div class="dash-header">
        <div>
          <h2>Hi ${firstName}</h2>
          <div class="dash-sub">
            Year ${u.year_of_study}, ${esc(u.department)}, ${esc((u.experience_level || '').toLowerCase())} level.
            ${(u.skills || []).length ? `Skills: ${esc(u.skills.join(', '))}.` : 'Add your skills in Profile to get better matches.'}
          </div>
        </div>
        <div style="display:flex; gap:8px; flex-wrap:wrap;">
          <button class="btn btn-outline-light" id="stu-explore-btn">Browse all</button>
          <button class="btn btn-primary" id="stu-ai-btn">${icon('chat')}Ask the assistant</button>
        </div>
      </div>

      <div class="kpi-grid">
        <div class="kpi-card"><div class="kpi-num">${data.summary.registered_count}</div><div class="kpi-label">Registered</div></div>
        <div class="kpi-card"><div class="kpi-num">${data.summary.saved_count}</div><div class="kpi-label">Saved</div></div>
        <div class="kpi-card"><div class="kpi-num">${data.summary.potential_activity_points}</div><div class="kpi-label">Activity points from registrations</div></div>
        <div class="kpi-card"><div class="kpi-num">${unread}</div><div class="kpi-label">Unread notification${unread === 1 ? '' : 's'}</div></div>
      </div>

      <div class="dash-tabs">
        <button class="dash-tab ${state.dashTab === 'overview' ? 'active' : ''}" data-tab="overview">For you (${data.recommendations.length})</button>
        <button class="dash-tab ${state.dashTab === 'registrations' ? 'active' : ''}" data-tab="registrations">Registered (${data.registrations.length})</button>
        <button class="dash-tab ${state.dashTab === 'saved' ? 'active' : ''}" data-tab="saved">Saved (${data.saved.length})</button>
        <button class="dash-tab ${state.dashTab === 'deadlines' ? 'active' : ''}" data-tab="deadlines">Deadlines</button>
        <button class="dash-tab ${state.dashTab === 'notifications' ? 'active' : ''}" data-tab="notifications">Notifications${unread ? ` (${unread})` : ''}</button>
        <button class="dash-tab ${state.dashTab === 'profile' ? 'active' : ''}" data-tab="profile">Profile and privacy</button>
      </div>

      <div id="stu-tab-body"></div>
    `;

    document.getElementById('stu-explore-btn').addEventListener('click', () => showPublicView('explore-section'));
    document.getElementById('stu-ai-btn').addEventListener('click', openAIDrawer);
    // The tab body is re-created on every render, so this listener never piles up.
    document.getElementById('stu-tab-body').addEventListener('click', (e) => {
      if (e.target.closest('.js-browse')) showPublicView('explore-section');
    });
    root.querySelectorAll('[data-tab]').forEach((t) => {
      t.addEventListener('click', () => {
        state.dashTab = t.dataset.tab;
        pushDashRoute();
        renderStudentDashboard();
      });
    });

    const body = document.getElementById('stu-tab-body');
    const browseBtn = '<button type="button" class="btn btn-primary btn-sm js-browse">Browse opportunities</button>';
    if (state.dashTab === 'overview') {
      body.innerHTML = data.recommendations.length
        ? `<div class="opp-grid">${data.recommendations.map(renderOpportunityCard).join('')}</div>`
        : emptyState('No matches yet', 'Add skills and interests in Profile and privacy, and matching events will show up here.', browseBtn);
      attachCardEvents(body);
    } else if (state.dashTab === 'registrations') {
      body.innerHTML = data.registrations.length
        ? `<div class="opp-grid">${data.registrations.map((r) => `
            <article class="opp-card">
              ${dateStub(r.event_date)}
              <div class="opp-body">
                <div class="opp-club"><span>${esc(r.club_name)}</span><span class="badge badge-green">${icon('check')}Registered</span></div>
                <h3 class="opp-title"><button type="button" class="opp-open js-view-opp" data-id="${r.id}">${esc(r.title)}</button></h3>
                <div class="opp-meta">
                  <span>${icon('calendar')}Event on ${formatWhen(r, r.event_date)}</span>
                  <span>${icon('pin')}${esc(r.venue)}</span>
                  ${r.team_name ? `<span>${icon('users')}Team ${esc(r.team_name)}</span>` : ''}
                </div>
                <div class="opp-foot">
                  <span class="small muted">${r.activity_points} activity points</span>
                  <a class="btn btn-outline-light btn-sm" href="/api/opportunities/${r.id}/ics" download>${icon('calendar')}Add to calendar</a>
                </div>
              </div>
            </article>
          `).join('')}</div>`
        : emptyState('You have not registered for anything yet', 'Open an event and choose Register. It will show up here with its date and a calendar file.', browseBtn);
      attachCardEvents(body);
    } else if (state.dashTab === 'saved') {
      body.innerHTML = data.saved.length
        ? `<div class="opp-grid">${data.saved.map(renderOpportunityCard).join('')}</div>`
        : emptyState('Nothing saved yet', 'Use the bookmark on any event to keep it here and track its deadline.', browseBtn);
      attachCardEvents(body);
    } else if (state.dashTab === 'deadlines') {
      body.innerHTML = data.deadline_tracker.length ? `
        <div class="panel-card">
          <h3 style="margin-bottom:4px;">Coming up</h3>
          <p class="small muted" style="margin:0 0 12px;">Events you saved or registered for, plus anything closing within a week.</p>
          <div class="table-wrap">
          <table class="data-table">
            <thead><tr><th>Opportunity</th><th>Club</th><th>Register by</th><th>Time left</th><th><span class="sr-only">Actions</span></th></tr></thead>
            <tbody>
              ${data.deadline_tracker.map((d) => `
                <tr>
                  <td><button type="button" class="link-btn js-view-opp" data-id="${d.id}">${esc(d.title)}</button></td>
                  <td>${esc(d.club_name)}</td>
                  <td style="white-space:nowrap;">${formatDate(d.deadline)}</td>
                  <td style="white-space:nowrap;">${isSoon(d.days_left) ? `<span class="mark-soon">${deadlineText(d.days_left)}</span>` : deadlineText(d.days_left)}</td>
                  <td><a class="btn btn-quiet btn-sm" href="/api/opportunities/${d.id}/ics" download aria-label="Add ${esc(d.title)} to calendar">${icon('calendar')}Calendar</a></td>
                </tr>
              `).join('')}
            </tbody>
          </table>
          </div>
        </div>
      ` : emptyState('No deadlines to track', 'Save or register for events and their deadlines will be listed here.', browseBtn);
      attachCardEvents(body);
    } else if (state.dashTab === 'notifications') {
      body.innerHTML = `
        <div class="panel-card">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:10px; margin-bottom:6px;">
            <h3>Notifications</h3>
            ${unread ? '<button class="btn btn-quiet btn-sm" id="mark-all-read-btn">Mark all as read</button>' : ''}
          </div>
          ${data.notifications.length ? data.notifications.map((n) => `
            <div class="list-row ${n.is_read ? '' : 'unread'}" style="display:flex; justify-content:space-between; align-items:center; gap:12px;">
              <div>
                <span>${esc(n.title)}</span>
                <div class="small muted" style="font-weight:400;">${esc(n.message)}</div>
              </div>
              ${n.opportunity_id ? `<button class="btn btn-outline-light btn-sm js-view-opp" data-id="${n.opportunity_id}">Open</button>` : ''}
            </div>
          `).join('') : '<p class="small muted" style="margin:0;">Nothing yet. You will hear here when an event you joined changes.</p>'}
        </div>
      `;
      attachCardEvents(body);
      document.getElementById('mark-all-read-btn')?.addEventListener('click', async () => {
        await apiRequest('/api/student/notifications/read-all', { method: 'POST' });
        renderStudentDashboard();
      });
    } else if (state.dashTab === 'profile') {
      const learnedTopics = u.conversational_signals?.topics || [];
      body.innerHTML = `
        <div class="panel-card">
          <h3 style="margin-bottom:4px;">Your profile</h3>
          <p class="small muted" style="margin:0 0 14px;">Matches in For you are based on these details.</p>
          <form id="stu-profile-form" class="auth-grid">
            <label class="field">Full name<input type="text" id="sp-name" class="input-ctrl" minlength="2" maxlength="120" value="${esc(u.name)}" required /></label>
            <label class="field">Department<input type="text" id="sp-dept" class="input-ctrl" maxlength="64" value="${esc(u.department)}" required /></label>
            <label class="field">Year
              <select id="sp-year" class="select-ctrl">
                ${[1, 2, 3, 4].map((y) => `<option value="${y}" ${u.year_of_study === y ? 'selected' : ''}>Year ${y}</option>`).join('')}
              </select>
            </label>
            <label class="field">Experience
              <select id="sp-exp" class="select-ctrl">
                ${['Beginner', 'Intermediate', 'Advanced'].map((e) => `<option value="${e}" ${u.experience_level === e ? 'selected' : ''}>${e}</option>`).join('')}
              </select>
            </label>
            <label class="field span-2">Skills <span class="hint">Separate with commas</span><input type="text" id="sp-skills" class="input-ctrl" value="${esc((u.skills || []).join(', '))}" /></label>
            <label class="field span-2">Interests <span class="hint">Separate with commas</span><input type="text" id="sp-interests" class="input-ctrl" value="${esc((u.interests || []).join(', '))}" /></label>
            <label class="field span-2">Preferred categories <span class="hint">For example Hackathon, Workshop</span><input type="text" id="sp-cats" class="input-ctrl" value="${esc((u.preferred_categories || []).join(', '))}" /></label>
            <label class="span-2 small" style="display:flex; align-items:flex-start; gap:10px;">
              <input type="checkbox" id="sp-consent" ${u.ai_profile_consent ? 'checked' : ''} style="margin-top:2px;" /> Let the assistant use my profile to recommend events
            </label>
            <label class="span-2 small" style="display:flex; align-items:flex-start; gap:10px;">
              <input type="checkbox" id="sp-conv-consent" ${u.ai_conversation_consent !== false ? 'checked' : ''} style="margin-top:2px;" /> Use topics from my assistant chats to improve recommendations
            </label>
            <button type="submit" class="btn btn-primary span-2">Save profile</button>
          </form>
        </div>

        <div class="panel-card">
          <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:12px; flex-wrap:wrap; margin-bottom:12px;">
            <div>
              <h3>Topics learned from your chats</h3>
              <p class="small muted" style="margin:4px 0 0; max-width:60ch;">Only short topic tags are kept, never your messages. They are stored only while chat personalisation is on.</p>
            </div>
            <button type="button" class="btn btn-outline-light btn-sm" id="clear-ai-signals-btn">Forget these topics</button>
          </div>
          <div class="skill-tags">
            ${learnedTopics.length
              ? learnedTopics.map((t) => `<span class="skill-tag">${esc(t)}</span>`).join('')
              : '<span class="small muted">No topics stored.</span>'}
          </div>
        </div>
        ${accountPanelHtml()}
      `;
      bindAccountPanel();
      document.getElementById('clear-ai-signals-btn')?.addEventListener('click', async () => {
        const ok = await uiDialog({ title: 'Reset learned topics?', message: 'Your recommendations will no longer use topics from past AI chats.', confirmLabel: 'Reset' });
        if (!ok) return;
        const res = await apiRequest('/api/ai/signals', { method: 'DELETE' });
        state.user.conversational_signals = res.conversational_signals;
        setSession(getToken(), state.user);
        showToast('Cleared all AI-learned chat topics.');
        loadOpportunities();
        renderStudentDashboard();
      });
      document.getElementById('stu-profile-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        let updated;
        try {
        updated = await apiRequest('/api/auth/profile', {
          method: 'PATCH',
          body: JSON.stringify({
            name: document.getElementById('sp-name').value,
            department: document.getElementById('sp-dept').value,
            year_of_study: Number(document.getElementById('sp-year').value),
            experience_level: document.getElementById('sp-exp').value,
            skills: document.getElementById('sp-skills').value.split(',').map((s) => s.trim()).filter(Boolean),
            interests: document.getElementById('sp-interests').value.split(',').map((s) => s.trim()).filter(Boolean),
            preferred_categories: document.getElementById('sp-cats').value.split(',').map((s) => s.trim()).filter(Boolean),
            ai_profile_consent: document.getElementById('sp-consent').checked,
            ai_conversation_consent: document.getElementById('sp-conv-consent').checked,
          }),
        });
        } catch (err) {
          showFormError(e.target, err, { name: 'sp-name', department: 'sp-dept', skills: 'sp-skills', interests: 'sp-interests', preferred_categories: 'sp-cats' });
          return;
        }
        state.user = updated;
        setSession(getToken(), updated);
        document.getElementById('ai-consent-toggle').checked = Boolean(updated.ai_profile_consent);
        showToast('Profile saved! AI Match percentages updated.');
        renderStudentDashboard();
      });
    }
  } catch (err) {
    root.innerHTML = `<div class="panel-card">Error: ${esc(err.message)}</div>`;
  }
}

/* ==========================================================================
   Organiser Dashboard (with AI Notice Parser + Student Registrations)
   ========================================================================== */
async function renderOrganiserDashboard() {
  const root = document.getElementById('workspace-root');
  try {
    const [data, notifHtml] = await Promise.all([apiRequest('/api/organiser/overview'), notificationsPanelHtml()]);
    const toLocalInput = (d) => {
      const dt = new Date(d);
      return new Date(dt.getTime() - dt.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
    };
    const nowPlus7 = toLocalInput(Date.now() + 7 * 86400000);
    const nowPlus14 = toLocalInput(Date.now() + 14 * 86400000);
    const editing = state.editingOppId ? data.opportunities.find((o) => o.id === state.editingOppId) : null;
    if (state.editingOppId && !editing) state.editingOppId = null;

    root.innerHTML = `
      <div class="dash-header">
        <div>
          <span class="badge ${data.is_approved ? 'badge-green' : ''}">
            ${data.is_approved ? `${icon('check')}Verified club` : 'Waiting for admin approval'}
          </span>
          <h2>${esc(data.club_name)}</h2>
          <div class="dash-sub">Publish events, manage registrations and answer students' questions.</div>
        </div>
        <button class="btn btn-outline-light" id="org-explore-btn">View public listings</button>
      </div>

      ${data.is_approved ? '' : '<div class="notice-banner" style="margin:0 0 20px;">An admin is reviewing your club. You can prepare listings now and publish them once you are approved.</div>'}

      <div class="kpi-grid">
        <div class="kpi-card"><div class="kpi-num">${data.metrics.total_opportunities}</div><div class="kpi-label">Listings</div></div>
        <div class="kpi-card"><div class="kpi-num">${data.metrics.published_count}</div><div class="kpi-label">Live now</div></div>
        <div class="kpi-card"><div class="kpi-num">${data.metrics.total_registrations}</div><div class="kpi-label">Student registrations</div></div>
      </div>

      ${notifHtml}

      <div class="panel-card">
        <h3 style="margin-bottom:4px;">Fill the form from a notice</h3>
        <p class="small muted" style="margin:0 0 12px;">Paste a WhatsApp or email announcement, or upload a PDF, and the form below is filled in for you. Check every field before publishing.</p>
        <label class="sr-only" for="ai-notice-raw">Notice text</label>
        <textarea id="ai-notice-raw" class="textarea-ctrl" rows="3" maxlength="8000" placeholder="Example: Coding Club RVCE presents CloudSprint Hackathon! Venue: IEM Auditorium. Open to 1st & 2nd year students, beginner-friendly, Free entry, 15 AICTE points. Skills: Python, Git. Register at https://rvce.edu.in/cloudsprint"></textarea>
        <div style="display:flex; gap:10px; margin-top:10px; flex-wrap:wrap; align-items:center;">
          <button type="button" class="btn btn-primary btn-sm" id="ai-parse-btn">Fill in the form</button>
          <label class="btn btn-outline-light btn-sm" for="ai-notice-pdf" style="cursor:pointer;">Upload PDF or text file</label>
          <input type="file" id="ai-notice-pdf" accept=".pdf,.txt,application/pdf,text/plain" class="sr-only" />
        </div>
      </div>

      <div class="panel-card" id="opp-form-card">
        <h3 style="margin-bottom:14px;">${editing ? `Editing ${esc(editing.title)}` : 'New listing'}</h3>
        <form id="create-opp-form" style="display:grid; grid-template-columns:1fr 1fr; gap:12px;">
          <label style="font-size:0.82rem; color:var(--text-slate); grid-column:1/-1;">Title
            <input type="text" id="co-title" class="input-ctrl" minlength="3" maxlength="200" placeholder="Opportunity Title" required />
          </label>
          <label style="font-size:0.82rem; color:var(--text-slate);">Category
            <select id="co-cat" class="select-ctrl">
              ${CATEGORY_META.map((c) => `<option value="${c.name}">${c.name}</option>`).join('')}
            </select>
          </label>
          <label style="font-size:0.82rem; color:var(--text-slate);">Mode
            <select id="co-mode" class="select-ctrl">
              <option value="Offline">Offline</option><option value="Online">Online</option><option value="Hybrid">Hybrid</option>
            </select>
          </label>
          <label style="font-size:0.82rem; color:var(--text-slate); grid-column:1/-1;">Venue
            <input type="text" id="co-venue" class="input-ctrl" maxlength="180" placeholder="Venue (e.g. IEM Auditorium, RVCE)" required />
          </label>
          <label style="font-size:0.82rem; color:var(--text-slate);">Registration Deadline<input type="datetime-local" id="co-deadline" class="input-ctrl" value="${nowPlus7}" required /></label>
          <label style="font-size:0.82rem; color:var(--text-slate);">Event Date<input type="datetime-local" id="co-eventdate" class="input-ctrl" value="${nowPlus14}" required /></label>
          <label style="font-size:0.82rem; color:var(--text-slate);">Required Skills
            <input type="text" id="co-skills" class="input-ctrl" placeholder="Python, Git, Figma" />
          </label>
          <label style="font-size:0.82rem; color:var(--text-slate);">AICTE Activity Points
            <input type="number" id="co-points" class="input-ctrl" min="0" max="100" value="15" />
          </label>
          <label style="font-size:0.82rem; color:var(--text-slate);">Capacity (max participants)
            <input type="number" id="co-capacity" class="input-ctrl" min="1" max="100000" value="150" />
          </label>
          <label style="font-size:0.82rem; color:var(--text-slate);">Fee
            <input type="text" id="co-fee" class="input-ctrl" maxlength="64" value="Free" />
          </label>
          <fieldset style="grid-column:1/-1; border:none; padding:0; margin:0; display:flex; gap:14px; flex-wrap:wrap; font-size:0.88rem;">
            <legend style="font-size:0.82rem; color:var(--text-slate); margin-bottom:6px;">Eligible years</legend>
            ${[1, 2, 3, 4].map((y) => `<label style="display:flex; gap:6px; align-items:center;"><input type="checkbox" class="co-year" value="${y}" checked /> Year ${y}</label>`).join('')}
          </fieldset>
          <label style="font-size:0.82rem; color:var(--text-slate); grid-column:1/-1;">Eligibility Criteria
            <input type="text" id="co-elig" class="input-ctrl" maxlength="1000" value="Open to all RVCE students (1st to 4th Year)" />
          </label>
          <label style="font-size:0.82rem; color:var(--text-slate); grid-column:1/-1;">Registration / External URL (optional, https://…)
            <input type="url" id="co-link" class="input-ctrl" maxlength="400" placeholder="https://" />
          </label>
          <label style="font-size:0.82rem; color:var(--text-slate); grid-column:1/-1;">Description
            <textarea id="co-desc" class="textarea-ctrl" rows="4" minlength="10" maxlength="5000" placeholder="Detailed description..." required></textarea>
          </label>
          <label style="display:flex; align-items:center; gap:8px; font-size:0.88rem;">
            <input type="checkbox" id="co-beginner" checked /> Beginner-Friendly (SDG 4 Inclusive)
          </label>
          <div style="display:flex; gap:8px; justify-content:flex-end;">
            ${editing ? '<button type="button" class="btn btn-outline-light" id="co-cancel-edit">Cancel</button>' : ''}
            <button type="submit" class="btn btn-primary" ${data.is_approved ? '' : 'disabled title="Available once an admin approves your club"'}>${editing ? 'Save changes' : 'Publish'}</button>
          </div>
        </form>
      </div>

      <div class="panel-card">
        <h3 style="margin-bottom:14px;">Your listings</h3>
        ${data.opportunities.length ? `
        <div class="table-wrap">
        <table class="data-table">
          <thead><tr><th>Title</th><th>Status</th><th>Deadline</th><th>Seats</th><th>Actions</th></tr></thead>
          <tbody>
            ${data.opportunities.map((o) => `
              <tr>
                <td><button type="button" class="link-btn js-view-opp" data-id="${o.id}" style="text-align:left;">${esc(o.title)}</button><div style="font-size:0.8rem; color:var(--text-slate);">${esc(o.category)}</div></td>
                <td><span class="badge ${o.status === 'published' ? 'badge-green' : o.status === 'removed' ? 'badge-off' : ''}">${esc(STATUS_LABELS[o.status] || o.status)}</span></td>
                <td>${formatDate(o.deadline)}</td>
                <td><span class="badge badge-blue">${o.registrations_count}${o.max_participants ? ` / ${o.max_participants}` : ''}</span></td>
                <td>
                  <div style="display:flex; gap:6px; flex-wrap:wrap;">
                    <button class="btn btn-outline-light btn-sm js-org-regs" data-id="${o.id}">Participants</button>
                    ${o.status !== 'removed' ? `<button class="btn btn-outline-light btn-sm js-org-edit" data-id="${o.id}">Edit</button>` : ''}
                    ${o.status === 'published' ? `<button class="btn btn-outline-light btn-sm js-org-status" data-id="${o.id}" data-val="archived">Close</button>` : ''}
                    ${o.status === 'archived' ? `<button class="btn btn-outline-light btn-sm js-org-status" data-id="${o.id}" data-val="published">Reopen</button>` : ''}
                    <button class="btn btn-outline-light btn-sm js-org-del" data-id="${o.id}">Delete</button>
                  </div>
                </td>
              </tr>
            `).join('')}
          </tbody>
        </table>
        </div>` : '<p style="margin:0; color:var(--text-slate);">No opportunities yet. Publish your first one above.</p>'}
      </div>

      ${accountPanelHtml()}
    `;

    bindAccountPanel();
    bindNotificationsPanel(renderOrganiserDashboard);
    attachCardEvents(root);
    document.getElementById('org-explore-btn').addEventListener('click', () => showPublicView('explore-section'));

    const fillForm = (p) => {
      if (p.title) document.getElementById('co-title').value = p.title;
      if (p.category) document.getElementById('co-cat').value = p.category;
      if (p.venue) document.getElementById('co-venue').value = p.venue;
      if (p.mode) document.getElementById('co-mode').value = p.mode;
      if (p.required_skills) document.getElementById('co-skills').value = p.required_skills.join(', ');
      if (p.activity_points != null) document.getElementById('co-points').value = p.activity_points;
      if (p.max_participants) document.getElementById('co-capacity').value = p.max_participants;
      if (p.fee) document.getElementById('co-fee').value = p.fee;
      if (p.eligibility) document.getElementById('co-elig').value = p.eligibility;
      if (p.registration_link != null) document.getElementById('co-link').value = p.registration_link;
      if (p.description) document.getElementById('co-desc').value = p.description;
      if (p.deadline) document.getElementById('co-deadline').value = toLocalInput(p.deadline);
      if (p.event_date) document.getElementById('co-eventdate').value = toLocalInput(p.event_date);
      if (p.eligible_years) {
        document.querySelectorAll('.co-year').forEach((cb) => { cb.checked = p.eligible_years.includes(Number(cb.value)); });
      }
      document.getElementById('co-beginner').checked = Boolean(p.beginner_friendly);
    };

    if (editing) {
      // The overview list has no description/eligibility text: load the full record.
      try {
        const full = await apiRequest(`/api/opportunities/${editing.id}`);
        fillForm({ ...full, max_participants: editing.max_participants });
      } catch (err) {
        showToast(err.message);
      }
      document.getElementById('opp-form-card').scrollIntoView({ behavior: 'smooth', block: 'start' });
      document.getElementById('co-title').focus({ preventScroll: true });
    }

    document.getElementById('co-cancel-edit')?.addEventListener('click', () => {
      state.editingOppId = null;
      renderOrganiserDashboard();
    });

    const runParse = async (request) => {
      try {
        const parsed = await request();
        fillForm(parsed);
        showToast(`Auto-filled via ${parsed.parser_engine || 'AI'}. Please review before publishing.`);
      } catch (err) {
        showToast(err.message);
      }
    };

    document.getElementById('ai-parse-btn').addEventListener('click', () => {
      const raw = document.getElementById('ai-notice-raw').value.trim();
      if (raw.length < 10) return showToast('Paste a longer notice text first.');
      runParse(() => apiRequest('/api/ai/parse-notice', { method: 'POST', body: JSON.stringify({ raw_text: raw }) }));
    });

    document.getElementById('ai-notice-pdf').addEventListener('change', (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      if (file.size > 5 * 1024 * 1024) {
        showToast('That file is larger than 5 MB.');
        e.target.value = '';
        return;
      }
      const fd = new FormData();
      fd.append('file', file);
      runParse(() => apiRequest('/api/ai/parse-pdf', { method: 'POST', body: fd }));
      e.target.value = '';
    });

    document.getElementById('create-opp-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const deadlineVal = document.getElementById('co-deadline').value;
      const eventVal = document.getElementById('co-eventdate').value;
      const years = [...document.querySelectorAll('.co-year')].filter((cb) => cb.checked).map((cb) => Number(cb.value));
      const body = {
        title: document.getElementById('co-title').value,
        category: document.getElementById('co-cat').value,
        venue: document.getElementById('co-venue').value,
        mode: document.getElementById('co-mode').value,
        deadline: deadlineVal ? new Date(deadlineVal).toISOString() : null,
        event_date: eventVal ? new Date(eventVal).toISOString() : null,
        required_skills: document.getElementById('co-skills').value.split(',').map((x) => x.trim()).filter(Boolean),
        activity_points: Number(document.getElementById('co-points').value) || 0,
        max_participants: Number(document.getElementById('co-capacity').value) || 150,
        fee: document.getElementById('co-fee').value || 'Free',
        eligible_years: years,
        eligibility: document.getElementById('co-elig').value,
        registration_link: document.getElementById('co-link').value.trim(),
        description: document.getElementById('co-desc').value,
        beginner_friendly: document.getElementById('co-beginner').checked,
        difficulty: document.getElementById('co-beginner').checked ? 'Beginner' : 'Intermediate',
      };
      const fieldMap = {
        title: 'co-title', venue: 'co-venue', deadline: 'co-deadline', event_date: 'co-eventdate',
        registration_link: 'co-link', description: 'co-desc', activity_points: 'co-points',
        max_participants: 'co-capacity', eligibility: 'co-elig', fee: 'co-fee', required_skills: 'co-skills',
      };
      try {
        if (state.editingOppId) {
          await apiRequest(`/api/opportunities/${state.editingOppId}`, { method: 'PATCH', body: JSON.stringify(body) });
          showToast('Changes saved. Registered students were notified of date or venue changes.');
          state.editingOppId = null;
        } else {
          await apiRequest('/api/opportunities', {
            method: 'POST',
            body: JSON.stringify({ ...body, tags: [body.category, 'RVCE'] }),
          });
          showToast('Opportunity published!');
        }
        loadOpportunities();
        renderOrganiserDashboard();
      } catch (err) {
        // Cross-field rules (e.g. event before deadline) come back without a field name.
        const msg = /deadline/i.test(err.message) && !/:/.test(err.message) ? `deadline: ${err.message}` : err.message;
        showFormError(e.target, new Error(msg), fieldMap);
      }
    });

    root.querySelectorAll('.js-org-edit').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.editingOppId = Number(btn.dataset.id);
        renderOrganiserDashboard();
      });
    });

    root.querySelectorAll('.js-org-status').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const closing = btn.dataset.val === 'archived';
        if (closing) {
          const ok = await uiDialog({ title: 'Close this opportunity?', message: 'It disappears from the public feed and registered students are notified. You can reopen it later.', confirmLabel: 'Close it' });
          if (!ok) return;
        }
        try {
          await apiRequest(`/api/opportunities/${btn.dataset.id}`, { method: 'PATCH', body: JSON.stringify({ status: btn.dataset.val }) });
          showToast(closing ? 'Opportunity closed.' : 'Opportunity reopened.');
          renderOrganiserDashboard();
          loadOpportunities();
        } catch (err) {
          showToast(err.message);
        }
      });
    });

    root.querySelectorAll('.js-org-regs').forEach((btn) => {
      btn.addEventListener('click', async () => {
        try {
          const res = await apiRequest(`/api/opportunities/${btn.dataset.id}/registrations`);
          openModal(`
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:14px; gap:10px;">
              <h3>Participants: ${esc(res.opportunity_title)} (${res.items.length}${res.capacity ? ` / ${res.capacity}` : ''})</h3>
              <button class="icon-btn" id="p-close" aria-label="Close" data-autofocus>&times;</button>
            </div>
            ${res.items.length
              ? `<button type="button" class="btn btn-outline-light btn-sm" id="p-csv" style="margin-bottom:12px;">Download CSV</button>
                <div class="table-wrap"><table class="data-table"><thead><tr><th>Name</th><th>Email</th><th>USN</th><th>Dept / Yr</th><th>Team</th></tr></thead><tbody>
                ${res.items.map((p) => `<tr><td>${esc(p.student_name)}</td><td><a href="mailto:${esc(p.email)}">${esc(p.email)}</a></td><td>${esc(p.usn || '-')}</td><td>${esc(p.department)} Yr ${p.year_of_study}</td><td>${esc(p.team_name || 'Solo')}</td></tr>`).join('')}
              </tbody></table></div>`
              : '<p>No students registered yet.</p>'}
          `, 'Participants');
          document.getElementById('p-close')?.addEventListener('click', hideModal);
          document.getElementById('p-csv')?.addEventListener('click', async () => {
            try {
              const resp = await fetch(`/api/opportunities/${btn.dataset.id}/registrations?format=csv`, {
                headers: { Authorization: `Bearer ${getToken()}` },
              });
              if (!resp.ok) throw new Error('Could not download the participant list.');
              const blob = await resp.blob();
              const url = URL.createObjectURL(blob);
              const a = document.createElement('a');
              a.href = url;
              a.download = `participants-${btn.dataset.id}.csv`;
              document.body.appendChild(a);
              a.click();
              a.remove();
              setTimeout(() => URL.revokeObjectURL(url), 1000);
            } catch (err) {
              showToast(err.message);
            }
          });
        } catch (err) {
          showToast(err.message);
        }
      });
    });

    root.querySelectorAll('.js-org-del').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const ok = await uiDialog({
          title: 'Delete this opportunity?',
          message: 'Its registrations, reviews and discussion are deleted too, and registered students are told it was cancelled. This cannot be undone.',
          confirmLabel: 'Delete',
          danger: true,
        });
        if (!ok) return;
        try {
          await apiRequest(`/api/opportunities/${btn.dataset.id}`, { method: 'DELETE' });
          showToast('Deleted.');
          if (state.editingOppId === Number(btn.dataset.id)) state.editingOppId = null;
          renderOrganiserDashboard();
          loadOpportunities();
        } catch (err) {
          showToast(err.message);
        }
      });
    });
  } catch (err) {
    root.innerHTML = `<div class="panel-card">Error: ${esc(err.message)}</div>`;
  }
}

/* ==========================================================================
   Admin Dashboard (Moderation, User Management, SDG 4 Analytics)
   ========================================================================== */
async function renderAdminDashboard() {
  const root = document.getElementById('workspace-root');
  const f = state.adminFilters || (state.adminFilters = { q: '', role: '', offset: 0, listing: 'all' });
  const focusKey = rememberFocus(root);
  try {
    const params = new URLSearchParams({ limit: '50', offset: String(f.offset) });
    if (f.q) params.set('q', f.q);
    if (f.role) params.set('role', f.role);
    const [data, notifHtml, sourcesData] = await Promise.all([
      apiRequest(`/api/admin/overview?${params}`),
      notificationsPanelHtml(),
      apiRequest('/api/admin/sources'),
    ]);
    const k = data.kpis;
    const from = data.users_total ? data.users_offset + 1 : 0;
    const to = data.users_offset + data.users.length;

    root.innerHTML = `
      <div class="dash-header">
        <div>
          <h2>Admin console</h2>
          <div class="dash-sub">Approve clubs, manage accounts and moderate listings.</div>
        </div>
        <button class="btn btn-outline-light" id="adm-explore-btn">View public listings</button>
      </div>

      <div class="kpi-grid">
        <div class="kpi-card"><div class="kpi-num">${k.total_users}</div><div class="kpi-label">Accounts, ${k.students_count} of them students</div></div>
        <div class="kpi-card"><div class="kpi-num">${k.pending_organisers}</div><div class="kpi-label">Clubs waiting for approval</div></div>
        <div class="kpi-card"><div class="kpi-num">${k.published_opportunities}</div><div class="kpi-label">Live listings</div></div>
        <div class="kpi-card"><div class="kpi-num">${data.opportunities.filter((o) => o.status === 'pending').length}</div><div class="kpi-label">Listings waiting for review</div></div>
        <div class="kpi-card"><div class="kpi-num">${k.sdg4_beginner_ratio_pct}%</div><div class="kpi-label">Listings open to beginners</div></div>
      </div>

      ${notifHtml}

      <div class="panel-card">
        <h3 style="margin-bottom:14px;">Accounts and clubs</h3>
        <form id="adm-user-search" style="display:flex; gap:8px; flex-wrap:wrap; margin-bottom:12px;">
          <label class="sr-only" for="adm-q">Search users</label>
          <input type="search" id="adm-q" class="input-ctrl" style="flex:2; min-width:180px;" placeholder="Search name, email or club" value="${esc(f.q)}" maxlength="120" />
          <label class="sr-only" for="adm-role">Role</label>
          <select id="adm-role" class="select-ctrl" style="flex:1; min-width:140px;">
            <option value="" ${!f.role ? 'selected' : ''}>All roles</option>
            <option value="student" ${f.role === 'student' ? 'selected' : ''}>Students</option>
            <option value="organiser" ${f.role === 'organiser' ? 'selected' : ''}>Organisers</option>
            <option value="admin" ${f.role === 'admin' ? 'selected' : ''}>Admins</option>
          </select>
          <button type="submit" class="btn btn-primary btn-sm">Search</button>
        </form>
        <div class="table-wrap">
        <table class="data-table">
          <thead><tr><th>Name / Club</th><th>Email</th><th>Role</th><th>Status</th><th>Actions</th></tr></thead>
          <tbody>
            ${data.users.map((u) => `
              <tr>
                <td><strong>${esc(u.club_name || u.name)}</strong>${u.club_name ? `<div style="font-size:0.8rem; color:var(--text-slate);">${esc(u.name)}</div>` : ''}${u.role === 'organiser' && u.club_description ? `<div style="font-size:0.8rem; color:var(--text-slate); max-width:320px;">${esc(u.club_description)}</div>` : ''}</td>
                <td>${esc(u.email)}</td>
                <td><span class="badge badge-blue">${esc({ student: 'Student', organiser: 'Organiser', admin: 'Admin' }[u.role] || u.role)}</span></td>
                <td>
                  ${u.role === 'organiser' ? `<span class="badge ${u.is_approved ? 'badge-green' : ''}">${u.is_approved ? 'Approved' : 'Pending'}</span>` : ''}
                  <span class="badge ${u.is_active ? 'badge-green' : 'badge-off'}">${u.is_active ? 'Active' : 'Disabled'}</span>
                </td>
                <td>
                  <div style="display:flex; gap:6px; flex-wrap:wrap;">
                    ${u.role === 'organiser' ? `<button class="btn btn-outline-light btn-sm js-adm-approve" data-id="${u.id}" data-val="${!u.is_approved}">${u.is_approved ? 'Revoke' : 'Approve club'}</button>` : ''}
                    ${u.id !== state.user.id ? `<button class="btn btn-outline-light btn-sm js-adm-active" data-id="${u.id}" data-val="${!u.is_active}">${u.is_active ? 'Deactivate' : 'Activate'}</button>` : ''}
                    ${u.id !== state.user.id ? `<button class="btn btn-outline-light btn-sm js-adm-reset" data-id="${u.id}" data-name="${esc(u.name)}">Reset password</button>` : ''}
                    ${u.id !== state.user.id ? `<button class="btn btn-outline-light btn-sm js-adm-deluser" data-id="${u.id}" data-name="${esc(u.club_name || u.name)}">Delete</button>` : ''}
                  </div>
                </td>
              </tr>
            `).join('') || '<tr><td colspan="5">No users match this search.</td></tr>'}
          </tbody>
        </table>
        </div>
        <div class="pager">
          <span>Showing ${from}–${to} of ${data.users_total}</span>
          <span style="display:flex; gap:8px;">
            <button type="button" class="btn btn-outline-light btn-sm" id="adm-prev" ${data.users_offset > 0 ? '' : 'disabled'}>Previous</button>
            <button type="button" class="btn btn-outline-light btn-sm" id="adm-next" ${to < data.users_total ? '' : 'disabled'}>Next</button>
          </span>
        </div>
      </div>

      ${sourcesPanelHtml(sourcesData)}

      <div class="panel-card">
        <div class="panel-head">
          <h3>Listings</h3>
          <label class="inline-field" for="adm-listing-filter">Show
            <select id="adm-listing-filter" class="select-ctrl">
              ${Object.entries(LISTING_FILTERS).map(([v, l]) => `<option value="${v}" ${f.listing === v ? 'selected' : ''}>${l}</option>`).join('')}
            </select>
          </label>
        </div>
        <div class="table-wrap">
        <table class="data-table">
          <thead><tr><th>Title</th><th>From</th><th>Closes</th><th>Registrations</th><th>Status</th><th>Actions</th></tr></thead>
          <tbody>
            ${filterAdminListings(data.opportunities, f.listing).map((o) => `
              <tr>
                <td>
                  <button type="button" class="link-btn js-view-opp" data-id="${o.id}" style="text-align:left;">${esc(o.title)}</button>
                  ${o.link ? `<div class="cell-link"><a href="${esc(o.link)}" target="_blank" rel="noopener noreferrer">${esc(o.link)}</a></div>` : ''}
                </td>
                <td>
                  ${esc(o.club_name)}
                  ${o.source_name ? `<div class="cell-sub">Imported: ${esc(o.source_name)}</div>` : ''}
                  ${o.submitted_by ? `<div class="cell-sub">Shared by ${esc(o.submitted_by.name)} (${esc(o.submitted_by.email)})</div>` : ''}
                </td>
                <td>${formatDate(o.deadline)}</td>
                <td>${o.is_external ? '<span class="cell-sub">On their site</span>' : o.registrations_count}</td>
                <td><span class="badge ${o.status === 'published' ? 'badge-green' : o.status === 'removed' ? 'badge-off' : ''}">${esc(STATUS_LABELS[o.status] || o.status)}</span></td>
                <td>
                  <div style="display:flex; gap:6px; flex-wrap:wrap;">
                    <button class="btn btn-outline-light btn-sm js-adm-feat" data-id="${o.id}" data-val="${!o.featured}">${o.featured ? 'Unfeature' : 'Feature'}</button>
                    ${o.status !== 'published' ? `<button class="btn btn-outline-light btn-sm js-adm-status" data-id="${o.id}" data-val="published">Publish</button>` : ''}
                    ${o.status === 'published' ? `<button class="btn btn-outline-light btn-sm js-adm-status" data-id="${o.id}" data-val="archived">Archive</button>` : ''}
                    ${o.status !== 'removed' ? `<button class="btn btn-outline-light btn-sm js-adm-status" data-id="${o.id}" data-val="removed">Take down</button>` : ''}
                  </div>
                </td>
              </tr>
            `).join('') || '<tr><td colspan="6">Nothing here right now.</td></tr>'}
          </tbody>
        </table>
        </div>
      </div>

      ${accountPanelHtml()}
    `;

    bindAccountPanel();
    bindNotificationsPanel(renderAdminDashboard);
    bindSourcesPanel(root);
    restoreFocus(root, focusKey);
    attachCardEvents(root);
    document.getElementById('adm-listing-filter').addEventListener('change', (e) => {
      f.listing = e.target.value;
      renderAdminDashboard();
    });
    document.getElementById('adm-explore-btn').addEventListener('click', () => showPublicView('explore-section'));

    document.getElementById('adm-user-search').addEventListener('submit', (e) => {
      e.preventDefault();
      f.q = document.getElementById('adm-q').value.trim();
      f.role = document.getElementById('adm-role').value;
      f.offset = 0;
      renderAdminDashboard();
    });
    document.getElementById('adm-role').addEventListener('change', (e) => {
      f.role = e.target.value;
      f.offset = 0;
      renderAdminDashboard();
    });
    document.getElementById('adm-prev')?.addEventListener('click', () => {
      f.offset = Math.max(0, f.offset - 50);
      renderAdminDashboard();
    });
    document.getElementById('adm-next')?.addEventListener('click', () => {
      f.offset += 50;
      renderAdminDashboard();
    });

    const act = async (fn, okMsg) => {
      try {
        await fn();
        if (okMsg) showToast(okMsg);
        renderAdminDashboard();
        loadOpportunities();
      } catch (err) {
        showToast(err.message);
      }
    };

    root.querySelectorAll('.js-adm-approve').forEach((btn) => {
      btn.addEventListener('click', () => act(
        () => apiRequest(`/api/admin/users/${btn.dataset.id}`, { method: 'PATCH', body: JSON.stringify({ is_approved: btn.dataset.val === 'true' }) }),
        'Organiser status updated.'
      ));
    });

    root.querySelectorAll('.js-adm-active').forEach((btn) => {
      btn.addEventListener('click', async () => {
        if (btn.dataset.val !== 'true') {
          const ok = await uiDialog({ title: 'Deactivate this account?', message: 'They are signed out immediately. A club\'s events are hidden while it is deactivated.', confirmLabel: 'Deactivate', danger: true });
          if (!ok) return;
        }
        act(
          () => apiRequest(`/api/admin/users/${btn.dataset.id}`, { method: 'PATCH', body: JSON.stringify({ is_active: btn.dataset.val === 'true' }) }),
          'User account updated.'
        );
      });
    });

    root.querySelectorAll('.js-adm-reset').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const ok = await uiDialog({ title: `Reset password for ${btn.dataset.name}?`, message: 'They are signed out everywhere and must use the temporary password you will see next.', confirmLabel: 'Reset password' });
        if (!ok) return;
        try {
          const res = await apiRequest(`/api/admin/users/${btn.dataset.id}/reset-password`, { method: 'POST' });
          await uiDialog({
            title: 'Temporary password',
            message: `Give this to ${res.email} privately. It is shown only once:\n\n${res.temporary_password}`,
            confirmLabel: 'Done',
          });
        } catch (err) {
          showToast(err.message);
        }
      });
    });

    root.querySelectorAll('.js-adm-deluser').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const ok = await uiDialog({
          title: `Delete ${btn.dataset.name}?`,
          message: 'This permanently deletes the account with its registrations, posts and reviews, and for a club all of its opportunities. Deactivating is reversible; this is not.',
          confirmLabel: 'Delete permanently',
          danger: true,
        });
        if (!ok) return;
        act(() => apiRequest(`/api/admin/users/${btn.dataset.id}`, { method: 'DELETE' }), 'Account deleted.');
      });
    });

    root.querySelectorAll('.js-adm-feat').forEach((btn) => {
      btn.addEventListener('click', () => act(
        () => apiRequest(`/api/admin/opportunities/${btn.dataset.id}`, { method: 'PATCH', body: JSON.stringify({ featured: btn.dataset.val === 'true' }) })
      ));
    });

    root.querySelectorAll('.js-adm-status').forEach((btn) => {
      btn.addEventListener('click', async () => {
        if (btn.dataset.val === 'removed') {
          const ok = await uiDialog({ title: 'Take this opportunity down?', message: 'It is hidden from everyone and cannot be republished by its club. Registered students are notified. An imported item is not imported again.', confirmLabel: 'Take down', danger: true });
          if (!ok) return;
        }
        act(() => apiRequest(`/api/admin/opportunities/${btn.dataset.id}`, { method: 'PATCH', body: JSON.stringify({ status: btn.dataset.val }) }));
      });
    });
  } catch (err) {
    root.innerHTML = `<div class="panel-card">Error: ${esc(err.message)}</div>`;
  }
}

/* ==========================================================================
   Sharing an outside opportunity
   ========================================================================== */
async function shareOpportunityLink() {
  if (!state.user) {
    showToast('Sign in to share a link.');
    openAuthModal('login');
    return;
  }
  let value = '';
  let message = 'Paste the page where people register. An admin checks it before it appears.';
  for (;;) {
    const url = await uiDialog({
      title: 'Share an opportunity',
      message,
      confirmLabel: 'Share link',
      input: { label: 'Link to the opportunity', type: 'url', placeholder: 'https://', value, maxLength: 500, required: true },
    });
    if (!url) return;
    value = url;
    try {
      const res = await apiRequest('/api/opportunities/submit-link', { method: 'POST', body: JSON.stringify({ url }) });
      if (res.status === 'submitted') {
        showToast(`Thanks. "${res.title}" is waiting for an admin to check it.`);
      } else if (res.status === 'already_listed' && res.id) {
        showToast('That one is already listed.');
        openOpportunityModal(res.id);
      } else if (res.status === 'already_submitted') {
        showToast('Someone already shared that. It is waiting for review.');
      } else {
        showToast('That one is already listed.');
      }
      return;
    } catch (err) {
      message = `${err.message.replace(/^[a-z_]+: /, '')} Check the link and try again.`;
    }
  }
}

/* ==========================================================================
   Admin: imported listings and their sources
   ========================================================================== */
const LISTING_FILTERS = {
  all: 'All listings',
  pending: 'Waiting for review',
  imported: 'Imported from outside',
  shared: 'Shared by students',
  clubs: 'From RVCE clubs',
};

function filterAdminListings(items, filter) {
  const rows = items.filter((o) => {
    if (filter === 'pending') return o.status === 'pending';
    if (filter === 'imported') return o.is_external && !o.submitted_by;
    if (filter === 'shared') return Boolean(o.submitted_by);
    if (filter === 'clubs') return !o.is_external;
    return true;
  });
  // Items waiting for a decision come first.
  return rows.sort((a, b) => (a.status === 'pending' ? 0 : 1) - (b.status === 'pending' ? 0 : 1));
}

const SOURCE_HINTS = {
  codeforces: 'Uses the public Codeforces API. No link needed.',
  clist: 'Needs CLIST_USERNAME and CLIST_API_KEY on the server. Optionally list contest sites, comma separated (for example codechef.com, atcoder.jp).',
  kaggle: 'Needs KAGGLE_USERNAME and KAGGLE_KEY on the server. No link needed.',
  ical: 'Paste a calendar link ending in .ics, for example from Google Calendar, Luma or Meetup.',
  rss: 'Paste an RSS or Atom feed link from a blog, college news page or community.',
  webpage: 'Paste an events page that publishes event data. Sites whose robots.txt forbids it are skipped.',
  mailbox: 'Reads unread newsletters from the inbox set in IMAP_HOST, IMAP_USER and IMAP_PASSWORD.',
};
const SOURCE_STATUS = { never: 'Not run yet', ok: 'Working', error: 'Needs attention', running: 'Running' };

function sourcesPanelHtml(data) {
  const kinds = Object.entries(data.kinds).filter(([k]) => k !== 'submissions');
  return `
    <div class="panel-card" id="sources-panel">
      <h3>Where listings come from</h3>
      <p class="dash-sub" style="margin:4px 0 14px;">Each source is checked on its schedule. Items from sources set to publish straight away go live at once; the rest wait in the review list below.</p>
      <div class="table-wrap">
      <table class="data-table">
        <thead><tr><th>Source</th><th>Last check</th><th>Listings</th><th>Settings</th><th>Actions</th></tr></thead>
        <tbody>
          ${data.items.map((s) => `
            <tr>
              <td>
                <strong>${esc(s.name)}</strong>
                ${s.kind_label !== s.name ? `<div class="cell-sub">${esc(s.kind_label)}</div>` : ''}
                ${s.url && s.needs_url ? `<div class="cell-link"><a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.url)}</a></div>` : ''}
              </td>
              <td>
                ${s.can_run ? `<span class="badge ${s.last_status === 'ok' ? 'badge-green' : s.last_status === 'error' ? 'badge-danger' : ''}">${esc(SOURCE_STATUS[s.last_status] || s.last_status)}</span>` : '<span class="cell-sub">Arrives when shared</span>'}
                ${s.last_run_at ? `<div class="cell-sub">${esc(formatDateTime(s.last_run_at))}</div>` : ''}
                ${s.last_message ? `<div class="cell-sub">${esc(s.last_message)}</div>` : ''}
              </td>
              <td>${s.published_count} live<div class="cell-sub">${s.pending_count} waiting</div></td>
              <td>
                <label class="check-row"><input type="checkbox" class="js-src-toggle" data-id="${s.id}" data-field="enabled" ${s.enabled ? 'checked' : ''} /> On</label>
                ${s.can_run ? `<label class="check-row"><input type="checkbox" class="js-src-toggle" data-id="${s.id}" data-field="auto_publish" ${s.auto_publish ? 'checked' : ''} /> Publish straight away</label>
                <div class="cell-sub">Every ${s.interval_hours} h</div>` : '<div class="cell-sub">Always reviewed first</div>'}
              </td>
              <td>
                <div style="display:flex; gap:6px; flex-wrap:wrap;">
                  ${s.can_run ? `<button type="button" class="btn btn-outline-light btn-sm js-src-run" data-id="${s.id}" data-name="${esc(s.name)}">Check now</button>
                  <button type="button" class="btn btn-outline-light btn-sm js-src-del" data-id="${s.id}" data-name="${esc(s.name)}">Delete</button>` : ''}
                </div>
              </td>
            </tr>`).join('')}
        </tbody>
      </table>
      </div>

      <details class="add-source">
        <summary>Add a source</summary>
        <form id="src-form" class="auth-grid" novalidate>
          <div class="field">
            <label for="src-kind">Type</label>
            <select id="src-kind" class="select-ctrl">${kinds.map(([k, l]) => `<option value="${k}">${esc(l)}</option>`).join('')}</select>
          </div>
          <div class="field">
            <label for="src-name">Name shown to admins</label>
            <input id="src-name" class="input-ctrl" maxlength="120" required placeholder="For example, GDG Bangalore calendar" />
          </div>
          <div class="field span-2" id="src-url-field">
            <label for="src-url">Link</label>
            <input id="src-url" class="input-ctrl" type="text" inputmode="url" maxlength="500" aria-describedby="src-hint" />
            <div class="hint" id="src-hint"></div>
          </div>
          <div class="field">
            <label for="src-category">Category when unclear</label>
            <select id="src-category" class="select-ctrl">
              <option value="">Work it out from the text</option>
              ${['Hackathon', 'Workshop', 'Bootcamp', 'Competition', 'Internship', 'Research', 'Volunteering', 'Seminar'].map((c) => `<option>${c}</option>`).join('')}
            </select>
          </div>
          <div class="field">
            <label for="src-interval">Check every (hours)</label>
            <input id="src-interval" class="input-ctrl" type="number" min="1" max="168" value="6" />
          </div>
          <label class="check-row span-2"><input type="checkbox" id="src-auto" /> Publish straight away (only for sources you trust; items without a clear date are still reviewed)</label>
          <div class="span-2"><button type="submit" class="btn btn-primary btn-sm">Add source</button></div>
        </form>
      </details>
    </div>`;
}

function formatDateTime(iso) {
  return new Date(iso).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: IST });
}

function bindSourcesPanel(root) {
  const kindSel = document.getElementById('src-kind');
  const urlField = document.getElementById('src-url-field');
  const syncKind = () => {
    const k = kindSel.value;
    document.getElementById('src-hint').textContent = SOURCE_HINTS[k] || '';
    const needsUrl = ['ical', 'rss', 'webpage', 'clist'].includes(k);
    urlField.hidden = !needsUrl;
    document.getElementById('src-url').previousElementSibling.textContent = k === 'clist' ? 'Contest sites (optional)' : 'Link';
    document.getElementById('src-url').required = ['ical', 'rss', 'webpage'].includes(k);
  };
  kindSel.addEventListener('change', syncKind);
  syncKind();

  const form = document.getElementById('src-form');
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const body = {
      kind: kindSel.value,
      name: document.getElementById('src-name').value.trim(),
      url: urlField.hidden ? '' : document.getElementById('src-url').value.trim(),
      category: document.getElementById('src-category').value,
      interval_hours: Number(document.getElementById('src-interval').value) || 6,
      auto_publish: document.getElementById('src-auto').checked,
    };
    try {
      const src = await apiRequest('/api/admin/sources', { method: 'POST', body: JSON.stringify(body) });
      showToast(`Added ${src.name}. Checking it now.`);
      await runSourceNow(src.id, src.name);
    } catch (err) {
      showFormError(form, err, { name: 'src-name', url: 'src-url', interval_hours: 'src-interval' });
    }
  });

  root.querySelectorAll('.js-src-toggle').forEach((box) => {
    box.addEventListener('change', async () => {
      try {
        await apiRequest(`/api/admin/sources/${box.dataset.id}`, { method: 'PATCH', body: JSON.stringify({ [box.dataset.field]: box.checked }) });
        showToast('Source updated.');
      } catch (err) {
        box.checked = !box.checked;
        showToast(err.message);
      }
    });
  });

  root.querySelectorAll('.js-src-run').forEach((btn) => {
    btn.addEventListener('click', () => runSourceNow(btn.dataset.id, btn.dataset.name, btn));
  });

  root.querySelectorAll('.js-src-del').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const ok = await uiDialog({
        title: `Delete ${btn.dataset.name}?`,
        message: 'It stops being checked and anything from it still waiting for review is dropped. Live listings it brought in stay until they close; take any down individually below.',
        confirmLabel: 'Delete source',
        danger: true,
      });
      if (!ok) return;
      try {
        await apiRequest(`/api/admin/sources/${btn.dataset.id}`, { method: 'DELETE' });
        showToast('Source deleted.');
        renderAdminDashboard();
      } catch (err) {
        showToast(err.message);
      }
    });
  });
}

/**
 * The admin console re-renders after every action. Put keyboard focus back on the same
 * control, or on its section's heading when that control is gone (a deleted row).
 */
function rememberFocus(root) {
  const el = document.activeElement;
  const returnTo = uiDialogReturnTarget || el;
  if (!returnTo || !root.contains(returnTo) || returnTo === root) return null;
  const panel = returnTo.closest('.panel-card');
  return {
    id: returnTo.id || '',
    cls: [...returnTo.classList].find((c) => c.startsWith('js-')) || '',
    dataId: returnTo.dataset?.id || '',
    panelIndex: panel ? [...root.querySelectorAll('.panel-card')].indexOf(panel) : -1,
  };
}

function restoreFocus(root, key) {
  if (!key || (document.activeElement && document.activeElement !== document.body)) return;
  let target = key.id ? document.getElementById(key.id) : null;
  if (!target && key.cls) {
    target = [...root.querySelectorAll(`.${key.cls}`)].find((el) => el.dataset.id === key.dataId) || null;
  }
  if (!target && key.panelIndex >= 0) {
    target = root.querySelectorAll('.panel-card')[key.panelIndex]?.querySelector('h3') || null;
    target?.setAttribute('tabindex', '-1');
  }
  target?.focus({ preventScroll: true });
}

async function runSourceNow(id, name, btn = null) {
  if (btn) {
    btn.disabled = true;
    btn.textContent = 'Checking…';
  }
  try {
    const res = await apiRequest(`/api/admin/sources/${id}/run`, { method: 'POST' });
    showToast(`${name}: ${res.message}`);
  } catch (err) {
    showToast(err.message);
  }
  await renderAdminDashboard();
  loadOpportunities();
}

/* ==========================================================================
   Floating Open Doors AI Assistant
   ========================================================================== */
function openAIDrawer() {
  document.getElementById('ai-drawer').classList.add('open');
  document.getElementById('ai-chat-input')?.focus();
}

function closeAIDrawer() {
  document.getElementById('ai-drawer').classList.remove('open');
  document.getElementById('ai-fab')?.focus({ preventScroll: true });
}

function appendChatBubble(role, content, opps = []) {
  const box = document.getElementById('ai-messages');
  const div = document.createElement('div');
  div.className = `chat-bubble ${role}`;

  const oppsHtml = (opps || [])
    .map(
      (o) => `
      <button type="button" class="chat-opp-mini js-chat-opp" data-id="${o.id}">
        <strong>${esc(o.title)}</strong>
        <span>${esc(o.club_name)}, ${esc(deadlineText(o.days_left).toLowerCase())}</span>
      </button>
    `
    )
    .join('');

  div.innerHTML = `<div>${simpleMarkdown(content)}</div>${oppsHtml}`;
  box.appendChild(div);
  div.querySelectorAll('.js-chat-opp').forEach((card) => {
    card.addEventListener('click', () => openOpportunityModal(Number(card.dataset.id)));
  });
  box.scrollTop = box.scrollHeight;
}

async function loadChatHistory() {
  const box = document.getElementById('ai-messages');
  box.innerHTML = '';
  try {
    const res = await apiRequest(`/api/ai/history?session_id=${encodeURIComponent(state.aiSessionId)}`);
    if (res.messages && res.messages.length > 0) {
      res.messages.forEach((m) => appendChatBubble(m.role, m.content, m.opportunities || []));
    } else {
      appendChatBubble(
        'assistant',
        'Ask about any RVCE event listed here: who can join, deadlines, what to prepare, or what suits your year and skills. Answers come only from the current listings.'
      );
    }
  } catch {
    appendChatBubble('assistant', 'Ask about any RVCE event listed here: who can join, deadlines or what to prepare.');
  }
}

async function sendAIMessage(text) {
  const clean = (text || '').trim();
  if (!clean) return;
  appendChatBubble('user', clean);

  const box = document.getElementById('ai-messages');
  const typing = document.createElement('div');
  typing.className = 'chat-bubble assistant';
  typing.innerHTML = `<div class="typing-dots"><span></span><span></span><span></span></div>`;
  box.appendChild(typing);
  box.scrollTop = box.scrollHeight;

  const useProfile = document.getElementById('ai-consent-toggle')?.checked ?? true;
  try {
    const res = await apiRequest('/api/ai/chat', {
      method: 'POST',
      body: JSON.stringify({
        message: clean,
        session_id: state.aiSessionId,
        opportunity_id: state.aiContextOppId || state.focusedOpportunityId,
        use_profile: useProfile,
      }),
    });
    typing.remove();
    const nextStepsText =
      res.next_steps && res.next_steps.length
        ? `\n\n**Next Steps:**\n${res.next_steps.map((s) => `- ${s}`).join('\n')}`
        : '';
    appendChatBubble('assistant', `${res.reply}${nextStepsText}`, res.opportunities || []);
    document.getElementById('ai-status-sub').textContent = res.engine === 'gemini' ? 'Answers from current RVCE listings, using Gemini' : 'Answers from current RVCE listings';

    if (res.recommendations_updated && state.user) {
      state.user.conversational_signals = res.conversational_signals;
      setSession(getToken(), state.user);
      loadOpportunities();
      if (state.view === 'workspace' && state.user.role === 'student') {
        renderStudentDashboard();
      }
      showToast('Your recommendations were updated from this chat.');
    }
  } catch (err) {
    typing.remove();
    appendChatBubble('assistant', `That question could not be answered: ${err.message} Try again in a moment.`);
  }
}

/* ==========================================================================
   Bootstrap Application
   ========================================================================== */
async function initApp() {
  updateNavbar();

  // The navbar gains its bottom rule once the page scrolls
  window.addEventListener('scroll', updateNavbar, { passive: true });

  // Navigation buttons
  document.querySelectorAll('[data-nav="landing"]').forEach((el) =>
    el.addEventListener('click', (e) => {
      e.preventDefault();
      closeMobileDrawer();
      showPublicView('landing');
    })
  );
  document.querySelectorAll('[data-nav="explore"]').forEach((el) =>
    el.addEventListener('click', () => {
      closeMobileDrawer();
      showPublicView('explore-section');
    })
  );
  document.querySelectorAll('[data-scroll]').forEach((el) =>
    el.addEventListener('click', () => {
      closeMobileDrawer();
      showPublicView(el.dataset.scroll);
    })
  );

  document.getElementById('hamburger-btn').addEventListener('click', (e) => {
    const open = document.getElementById('mobile-drawer').classList.toggle('open');
    e.currentTarget.setAttribute('aria-expanded', String(open));
  });

  // Hero search hands its query to the explorer and jumps to the results.
  document.getElementById('hero-search-form').addEventListener('submit', (e) => {
    e.preventDefault();
    const q = document.getElementById('hero-q').value.trim();
    state.filters.q = q;
    document.getElementById('filter-q').value = q;
    loadOpportunities();
    showPublicView('explore-section');
  });
  document.getElementById('board-all-btn').addEventListener('click', () => {
    state.filters.sort = 'deadline';
    document.getElementById('filter-sort').value = 'deadline';
    loadOpportunities();
    showPublicView('explore-section');
  });
  document.getElementById('share-link-btn').addEventListener('click', shareOpportunityLink);
  document.getElementById('about-try-ai-btn').addEventListener('click', openAIDrawer);
  document.getElementById('about-demo-btn').addEventListener('click', () => openAuthModal('login'));

  // Modal backdrop click / Escape close
  document.getElementById('modal-backdrop').addEventListener('click', (e) => {
    if (e.target.id === 'modal-backdrop') closeModal();
  });
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape' || document.getElementById('app-dialog').open) return;
    if (document.getElementById('modal-backdrop').classList.contains('open')) closeModal();
    else if (document.getElementById('ai-drawer').classList.contains('open')) closeAIDrawer();
  });

  // Deep links (#/opportunity/12) and Back/Forward
  window.addEventListener('popstate', () => {
    state.routePushed = false;
    applyRoute();
  });

  // The server rejected the stored token (expired, password changed, account disabled).
  window.addEventListener('opendoors:session-expired', () => {
    if (!state.user) return;
    state.user = null;
    state.aiSessionId = getChatSessionId();
    clearDashRoute();
    showPublicView();
    loadOpportunities();
    loadChatHistory();
    showToast('Your session has ended. Please sign in again.');
  });

  // Explorer Filter Listeners
  let searchDebounce = null;
  document.getElementById('filter-q').addEventListener('input', (e) => {
    state.filters.q = e.target.value;
    clearTimeout(searchDebounce);
    searchDebounce = setTimeout(loadOpportunities, 220);
  });
  document.getElementById('filter-category').addEventListener('change', (e) => {
    state.filters.category = e.target.value;
    loadOpportunities();
  });
  document.getElementById('filter-year').addEventListener('change', (e) => {
    state.filters.year = e.target.value;
    loadOpportunities();
  });
  document.getElementById('filter-mode').addEventListener('change', (e) => {
    state.filters.mode = e.target.value;
    loadOpportunities();
  });
  document.getElementById('filter-sort').addEventListener('change', (e) => {
    state.filters.sort = e.target.value;
    loadOpportunities();
  });
  document.getElementById('chip-beginner').addEventListener('click', () => {
    state.filters.beginner_only = !state.filters.beginner_only;
    setToggle('chip-beginner', state.filters.beginner_only);
    loadOpportunities();
  });
  document.getElementById('chip-urgent').addEventListener('click', () => {
    state.filters.urgent_only = !state.filters.urgent_only;
    setToggle('chip-urgent', state.filters.urgent_only);
    loadOpportunities();
  });
  document.getElementById('filter-reset-btn').addEventListener('click', resetFilters);

  // AI Drawer Controls
  document.getElementById('ai-fab').addEventListener('click', openAIDrawer);
  document.getElementById('nav-ai-btn').addEventListener('click', openAIDrawer);
  document.getElementById('mobile-ai-btn').addEventListener('click', () => {
    closeMobileDrawer();
    openAIDrawer();
  });
  document.getElementById('ai-close-btn').addEventListener('click', closeAIDrawer);
  const clearContextChip = () => {
    state.aiContextOppId = null;
    const chip = document.getElementById('ai-context-chip');
    chip.textContent = '';
    chip.hidden = true;
  };
  document.getElementById('ai-context-chip')?.addEventListener('click', () => {
    clearContextChip();
    showToast('Cleared event chat context.');
  });
  document.getElementById('ai-clear-btn').addEventListener('click', async () => {
    const ok = await uiDialog({ title: 'Clear this conversation?', message: 'Your chat history with the assistant will be deleted.', confirmLabel: 'Clear' });
    if (!ok) return;
    clearContextChip();
    try {
      await apiRequest(`/api/ai/history?session_id=${encodeURIComponent(state.aiSessionId)}`, { method: 'DELETE' });
    } catch (err) {
      showToast(err.message);
    }
    loadChatHistory();
  });
  document.querySelectorAll('.suggest-pill').forEach((btn) => {
    btn.addEventListener('click', () => sendAIMessage(btn.textContent));
  });
  document.getElementById('ai-chat-form').addEventListener('submit', (e) => {
    e.preventDefault();
    const input = document.getElementById('ai-chat-input');
    const val = input.value;
    input.value = '';
    sendAIMessage(val);
  });

  // Check AI Status
  try {
    const aiStatus = await apiRequest('/api/ai/status');
    const badge = document.getElementById('ai-engine-badge');
    badge.textContent = aiStatus.gemini_configured ? `Google Gemini (${aiStatus.model})` : 'built-in search (no AI key set)';
  } catch {}

  // Refresh the stored profile; a revoked token signs the user out here.
  if (getToken()) {
    try {
      const me = await apiRequest('/api/auth/me');
      state.user = me;
      setSession(getToken(), me);
      document.getElementById('ai-consent-toggle').checked = Boolean(me.ai_profile_consent);
      updateNavbar();
    } catch {
      /* handled by the session-expired listener */
    }
  }

  await Promise.all([loadStatsAndCategories(), loadOpportunities(), loadChatHistory()]);
  applyRoute();
}

document.addEventListener('DOMContentLoaded', initApp);
