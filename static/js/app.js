import { apiRequest, clearSession, getStoredUser, getToken, setSession } from './api.js';
import { initHero3D } from './hero3d.js';
import { animateCounter, initRevealObserver } from './motion.js';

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
  aiSessionId: 'rvce-main',
  aiContextOppId: null,
};

const CATEGORY_META = [
  { name: 'Hackathon', icon: '⚡', desc: '24-hr buildathons & innovation sprints' },
  { name: 'Workshop', icon: '🛠️', desc: 'Hands-on coding, AI, ROS2 & web labs' },
  { name: 'Bootcamp', icon: '🚀', desc: 'Beginner launchpads for 1st & 2nd years' },
  { name: 'Competition', icon: '🏆', desc: 'Coding contests & startup pitches' },
  { name: 'Internship', icon: '💼', desc: 'Industry-backed micro-internships' },
  { name: 'Research', icon: '🔬', desc: 'AI/CV mentorship & paper drafting' },
  { name: 'Volunteering', icon: '🌍', desc: 'UN SDG 4 outreach & AICTE points' },
  { name: 'Seminar', icon: '🎓', desc: 'DTL showcases & research clinics' },
];

function esc(val) {
  return String(val ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function formatDate(iso) {
  if (!iso) return 'TBA';
  return new Date(iso).toLocaleDateString('en-IN', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
  });
}

function simpleMarkdown(text) {
  const safe = esc(text || '');
  return safe
    .replace(/^### (.+)$/gm, '<strong style="display:block;margin-bottom:6px;font-size:0.96rem;">$1</strong>')
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/\*(.+?)\*/g, '<em>$1</em>')
    .replace(/^- (.+)$/gm, '<div style="padding-left:10px;">• $1</div>')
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

  if (state.view === 'workspace' || window.scrollY > 36) {
    navbar.classList.add('scrolled');
  } else {
    navbar.classList.remove('scrolled');
  }

  if (state.user) {
    const dashLabel =
      state.user.role === 'admin'
        ? 'Admin Panel'
        : state.user.role === 'organiser'
          ? 'Club Studio'
          : 'My Dashboard';

    navActions.innerHTML = `
      <button class="btn btn-ghost-dark btn-sm" id="nav-dash-btn">${esc(dashLabel)}</button>
      <button class="btn btn-primary btn-sm" id="nav-logout-btn">Logout (${esc(state.user.name.split(' ')[0])})</button>
    `;
    mobileAuthSlot.innerHTML = `
      <button class="btn btn-primary btn-sm" id="m-dash-btn" style="flex:1;">${esc(dashLabel)}</button>
      <button class="btn btn-ghost-dark btn-sm" id="m-logout-btn" style="flex:1;">Logout</button>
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
      <button class="btn btn-ghost-dark btn-sm" id="nav-login-btn">Login</button>
      <button class="btn btn-primary btn-sm" id="nav-getstarted-btn">Get Started</button>
    `;
    mobileAuthSlot.innerHTML = `
      <button class="btn btn-ghost-dark btn-sm" id="mobile-login-btn" style="flex:1;">Login</button>
      <button class="btn btn-primary btn-sm" id="mobile-getstarted-btn" style="flex:1;">Get Started</button>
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
}

function showPublicView(scrollToId = null) {
  state.view = 'landing';
  document.getElementById('view-public').style.display = 'block';
  document.getElementById('view-workspace').style.display = 'none';
  updateNavbar();
  if (scrollToId) {
    setTimeout(() => {
      document.getElementById(scrollToId)?.scrollIntoView({ behavior: 'smooth' });
    }, 50);
  }
}

async function openWorkspace(tab = null) {
  if (!state.user) {
    openAuthModal('login');
    return;
  }
  state.view = 'workspace';
  if (tab) state.dashTab = tab;
  else state.dashTab = 'overview';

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
  state.aiContextOppId = null;
  showPublicView('landing');
  loadOpportunities();
  loadChatHistory();
  showToast('Logged out of Open Doors.');
}

/* ==========================================================================
   Opportunity Cards & Explorer
   ========================================================================== */
function renderOpportunityCard(opp) {
  const urgentClass = opp.days_left <= 3 ? 'badge-urgent' : 'badge-cyan';
  const matchBadge = state.user?.role === 'student'
    ? `<span class="badge badge-match">${opp.match_percent}% AI Match</span>`
    : `<span class="badge badge-blue">${esc(opp.category)}</span>`;

  const skillsHtml = (opp.required_skills || [])
    .slice(0, 4)
    .map((s) => `<span class="skill-tag">${esc(s)}</span>`)
    .join('');

  return `
    <article class="opp-card" data-opp-id="${opp.id}">
      <div class="opp-card-top">
        ${matchBadge}
        <span class="badge ${urgentClass}">${esc(opp.urgency_label)}</span>
      </div>
      <div>
        <div class="opp-club">${esc(opp.club_name)} · ${esc(opp.category)}</div>
        <h3 class="opp-title" style="margin-top:4px;">${esc(opp.title)}</h3>
      </div>
      <p class="opp-desc">${esc(opp.description)}</p>
      <div class="skill-tags">
        ${opp.beginner_friendly ? '<span class="skill-tag" style="background:#ECFDF5;color:#059669;">Beginner Friendly</span>' : ''}
        ${skillsHtml}
      </div>
      <div class="opp-meta">
        <span>📍 ${esc(opp.venue)}</span>
        <span>🏅 ${opp.activity_points || 0} Pts</span>
        <span>👥 ${opp.registrations_count || 0} joined</span>
        ${opp.feedback_count > 0 ? `<span>⭐ ${opp.avg_rating} (${opp.feedback_count})</span>` : ''}
      </div>
      <div class="opp-actions">
        <button class="btn btn-primary btn-sm js-view-opp" data-id="${opp.id}" style="flex:1;">
          ${opp.is_registered ? 'Registered ✓' : 'View & Register'}
        </button>
        <button class="icon-btn js-save-opp ${opp.is_saved ? 'saved' : ''}" data-id="${opp.id}" title="${opp.is_saved ? 'Saved' : 'Save opportunity'}">
          ${opp.is_saved ? '♥' : '♡'}
        </button>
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
      const isSaved = btn.classList.contains('saved');
      try {
        await apiRequest(`/api/opportunities/${id}/save`, { method: isSaved ? 'DELETE' : 'POST' });
        btn.classList.toggle('saved');
        btn.textContent = btn.classList.contains('saved') ? '♥' : '♡';
        showToast(isSaved ? 'Removed from saved list.' : 'Saved to your Deadline Tracker!');
      } catch (err) {
        showToast(err.message);
      }
    });
  });
}

async function loadStatsAndCategories() {
  try {
    const stats = await apiRequest('/api/opportunities/stats');
    animateCounter(document.getElementById('stat-opps'), stats.active_opportunities);
    animateCounter(document.getElementById('stat-clubs'), stats.verified_clubs);
    animateCounter(document.getElementById('stat-urgent'), stats.urgent_deadlines);

    const catGrid = document.getElementById('category-grid');
    catGrid.innerHTML = CATEGORY_META.map((cat) => {
      const count = stats.categories?.[cat.name] || 0;
      return `
        <button class="category-card js-cat-filter" data-cat="${esc(cat.name)}">
          <div class="cat-icon">${cat.icon}</div>
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <strong style="font-size:1.05rem;">${esc(cat.name)}</strong>
            <span class="badge badge-blue">${count}</span>
          </div>
          <p style="font-size:0.84rem;color:var(--text-slate);margin:8px 0 0;">${esc(cat.desc)}</p>
        </button>
      `;
    }).join('');

    catGrid.querySelectorAll('.js-cat-filter').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.filters.category = btn.dataset.cat;
        document.getElementById('filter-category').value = btn.dataset.cat;
        loadOpportunities();
        document.getElementById('explore-section')?.scrollIntoView({ behavior: 'smooth' });
      });
    });
  } catch (err) {
    console.error(err);
  }
}

