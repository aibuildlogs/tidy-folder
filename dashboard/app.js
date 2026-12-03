/* Tidy Folder: the local page. No build step and no external requests.
   It talks only to the Tidy Folder server on this computer, sending the per-launch
   token with every API call. Files are moved only by the server; this page shows
   the plan, asks for the yes, and plays back what the run log says happened. */
'use strict';
(function () {
  const doc = document;
  const root = doc.documentElement;

  // ---------------------------------------------------------------- storage (may be blocked)
  const store = (kind) => ({
    get(k) { try { return window[kind].getItem(k); } catch (e) { return null; } },
    set(k, v) { try { window[kind].setItem(k, v); return true; } catch (e) { return false; } },
  });
  const local = store('localStorage');
  const session = store('sessionStorage');

  // ---------------------------------------------------------------- theme, applied before first paint
  const darkMQ = matchMedia('(prefers-color-scheme: dark)');
  const savedTheme = local.get('tidy-folder-theme');
  if (savedTheme === 'light' || savedTheme === 'dark') root.dataset.theme = savedTheme;
  const isDark = () => (root.dataset.theme ? root.dataset.theme === 'dark' : darkMQ.matches);

  // ---------------------------------------------------------------- token: read ?t=, keep it in sessionStorage, hide it
  const params = new URLSearchParams(location.search);
  let TOKEN = params.get('t');
  if (TOKEN) {
    session.set('tidy-folder-token', TOKEN);
    params.delete('t');
    const q = params.toString();
    history.replaceState(null, '', location.pathname + (q ? '?' + q : '') + location.hash);
  } else {
    TOKEN = session.get('tidy-folder-token');
  }
  const SLOW = params.get('speed') === 'slow';
  const STEP = SLOW ? 420 : 120; // ms between two moves
  const FLIGHT = SLOW ? 1300 : 640; // ms a file spends in the air
  const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

  // ---------------------------------------------------------------- DOM helpers (text is always set as text)
  function h(tag, props, ...kids) {
    const el = doc.createElement(tag);
    if (props) {
      for (const k of Object.keys(props)) {
        const v = props[k];
        if (v == null || v === false) continue;
        if (k === 'class') el.className = v;
        else if (k === 'text') el.textContent = v;
        else if (k === 'html') el.innerHTML = v; // trusted constants only
        else if (k === 'style') for (const s of Object.keys(v)) el.style.setProperty(s, v[s]);
        else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v === true ? '' : v);
      }
    }
    for (const kid of kids.flat(3)) if (kid != null && kid !== false) el.append(kid);
    return el;
  }
  const put = (el, ...kids) => el.replaceChildren(...kids.flat(3).filter((k) => k != null && k !== false));
  function svg(markup) {
    const t = doc.createElement('template');
    t.innerHTML = markup; // trusted constants only
    return t.content.firstChild;
  }
  const I = {
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M4.6 4.6l1.4 1.4M18 18l1.4 1.4M2.5 12h2M19.5 12h2M4.6 19.4L6 18M18 6l1.4-1.4"/>',
    moon: '<path d="M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5z"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    alert: '<path d="M12 3.5l9.5 16.5h-19z"/><path d="M12 10v4.5M12 17.5v.3"/>',
    check: '<circle cx="12" cy="12" r="9"/><path d="M8 12.5l2.7 2.7L16 10"/>',
    x: '<path d="M6 6l12 12M18 6L6 18"/>',
    key: '<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M16 7l3 3"/>',
    replay: '<path d="M4 12a8 8 0 1 0 2.4-5.7"/><path d="M4 4v4.5h4.5"/>',
    finder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    undo: '<path d="M9 14L4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>',
    full: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
  };
  function icon(name) {
    return h('span', { class: 'ico', 'aria-hidden': 'true', html: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' + I[name] + '</svg>' });
  }
  const FOLD = '<svg class="fold" viewBox="0 0 64 52" aria-hidden="true"><path class="fb" d="M4 9a5 5 0 0 1 5-5h14l6 6h26a5 5 0 0 1 5 5v28a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5z"/><path class="ff" d="M4 17a5 5 0 0 1 5-5h46a5 5 0 0 1 5 5v26a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5z"/></svg>';
  const PAGE = '<svg class="page" viewBox="0 0 40 50" aria-hidden="true"><path class="pg" d="M2 3a3 3 0 0 1 3-3h22l11 11v36a3 3 0 0 1-3 3H5a3 3 0 0 1-3-3z"/><path class="pf" d="M27 0v8a3 3 0 0 0 3 3h8z"/></svg>';

  // ---------------------------------------------------------------- words and names
  const plural = (n, one, many) => n + ' ' + (n === 1 ? one : (many || one + 's'));
  const base = (p) => String(p).split('/').filter(Boolean).pop() || String(p);
  const dirOf = (p) => { const i = String(p).lastIndexOf('/'); return i < 0 ? '' : String(p).slice(0, i); };
  const tilde = (p) => String(p || '').replace(/^(?:\/Users\/[^/]+|[A-Za-z]:\/Users\/[^/]+)(?=\/|$)/, '~');
  const DEMO_RE = /\/demo\/(\d{8})-(\d{2})(\d{2})(\d{2})-[0-9a-f]{4}\/Desktop$/;
  const isDemo = (p) => DEMO_RE.test(p || '');
  const folderLabel = (p) => { const m = DEMO_RE.exec(p || ''); return m ? 'Demo Desktop (' + m[2] + ':' + m[3] + ')' : base(p); };
  const relTo = (p, target) => { const t = String(target).replace(/\/$/, '') + '/'; return String(p).startsWith(t) ? String(p).slice(t.length) : tilde(p); };
  function when(iso) {
    const d = new Date(String(iso || '').replace(/(\.\d{3})\d+/, '$1'));
    if (isNaN(d)) return String(iso || '');
    const o = { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false };
    if (d.getFullYear() !== new Date().getFullYear()) o.year = 'numeric';
    return d.toLocaleString(undefined, o);
  }
  function why(r) {
    let m;
    if (!r) return '';
    if (r === 'screenshot') return 'Looks like a screenshot';
    if ((m = /^extension \.(.+)$/.exec(r))) return 'A .' + m[1] + ' file';
    if ((m = /^name: (.+)$/.exec(r))) return 'The name says ' + m[1];
    if ((m = /^text: (.+)$/.exec(r))) return 'Inside, it says ' + m[1];
    if ((m = /^(macOS|mime) type (.+)$/.exec(r))) return 'macOS says it is ' + m[2];
    if (r === 'no clear match') return 'No clear purpose, so it goes in Other';
    if (r === 'unknown type') return 'An unknown kind of file';
    if (r === 'key file') return 'A key or certificate';
    return r.charAt(0).toUpperCase() + r.slice(1);
  }
  const LEFT = {
    folder: ['folder', 'folders'], bundle: ['app or bundle', 'apps and bundles'], hidden: ['hidden file', 'hidden files'],
    symlink: ['symlink', 'symlinks'], alias: ['Finder alias', 'Finder aliases'], shortcut: ['shortcut', 'shortcuts'],
    'unfinished download': ['unfinished download', 'unfinished downloads'],
    'not a regular file': ['special file', 'special files'], 'skipped by you': ['skipped by you', 'skipped by you'],
  };
  const leftLabel = (reason, n) => (LEFT[reason] ? n + ' ' + LEFT[reason][n === 1 ? 0 : 1] : n + ' ' + reason);
  const EVENT = { plan: 'when you last made a plan', apply: 'right after your last tidy', undo: 'right after your last undo', scheduled: 'at the last scheduled check', check: 'at your last check' };
  const EVENT_SHORT = { plan: 'Plan made', apply: 'After a tidy', undo: 'After an undo', scheduled: 'Scheduled check', check: 'Check' };
  const DAYS = { sun: 'Sunday', mon: 'Monday', tue: 'Tuesday', wed: 'Wednesday', thu: 'Thursday', fri: 'Friday', sat: 'Saturday' };
  const BY_OPTS = [['none', 'None'], ['year', 'Year'], ['month', 'Month']];
  const BY_TEXT = { none: '', year: ', sorted into year folders', month: ', sorted into year and month folders' };
  const ordinal = (n) => n + ([, 'st', 'nd', 'rd'][(n % 100 >> 3) ^ 1 && n % 10] || 'th');

  // ---------------------------------------------------------------- destination folders and their colours
  const CATS = {
    Screenshots: '#2f7cf6', Images: '#0f9f90', Videos: '#8e4ec6', Audio: '#e5466f', Documents: '#d99500',
    Spreadsheets: '#2b9a66', Presentations: '#ec6a2c', eBooks: '#a0693b', Design: '#cf3f97', Fonts: '#5b5bd6',
    Code: '#4f6b8a', Installers: '#6e56cf', Archives: '#99793a', Other: '#7d848e', 'Keys & Certificates': '#e5484d',
  };
  const ORDER = Object.keys(CATS);
  const DOC_ORDER = ['Resumes', 'Bills & Invoices', 'Receipts', 'Statements', 'Payslips', 'Tax', 'IDs', 'Other'];
  const KEYS = 'Keys & Certificates';
  function hash(s) { let x = 7; for (const ch of String(s)) x = (x * 31 + ch.charCodeAt(0)) >>> 0; return x; }
  const jitter = (seed, spread) => ((hash(seed) % 1000) / 1000 - 0.5) * 2 * spread;
  const colorOf = (key) => { const top = String(key).split('/')[0]; return CATS[top] || 'hsl(' + (hash(top) % 360) + ' 52% 52%)'; };
  function rank(key) {
    const [top, sub] = key.split('/');
    const i = ORDER.indexOf(top), j = sub ? DOC_ORDER.indexOf(sub) : -1;
    return [i < 0 ? 99 : i, j < 0 ? 50 : j, key.toLowerCase()];
  }
  function byRank(a, b) {
    const x = rank(a), y = rank(b);
    return x[0] - y[0] || x[1] - y[1] || (x[2] < y[2] ? -1 : x[2] > y[2] ? 1 : 0);
  }
  /* "Screenshots/2026/11 Nov" -> {base: "Screenshots", date: "2026/11 Nov"} for a month-grouped plan. */
  function splitDest(dir, by) {
    const parts = String(dir).split('/').filter(Boolean);
    let n = 0;
    const last = parts[parts.length - 1], prev = parts[parts.length - 2];
    if (by === 'month' && parts.length >= 3 && /^\d{4}$/.test(prev) && /^\d{2} [A-Za-z]{3}$/.test(last)) n = 2;
    else if (by === 'year' && parts.length >= 2 && /^\d{4}$/.test(last)) n = 1;
    return { base: parts.slice(0, parts.length - n).join('/'), date: parts.slice(parts.length - n).join('/') };
  }
  const tileKey = (dir, by) => splitDest(dir, by).base;
  const tileLabel = (key) => { const parts = key.split('/'); return { name: parts[parts.length - 1], parent: parts.slice(0, -1).join('/') }; };
  const extOf = (name) => { const i = name.lastIndexOf('.'); return i > 0 && i < name.length - 1 ? name.slice(i + 1, i + 5).toUpperCase() : ''; };
  function tilesOf(plan) {
    const map = new Map();
    for (const m of plan.moves) {
      const { base: key, date } = splitDest(m.dest_dir, plan.by);
      if (!map.has(key)) map.set(key, { key, files: [], dates: new Set() });
      const t = map.get(key);
      t.files.push(m);
      if (date) t.dates.add(date);
    }
    return [...map.values()].sort((a, b) => byRank(a.key, b.key));
  }

  // ---------------------------------------------------------------- API client
  class Fail extends Error { constructor(status, message) { super(message); this.status = status; } }
  async function api(method, path, body) {
    let res;
    try {
      const headers = { 'X-Tidy-Token': TOKEN || '' };
      if (body) headers['Content-Type'] = 'application/json';
      res = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined, cache: 'no-store', credentials: 'same-origin' });
    } catch (e) {
      throw new Fail(0, 'network');
    }
    let data = null;
    try { data = await res.json(); } catch (e) { /* not JSON */ }
    if (!res.ok) throw new Fail(res.status, (data && data.error) || res.statusText || 'error');
    return data;
  }
  /* Server messages turned into plain words. */
  function plain(e) {
    if (!(e instanceof Fail)) return 'Something went wrong in this page: ' + ((e && e.message) || e);
    const m = e.message || '';
    if (e.status === 0) return 'Tidy Folder is not answering. Check that it is still running, then reload this page.';
    if (e.status === 403 && /token/.test(m)) return 'This page’s private link has expired. Ask Claude to open Tidy Folder again, or open the link it printed.';
    const rules = [
      [/inside a git repository|looks like a software project/, 'That folder is part of a code project, so Tidy Folder leaves it alone.'],
      [/refusing to tidy/, 'Tidy Folder won’t tidy your whole home folder or the top of the disk. Pick a folder such as Desktop or Downloads.'],
      [/ is inside \//, 'That folder belongs to the system or to Tidy Folder itself, so it is left alone.'],
      [/^not a folder/, 'That folder could not be found. It may have been moved or renamed.'],
      [/already been applied/, 'This plan has already been used. Make a fresh plan to tidy again.'],
      [/already running|a tidy is running/, 'A tidy is already running. Wait for it to finish.'],
      [/nothing to undo/, 'There is nothing left to undo.'],
      [/already been undone/, 'That tidy has already been undone.'],
      [/no longer exists/, 'That folder is not there any more, so this tidy cannot be undone.'],
      [/bad destination/, 'That folder name can’t be used. Try a simple name like Documents/Tax.'],
      [/no such plan|bad plan id|no saved plans/, 'That plan is no longer available. Make a fresh plan.'],
      [/cannot move .*left in place/, 'That item is left in place on purpose and can’t be moved from here.'],
      [/cannot skip|not in the plan/, 'That file is no longer part of the plan.'],
      [/no such run/, 'That tidy could not be found.'],
      [/there is no current plan/, 'Make a plan first.'],
      [/outside the folder/, 'That item is outside the folder being tidied.'],
      [/no such file/, 'That file is not there any more.'],
      [/picker failed/, 'The folder picker didn’t open. Try again.'],
      [/no folder picker here/, 'There is no folder picker on this system. Ask Claude to open Tidy Folder on the folder you want.'],
      [/launchctl/, 'macOS did not accept the schedule. ' + m],
    ];
    for (const [re, text] of rules) if (re.test(m)) return text;
    if (e.status >= 500) return 'Tidy Folder hit a problem: ' + m;
    return m ? m.charAt(0).toUpperCase() + m.slice(1) : 'That didn’t work.';
  }

  // ---------------------------------------------------------------- notices
  let noticeTimer = 0;
  function notify(msg, kind) {
    const box = doc.getElementById('notice');
    const text = typeof msg === 'string' ? msg : plain(msg);
    kind = kind || (typeof msg === 'string' ? 'info' : 'error');
    box.className = 'notice ' + kind;
    box.setAttribute('role', kind === 'error' ? 'alert' : 'status');
    box.replaceChildren(icon(kind === 'error' ? 'alert' : 'check'), h('p', { text }),
      h('button', { type: 'button', 'aria-label': 'Dismiss', onclick: clearNotice }, icon('x')));
    box.hidden = false;
    clearTimeout(noticeTimer);
    if (kind !== 'error') noticeTimer = setTimeout(clearNotice, 7000);
  }
  function clearNotice() { const box = doc.getElementById('notice'); box.hidden = true; box.replaceChildren(); }
  const say = (text) => { doc.getElementById('live').textContent = text; };
  function busy(btn, on) {
    if (btn) { btn.disabled = on; btn.classList.toggle('is-busy', on); btn.setAttribute('aria-busy', on ? 'true' : 'false'); }
  }

  // ---------------------------------------------------------------- state and navigation
  const S = {
    view: 'start', plan: null, by: 'none', run: null, undone: false, undoClean: false, adjusts: [], busy: false, anim: null, scene: null,
    chips: new Map(), tiles: new Map(), snapFolder: null, form: null,
    os: 'mac', fm: 'Finder', schedulesNote: '',
  };
  function hostInfo(st) {
    S.os = st.os || 'mac';
    S.fm = st.file_manager || 'Finder';
    S.schedulesNote = st.schedules_note || '';
  }

  function go(view) {
    if (!TOKEN) view = 'nokey';
    else if (view === 'tidy') view = S.anim ? 'board' : !S.plan ? 'start' : S.run && S.run.id === S.plan.id ? 'done' : 'board';
    const changed = view !== S.view;
    S.view = view;
    const navKey = view === 'history' || view === 'schedules' ? view : 'tidy';
    for (const b of doc.querySelectorAll('.nav [data-go]')) {
      if (b.dataset.go === navKey) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
    }
    history.replaceState(null, '', location.pathname + location.search + (navKey === 'tidy' ? '' : '#' + navKey));
    render();
    if (changed) window.scrollTo(0, 0);
  }
  function render() {
    if (S.scene) { S.scene.stop(); S.scene = null; }
    const v = S.view;
    const node = v === 'board' ? viewBoard() : v === 'done' ? viewDone() : v === 'history' ? viewHistory()
      : v === 'schedules' ? viewSchedules() : v === 'nokey' ? viewNoKey() : viewStart();
    doc.getElementById('app').replaceChildren(node);
    if (v === 'done') mountScene();
  }

  function seg(options, value, onPick, labelledBy, disabled) {
    return h('div', { class: 'seg', role: 'group', 'aria-labelledby': labelledBy },
      options.map(([v, label]) => h('button', {
        type: 'button', 'aria-pressed': v === value ? 'true' : 'false', disabled: !!disabled,
        onclick: (e) => { if (v !== value) onPick(v, e.currentTarget); },
      }, label)));
  }

  // ---------------------------------------------------------------- making plans
  let carry = []; // the person's Skip and Move to choices a re-plan re-applies
  async function withPlan(request, btn) {
    if (S.busy || S.anim) return;
    S.busy = true;
    busy(btn, true);
    carry = [];
    try {
      const plan = await request();
      if (!plan) return;
      S.plan = plan; S.run = null; S.undone = false; S.undoClean = false; S.by = plan.by || 'none';
      S.adjusts = carry;
      carry = [];
      clearNotice();
      go('board');
    } catch (e) {
      notify(e);
    } finally {
      S.busy = false;
      if (btn && btn.isConnected) busy(btn, false);
    }
  }
  const makePlan = (folder, by, btn) => withPlan(() => api('POST', '/api/plan', { folder, by: by || 'none', include_keys: false }), btn);
  const startDemo = (btn) => withPlan(() => api('POST', '/api/demo', {}), btn);
  function chooseFolder(btn) {
    return withPlan(async () => {
      const r = await api('POST', '/api/pick-folder', {});
      if (!r || r.cancelled || !r.folder) return null;
      return api('POST', '/api/plan', { folder: r.folder, by: S.by, include_keys: false });
    }, btn);
  }
  /* Changing the date folders makes a new plan. The person's Skip and Move to choices
     are re-applied to it, for the files that are still there, so none are lost. */
  async function reapply(plan, recs) {
    let cur = plan, kept = [];
    for (const r of recs) {
      const mv = cur.moves.find((m) => m.name === r.name);
      const sk = cur.skipped.find((x) => x.name === r.name && x.reason === 'key file');
      let body;
      if (r.skip) { if (!mv) continue; body = { skip: [r.name] }; }
      else {
        if (!mv && !sk) continue;
        const date = mv && r.dated ? splitDest(mv.dest_dir, cur.by).date : '';
        body = { to: [[r.name, date ? r.cat + '/' + date : r.cat]] };
      }
      try {
        cur = await api('POST', '/api/adjust', Object.assign({ plan_id: cur.id }, body));
        kept.push(r);
      } catch (e) { /* that one change could not be kept; the plan is still good */ }
    }
    carry = kept;
    return cur;
  }
  const replan = (by) => {
    if (!S.plan) return null;
    const recs = S.adjusts.slice();
    return withPlan(async () => {
      const fresh = await api('POST', '/api/plan', { folder: S.plan.target, by, include_keys: !!S.plan.include_keys });
      return recs.length ? reapply(fresh, recs) : fresh;
    }, null);
  };
  async function adjust(body, errBox, rec) {
    if (S.busy || S.anim || !S.plan) return null;
    S.busy = true;
    try {
      const plan = await api('POST', '/api/adjust', Object.assign({ plan_id: S.plan.id }, body));
      S.plan = plan;
      if (rec) S.adjusts.push(rec);
      if (S.view === 'board') render();
      return plan;
    } catch (e) {
      if (errBox) errBox.textContent = plain(e); else notify(e);
      return null;
    } finally {
      S.busy = false;
    }
  }

  // ---------------------------------------------------------------- screen 1: start
  function viewStart() {
    const quick = [['Desktop', '~/Desktop', 'Screenshots and downloads pile up here'], ['Downloads', '~/Downloads', 'Installers, PDFs and zips'], ['Documents', '~/Documents', 'Only the loose files on top']];
    const recent = h('ul', { class: 'mini-list' }, h('li', { class: 'empty', text: 'Loading…' }));
    const scheds = h('ul', { class: 'mini-list' }, h('li', { class: 'empty', text: 'Loading…' }));
    loadStartLists(recent, scheds);
    const pending = S.plan && !(S.run && S.run.id === S.plan.id);
    return h('section', { class: 'start' },
      h('h1', { class: 'hero-title', text: 'Which folder should we tidy?' }),
      h('p', { class: 'lede', text: 'You’ll see the plan first. Nothing moves until you say yes, and Undo puts back every file that is still where the tidy put it.' }),
      pending ? h('p', { class: 'field-row' }, h('button', { class: 'btn', type: 'button', onclick: () => go('board') },
        'Back to the plan for ' + base(S.plan.target))) : null,
      h('div', { class: 'pick' },
        quick.map(([name, path, hint]) => h('button', { class: 'pick-btn', type: 'button', onclick: (e) => makePlan(path, S.by, e.currentTarget) },
          svg(FOLD), h('b', { text: name }), h('small', { text: hint }))),
        h('button', { class: 'pick-btn choose', type: 'button', onclick: (e) => chooseFolder(e.currentTarget) },
          svg(FOLD), h('b', { text: 'Choose folder…' }), h('small', { text: 'Pick any folder in ' + S.fm }))),
      h('div', { class: 'field-row' }, h('span', { class: 'field-label', id: 'startBy', text: 'Date folders' }),
        seg(BY_OPTS, S.by, (v) => { S.by = v; render(); }, 'startBy')),
      h('div', { class: 'demo-card' },
        h('div', null, h('h2', { text: 'Try a demo folder first' }),
          h('p', { text: 'Tidies a practice folder of 40 made-up files, kept in Tidy Folder’s own data folder (~/.claude/tidy-folder/demo). They are safe to delete. Your real files are not touched.' })),
        h('button', { class: 'btn primary', type: 'button', onclick: (e) => startDemo(e.currentTarget) }, 'Try the demo')),
      h('div', { class: 'start-lists' },
        h('div', null, h('h2', { class: 'section-title', text: 'Recent tidies' }), recent),
        h('div', null, h('h2', { class: 'section-title', text: 'Schedules' }), scheds)));
  }
  async function loadStartLists(recent, scheds) {
    const [hr, sr] = await Promise.allSettled([api('GET', '/api/history'), api('GET', '/api/schedules')]);
    if (hr.status === 'fulfilled') {
      const runs = (hr.value.runs || []).slice(0, 4);
      recent.replaceChildren(...(runs.length ? runs.map((r) => h('li', null, h('b', { text: folderLabel(r.target) }),
        h('span', { text: when(r.applied_at) + ', ' + plural(r.moved, 'file') + (r.status === 'undone' ? ', undone' : '') })))
        : [h('li', { class: 'empty', text: 'Nothing tidied yet.' })]));
    } else recent.replaceChildren(h('li', { class: 'empty', text: plain(hr.reason) }));
    if (sr.status === 'fulfilled') {
      const list = sr.value.schedules || [];
      scheds.replaceChildren(...(list.length ? list.map((s) => h('li', null, h('b', { text: folderLabel(s.folder) }), h('span', { text: schedWhen(s) })))
        : [h('li', { class: 'empty', text: 'No schedules. Add one under Schedules.' })]));
    } else scheds.replaceChildren(h('li', { class: 'empty', text: plain(sr.reason) }));
  }

  // ---------------------------------------------------------------- screens 2 and 3: the folder board (plan and running)
  function viewBoard() {
    const p = S.plan;
    const n = p.moves.length;
    const pb = S.anim;
    const tiles = tilesOf(p);
    S.chips = new Map();
    S.tiles = new Map();
    const demo = isDemo(p.target);
    const head = h('div', { class: 'board-head' },
      h('div', null,
        h('h1', { class: 'folder-title' }, base(p.target), demo ? h('span', { class: 'pill', text: 'Demo folder' }) : null),
        h('p', { class: 'path', text: demo ? 'A practice folder of made-up files. Your real Desktop is not touched.' : tilde(p.target) })),
      h('button', { class: 'btn', type: 'button', disabled: !!pb, onclick: () => go('start') }, 'Choose another folder'));
    const chips = p.moves.map((m) => {
      const key = tileKey(m.dest_dir, p.by);
      const el = h('span', { class: 'chip' + (pb && pb.moved.has(m.name) ? ' gone' : ''), style: { '--c': colorOf(key), '--r': jitter(m.name, 1.8).toFixed(2) + 'deg' }, title: m.name },
        h('i', { class: 'chip-ico', 'aria-hidden': 'true' }), h('span', { class: 'chip-name', text: m.name }));
      S.chips.set(m.name, el);
      return el;
    });
    const tray = h('section', { class: 'tray', 'aria-label': 'Loose files' },
      h('div', { class: 'tray-head' }, h('h2', { class: 'tray-title num', id: 'trayTitle', text: plural(n, 'loose file') }),
        h('span', { class: 'tray-note', text: 'in ' + base(p.target) })),
      n ? h('div', { class: 'chips', id: 'chips' }, chips) : h('p', { class: 'tray-empty', text: 'No loose files to tidy here. Everything is already in a folder or left in place.' }));
    const grid = h('div', { class: 'tiles', id: 'tiles' }, tiles.map((t) => tileEl(t.key, t.files.length, t.dates.size)));
    if (pb) for (const key of pb.landedBy.keys()) if (!S.tiles.has(key)) grid.append(tileEl(key, 0, 0));
    const board = h('div', { class: 'board' },
      h('div', { class: 'board-left' }, tray, grid,
        n && !pb ? h('p', { class: 'tiles-hint', text: 'Click a folder to see its files and why each one goes there. You can move a file somewhere else or skip it.' }) : null),
      h('div', { class: 'panel' }, panelMain(p, tiles.length), panelExtra(p)));
    const out = h('div', null, head, sinceBanner(p.since), board);
    if (pb) requestAnimationFrame(() => updateCounter(pb));
    return out;
  }

  function tileEl(key, planned, nDates) {
    const { name, parent } = tileLabel(key);
    const count = h('span', { class: 'tile-count' });
    const extra = [parent && 'in ' + parent, nDates && plural(nDates, 'date folder')].filter(Boolean).join(', ');
    const el = h('button', { class: 'tile', type: 'button', 'data-fill': '0', style: { '--c': colorOf(key) }, onclick: () => { if (!S.anim) openTile(key); } },
      h('span', { class: 'tile-fill' }, h('span', { class: 'tile-level' })),
      h('span', { class: 'tile-top' }, h('span', { class: 'tile-name', text: name })),
      extra ? h('span', { class: 'tile-parent', text: extra }) : null,
      count);
    const t = { el, count, planned, landed: S.anim ? S.anim.landedBy.get(key) || 0 : 0, name };
    S.tiles.set(key, t);
    paintTile(t, !!S.anim);
    return el;
  }
  function paintTile(t, running) {
    const word = running ? (t.planned ? 'of ' + t.planned : 'moved here') : t.planned === 1 ? 'file coming' : 'files coming';
    t.count.replaceChildren(h('b', { class: 'num', text: running ? t.landed : t.planned }), ' ' + word);
    const pct = running ? (t.planned ? Math.min(100, Math.round((t.landed / t.planned) * 100)) : 100) : 0;
    t.el.style.setProperty('--fill', pct + '%');
    t.el.dataset.fill = String(pct);
    t.el.setAttribute('aria-label', t.name + ': ' + (running ? t.landed + ' ' + word : plural(t.planned, 'file') + ' coming. Show the files'));
  }

  function panelMain(p, nTiles) {
    const n = p.moves.length;
    const running = !!S.anim;
    return h('section', { class: 'card panel-main', 'aria-label': 'Plan summary' },
      h('div', { class: 'big' }, h('span', { class: 'big-num num', id: 'bigNum', text: n }), h('span', { class: 'big-of num', id: 'bigOf' })),
      h('p', { class: 'big-label', id: 'bigLabel', text: n ? (n === 1 ? 'file' : 'files') + ' ready to go into ' + plural(nTiles, 'folder') : 'Nothing here needs tidying.' }),
      h('div', { class: 'progress', id: 'progress', hidden: !running }, h('i')),
      h('button', { class: 'btn-tidy', id: 'tidyBtn', type: 'button', disabled: !n || running, onclick: startTidy },
        running ? 'Tidying…' : n ? 'Tidy ' + plural(n, 'file') : 'Nothing to tidy'),
      h('p', { class: 'fine', text: running ? 'Every move is written down as it happens, so Undo knows what to put back.' : 'Nothing moves until you press this. Undo can put the files back afterwards.' }),
      h('button', { class: 'btn small quiet skip-anim', id: 'skipAnim', type: 'button', hidden: !running, onclick: () => { if (S.anim) { S.anim.skip = true; kick(S.anim); } } }, 'Skip the animation'),
      h('div', { class: 'field-row' }, h('span', { class: 'field-label', id: 'byLabel', text: 'Date folders' }),
        seg(BY_OPTS, p.by, replan, 'byLabel', running)));
  }

  function fmtSize(n) {
    if (n < 1024) return n + ' bytes';
    const units = ['KB', 'MB', 'GB', 'TB'];
    let i = -1;
    do { n /= 1024; i++; } while (n >= 1024 && i < units.length - 1);
    return (n >= 10 ? Math.round(n) : n.toFixed(1)) + ' ' + units[i];
  }

  function panelExtra(p) {
    const attention = p.skipped.filter((s) => s.attention);
    const quiet = p.skipped.filter((s) => !s.attention);
    const out = h('div', { class: 'panel-extra' });
    if (attention.length) {
      out.append(h('section', { class: 'card needs', 'aria-label': 'Needs you' },
        h('h2', { class: 'side-h' }, icon('key'), 'Needs you'),
        attention.map((s) => h('div', { class: 'needs-item' }, h('b', { text: s.name }),
          h('p', { text: s.reason === 'key file' ? 'A key or certificate. It stays where it is unless you move it.' : why(s.reason) }),
          s.reason === 'key file' ? h('button', {
            class: 'btn small', type: 'button', disabled: !!S.anim,
            onclick: (e) => { e.currentTarget.disabled = true; adjust({ to: [[s.name, KEYS]] }, null, { name: s.name, cat: KEYS, dated: false }); },
          }, 'Move to Keys & Certificates') : null))));
    }
    const dups = p.duplicates || [];
    if (dups.length) {
      out.append(h('section', { class: 'card', 'aria-label': 'Identical files' },
        h('h2', { class: 'side-h' }, 'Identical files'),
        h('p', { class: 'sub', text: 'These have exactly the same content. Every copy is kept and moved as planned; nothing is deleted.' }),
        h('ul', { class: 'plain-list' }, dups.map((g) => h('li', { text: g.names.join(' = ') + ' (' + fmtSize(g.size) + ')' })))));
    }
    if (quiet.length) {
      const groups = new Map();
      for (const s of quiet) {
        if (!groups.has(s.reason)) groups.set(s.reason, []);
        groups.get(s.reason).push(s.name);
      }
      out.append(h('section', { class: 'card', 'aria-label': 'Left in place' },
        h('h2', { class: 'side-h' }, 'Left in place'),
        h('p', { class: 'sub', text: 'These stay exactly where they are.' }),
        h('ul', { class: 'left-list' }, [...groups].map(([reason, names]) => h('li', null, h('details', null,
          h('summary', null, h('span', { text: leftLabel(reason, names.length) })),
          h('div', { class: 'names', text: names.join(', ') })))))));
    }
    return out;
  }

  function sinceBanner(d) {
    if (!d) return null;
    const a = d.added || [], r = d.removed || [], c = d.changed || [], f = d.folders_changed || [];
    const parts = [];
    if (a.length) parts.push(a.length + ' new');
    if (r.length) parts.push(r.length + ' gone');
    if (c.length) parts.push(c.length + ' changed');
    if (f.length) parts.push(plural(f.length, 'folder') + ' with different contents');
    const list = (label, names) => (names.length ? label + ': ' + names.slice(0, 5).join(', ') + (names.length > 5 ? ' and ' + (names.length - 5) + ' more' : '') : null);
    const names = [list('New', a), list('Gone', r), list('Changed', c)].filter(Boolean).join('. ');
    return h('section', { class: 'since', 'aria-label': 'Since your last tidy' }, icon('clock'),
      h('div', null,
        h('h2', { text: 'Since your last tidy' }),
        h('p', { text: (parts.length ? parts.join(', ') : 'Nothing has changed') + '. Compared with ' + when(d.since) + ', ' + (EVENT[d.event] || d.event) + '.' }),
        names ? h('p', { class: 'names', text: names }) : null));
  }

  // ---------------------------------------------------------------- the tile sheet: reasons, Move to… and Skip
  const sheet = () => doc.getElementById('sheet');
  function showSheet(dlg) { if (!dlg.open) dlg.showModal(); }
  function sheetHead(title, sub, color) {
    return h('div', { class: 'sheet-head', style: color ? { '--c': color } : null },
      color ? h('span', { class: 'sheet-swatch' }) : null,
      h('div', null, h('h2', { id: 'sheetTitle', text: title }), sub ? h('p', { text: sub }) : null),
      h('button', { class: 'icon-btn', type: 'button', 'aria-label': 'Close', onclick: () => sheet().close() }, icon('x')));
  }
  function openTile(key) {
    const dlg = sheet();
    dlg.onclose = null;
    const draw = () => {
      const files = S.plan.moves.filter((m) => tileKey(m.dest_dir, S.plan.by) === key);
      if (!files.length) { dlg.close(); return; }
      const { name, parent } = tileLabel(key);
      const err = h('p', { class: 'sheet-err', role: 'alert' });
      dlg.replaceChildren(
        sheetHead(name, plural(files.length, 'file') + ' will go into ' + (parent ? parent + '/' : '') + name + (S.plan.by !== 'none' ? ', inside date folders' : '') + '.', colorOf(key)),
        h('div', { class: 'sheet-body' }, files.map((m) => fileRow(m, key, draw, err)), err));
    };
    draw();
    showSheet(dlg);
  }
  function fileRow(m, key, redraw, err) {
    const { date } = splitDest(m.dest_dir, S.plan.by);
    const notes = [why(m.reason)];
    if (date) notes.push('Goes in ' + date);
    if (m.dest_name !== m.name) notes.push('Saved as ' + m.dest_name + ', because that name is already taken');
    const row = h('div', { class: 'frow' });
    let mover = null;
    const moveBtn = h('button', { class: 'btn small', type: 'button', 'aria-expanded': 'false', onclick: () => {
      if (mover) { mover.remove(); mover = null; moveBtn.setAttribute('aria-expanded', 'false'); return; }
      mover = moverEl(m, key, date, redraw, err);
      row.append(mover);
      moveBtn.setAttribute('aria-expanded', 'true');
      mover.querySelector('button, input').focus();
    } }, 'Move to…');
    const skipBtn = h('button', { class: 'btn small quiet', type: 'button', onclick: async () => {
      skipBtn.disabled = true;
      if (await adjust({ skip: [m.name] }, err, { name: m.name, skip: true })) redraw(); else skipBtn.disabled = false;
    } }, 'Skip');
    row.append(h('div', { class: 'frow-top' },
      h('div', null, h('div', { class: 'frow-name', text: m.name }), h('div', { class: 'frow-why', text: notes.join('. ') + '.' })),
      h('div', { class: 'frow-acts' }, moveBtn, skipBtn)));
    return row;
  }
  function cleanFolder(v) {
    const parts = String(v).split('/').map((s) => s.trim()).filter(Boolean);
    if (!parts.length || parts.some((s) => s === '..' || s.startsWith('.'))) return '';
    return parts.join('/');
  }
  function moverEl(m, key, date, redraw, err) {
    const keys = new Set(S.plan.moves.map((x) => tileKey(x.dest_dir, S.plan.by)));
    if (key.split('/')[0] === 'Documents') for (const d of DOC_ORDER) keys.add('Documents/' + d);
    keys.delete(key);
    const to = (dest, cat, dated) => async () => {
      err.textContent = '';
      if (await adjust({ to: [[m.name, dest]] }, err, { name: m.name, cat, dated })) redraw();
    };
    const input = h('input', { type: 'text', placeholder: 'Or type a folder, like Documents/Tax', 'aria-label': 'Folder to move it to', maxlength: '200', autocomplete: 'off' });
    return h('div', { class: 'mover' },
      h('div', { class: 'mover-opts' }, [...keys].sort(byRank).map((k) => {
        const l = tileLabel(k);
        return h('button', { class: 'mover-opt', type: 'button', style: { '--c': colorOf(k) }, onclick: to(date ? k + '/' + date : k, k, !!date) },
          h('i'), l.name + (l.parent ? ' (' + l.parent + ')' : ''));
      })),
      h('form', { onsubmit: (e) => {
        e.preventDefault();
        const v = cleanFolder(input.value);
        if (!v) { err.textContent = input.value.trim() ? 'That folder name can’t be used. Use a plain name, like Documents/Tax.' : 'Type a folder name, like Documents/Tax.'; return; }
        to(v, v, false)();
      } }, input, h('button', { class: 'btn small primary', type: 'submit' }, 'Move')));
  }

  // ---------------------------------------------------------------- running: replay /api/run moves in log order
  async function startTidy() {
    const p = S.plan;
    if (!p || S.anim || S.busy || !p.moves.length) return;
    const btn = doc.getElementById('tidyBtn');
    btn.disabled = S.busy = true;
    btn.textContent = 'Starting…';
    try {
      const r = await api('POST', '/api/apply', { plan_id: p.id });
      S.busy = false;
      startPlayback(r.run_id);
    } catch (e) {
      btn.disabled = S.busy = false;
      btn.textContent = 'Tidy ' + plural(p.moves.length, 'file');
      notify(e);
    }
  }
  function startPlayback(runId) {
    const pb = {
      runId, queue: [], seen: 0, all: [], final: null, flying: 0, landed: 0, timer: 0, skip: false, fails: 0,
      total: S.plan ? S.plan.moves.length : 0, moved: new Set(), landedBy: new Map(),
    };
    S.anim = pb; S.run = null; S.undone = false;
    if (S.view === 'board') render();
    pollRun(pb);
  }
  async function pollRun(pb) {
    if (S.anim !== pb) return;
    let r;
    try {
      r = await api('GET', '/api/run?id=' + encodeURIComponent(pb.runId));
      pb.fails = 0;
    } catch (e) {
      if (++pb.fails < 8 && e.status !== 404) { setTimeout(() => pollRun(pb), 800); return; }
      r = { id: pb.runId, status: 'error', total: pb.total, moves: pb.all, skipped: [], error: plain(e) };
    }
    if (r.moves.length > pb.seen) { pb.queue.push(...r.moves.slice(pb.seen)); pb.seen = r.moves.length; }
    pb.all = r.moves;
    if (r.total != null) pb.total = r.total;
    if (r.status === 'running') setTimeout(() => pollRun(pb), 300);
    else pb.final = r;
    kick(pb);
  }
  function kick(pb) { if (!pb.timer) step(pb); }
  function step(pb) {
    pb.timer = 0;
    if (S.anim !== pb) return;
    if (pb.queue.length) {
      launch(pb, pb.queue.shift());
      const gap = pb.skip ? 0 : SLOW || pb.total <= 200 ? STEP : Math.max(25, Math.round(24000 / pb.total));
      pb.timer = setTimeout(() => step(pb), gap);
      return;
    }
    if (pb.final && pb.flying === 0) finish(pb);
  }
  function launch(pb, mv) {
    const name = base(mv[0]);
    const key = tileKey(dirOf(mv[1]), S.plan.by);
    pb.moved.add(name);
    const chip = S.chips.get(name);
    let tile = S.tiles.get(key);
    const grid = doc.getElementById('tiles');
    if (!tile && grid) { // a destination the plan didn't show: add its tile (only what the log says)
      const el = tileEl(key, 0, 0);
      el.classList.add('is-new');
      grid.append(el);
      tile = S.tiles.get(key);
    }
    const live = chip && chip.isConnected && tile && tile.el.isConnected && !doc.hidden;
    if (!live || pb.skip || reduced()) {
      if (chip) chip.classList.add('gone');
      land(pb, key);
      return;
    }
    pb.flying++;
    revealChip(chip);
    const flight = fly(chip, tile.el);
    chip.classList.add('gone');
    flight.then(() => { pb.flying--; land(pb, key); kick(pb); });
  }
  function revealChip(chip) {
    const box = chip.parentElement;
    const cr = chip.getBoundingClientRect(), br = box.getBoundingClientRect();
    if (cr.top < br.top || cr.bottom > br.bottom) box.scrollTop += cr.top - br.top - 6;
  }
  function arc(dx, dy, lift, endScale) {
    return [
      { transform: 'translate(0px, 0px) scale(1) rotate(0deg)', opacity: 1 },
      { transform: 'translate(' + dx * 0.5 + 'px, ' + (dy * 0.5 - lift) + 'px) scale(1.1) rotate(' + (dx > 0 ? 7 : -7) + 'deg)', opacity: 1, offset: 0.5 },
      { transform: 'translate(' + dx + 'px, ' + dy + 'px) scale(' + endScale + ') rotate(0deg)', opacity: 0.1 },
    ];
  }
  function fly(fromEl, toEl) {
    const a = fromEl.getBoundingClientRect(), b = toEl.getBoundingClientRect();
    const c = fromEl.cloneNode(true);
    c.classList.add('flying');
    c.classList.remove('gone');
    const st = { position: 'fixed', left: a.left + 'px', top: a.top + 'px', width: a.width + 'px', margin: '0', 'z-index': '60', 'pointer-events': 'none' };
    for (const k of Object.keys(st)) c.style.setProperty(k, st[k]);
    doc.body.append(c);
    const dx = b.left + b.width / 2 - (a.left + a.width / 2);
    const dy = b.top + b.height / 2 - (a.top + a.height / 2);
    c.animate(arc(dx, dy, Math.min(90, 34 + Math.abs(dx) * 0.1), 0.45), { duration: FLIGHT, easing: 'cubic-bezier(.45,0,.2,1)', fill: 'forwards' });
    // land on a timer, not on the animation's end, so a hidden tab never stalls the count
    return new Promise((done) => setTimeout(() => { c.remove(); done(); }, FLIGHT));
  }
  function land(pb, key) {
    pb.landed++;
    pb.landedBy.set(key, (pb.landedBy.get(key) || 0) + 1);
    const t = S.tiles.get(key);
    if (t && t.el.isConnected) {
      t.landed = pb.landedBy.get(key);
      paintTile(t, true);
      if (!reduced()) { t.el.classList.remove('bump'); void t.el.offsetWidth; t.el.classList.add('bump'); }
    }
    updateCounter(pb);
  }
  function updateCounter(pb) {
    const num = doc.getElementById('bigNum');
    if (!num || S.anim !== pb) return;
    const total = pb.total || 0;
    num.textContent = pb.landed;
    doc.getElementById('bigOf').textContent = 'of ' + total;
    doc.getElementById('bigLabel').textContent = total === 1 ? 'file moved' : 'files moved so far';
    const bar = doc.getElementById('progress');
    bar.hidden = false;
    bar.firstChild.style.setProperty('--p', (total ? (pb.landed / total) * 100 : 100) + '%');
    const left = Math.max(0, S.plan.moves.length - pb.moved.size);
    const title = doc.getElementById('trayTitle');
    if (title) title.textContent = left ? plural(left, 'loose file') + ' left' : 'No loose files left';
    if (pb.landed === total || pb.landed % 10 === 0) say(pb.landed + ' of ' + total + ' files moved');
  }
  function finish(pb) {
    S.anim = null;
    const r = pb.final;
    S.run = r;
    if (r.status === 'error') notify('The tidy stopped early: ' + (r.error || 'an unknown problem') + '. Everything that moved is listed, and Undo can put it back.', 'error');
    say('Tidy finished. ' + plural(r.moves.length, 'file') + ' moved.');
    if (S.view === 'board') setTimeout(() => { if (S.view === 'board' && S.run === r && !S.anim) go('done'); }, reduced() ? 150 : 900);
  }

  // ---------------------------------------------------------------- screen 4: done, with the desktop replay
  function viewDone() {
    const r = S.run, p = S.plan;
    const moves = r.moves || [];
    const groups = new Map();
    for (const mv of moves) { const k = tileKey(dirOf(mv[1]), p.by); groups.set(k, (groups.get(k) || 0) + 1); }
    const name = base(p.target);
    const title = S.undone ? name + ' is back as it was' : r.status === 'error' ? 'The tidy stopped early' : name + ' is tidy';
    const lede = S.undone ? (S.undoClean ? 'This tidy was undone. Every file went back to where it was.'
      : 'This tidy was undone. Every file that was still where the tidy put it went back.')
      : plural(moves.length, 'file') + ' moved into ' + plural(groups.size, 'folder') + '. Nothing was overwritten or deleted.';
    const renamed = moves.filter((mv) => base(mv[0]) !== base(mv[1]));
    const left = new Map();
    for (const s of p.skipped) left.set(s.reason, (left.get(s.reason) || 0) + 1);
    return h('section', { class: 'done' },
      h('div', { class: 'done-head' },
        h('div', null, h('h1', { class: 'hero-title', text: title }), h('p', { class: 'lede', text: lede })),
        h('div', { class: 'done-actions' },
          h('button', { class: 'btn primary', type: 'button', disabled: !moves.length, onclick: () => S.scene && S.scene.play() }, icon('replay'), 'Replay'),
          h('button', { class: 'btn', type: 'button', onclick: (e) => openInFinder(moves, e.currentTarget) }, icon('finder'), 'Open in ' + S.fm),
          S.undone
            ? h('button', { class: 'btn', type: 'button', onclick: (e) => makePlan(p.target, p.by, e.currentTarget) }, 'Plan this folder again')
            : h('button', { class: 'btn', type: 'button', disabled: !moves.length, onclick: () => openUndo(r.id, p.target) }, icon('undo'), 'Undo this tidy'),
          h('button', { class: 'btn quiet', type: 'button', onclick: () => go('start') }, 'Tidy another folder'))),
      h('div', { class: 'scene', id: 'scene', role: 'region', 'aria-label': 'Replay of the tidy on a Mac desktop' }),
      h('div', { class: 'done-cols' },
        h('div', null, h('h2', { text: 'Where everything went' }),
          groups.size ? h('ul', { class: 'where' }, [...groups].sort((a, b) => byRank(a[0], b[0])).map(([k, n]) => h('li', { style: { '--c': colorOf(k) } },
            h('i'), h('span', null, tileLabel(k).name, tileLabel(k).parent ? h('small', { text: ' in ' + tileLabel(k).parent }) : null), h('b', { text: n }))))
            : h('p', { class: 'empty', text: 'Nothing moved.' })),
        h('div', null, h('h2', { text: 'Renamed to avoid a clash' }),
          renamed.length ? h('ul', { class: 'plain-list' }, renamed.map((mv) => h('li', { text: base(mv[0]) + ' was saved as ' + base(mv[1]) + ' in ' + dirOf(mv[1]) })))
            : h('p', { class: 'empty', text: 'No name clashes. Every file kept its name.' })),
        h('div', null, h('h2', { text: 'Not moved' }),
          (r.skipped || []).length ? h('ul', { class: 'plain-list' }, r.skipped.map(([n, w]) => h('li', { text: base(n) + ': ' + w }))) : null,
          left.size ? h('p', { class: 'sub', text: 'Left in place: ' + [...left].map(([k, n]) => (k === 'key file' ? plural(n, 'key file') : leftLabel(k, n))).join(', ') + '.' })
            : !(r.skipped || []).length ? h('p', { class: 'empty', text: 'Everything in the plan moved.' }) : null)));
  }
  async function openInFinder(moves, btn) {
    const first = moves.length && !S.undone ? moves[0][1].split('/')[0] : S.plan.target;
    busy(btn, true);
    try { await api('POST', '/api/reveal', { path: first }); } catch (e) { notify(e); } finally { busy(btn, false); }
  }
  function mountScene() {
    const stage = doc.getElementById('scene');
    if (!stage || !S.run) return;
    S.scene = makeScene(stage, S.run.moves || [], S.plan, S.run.skipped || []);
    if (S.undone) S.scene.reset(); else S.scene.end();
  }

  /* The Mac desktop scene. Icons fly only for moves in the run log; above ~80
     files, moves to the same folder share one stacked icon. */
  function makeScene(stage, moves, plan, runSkipped) {
    const name = base(plan.target);
    const total = moves.length;
    const totals = new Map();
    for (const mv of moves) { const k = String(mv[1]).split('/')[0]; totals.set(k, (totals.get(k) || 0) + 1); }
    const keys = [...totals.keys()].sort(byRank);
    const destTops = new Set(keys);
    const existing = new Set(plan.skipped.filter((s) => s.reason === 'folder').map((s) => s.name));
    const stills = plan.skipped.filter((s) => s.reason !== 'hidden' && !(s.reason === 'folder' && destTops.has(s.name)))
      .map((s) => ({ name: s.name, folder: s.reason === 'folder' || s.reason === 'bundle' }))
      .concat(runSkipped.map(([n]) => ({ name: base(n), folder: false }))).slice(0, 8);

    const files = h('div', { class: 'desk-files' });
    const folders = h('div', { class: 'desk-folders' });
    const fill = h('i');
    const title = h('b');
    const count = h('span', { class: 'num' });
    const again = h('button', { class: 'btn small', type: 'button', onclick: () => play() }, icon('replay'), 'Replay');
    const full = h('button', { class: 'icon-btn', type: 'button', 'aria-label': 'Full screen', title: 'Full screen', onclick: () => {
      if (doc.fullscreenElement) doc.exitFullscreen(); else if (stage.requestFullscreen) stage.requestFullscreen().catch(() => {});
    } }, icon('full'));
    const now = new Date();
    stage.replaceChildren(h('div', { class: 'wall' }),
      h('div', { class: 'menubar', 'aria-hidden': 'true' }, h('b', { text: 'Finder' }), ['File', 'Edit', 'View', 'Go', 'Window'].map((t) => h('span', { text: t })),
        h('span', { class: 'clock', text: now.toLocaleString(undefined, { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }) })),
      h('div', { class: 'desk' }, files, folders),
      h('div', { class: 'glassbar' }, title, h('div', { class: 'progress' }, fill), count, again, full));

    const fEls = new Map();
    for (const k of keys) {
      const badge = h('span', { class: 'dbadge' });
      const el = h('div', { class: 'dfolder', style: { '--c': colorOf(k) } }, svg(FOLD), h('div', { class: 'dlabel', text: k }), badge);
      fEls.set(k, { el, badge, n: 0, made: !existing.has(k) });
      folders.append(el);
    }
    // one icon per move, or (past ~80 files, or on a small screen) one stacked icon per few moves to the same folder
    const w = files.clientWidth || 800, ht = files.clientHeight || 420;
    const room = Math.max(12, Math.floor((w * ht) / 5200));
    const size = Math.max(total > 80 ? Math.ceil(total / 64) : 1, total > room ? Math.ceil(total / room) : 1);
    const icons = [];
    const open = new Map();
    for (const [src, dst] of moves) {
      const key = String(dst).split('/')[0];
      let cur = open.get(key);
      if (!cur || cur.names.length >= size) { cur = { key, names: [] }; open.set(key, cur); icons.push(cur); }
      cur.names.push(base(src));
    }
    const n = icons.length + stills.length;
    const cols = Math.max(1, Math.round(Math.sqrt((n * w) / ht)));
    const rows = Math.max(1, Math.ceil(n / cols));
    const cw = w / cols, ch = ht / rows;
    const sizeCls = cw < 56 || ch < 58 ? ' small tiny' : cw < 88 || ch < 92 ? ' small' : '';
    const cells = [...Array(n).keys()].sort((a, b) => hash('c' + a + name) % 997 - hash('c' + b + name) % 997);
    const place = (el, cell, seed) => {
      const col = cell % cols, row = Math.floor(cell / cols);
      el.style.setProperty('left', ((col + 0.5 + jitter(seed + 'x', 0.28)) / cols) * 100 + '%');
      el.style.setProperty('top', ((row + 0.5 + jitter(seed + 'y', 0.22)) / rows) * 100 + '%');
    };
    icons.forEach((it, i) => {
      const stack = it.names.length > 1;
      const ext = extOf(it.names[0]);
      it.el = h('div', { class: 'dfile' + (stack ? ' stack' : '') + sizeCls, style: { '--c': colorOf(it.key), '--r': jitter(it.names[0] + 'r', 9).toFixed(1) + 'deg' } },
        h('div', { class: 'dfile-body' }, svg(PAGE), ext ? h('span', { class: 'dext', text: ext }) : null, stack ? h('span', { class: 'dcount', text: '×' + it.names.length }) : null),
        h('div', { class: 'dlabel', text: it.names[0] }));
      place(it.el, cells[i], it.names[0]);
      files.append(it.el);
    });
    stills.forEach((s, i) => {
      const el = h('div', { class: 'dfile still' + sizeCls, style: { '--c': '#8a919c', '--r': jitter(s.name + 'r', 6).toFixed(1) + 'deg' } },
        h('div', { class: 'dfile-body' }, svg(s.folder ? FOLD : PAGE), !s.folder && extOf(s.name) ? h('span', { class: 'dext', text: extOf(s.name) }) : null),
        h('div', { class: 'dlabel', text: s.name }));
      place(el, cells[icons.length + i], s.name);
      files.append(el);
    });

    let timers = [], anims = [], landed = 0, playing = false;
    const layout = () => {
      const rowH = matchMedia('(max-width: 640px)').matches ? 66 : 76;
      folders.style.setProperty('--rows', String(Math.max(1, Math.floor(folders.clientHeight / rowH))));
    };
    const ro = window.ResizeObserver ? new ResizeObserver(layout) : null;
    if (ro) ro.observe(stage);
    layout();
    function setBar(k, finished) {
      fill.style.setProperty('--p', (total ? (k / total) * 100 : 100) + '%');
      count.textContent = k + ' / ' + total;
      title.textContent = finished ? name + ' is tidy' : playing ? 'Tidying ' + name : name + ' before the tidy';
      again.hidden = playing;
    }
    function clear() {
      timers.forEach(clearTimeout);
      anims.forEach((a) => a.cancel());
      timers = []; anims = [];
    }
    function reset() {
      clear();
      playing = false;
      landed = 0;
      for (const it of icons) it.el.classList.remove('gone', 'flying');
      for (const f of fEls.values()) { f.n = 0; f.badge.textContent = ''; f.badge.classList.remove('on'); f.el.classList.toggle('ghost', f.made); }
      setBar(0, false);
    }
    function end() {
      reset();
      for (const it of icons) it.el.classList.add('gone');
      for (const [k, f] of fEls) { f.n = totals.get(k); f.badge.textContent = f.n; f.badge.classList.add('on'); f.el.classList.remove('ghost'); }
      landed = total;
      setBar(total, true);
    }
    function arrive(it) {
      const f = fEls.get(it.key);
      it.el.classList.add('gone');
      it.el.classList.remove('flying');
      f.n += it.names.length;
      f.badge.textContent = f.n;
      f.badge.classList.add('on');
      f.el.classList.remove('ghost');
      if (!reduced()) { f.el.classList.remove('bump'); void f.el.offsetWidth; f.el.classList.add('bump'); }
      landed += it.names.length;
      if (landed >= total) { playing = false; say('Replay finished. ' + plural(total, 'file') + ' tidied.'); }
      setBar(landed, landed >= total);
    }
    function send(it) {
      if (reduced() || !stage.isConnected || doc.hidden) { arrive(it); return; }
      const a = it.el.querySelector('.dfile-body').getBoundingClientRect();
      const b = fEls.get(it.key).el.querySelector('.fold').getBoundingClientRect();
      const dx = b.left + b.width / 2 - (a.left + a.width / 2), dy = b.top + b.height / 2 - (a.top + a.height / 2);
      it.el.classList.add('flying');
      anims.push(it.el.animate(arc(dx, dy, 40 + Math.abs(jitter(it.names[0], 40)), 0.3), { duration: FLIGHT * 1.15, easing: 'cubic-bezier(.45,0,.2,1)', fill: 'forwards' }));
      timers.push(setTimeout(() => arrive(it), FLIGHT * 1.15));
    }
    function play() {
      reset();
      playing = true;
      setBar(0, false);
      say('Replaying the tidy.');
      let i = 0;
      const next = () => {
        if (i >= icons.length) return;
        send(icons[i++]);
        if (i < icons.length) timers.push(setTimeout(next, STEP));
      };
      timers.push(setTimeout(next, reduced() ? 100 : 650));
    }
    return { play, end, reset, stop: () => { clear(); if (ro) ro.disconnect(); } };
  }

  // ---------------------------------------------------------------- undo: dry run first, then a confirm click
  async function openUndo(runId, target) {
    if (S.busy || S.anim) return;
    const dlg = sheet();
    let changed = false;
    dlg.onclose = () => { if (changed) render(); };
    const body = h('div', { class: 'sheet-body' }, h('p', { class: 'big-line', text: 'Checking what would move back…' }));
    const foot = h('div', { class: 'sheet-foot' });
    dlg.replaceChildren(sheetHead('Undo this tidy', folderLabel(target), null), body, foot);
    showSheet(dlg);
    const closeBtn = (label, primary) => h('button', { class: 'btn' + (primary ? ' primary' : ''), type: 'button', onclick: () => dlg.close() }, label);
    let pre;
    try {
      pre = await api('POST', '/api/undo', { run_id: runId, dry_run: true });
    } catch (e) {
      body.replaceChildren(h('p', { class: 'sheet-err', text: plain(e) }));
      foot.replaceChildren(closeBtn('Close', true));
      return;
    }
    const back = pre.restored.length + pre.renamed.length;
    const block = (heading, text, items) => (items.length ? h('div', null, h('h3', { class: 'big-line', text: heading }), h('p', { class: 'sub', text }),
      h('ul', { class: 'plain-list' }, items.slice(0, 50).map((x) => h('li', { text: x })), items.length > 50 ? h('li', { text: 'and ' + (items.length - 50) + ' more' }) : null)) : null);
    put(body,
      h('p', { class: 'big-line', text: back ? plural(back, 'file') + ' will move back into ' + base(pre.target) + '.' : 'There is nothing left to move back.' }),
      h('p', { class: 'sub', text: 'This is a preview. Nothing has moved yet.' }),
      pre.restored.length ? h('details', null, h('summary', { class: 'sub', text: 'See the ' + plural(pre.restored.length, 'file') + ' going back' }),
        h('ul', { class: 'plain-list' }, pre.restored.map((x) => h('li', { text: relTo(x[0], pre.target) })))) : null,
      block('Coming back with a new name', 'Something else now uses their old name, so these come back with “(restored)” added:', pre.renamed.map((x) => base(x[1]))),
      block('Can’t be found', 'These were moved or deleted after the tidy, so they can’t be put back:', pre.missing.map((x) => relTo(x, pre.target))),
      block('Folders that will be removed', 'The tidy made these folders. They will be empty, so they go too:', pre.removed_dirs.map((x) => relTo(x, pre.target)).sort()));
    const confirm = h('button', { class: 'btn primary', type: 'button', disabled: !back && !pre.removed_dirs.length, onclick: async () => {
      S.busy = true;
      busy(confirm, true);
      try {
        const res = await api('POST', '/api/undo', { run_id: runId, dry_run: false });
        changed = true;
        const failed = res.failed || [], kept = res.kept_dirs || [];
        if (S.run && S.run.id === runId && !failed.length) {
          S.undone = true;
          S.undoClean = !res.renamed.length && !res.missing.length;
        }
        const k = res.restored.length + res.renamed.length;
        const all = !res.renamed.length && !res.missing.length && !failed.length;
        put(body, h('p', { class: 'big-line', text: plural(k, 'file') + ' moved back into ' + base(res.target) + '.' }),
          res.renamed.length ? h('p', { class: 'sub', text: plural(res.renamed.length, 'file') + ' came back with “(restored)” added, because the old name was taken.' }) : null,
          res.removed_dirs.length ? h('p', { class: 'sub', text: plural(res.removed_dirs.length, 'empty folder') + ' made by the tidy ' + (res.removed_dirs.length === 1 ? 'was' : 'were') + ' removed.' }) : null,
          all ? h('p', { class: 'sub', text: 'Every file went back to where it was.' }) : null,
          block('Can’t be found', 'These were moved or deleted after the tidy, so they were not put back:', res.missing.map((x) => relTo(x, res.target))),
          block('Could not put back', 'These are still where the tidy left them. Fix that (close the file in the program using it, or unlock it in ' + S.fm + '), then press Undo again. Only these files are tried again.',
            failed.map((f) => relTo(f.path, res.target) + ': ' + f.error)),
          block('Folders left in place', 'These folders could not be removed, so they were left as they are:', kept.map((x) => relTo(x, res.target)).sort()));
        foot.replaceChildren(closeBtn('Done', true));
        say('Undo finished. ' + plural(k, 'file') + ' moved back' + (failed.length ? ', ' + plural(failed.length, 'file') + ' could not be put back.' : '.'));
      } catch (e) {
        busy(confirm, false);
        body.append(h('p', { class: 'sheet-err', text: plain(e) }));
      } finally {
        S.busy = false;
      }
    } }, back ? 'Move ' + plural(back, 'file') + ' back' : 'Remove the empty folders');
    foot.replaceChildren(closeBtn('Cancel'), confirm);
  }

  // ---------------------------------------------------------------- screen 5: history
  function viewHistory() {
    const runsBox = h('div', { class: 'rows' }, h('p', { class: 'empty', text: 'Loading…' }));
    const snapBox = h('div');
    loadHistory(runsBox, snapBox);
    return h('section', null,
      h('h1', { class: 'page-title', text: 'History' }),
      h('p', { class: 'lede', text: 'Every tidy is written down as it happens. Undo puts back every file that is still where the tidy put it.' }),
      h('h2', { class: 'section-title', text: 'Past tidies' }), runsBox,
      h('h2', { class: 'section-title', text: 'Snapshots' }),
      h('p', { class: 'sub', text: 'Tidy Folder notes what is in a folder each time it plans, tidies or undoes, so you can see what changed in between.' }),
      snapBox);
  }
  async function loadHistory(runsBox, snapBox) {
    let data;
    try { data = await api('GET', '/api/history'); } catch (e) { runsBox.replaceChildren(h('p', { class: 'empty', text: plain(e) })); return; }
    const runs = data.runs || [];
    runsBox.replaceChildren(...(runs.length ? runs.map(runRow) : [h('p', { class: 'empty', text: 'No tidies yet. When you tidy a folder, it shows up here.' })]));
    const folders = [...new Set([S.plan && S.plan.target].concat(runs.map((r) => r.target)).filter(Boolean))];
    if (!folders.length) { snapBox.replaceChildren(h('p', { class: 'empty', text: 'No snapshots yet.' })); return; }
    const list = h('div');
    const tabs = h('div', { class: 'folder-tabs', role: 'group', 'aria-label': 'Folder' });
    const show = (f) => {
      S.snapFolder = f;
      tabs.replaceChildren(...folders.slice(0, 8).map((x) => h('button', { class: 'btn small', type: 'button', 'aria-pressed': x === f ? 'true' : 'false', onclick: () => show(x) },
        folderLabel(x))));
      list.replaceChildren(h('p', { class: 'empty', text: 'Loading…' }));
      loadSnaps(f, list);
    };
    snapBox.replaceChildren(tabs, list);
    show(folders.includes(S.snapFolder) ? S.snapFolder : folders[0]);
  }
  function runRow(r) {
    const st = { applied: ['Tidied', ''], undone: ['Undone', 'undone'], partial: ['Partly done', 'partial'] }[r.status] || [r.status, ''];
    return h('div', { class: 'row' }, svg(FOLD),
      h('div', null, h('div', { class: 'row-name' }, folderLabel(r.target)), h('div', { class: 'row-sub', text: isDemo(r.target) ? 'Practice folder' : tilde(r.target) })),
      h('div', { class: 'row-meta', text: when(r.applied_at) + ', ' + plural(r.moved, 'file') + ' moved' }),
      h('div', { class: 'row-end' }, h('span', { class: 'state-line ' + st[1], text: st[0] }),
        r.status !== 'undone' && r.moved > 0 ? h('button', { class: 'btn small', type: 'button', onclick: () => openUndo(r.run_id, r.target) }, 'Undo this tidy') : null));
  }
  async function loadSnaps(folder, list) {
    const q = encodeURIComponent(folder);
    const [hist, ch] = await Promise.allSettled([api('GET', '/api/history?folder=' + q), api('GET', '/api/changes?folder=' + q)]);
    if (S.snapFolder !== folder) return;
    let now;
    if (ch.status === 'rejected') now = h('p', { text: plain(ch.reason) });
    else if (!ch.value) now = h('p', { text: 'No snapshot of this folder yet.' });
    else {
      const d = ch.value;
      const bits = [[d.added, 'new'], [d.removed, 'gone'], [d.changed, 'changed']].filter((x) => x[0].length).map((x) => x[0].length + ' ' + x[1]);
      const names = d.added.concat(d.removed, d.changed);
      now = h('div', null, h('p', { text: 'Right now, compared with the last snapshot (' + when(d.since) + '): ' + (bits.length ? bits.join(', ') : 'nothing has changed') + '.' }),
        names.length ? h('p', { class: 'names', text: names.slice(0, 8).join(', ') + (names.length > 8 ? ' and ' + (names.length - 8) + ' more' : '') }) : null);
    }
    const snaps = hist.status === 'fulfilled' ? hist.value.snapshots || [] : [];
    const delta = (a, b, word) => (a - b ? (a > b ? '+' : '−') + plural(Math.abs(a - b), word) : '');
    list.replaceChildren(h('div', { class: 'snap-now' }, now),
      ...(snaps.length ? snaps.map((s, i) => {
        const older = snaps[i + 1];
        const dt = older ? [delta(s.files, older.files, 'file'), delta(s.folders, older.folders, 'folder')].filter(Boolean).join(', ') || 'no change' : 'first snapshot';
        const cls = older && s.files > older.files ? ' up' : older && s.files < older.files ? ' down' : '';
        return h('div', { class: 'snap' }, h('span', { text: when(s.taken) }),
          h('span', { text: (EVENT_SHORT[s.event] || s.event) + ': ' + plural(s.files, 'file') + ', ' + plural(s.folders, 'folder') }),
          h('span', { class: 'delta' + cls, text: dt }));
      }) : [h('p', { class: 'empty', text: hist.status === 'rejected' ? plain(hist.reason) : 'No snapshots yet.' })]));
  }

  // ---------------------------------------------------------------- screen 6: schedules
  function schedWhen(s) {
    const at = 'at ' + s.at;
    const t = s.every === 'day' ? 'Every day ' + at : s.every === 'week' ? 'Every ' + (DAYS[s.weekday] || s.weekday) + ' ' + at : 'On the ' + ordinal(Number(s.day) || 1) + ' of every month ' + at;
    return t + (BY_TEXT[s.by] || '');
  }
  function viewSchedules() {
    if (S.schedulesNote) {
      return h('section', null,
        h('h1', { class: 'page-title' }, 'Schedules ', h('span', { class: 'pill', text: 'Beta' })),
        h('p', { class: 'lede', text: S.schedulesNote }),
        h('p', { class: 'sub', text: 'On a Mac, a schedule looks at a folder on a timer and sends a notification when files are ready to tidy. It never moves anything by itself.' }));
    }
    const f = S.form || (S.form = { folder: '~/Downloads', label: 'Downloads', every: 'week', weekday: 'sun', day: 1, at: '10:00', by: 'none', review: false });
    const listBox = h('div', { class: 'rows' }, h('p', { class: 'empty', text: 'Loading…' }));
    const formBox = h('div');
    loadSchedules(listBox);
    drawForm(formBox, f);
    return h('section', null,
      h('h1', { class: 'page-title' }, 'Schedules ', h('span', { class: 'pill', text: 'Beta' })),
      h('p', { class: 'lede', text: 'A schedule looks at a folder on a timer and sends a Mac notification when files are ready to tidy. It never moves anything by itself.' }),
      h('p', { class: 'sub', text: 'Schedules are in beta. macOS may ask for permission the first time a scheduled check reads a folder. If a check fails with “Operation not permitted”, the simplest fix is to remove the schedule.' }),
      h('div', { class: 'sched-grid' },
        h('div', null, h('h2', { class: 'section-title', text: 'Your schedules' }), listBox),
        h('div', null, h('h2', { class: 'section-title', text: 'Add a schedule' }), formBox)));
  }
  async function loadSchedules(box) {
    let list;
    try { list = (await api('GET', '/api/schedules')).schedules || []; } catch (e) { box.replaceChildren(h('p', { class: 'empty', text: plain(e) })); return; }
    box.replaceChildren(...(list.length ? list.map((s) => schedRow(s, box)) : [h('p', { class: 'empty', text: 'No schedules yet.' })]));
  }
  function schedRow(s, box) {
    const acts = h('div', { class: 'confirm-inline' });
    const ask = () => acts.replaceChildren(h('button', { class: 'btn small', type: 'button', onclick: confirmRemove }, 'Remove'));
    async function confirmRemove() {
      const yes = h('button', { class: 'btn small danger', type: 'button', onclick: async () => {
        busy(yes, true);
        try {
          await api('DELETE', '/api/schedules', { label: s.label });
          notify('Schedule removed. Its settings file was deleted.');
          loadSchedules(box);
        } catch (e) { busy(yes, false); notify(e); }
      } }, 'Remove');
      acts.replaceChildren(h('span', { text: 'Remove this schedule?' }), yes, h('button', { class: 'btn small quiet', type: 'button', onclick: ask }, 'Keep'));
    }
    ask();
    return h('div', { class: 'row sched-row' }, svg(FOLD),
      h('div', null, h('div', { class: 'row-name', text: folderLabel(s.folder) }), h('div', { class: 'row-meta', text: schedWhen(s) }),
        h('div', { class: 'row-sub', text: isDemo(s.folder) ? 'Practice folder' : tilde(s.folder) })),
      acts);
  }
  function drawForm(box, f) {
    const redraw = () => drawForm(box, f);
    if (f.review) { box.replaceChildren(scheduleReview(f, redraw)); return; }
    const folders = [['~/Desktop', 'Desktop'], ['~/Downloads', 'Downloads'], ['~/Documents', 'Documents']];
    if (S.plan && !folders.some((x) => x[0] === S.plan.target)) folders.push([S.plan.target, folderLabel(S.plan.target)]);
    if (!folders.some((x) => x[0] === f.folder)) folders.push([f.folder, f.label]);
    const pick = h('button', { class: 'btn small', type: 'button', onclick: async () => {
      busy(pick, true);
      try {
        const r = await api('POST', '/api/pick-folder', {});
        if (r && r.folder) { f.folder = r.folder; f.label = folderLabel(r.folder); redraw(); }
      } catch (e) { notify(e); } finally { if (pick.isConnected) busy(pick, false); }
    } }, 'Choose…');
    const sel = (label, value, opts, onChange) => h('select', { 'aria-label': label, onchange: (e) => onChange(e.target.value) },
      opts.map(([v, t]) => h('option', { value: v, selected: String(v) === String(value) }, t)));
    box.replaceChildren(h('div', { class: 'card form' },
      h('div', { class: 'field-row' }, h('span', { class: 'field-label', id: 'sfFolder', text: 'Folder' }),
        seg(folders.map((x) => [x[0], x[1]]), f.folder, (v) => { f.folder = v; f.label = (folders.find((x) => x[0] === v) || [v, base(v)])[1]; redraw(); }, 'sfFolder'), pick),
      h('div', { class: 'field-row' }, h('span', { class: 'field-label', id: 'sfEvery', text: 'How often' }),
        seg([['day', 'Every day'], ['week', 'Every week'], ['month', 'Every month']], f.every, (v) => { f.every = v; redraw(); }, 'sfEvery')),
      f.every === 'week' ? h('div', { class: 'field-row' }, h('span', { class: 'field-label', text: 'On' }),
        sel('Day of the week', f.weekday, Object.keys(DAYS).map((d) => [d, DAYS[d]]), (v) => { f.weekday = v; })) : null,
      f.every === 'month' ? h('div', { class: 'field-row' }, h('span', { class: 'field-label', text: 'On day' }),
        sel('Day of the month', f.day, [...Array(28).keys()].map((i) => [i + 1, ordinal(i + 1)]), (v) => { f.day = Number(v); })) : null,
      h('div', { class: 'field-row' }, h('label', { class: 'field-label', for: 'sfAt', text: 'At' }),
        h('input', { id: 'sfAt', type: 'time', value: f.at, required: true, onchange: (e) => { f.at = e.target.value; } })),
      h('div', { class: 'field-row' }, h('span', { class: 'field-label', id: 'sfBy', text: 'Date folders' }),
        seg(BY_OPTS, f.by, (v) => { f.by = v; redraw(); }, 'sfBy')),
      h('div', null, h('button', { class: 'btn primary', type: 'button', onclick: () => {
        if (!/^\d{2}:\d{2}$/.test(f.at || '')) { notify('Pick a time for the check, like 10:00.', 'error'); return; }
        f.review = true;
        redraw();
      } }, 'Review schedule'))));
  }
  function scheduleReview(f, redraw) {
    const slug = base(f.folder).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'folder';
    const save = h('button', { class: 'btn primary', type: 'button', onclick: async () => {
      const body = { folder: f.folder, every: f.every, at: f.at, by: f.by, load: true };
      if (f.every === 'week') body.weekday = f.weekday;
      if (f.every === 'month') body.day = Number(f.day);
      busy(save, true);
      try {
        const r = await api('POST', '/api/schedules', body);
        f.review = false;
        notify('Schedule saved. It added ' + tilde(r.plist) + '.');
        render();
      } catch (e) { busy(save, false); notify(e); }
    } }, 'Save schedule');
    return h('section', { class: 'card review', 'aria-label': 'Check this schedule' },
      h('h2', { text: 'Check this schedule' }),
      h('dl', { class: 'kv' },
        h('dt', { text: 'Folder' }), h('dd', { text: f.label + (isDemo(f.folder) ? ', a practice folder' : ' (' + tilde(f.folder) + ')') }),
        h('dt', { text: 'When' }), h('dd', { text: schedWhen(f) }),
        h('dt', { text: 'What it does' }), h('dd', { text: 'Looks at the loose files, makes a plan and sends a notification if any are ready to tidy. It never moves anything. You still see the plan and say yes.' }),
        h('dt', { text: 'What it adds' }), h('dd', { text: 'One small file, com.tidy-folder.' + slug + '-….plist, in ~/Library/LaunchAgents. Removing the schedule deletes it.' }),
        h('dt', { text: 'Right after saving' }), h('dd', { text: 'The check runs once straight away, so macOS can ask for permission to read ' + f.label + '.' })),
      h('div', { class: 'acts' }, save, h('button', { class: 'btn', type: 'button', onclick: () => { f.review = false; redraw(); } }, 'Change')));
  }

  const viewNoKey = () => h('section', { class: 'nokey' }, h('h1', { class: 'page-title', text: 'Open Tidy Folder from its link' }),
    h('p', { text: 'For safety, this page only works with the private link Tidy Folder makes each time it starts. Ask Claude to open Tidy Folder again, or open the link it printed.' }));

  // ---------------------------------------------------------------- start-up and light polling
  function paintThemeBtn() {
    const b = doc.getElementById('themeBtn'), dark = isDark();
    b.replaceChildren(icon(dark ? 'sun' : 'moon'));
    b.setAttribute('aria-label', dark ? 'Switch to light theme' : 'Switch to dark theme');
  }
  async function watchState() {
    if (doc.hidden || S.busy || S.anim || S.view !== 'board' || sheet().open) return;
    try {
      const st = await api('GET', '/api/state');
      hostInfo(st);
      if (S.busy || S.anim || S.view !== 'board' || sheet().open) return;
      if (st.plan && st.run && st.run.status === 'running' && st.run.id === st.plan.id) { S.plan = st.plan; startPlayback(st.run.id); }
      else if (st.plan && JSON.stringify(st.plan) !== JSON.stringify(S.plan)) {
        if (st.plan.id !== (S.plan && S.plan.id)) S.adjusts = [];
        S.plan = st.plan; S.run = null;
        render();
        notify('The plan was updated in another window.');
      }
    } catch (e) { /* quiet: the next action reports any problem */ }
  }
  async function init() {
    doc.addEventListener('click', (e) => {
      const t = e.target.closest('[data-go]');
      if (t) { e.preventDefault(); go(t.dataset.go); }
    });
    doc.getElementById('themeBtn').addEventListener('click', () => {
      root.dataset.theme = isDark() ? 'light' : 'dark';
      local.set('tidy-folder-theme', root.dataset.theme);
      paintThemeBtn();
    });
    darkMQ.addEventListener('change', paintThemeBtn);
    paintThemeBtn();
    sheet().addEventListener('click', (e) => { if (e.target === sheet()) sheet().close(); });
    if (!TOKEN) { go('nokey'); return; }
    const hashView = location.hash.slice(1);
    let st;
    try {
      st = await api('GET', '/api/state');
    } catch (e) {
      if (e.status === 403 && /token/.test(e.message)) { TOKEN = null; session.set('tidy-folder-token', ''); }
      go(hashView === 'history' || hashView === 'schedules' ? hashView : 'start');
      notify(e);
      return;
    }
    hostInfo(st);
    S.plan = st.plan;
    if (S.plan) {
      S.by = S.plan.by || 'none';
      if (st.run && st.run.status === 'running' && st.run.id === S.plan.id) {
        go('board');
        startPlayback(st.run.id);
        setInterval(watchState, 4000);
        return;
      }
      try {
        const me = ((await api('GET', '/api/history')).runs || []).find((x) => x.run_id === S.plan.id);
        if (me) { // this plan was already applied: show how it went
          const r = await api('GET', '/api/run?id=' + encodeURIComponent(S.plan.id));
          if (r.status !== 'running') { S.run = r; S.undone = me.status === 'undone'; }
        }
      } catch (e) { notify(e); }
    }
    go(hashView === 'history' || hashView === 'schedules' ? hashView : 'tidy');
    setInterval(watchState, 4000);
  }
  if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', init); else init();
})();