async function loadOpportunities() {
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
    state.opportunities = data.items || [];

    const exploreGrid = document.getElementById('explore-opp-grid');
    const countEl = document.getElementById('explore-count');
    countEl.textContent = `Showing ${state.opportunities.length} opportunities`;

    if (state.opportunities.length === 0) {
      exploreGrid.innerHTML = `
        <div class="panel-card" style="grid-column:1/-1; text-align:center;">
          <strong>No opportunities matched your current filters.</strong>
          <p style="color:var(--text-slate); margin:8px 0 14px;">Try resetting filters or ask the Open Doors AI Assistant for recommendations.</p>
          <button class="btn btn-primary btn-sm" id="empty-reset-btn">Reset All Filters</button>
        </div>
      `;
      document.getElementById('empty-reset-btn')?.addEventListener('click', resetFilters);
    } else {
      exploreGrid.innerHTML = state.opportunities.map(renderOpportunityCard).join('');
      attachCardEvents(exploreGrid);
    }

    // Featured subset (only load once or refresh)
    const featuredData = await apiRequest('/api/opportunities?featured_only=true&sort=recommended');
    const featGrid = document.getElementById('featured-opp-grid');
    featGrid.innerHTML = (featuredData.items || []).slice(0, 6).map(renderOpportunityCard).join('');
    attachCardEvents(featGrid);
  } catch (err) {
    console.error('Failed loading opportunities', err);
  }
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
  document.getElementById('filter-category').value = 'all';
  document.getElementById('filter-year').value = '';
  document.getElementById('filter-mode').value = 'all';
  document.getElementById('filter-sort').value = 'recommended';
  document.getElementById('chip-beginner').classList.remove('active');
  document.getElementById('chip-urgent').classList.remove('active');
  loadOpportunities();
}

/* ==========================================================================
   Opportunity Detail Modal (Prep Roadmap + Teammates + ICS + AI Explain)
   ========================================================================== */
function openModal(html) {
  const backdrop = document.getElementById('modal-backdrop');
  const panel = document.getElementById('modal-panel');
  panel.innerHTML = html;
  backdrop.classList.add('open');
}

function closeModal() {
  state.focusedOpportunityId = null;
  document.getElementById('modal-backdrop').classList.remove('open');
}

async function openOpportunityModal(oppId, modalTab = 'overview') {
  try {
    const opp = await apiRequest(`/api/opportunities/${oppId}`);
    state.focusedOpportunityId = opp.id;

    const roadmap = opp.prep_roadmap || { steps: [], missing_skills: [] };
    const teammates = opp.teammate_posts || [];
    const feedbacks = opp.feedbacks || [];
    const discussions = opp.discussions || [];
    const aiSum = opp.discussion_ai_summary || { summary: '', key_points: [], sentiment: '', engine: '' };

    const reasonsHtml = (opp.match_reasons || [])
      .map((r) => `<li style="margin-bottom:4px;">${esc(r)}</li>`)
      .join('');

    const starsStr = (rating) => '★'.repeat(rating) + '☆'.repeat(5 - rating);

    openModal(`
      <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:14px;">
        <div>
          <div style="display:flex; gap:8px; flex-wrap:wrap; margin-bottom:8px;">
            <span class="badge badge-blue">${esc(opp.category)}</span>
            <span class="badge badge-purple">${esc(opp.difficulty)}</span>
            <span class="badge badge-cyan">${esc(opp.urgency_label)}</span>
            ${state.user?.role === 'student' ? `<span class="badge badge-match">${opp.match_percent}% AI Match</span>` : ''}
            ${opp.feedback_count > 0 ? `<span class="badge badge-green">⭐ ${opp.avg_rating}/5 (${opp.feedback_count})</span>` : ''}
          </div>
          <h2 style="font-size:1.5rem;">${esc(opp.title)}</h2>
          <div style="color:var(--text-slate); font-weight:600; margin-top:4px;">${esc(opp.club_name)} · ${esc(opp.venue)} (${esc(opp.mode)})</div>
        </div>
        <button class="icon-btn" id="modal-close-x" aria-label="Close modal">&times;</button>
      </div>

      <div class="dash-tabs" style="margin:16px 0;">
        <button class="dash-tab ${modalTab === 'overview' ? 'active' : ''}" data-mtab="overview">Overview &amp; Fit</button>
        <button class="dash-tab ${modalTab === 'discussion' ? 'active' : ''}" data-mtab="discussion">Discussion &amp; AI Summary (${discussions.length})</button>
        <button class="dash-tab ${modalTab === 'feedback' ? 'active' : ''}" data-mtab="feedback">Feedback (${feedbacks.length})</button>
        <button class="dash-tab ${modalTab === 'teammates' ? 'active' : ''}" data-mtab="teammates">Teammates (${teammates.length})</button>
      </div>

      <div id="modal-tab-overview" style="display:${modalTab === 'overview' ? 'block' : 'none'};">
        <p style="margin:0 0 16px; color:var(--text-slate);">${esc(opp.description)}</p>

        <div style="display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:12px; background:#F5F7FC; padding:14px; border-radius:12px; margin-bottom:16px; font-size:0.86rem;">
          <div><strong>Deadline:</strong><br/>${formatDate(opp.deadline)}</div>
          <div><strong>Event Date:</strong><br/>${formatDate(opp.event_date)}</div>
          <div><strong>Fee / Points:</strong><br/>${esc(opp.fee)} · ${opp.activity_points} AICTE Pts</div>
          <div><strong>Eligible Years:</strong><br/>Year ${(opp.eligible_years || []).join(', ')}</div>
        </div>

        <div style="margin-bottom:16px;">
          <strong>Eligibility Criteria</strong>
          <p style="margin:4px 0 0; font-size:0.9rem; color:var(--text-slate);">${esc(opp.eligibility)}</p>
        </div>

        ${reasonsHtml ? `
          <div style="background:rgba(82,107,255,0.06); border:1px solid rgba(82,107,255,0.2); border-radius:12px; padding:14px; margin-bottom:16px;">
            <strong style="color:var(--electric-blue);">AI Fit &amp; Prep Checklist</strong>
            <ul style="margin:8px 0 8px 18px; font-size:0.88rem; color:var(--text-dark);">${reasonsHtml}</ul>
            <div style="font-size:0.84rem; color:var(--text-slate); border-top:1px solid rgba(82,107,255,0.15); padding-top:8px;">
              <strong>3-Step SDG 4 Prep Plan:</strong>
              <ol style="margin:6px 0 0 18px;">${roadmap.steps.map((s) => `<li>${esc(s)}</li>`).join('')}</ol>
            </div>
          </div>
        ` : ''}

        <div style="display:flex; flex-wrap:wrap; gap:10px;">
          ${opp.is_registered
            ? `<button class="btn btn-outline-light" id="modal-cancel-reg">Cancel Registration</button>`
            : `<button class="btn btn-primary" id="modal-reg-btn">Register Now</button>`}
          <a class="btn btn-outline-light" href="/api/opportunities/${opp.id}/ics" download>Add to Calendar (.ics)</a>
          <button class="btn btn-outline-light" id="modal-ask-ai">Ask AI About Eligibility</button>
          ${opp.registration_link ? `<a class="btn btn-outline-light" href="${esc(opp.registration_link)}" target="_blank" rel="noopener">Official Link ↗</a>` : ''}
        </div>
      </div>

      <div id="modal-tab-discussion" style="display:${modalTab === 'discussion' ? 'block' : 'none'};">
        <div style="background:linear-gradient(135deg, rgba(82,107,255,0.07), rgba(64,217,255,0.09)); border:1px solid rgba(82,107,255,0.24); border-radius:14px; padding:16px; margin-bottom:16px;">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap; margin-bottom:8px;">
            <strong style="color:var(--electric-blue);">✨ AI Discussion &amp; Feedback Summary</strong>
            <div style="display:flex; gap:8px; align-items:center;">
              <span class="badge badge-cyan">${esc(aiSum.sentiment || 'Active')}</span>
              <button type="button" class="btn btn-outline-light btn-sm" id="refresh-disc-summary-btn">Refresh AI Summary</button>
            </div>
          </div>
          <p id="disc-ai-summary-text" style="margin:0 0 8px; font-size:0.9rem; color:var(--text-dark);">${esc(aiSum.summary)}</p>
          <ul id="disc-ai-summary-points" style="margin:0 0 0 18px; font-size:0.84rem; color:var(--text-slate);">
            ${(aiSum.key_points || []).map((kp) => `<li style="margin-bottom:3px;">${esc(kp)}</li>`).join('')}
          </ul>
        </div>

        <div style="display:flex; flex-direction:column; gap:10px; max-height:240px; overflow-y:auto; margin-bottom:14px;">
          ${discussions.length
            ? discussions.map((d) => `
              <div style="padding:11px 13px; border-radius:12px; border:1px solid var(--border-light); background:${d.user_role === 'organiser' ? '#EEF4FF' : '#FAFBFD'};">
                <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; font-size:0.82rem;">
                  <span>
                    <strong>${esc(d.user_name)}</strong>
                    <span class="badge ${d.user_role === 'organiser' ? 'badge-blue' : 'badge-purple'}" style="margin-left:6px; font-size:0.68rem;">
                      ${d.user_role === 'organiser' ? 'Club Organiser' : `Yr ${d.year_of_study} ${esc(d.department)}`}
                    </span>
                  </span>
                  <span style="color:var(--text-muted);">${formatDate(d.created_at)}</span>
                </div>
                <div style="margin-top:6px; font-size:0.9rem; color:var(--text-dark);">${esc(d.message)}</div>
              </div>
            `).join('')
            : '<div style="font-size:0.88rem; color:var(--text-slate);">No discussion posts yet. Ask a question about teams, prerequisites, or venue!</div>'}
        </div>

        ${state.user ? `
          <form id="discussion-post-form" style="display:flex; gap:8px;">
            <input type="text" id="disc-msg-input" class="input-ctrl" placeholder="Ask a question or share an update with participants..." required />
            <button type="submit" class="btn btn-primary btn-sm">Post</button>
          </form>
        ` : `<button type="button" class="btn btn-outline-light btn-sm" id="disc-login-prompt">Sign in to join the discussion</button>`}
      </div>

      <div id="modal-tab-feedback" style="display:${modalTab === 'feedback' ? 'block' : 'none'};">
        <div style="display:flex; justify-content:space-between; align-items:center; background:#F5F7FC; padding:14px 16px; border-radius:12px; margin-bottom:14px;">
          <div>
            <strong style="font-size:1.1rem;">${opp.avg_rating ? `⭐ ${opp.avg_rating} / 5.0` : 'No Ratings Yet'}</strong>
            <div style="font-size:0.82rem; color:var(--text-slate);">Based on ${feedbacks.length} student review${feedbacks.length === 1 ? '' : 's'}</div>
          </div>
          <span class="badge badge-green">Verified Student Feedback</span>
        </div>

        ${state.user?.role === 'student' ? `
          <form id="feedback-form" style="background:#FAFBFD; border:1px solid var(--border-light); border-radius:12px; padding:14px; margin-bottom:16px;">
            <div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:10px; flex-wrap:wrap; gap:8px;">
              <strong style="font-size:0.92rem;">Share Your Event Feedback</strong>
              <div id="star-picker" style="display:flex; gap:4px;">
                ${[1, 2, 3, 4, 5].map((n) => `<button type="button" class="star-btn active" data-star="${n}" style="background:none;border:none;font-size:1.35rem;color:#F59E0B;padding:0 2px;">★</button>`).join('')}
              </div>
              <input type="hidden" id="fb-rating-val" value="5" />
            </div>
            <div style="display:flex; gap:8px;">
              <input type="text" id="fb-comment-input" class="input-ctrl" placeholder="How was the mentorship, difficulty, or organisation?" required />
              <button type="submit" class="btn btn-primary btn-sm">Submit</button>
            </div>
          </form>
        ` : `<div style="font-size:0.85rem; color:var(--text-slate); margin-bottom:12px;">Sign in as a Student to leave a star rating and review.</div>`}

        <div style="display:flex; flex-direction:column; gap:10px; max-height:240px; overflow-y:auto;">
          ${feedbacks.length
            ? feedbacks.map((f) => `
              <div style="padding:12px 14px; border-radius:12px; border:1px solid var(--border-light); background:#FFFFFF;">
                <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
                  <strong>${esc(f.user_name)} <span style="font-weight:500; color:var(--text-slate); font-size:0.82rem;">(Yr ${f.year_of_study} ${esc(f.department)})</span></strong>
                  <span style="color:#F59E0B; font-weight:700; letter-spacing:1px;">${starsStr(f.rating)}</span>
                </div>
                <p style="margin:6px 0 0; font-size:0.88rem; color:var(--text-slate);">${esc(f.comment)}</p>
              </div>
            `).join('')
            : '<div style="font-size:0.88rem; color:var(--text-slate);">No reviews yet. Be the first student to rate this event!</div>'}
        </div>
      </div>

      <div id="modal-tab-teammates" style="display:${modalTab === 'teammates' ? 'block' : 'none'};">
        <div style="display:flex; flex-direction:column; gap:8px; margin-bottom:12px;">
          ${teammates.length
            ? teammates.map((t) => `
              <div style="padding:10px 12px; background:#F8FAFC; border:1px solid var(--border-light); border-radius:10px; font-size:0.86rem;">
                <strong>${esc(t.student_name)}</strong> (Yr ${t.year_of_study} ${esc(t.department)}) · Looking for: <em>${esc((t.looking_for_skills || []).join(', '))}</em>
                <div style="color:var(--text-slate); margin-top:3px;">${esc(t.message)}</div>
              </div>
            `).join('')
            : '<div style="font-size:0.86rem; color:var(--text-slate);">No teammate posts yet. Be the first to post!</div>'}
        </div>
        ${state.user?.role === 'student' ? `
          <form id="teammate-post-form" style="display:flex; gap:8px; flex-wrap:wrap;">
            <input type="text" id="tm-skills" class="input-ctrl" style="flex:1; min-width:160px;" placeholder="Skills needed (e.g. UI/UX, Python)" />
            <input type="text" id="tm-msg" class="input-ctrl" style="flex:2; min-width:200px;" placeholder="Introduce yourself & team goal..." required />
            <button class="btn btn-primary btn-sm" type="submit">Post</button>
          </form>
        ` : ''}
      </div>
    `);

    document.getElementById('modal-close-x')?.addEventListener('click', closeModal);
    document.querySelectorAll('[data-mtab]').forEach((tabBtn) => {
      tabBtn.addEventListener('click', () => openOpportunityModal(opp.id, tabBtn.dataset.mtab));
    });

    document.getElementById('modal-ask-ai')?.addEventListener('click', () => {
      state.aiContextOppId = opp.id;
      const chip = document.getElementById('ai-context-chip');
      chip.textContent = `Context: ${opp.title.slice(0, 18)}... ×`;
      chip.title = 'Click to clear event context';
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
        showToast(`AI Summary refreshed (${res.engine})!`);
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
        showToast('Comment posted to discussion!');
        openOpportunityModal(opp.id, 'discussion');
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
          sb.style.color = Number(sb.dataset.star) <= val ? '#F59E0B' : '#CBD5E1';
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
        showToast('Feedback submitted! Thank you.');
        await openOpportunityModal(opp.id, 'feedback');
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
      const teamName = prompt('Optional Team Name (leave blank for solo):', '') || '';
      try {
        await apiRequest(`/api/opportunities/${opp.id}/register`, {
          method: 'POST',
          body: JSON.stringify({ team_name: teamName, notes: '' }),
        });
        showToast(`Registered for ${opp.title}!`);
        await openOpportunityModal(opp.id, 'overview');
        loadOpportunities();
      } catch (err) {
        showToast(err.message);
      }
    });

    document.getElementById('modal-cancel-reg')?.addEventListener('click', async () => {
      try {
        await apiRequest(`/api/opportunities/${opp.id}/register`, { method: 'DELETE' });
        showToast('Registration cancelled.');
        await openOpportunityModal(opp.id, 'overview');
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
        showToast('Teammate post added!');
        openOpportunityModal(opp.id, 'teammates');
      } catch (err) {
        showToast(err.message);
      }
    });
  } catch (err) {
    showToast(err.message);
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

  const demoButtonsHtml = [
    ...demoData.students.map((d) => `<button type="button" class="toggle-chip js-demo-login" data-email="${esc(d.email)}" data-pass="${esc(d.password)}">🎓 ${esc(d.label)}</button>`),
    ...demoData.organisers.map((d) => `<button type="button" class="toggle-chip js-demo-login" data-email="${esc(d.email)}" data-pass="${esc(d.password)}">🏛️ ${esc(d.label)}</button>`),
    ...demoData.admin.map((d) => `<button type="button" class="toggle-chip js-demo-login" data-email="${esc(d.email)}" data-pass="${esc(d.password)}">🛡️ ${esc(d.label)}</button>`),
  ].join('');

  openModal(`
    <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:16px;">
      <h2 style="font-size:1.45rem;">OPEN DOORS · RVCE Access</h2>
      <button class="icon-btn" id="auth-close-x">&times;</button>
    </div>

    <div class="dash-tabs" style="margin-bottom:18px;">
      <button class="dash-tab ${mode === 'login' ? 'active' : ''}" data-auth-tab="login">Login</button>
      <button class="dash-tab ${mode === 'register-student' ? 'active' : ''}" data-auth-tab="register-student">Student Sign Up</button>
      <button class="dash-tab ${mode === 'register-organiser' ? 'active' : ''}" data-auth-tab="register-organiser">Club / Organiser Sign Up</button>
    </div>

    <div id="auth-form-container"></div>

    <div style="margin-top:20px; padding-top:16px; border-top:1px solid var(--border-light);">
      <div style="font-size:0.8rem; font-weight:700; color:var(--text-slate); margin-bottom:10px; text-transform:uppercase;">
        1-Click RVCE Demo Login (For Live Evaluation)
      </div>
      <div style="display:flex; flex-wrap:wrap; gap:8px;">
        ${demoButtonsHtml}
      </div>
    </div>
  `);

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
      <form id="login-form" style="display:flex; flex-direction:column; gap:12px;">
        <input type="email" id="login-email" class="input-ctrl" placeholder="RVCE Email (e.g. aarav.cs26@rvce.edu.in)" required />
        <input type="password" id="login-password" class="input-ctrl" placeholder="Password" required />
        <button type="submit" class="btn btn-primary">Sign In</button>
      </form>
    `;
    document.getElementById('login-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      await performLogin(
        document.getElementById('login-email').value,
        document.getElementById('login-password').value
      );
    });
  } else if (mode === 'register-student') {
    container.innerHTML = `
      <form id="reg-student-form" style="display:grid; grid-template-columns:1fr 1fr; gap:12px;">
        <input type="text" id="rs-name" class="input-ctrl" placeholder="Full Name" required />
        <input type="email" id="rs-email" class="input-ctrl" placeholder="RVCE Email" required />
        <input type="password" id="rs-pass" class="input-ctrl" placeholder="Password (min 6 chars)" minlength="6" required />
        <input type="text" id="rs-usn" class="input-ctrl" placeholder="USN (e.g. 1RV26CS001)" />
        <select id="rs-dept" class="select-ctrl">
          <option value="CSE">CSE</option><option value="ISE">ISE</option><option value="AI&ML">AI&amp;ML</option>
          <option value="ECE">ECE</option><option value="ME">ME</option><option value="EEE">EEE</option>
        </select>
        <select id="rs-year" class="select-ctrl">
          <option value="1">1st Year</option><option value="2">2nd Year</option>
          <option value="3">3rd Year</option><option value="4">4th Year</option>
        </select>
        <select id="rs-exp" class="select-ctrl">
          <option value="Beginner">Beginner</option><option value="Intermediate">Intermediate</option><option value="Advanced">Advanced</option>
        </select>
        <input type="text" id="rs-skills" class="input-ctrl" placeholder="Skills (Python, HTML, Git)" />
        <input type="text" id="rs-interests" class="input-ctrl" style="grid-column:1/-1;" placeholder="Interests (AI, Hackathons, Robotics, SDG 4)" />
        <label style="grid-column:1/-1; font-size:0.85rem; color:var(--text-slate); display:flex; align-items:center; gap:8px;">
          <input type="checkbox" id="rs-consent" checked /> Allow Open Doors AI to use my profile for personalised recommendations
        </label>
        <button type="submit" class="btn btn-primary" style="grid-column:1/-1;">Create Student Account</button>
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
        showToast(err.message);
      }
    });
  } else {
    container.innerHTML = `
      <form id="reg-org-form" style="display:flex; flex-direction:column; gap:12px;">
        <input type="text" id="ro-name" class="input-ctrl" placeholder="Coordinator Name" required />
        <input type="email" id="ro-email" class="input-ctrl" placeholder="Club Official Email" required />
        <input type="password" id="ro-pass" class="input-ctrl" placeholder="Password (min 6 chars)" minlength="6" required />
        <input type="text" id="ro-club" class="input-ctrl" placeholder="Club / Chapter Name (e.g. DSC RVCE)" required />
        <textarea id="ro-desc" class="textarea-ctrl" rows="3" placeholder="Brief description of club activities..."></textarea>
        <button type="submit" class="btn btn-primary">Register Organiser Account</button>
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
        showToast(err.message);
      }
    });
  }
}

async function performLogin(email, password) {
  try {
    const res = await apiRequest('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    });
    handleAuthSuccess(res);
  } catch (err) {
    showToast(err.message);
  }
}

function handleAuthSuccess(res) {
  setSession(res.access_token, res.user);
  state.user = res.user;
  document.getElementById('ai-consent-toggle').checked = Boolean(res.user.ai_profile_consent);
  closeModal();
  updateNavbar();
  loadOpportunities();
  loadChatHistory();
  showToast(`Welcome, ${res.user.name}!`);
  openWorkspace();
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

    root.innerHTML = `
      <div class="dash-header">
        <div>
          <span class="badge badge-cyan" style="margin-bottom:8px;">Student Dashboard · RVCE</span>
          <h2 style="font-size:1.7rem;">Welcome back, ${esc(u.name)}</h2>
          <div style="color:#B4BED6; font-size:0.9rem; margin-top:4px;">
            Year ${u.year_of_study} · ${esc(u.department)} · ${esc(u.experience_level)} · Skills: ${esc((u.skills || []).join(', ') || 'None yet')}
          </div>
        </div>
        <div style="display:flex; gap:10px; flex-wrap:wrap;">
          <button class="btn btn-ghost-dark btn-sm" id="stu-explore-btn">Explore All</button>
          <button class="btn btn-primary btn-sm" id="stu-ai-btn">Ask Campus AI</button>
        </div>
      </div>

      <div class="kpi-grid">
        <div class="kpi-card"><div class="kpi-num">${data.summary.registered_count}</div><div class="kpi-label">Registered Events</div></div>
        <div class="kpi-card"><div class="kpi-num">${data.summary.saved_count}</div><div class="kpi-label">Saved Opportunities</div></div>
        <div class="kpi-card"><div class="kpi-num">${data.summary.potential_activity_points}</div><div class="kpi-label">Potential AICTE Points</div></div>
        <div class="kpi-card"><div class="kpi-num">${data.summary.unread_notifications}</div><div class="kpi-label">Unread Alerts</div></div>
      </div>

      <div class="dash-tabs">
        <button class="dash-tab ${state.dashTab === 'overview' ? 'active' : ''}" data-tab="overview">AI Recommendations (${data.recommendations.length})</button>
        <button class="dash-tab ${state.dashTab === 'registrations' ? 'active' : ''}" data-tab="registrations">My Registrations (${data.registrations.length})</button>
        <button class="dash-tab ${state.dashTab === 'saved' ? 'active' : ''}" data-tab="saved">Saved (${data.saved.length})</button>
        <button class="dash-tab ${state.dashTab === 'deadlines' ? 'active' : ''}" data-tab="deadlines">Deadline Tracker</button>
        <button class="dash-tab ${state.dashTab === 'notifications' ? 'active' : ''}" data-tab="notifications">Notifications (${data.notifications.length})</button>
        <button class="dash-tab ${state.dashTab === 'profile' ? 'active' : ''}" data-tab="profile">Profile &amp; AI Settings</button>
      </div>

      <div id="stu-tab-body"></div>
    `;

    document.getElementById('stu-explore-btn').addEventListener('click', () => showPublicView('explore-section'));
    document.getElementById('stu-ai-btn').addEventListener('click', openAIDrawer);
    root.querySelectorAll('[data-tab]').forEach((t) => {
      t.addEventListener('click', () => {
        state.dashTab = t.dataset.tab;
        renderStudentDashboard();
      });
    });

    const body = document.getElementById('stu-tab-body');
    if (state.dashTab === 'overview') {
      body.innerHTML = `<div class="opp-grid">${data.recommendations.map(renderOpportunityCard).join('')}</div>`;
      attachCardEvents(body);
    } else if (state.dashTab === 'registrations') {
      body.innerHTML = data.registrations.length
        ? `<div class="opp-grid">${data.registrations.map((r) => `
            <div class="opp-card">
              <div class="opp-card-top">
                <span class="badge badge-green">Registered ✓</span>
                <span class="badge badge-blue">${r.activity_points} Pts</span>
              </div>
              <h3 class="opp-title">${esc(r.title)}</h3>
              <div class="opp-club">${esc(r.club_name)} · ${esc(r.venue)}</div>
              <div style="font-size:0.86rem; color:var(--text-slate);">Event Date: ${formatDate(r.event_date)} ${r.team_name ? `· Team: <strong>${esc(r.team_name)}</strong>` : ''}</div>
              <div class="opp-actions">
                <button class="btn btn-outline-light btn-sm js-view-opp" data-id="${r.id}">Manage / View Details</button>
                <a class="btn btn-primary btn-sm" href="/api/opportunities/${r.id}/ics" download>Calendar .ics</a>
              </div>
            </div>
          `).join('')}</div>`
        : `<div class="panel-card">No registrations yet. Explore AI recommendations to join an RVCE event!</div>`;
      attachCardEvents(body);
    } else if (state.dashTab === 'saved') {
      body.innerHTML = data.saved.length
        ? `<div class="opp-grid">${data.saved.map(renderOpportunityCard).join('')}</div>`
        : `<div class="panel-card">No saved opportunities yet. Click the ♥ icon on any card to bookmark it.</div>`;
      attachCardEvents(body);
    } else if (state.dashTab === 'deadlines') {
      body.innerHTML = `
        <div class="panel-card">
          <h3 style="margin-bottom:14px;">Upcoming Deadline Tracker</h3>
          <table class="data-table">
            <thead><tr><th>Opportunity</th><th>Club</th><th>Deadline</th><th>Urgency</th><th>Action</th></tr></thead>
            <tbody>
              ${data.deadline_tracker.map((d) => `
                <tr>
                  <td><strong>${esc(d.title)}</strong></td>
                  <td>${esc(d.club_name)}</td>
                  <td>${formatDate(d.deadline)}</td>
                  <td><span class="badge ${d.days_left <= 3 ? 'badge-urgent' : 'badge-cyan'}">${esc(d.urgency_label)}</span></td>
                  <td>
                    <button class="btn btn-outline-light btn-sm js-view-opp" data-id="${d.id}">Open</button>
                    <a class="btn btn-outline-light btn-sm" href="/api/opportunities/${d.id}/ics" download>.ics</a>
                  </td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>
      `;
      attachCardEvents(body);
    } else if (state.dashTab === 'notifications') {
      body.innerHTML = `
        <div class="panel-card">
          <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:14px;">
            <h3>Notifications &amp; Alerts</h3>
            <button class="btn btn-outline-light btn-sm" id="mark-all-read-btn">Mark All Read</button>
          </div>
          <div style="display:flex; flex-direction:column; gap:10px;">
            ${data.notifications.map((n) => `
              <div style="padding:12px 14px; border-radius:12px; border:1px solid var(--border-light); background:${n.is_read ? '#fff' : '#EEF4FF'}; display:flex; justify-content:space-between; align-items:center; gap:12px;">
                <div>
                  <strong>${esc(n.title)}</strong>
                  <div style="font-size:0.86rem; color:var(--text-slate);">${esc(n.message)}</div>
                </div>
                ${n.opportunity_id ? `<button class="btn btn-outline-light btn-sm js-view-opp" data-id="${n.opportunity_id}">View</button>` : ''}
              </div>
            `).join('')}
          </div>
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
          <h3 style="margin-bottom:14px;">Update Student Profile (Feeds AI Recommendation Engine)</h3>
          <form id="stu-profile-form" style="display:grid; grid-template-columns:1fr 1fr; gap:12px;">
            <input type="text" id="sp-name" class="input-ctrl" value="${esc(u.name)}" placeholder="Full Name" />
            <input type="text" id="sp-dept" class="input-ctrl" value="${esc(u.department)}" placeholder="Department" />
            <select id="sp-year" class="select-ctrl">
              ${[1, 2, 3, 4].map((y) => `<option value="${y}" ${u.year_of_study === y ? 'selected' : ''}>Year ${y}</option>`).join('')}
            </select>
            <select id="sp-exp" class="select-ctrl">
              ${['Beginner', 'Intermediate', 'Advanced'].map((e) => `<option value="${e}" ${u.experience_level === e ? 'selected' : ''}>${e}</option>`).join('')}
            </select>
            <input type="text" id="sp-skills" class="input-ctrl" style="grid-column:1/-1;" value="${esc((u.skills || []).join(', '))}" placeholder="Skills (comma separated)" />
            <input type="text" id="sp-interests" class="input-ctrl" style="grid-column:1/-1;" value="${esc((u.interests || []).join(', '))}" placeholder="Interests (comma separated)" />
            <input type="text" id="sp-cats" class="input-ctrl" style="grid-column:1/-1;" value="${esc((u.preferred_categories || []).join(', '))}" placeholder="Preferred Categories (Hackathon, Workshop...)" />
            <label style="grid-column:1/-1; display:flex; align-items:center; gap:8px; font-size:0.9rem;">
              <input type="checkbox" id="sp-consent" ${u.ai_profile_consent ? 'checked' : ''} /> Grant Open Doors AI Assistant permission to use my profile
            </label>
            <label style="grid-column:1/-1; display:flex; align-items:center; gap:8px; font-size:0.9rem;">
              <input type="checkbox" id="sp-conv-consent" ${u.ai_conversation_consent !== false ? 'checked' : ''} /> Personalise my recommendations based on topics from my AI Assistant conversations
            </label>
            <button type="submit" class="btn btn-primary" style="grid-column:1/-1;">Save Profile &amp; Refresh AI Matches</button>
          </form>
        </div>

        <div class="panel-card">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap; margin-bottom:10px;">
            <div>
              <h3 style="margin:0;">Privacy Transparency: Topics Learned from AI Chats</h3>
              <p style="margin:4px 0 0; font-size:0.84rem; color:var(--text-slate);">
                Only short topic tags are stored when chat personalisation is enabled—never raw chat transcripts.
              </p>
            </div>
            <button type="button" class="btn btn-outline-light btn-sm" id="clear-ai-signals-btn">Reset Learned Topics</button>
          </div>
          <div class="skill-tags">
            ${learnedTopics.length
              ? learnedTopics.map((t) => `<span class="skill-tag" style="background:#EEF2FF;color:var(--electric-blue);font-weight:600;">${esc(t)}</span>`).join('')
              : '<span style="font-size:0.86rem; color:var(--text-slate);">No conversational topics stored yet.</span>'}
          </div>
        </div>
      `;
      document.getElementById('clear-ai-signals-btn')?.addEventListener('click', async () => {
        const res = await apiRequest('/api/ai/signals', { method: 'DELETE' });
        state.user.conversational_signals = res.conversational_signals;
        setSession(getToken(), state.user);
        showToast('Cleared all AI-learned chat topics.');
        loadOpportunities();
        renderStudentDashboard();
      });
      document.getElementById('stu-profile-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const updated = await apiRequest('/api/auth/profile', {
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
    const data = await apiRequest('/api/organiser/overview');
    const nowPlus7 = new Date(Date.now() + 7 * 86400000).toISOString().slice(0, 16);
    const nowPlus14 = new Date(Date.now() + 14 * 86400000).toISOString().slice(0, 16);

    root.innerHTML = `
      <div class="dash-header">
        <div>
          <span class="badge ${data.is_approved ? 'badge-green' : 'badge-urgent'}" style="margin-bottom:8px;">
            ${data.is_approved ? 'Verified RVCE Organiser' : 'Pending Admin Approval'}
          </span>
          <h2 style="font-size:1.7rem;">${esc(data.club_name)} Studio</h2>
          <div style="color:#B4BED6; font-size:0.9rem;">Publish opportunities, parse WhatsApp notices with AI, and manage student registrations.</div>
        </div>
        <button class="btn btn-ghost-dark btn-sm" id="org-explore-btn">View Public Feed</button>
      </div>

      <div class="kpi-grid">
        <div class="kpi-card"><div class="kpi-num">${data.metrics.total_opportunities}</div><div class="kpi-label">Club Opportunities</div></div>
        <div class="kpi-card"><div class="kpi-num">${data.metrics.published_count}</div><div class="kpi-label">Published Live</div></div>
        <div class="kpi-card"><div class="kpi-num">${data.metrics.total_registrations}</div><div class="kpi-label">Total Student Signups</div></div>
        <div class="kpi-card"><div class="kpi-num">${data.is_approved ? 'Active' : 'Pending'}</div><div class="kpi-label">Verification Status</div></div>
      </div>

      <div class="panel-card">
        <h3 style="margin-bottom:8px;">✨ AI Quick-Fill from WhatsApp / Email / PDF Notice</h3>
        <p style="font-size:0.86rem; color:var(--text-slate); margin-top:0;">Paste a raw WhatsApp announcement below and let AI auto-populate the event form.</p>
        <textarea id="ai-notice-raw" class="textarea-ctrl" rows="3" placeholder="Example: Coding Club RVCE presents CloudSprint Hackathon! Venue: IEM Auditorium. Open to 1st & 2nd year students, beginner-friendly, Free entry, 15 AICTE points. Skills: Python, Git. Register at https://rvce.edu.in/cloudsprint"></textarea>
        <div style="display:flex; gap:10px; margin-top:10px; flex-wrap:wrap;">
          <button type="button" class="btn btn-primary btn-sm" id="ai-parse-btn">Auto-Fill with AI</button>
        </div>
      </div>

      <div class="panel-card">
        <h3 style="margin-bottom:14px;">Publish New Opportunity</h3>
        <form id="create-opp-form" style="display:grid; grid-template-columns:1fr 1fr; gap:12px;">
          <input type="text" id="co-title" class="input-ctrl" placeholder="Opportunity Title" required />
          <select id="co-cat" class="select-ctrl">
            ${CATEGORY_META.map((c) => `<option value="${c.name}">${c.name}</option>`).join('')}
          </select>
          <input type="text" id="co-venue" class="input-ctrl" placeholder="Venue (e.g. IEM Auditorium, RVCE)" required />
          <select id="co-mode" class="select-ctrl">
            <option value="Offline">Offline</option><option value="Online">Online</option><option value="Hybrid">Hybrid</option>
          </select>
          <label style="font-size:0.82rem; color:var(--text-slate);">Registration Deadline<input type="datetime-local" id="co-deadline" class="input-ctrl" value="${nowPlus7}" required /></label>
          <label style="font-size:0.82rem; color:var(--text-slate);">Event Date<input type="datetime-local" id="co-eventdate" class="input-ctrl" value="${nowPlus14}" required /></label>
          <input type="text" id="co-skills" class="input-ctrl" placeholder="Required Skills (Python, Git, Figma)" />
          <input type="number" id="co-points" class="input-ctrl" value="15" placeholder="AICTE Activity Points" />
          <input type="text" id="co-elig" class="input-ctrl" style="grid-column:1/-1;" value="Open to all RVCE students (1st to 4th Year)" placeholder="Eligibility Criteria" />
          <input type="text" id="co-link" class="input-ctrl" style="grid-column:1/-1;" placeholder="Registration / External URL (optional)" />
          <textarea id="co-desc" class="textarea-ctrl" style="grid-column:1/-1;" rows="3" placeholder="Detailed description..." required></textarea>
          <label style="display:flex; align-items:center; gap:8px; font-size:0.88rem;">
            <input type="checkbox" id="co-beginner" checked /> Beginner-Friendly (SDG 4 Inclusive)
          </label>
          <button type="submit" class="btn btn-primary">Publish Opportunity</button>
        </form>
      </div>

      <div class="panel-card">
        <h3 style="margin-bottom:14px;">Manage Club Opportunities</h3>
        <table class="data-table">
          <thead><tr><th>Title</th><th>Category</th><th>Deadline</th><th>Registrations</th><th>Actions</th></tr></thead>
          <tbody>
            ${data.opportunities.map((o) => `
              <tr>
                <td><strong>${esc(o.title)}</strong></td>
                <td>${esc(o.category)}</td>
                <td>${formatDate(o.deadline)}</td>
                <td><span class="badge badge-blue">${o.registrations_count}</span></td>
                <td style="display:flex; gap:6px;">
                  <button class="btn btn-outline-light btn-sm js-org-regs" data-id="${o.id}">Participants</button>
                  <button class="btn btn-outline-light btn-sm js-org-del" data-id="${o.id}">Delete</button>
                </td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      </div>
    `;

    document.getElementById('org-explore-btn').addEventListener('click', () => showPublicView('explore-section'));

    document.getElementById('ai-parse-btn').addEventListener('click', async () => {
      const raw = document.getElementById('ai-notice-raw').value.trim();
      if (raw.length < 10) return showToast('Paste a longer notice text first.');
      try {
        const parsed = await apiRequest('/api/ai/parse-notice', {
          method: 'POST',
          body: JSON.stringify({ raw_text: raw }),
        });
        if (parsed.title) document.getElementById('co-title').value = parsed.title;
        if (parsed.category) document.getElementById('co-cat').value = parsed.category;
        if (parsed.venue) document.getElementById('co-venue').value = parsed.venue;
        if (parsed.mode) document.getElementById('co-mode').value = parsed.mode;
        if (parsed.required_skills) document.getElementById('co-skills').value = parsed.required_skills.join(', ');
        if (parsed.activity_points != null) document.getElementById('co-points').value = parsed.activity_points;
        if (parsed.eligibility) document.getElementById('co-elig').value = parsed.eligibility;
        if (parsed.registration_link) document.getElementById('co-link').value = parsed.registration_link;
        if (parsed.description) document.getElementById('co-desc').value = parsed.description;
        document.getElementById('co-beginner').checked = Boolean(parsed.beginner_friendly);
        showToast(`Auto-filled via ${parsed.parser_engine}!`);
      } catch (err) {
        showToast(err.message);
      }
    });

    document.getElementById('create-opp-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        await apiRequest('/api/opportunities', {
          method: 'POST',
          body: JSON.stringify({
            title: document.getElementById('co-title').value,
            category: document.getElementById('co-cat').value,
            venue: document.getElementById('co-venue').value,
            mode: document.getElementById('co-mode').value,
            deadline: new Date(document.getElementById('co-deadline').value).toISOString(),
            event_date: new Date(document.getElementById('co-eventdate').value).toISOString(),
            required_skills: document.getElementById('co-skills').value.split(',').map((s) => s.trim()).filter(Boolean),
            activity_points: Number(document.getElementById('co-points').value) || 10,
            eligibility: document.getElementById('co-elig').value,
            registration_link: document.getElementById('co-link').value,
            description: document.getElementById('co-desc').value,
            beginner_friendly: document.getElementById('co-beginner').checked,
            difficulty: document.getElementById('co-beginner').checked ? 'Beginner' : 'Intermediate',
            tags: [document.getElementById('co-cat').value, 'RVCE'],
          }),
        });
        showToast('Opportunity published!');
        loadOpportunities();
        renderOrganiserDashboard();
      } catch (err) {
        showToast(err.message);
      }
    });

    root.querySelectorAll('.js-org-regs').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const res = await apiRequest(`/api/opportunities/${btn.dataset.id}/registrations`);
        openModal(`
          <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:14px;">
            <h3>Participants: ${esc(res.opportunity_title)}</h3>
            <button class="icon-btn" id="p-close">&times;</button>
          </div>
          ${res.items.length
            ? `<table class="data-table"><thead><tr><th>Name</th><th>USN</th><th>Dept / Yr</th><th>Team</th></tr></thead><tbody>
                ${res.items.map((p) => `<tr><td>${esc(p.student_name)}</td><td>${esc(p.usn || '-')}</td><td>${esc(p.department)} Yr ${p.year_of_study}</td><td>${esc(p.team_name || 'Solo')}</td></tr>`).join('')}
              </tbody></table>`
            : '<p>No students registered yet.</p>'}
        `);
        document.getElementById('p-close')?.addEventListener('click', closeModal);
      });
    });

    root.querySelectorAll('.js-org-del').forEach((btn) => {
      btn.addEventListener('click', async () => {
        if (!confirm('Delete this opportunity?')) return;
        await apiRequest(`/api/opportunities/${btn.dataset.id}`, { method: 'DELETE' });
        showToast('Deleted.');
        renderOrganiserDashboard();
        loadOpportunities();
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
  try {
    const data = await apiRequest('/api/admin/overview');
    const k = data.kpis;

    root.innerHTML = `
      <div class="dash-header">
        <div>
          <span class="badge badge-purple" style="margin-bottom:8px;">Platform Governance · UN SDG 4</span>
          <h2 style="font-size:1.7rem;">Open Doors Admin Console</h2>
          <div style="color:#B4BED6; font-size:0.9rem;">Manage RVCE clubs, moderate opportunities, and track inclusive student participation.</div>
        </div>
        <button class="btn btn-ghost-dark btn-sm" id="adm-explore-btn">Public Explorer</button>
      </div>

      <div class="kpi-grid">
        <div class="kpi-card"><div class="kpi-num">${k.total_users}</div><div class="kpi-label">Total Users (${k.students_count} Students)</div></div>
        <div class="kpi-card"><div class="kpi-num">${k.pending_organisers}</div><div class="kpi-label">Pending Club Approvals</div></div>
        <div class="kpi-card"><div class="kpi-num">${k.published_opportunities}</div><div class="kpi-label">Live Opportunities</div></div>
        <div class="kpi-card"><div class="kpi-num">${k.sdg4_beginner_ratio_pct}%</div><div class="kpi-label">SDG 4 Beginner-Inclusive Ratio</div></div>
      </div>

      <div class="panel-card">
        <h3 style="margin-bottom:14px;">User &amp; Club Verification Management</h3>
        <table class="data-table">
          <thead><tr><th>Name / Club</th><th>Email</th><th>Role</th><th>Status</th><th>Actions</th></tr></thead>
          <tbody>
            ${data.users.map((u) => `
              <tr>
                <td><strong>${esc(u.club_name || u.name)}</strong></td>
                <td>${esc(u.email)}</td>
                <td><span class="badge badge-blue">${esc(u.role)}</span></td>
                <td>
                  ${u.role === 'organiser' ? `<span class="badge ${u.is_approved ? 'badge-green' : 'badge-urgent'}">${u.is_approved ? 'Approved' : 'Pending'}</span>` : ''}
                  <span class="badge ${u.is_active ? 'badge-green' : 'badge-urgent'}">${u.is_active ? 'Active' : 'Disabled'}</span>
                </td>
                <td style="display:flex; gap:6px; flex-wrap:wrap;">
                  ${u.role === 'organiser' ? `<button class="btn btn-outline-light btn-sm js-adm-approve" data-id="${u.id}" data-val="${!u.is_approved}">${u.is_approved ? 'Revoke' : 'Approve Club'}</button>` : ''}
                  ${u.role !== 'admin' ? `<button class="btn btn-outline-light btn-sm js-adm-active" data-id="${u.id}" data-val="${!u.is_active}">${u.is_active ? 'Deactivate' : 'Activate'}</button>` : ''}
                </td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      </div>

      <div class="panel-card">
        <h3 style="margin-bottom:14px;">Opportunity Moderation</h3>
        <table class="data-table">
          <thead><tr><th>Title</th><th>Club</th><th>Registrations</th><th>Status</th><th>Actions</th></tr></thead>
          <tbody>
            ${data.opportunities.map((o) => `
              <tr>
                <td><strong>${esc(o.title)}</strong></td>
                <td>${esc(o.club_name)}</td>
                <td>${o.registrations_count}</td>
                <td><span class="badge ${o.status === 'published' ? 'badge-green' : 'badge-urgent'}">${esc(o.status)}</span></td>
                <td style="display:flex; gap:6px;">
                  <button class="btn btn-outline-light btn-sm js-adm-feat" data-id="${o.id}" data-val="${!o.featured}">${o.featured ? 'Unfeature' : 'Feature'}</button>
                  <button class="btn btn-outline-light btn-sm js-adm-status" data-id="${o.id}" data-val="${o.status === 'published' ? 'archived' : 'published'}">${o.status === 'published' ? 'Archive' : 'Publish'}</button>
                </td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      </div>
    `;

    document.getElementById('adm-explore-btn').addEventListener('click', () => showPublicView('explore-section'));

    root.querySelectorAll('.js-adm-approve').forEach((btn) => {
      btn.addEventListener('click', async () => {
        await apiRequest(`/api/admin/users/${btn.dataset.id}`, {
          method: 'PATCH',
          body: JSON.stringify({ is_approved: btn.dataset.val === 'true' }),
        });
        showToast('Organiser status updated.');
        renderAdminDashboard();
      });
    });

    root.querySelectorAll('.js-adm-active').forEach((btn) => {
      btn.addEventListener('click', async () => {
        await apiRequest(`/api/admin/users/${btn.dataset.id}`, {
          method: 'PATCH',
          body: JSON.stringify({ is_active: btn.dataset.val === 'true' }),
        });
        showToast('User account updated.');
        renderAdminDashboard();
      });
    });

    root.querySelectorAll('.js-adm-feat').forEach((btn) => {
      btn.addEventListener('click', async () => {
        await apiRequest(`/api/admin/opportunities/${btn.dataset.id}`, {
          method: 'PATCH',
          body: JSON.stringify({ featured: btn.dataset.val === 'true' }),
        });
        renderAdminDashboard();
        loadOpportunities();
      });
    });

    root.querySelectorAll('.js-adm-status').forEach((btn) => {
      btn.addEventListener('click', async () => {
        await apiRequest(`/api/admin/opportunities/${btn.dataset.id}`, {
          method: 'PATCH',
          body: JSON.stringify({ status: btn.dataset.val }),
        });
        renderAdminDashboard();
        loadOpportunities();
      });
    });
  } catch (err) {
    root.innerHTML = `<div class="panel-card">Error: ${esc(err.message)}</div>`;
  }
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
}

function appendChatBubble(role, content, opps = []) {
  const box = document.getElementById('ai-messages');
  const div = document.createElement('div');
  div.className = `chat-bubble ${role}`;

  const oppsHtml = (opps || [])
    .map(
      (o) => `
      <div class="chat-opp-mini js-chat-opp" data-id="${o.id}">
        <div style="font-weight:700; color:var(--text-dark); font-size:0.84rem;">${esc(o.title)}</div>
        <div style="font-size:0.75rem; color:var(--text-slate); margin-top:2px;">
          ${esc(o.club_name)} · ${esc(o.urgency_label)} · ${esc(o.venue)}
        </div>
      </div>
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
        'Hi! I am **Open Doors AI Assistant**. Ask me about RVCE hackathons, beginner coding contests, Python/AI workshops, eligibility, or upcoming deadlines — every answer is verified directly against our live database.'
      );
    }
  } catch {
    appendChatBubble('assistant', 'Hi! Ask me anything about RVCE opportunities on Open Doors.');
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
    document.getElementById('ai-status-sub').textContent = `Engine: ${res.engine}`;

    if (res.recommendations_updated && state.user) {
      state.user.conversational_signals = res.conversational_signals;
      setSession(getToken(), state.user);
      loadOpportunities();
      if (state.view === 'workspace' && state.user.role === 'student') {
        renderStudentDashboard();
      }
      showToast('Recommendations updated from your AI chat!');
    }
  } catch (err) {
    typing.remove();
    appendChatBubble('assistant', `Sorry, I couldn't process that right now: ${err.message}`);
  }
}

/* ==========================================================================
   Bootstrap Application
   ========================================================================== */
async function initApp() {
  initHero3D();
  initRevealObserver();
  updateNavbar();

  // Scroll glass navbar listener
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

  document.getElementById('hamburger-btn').addEventListener('click', () => {
    document.getElementById('mobile-drawer').classList.toggle('open');
  });

  document.getElementById('hero-explore-btn').addEventListener('click', () => showPublicView('explore-section'));
  document.getElementById('hero-getstarted-btn').addEventListener('click', () => {
    if (state.user) openWorkspace();
    else openAuthModal('register-student');
  });
  document.getElementById('about-try-ai-btn').addEventListener('click', openAIDrawer);
  document.getElementById('about-demo-btn').addEventListener('click', () => openAuthModal('login'));

  // Modal backdrop click close
  document.getElementById('modal-backdrop').addEventListener('click', (e) => {
    if (e.target.id === 'modal-backdrop') closeModal();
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
  document.getElementById('chip-beginner').addEventListener('click', (e) => {
    state.filters.beginner_only = !state.filters.beginner_only;
    e.currentTarget.classList.toggle('active', state.filters.beginner_only);
    loadOpportunities();
  });
  document.getElementById('chip-urgent').addEventListener('click', (e) => {
    state.filters.urgent_only = !state.filters.urgent_only;
    e.currentTarget.classList.toggle('active', state.filters.urgent_only);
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
  document.getElementById('ai-context-chip')?.addEventListener('click', () => {
    state.aiContextOppId = null;
    document.getElementById('ai-context-chip').textContent = '';
    showToast('Cleared event chat context.');
  });
  document.getElementById('ai-clear-btn').addEventListener('click', async () => {
    state.aiContextOppId = null;
    document.getElementById('ai-context-chip').textContent = '';
    await apiRequest(`/api/ai/history?session_id=${encodeURIComponent(state.aiSessionId)}`, {
      method: 'DELETE',
    });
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
    badge.textContent = aiStatus.gemini_configured ? `Gemini Active (${aiStatus.model})` : 'Local Grounded RAG Active';
  } catch {}

  await Promise.all([loadStatsAndCategories(), loadOpportunities(), loadChatHistory()]);
}

document.addEventListener('DOMContentLoaded', initApp);
