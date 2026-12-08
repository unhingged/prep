// prep page mode: the review layer over a designed HTML document. Every block carries data-prep="eNN".
// Clicking a part opens a bar right under it: type to comment, or turn it off. A rail on the right maps
// the document with a tick per mark; its drawer lists the marks. Send posts the whole round at once.
(() => {
  'use strict';
  const D = window.__prepData || JSON.parse(document.getElementById('prep-data').textContent);
  // How the page talks back: by default to the local `prep.py ask` server; the MCP App view brings its own.
  // Inside a window of several documents (bundle.html), Send belongs to the window: this page only keeps its drafts
  // and hands over its marks when asked.
  const EMB = !!D.embedded;
  const T = window.__prepTransport || (EMB ? {
    answer: async () => { throw new Error('Send from the sidebar.'); },
    draft: (d) => fetch(`/draft?doc=${encodeURIComponent(D.doc)}`, { method: 'POST', keepalive: true, headers: { 'Content-Type': 'application/json', 'X-Prep-Token': D.token },
      body: JSON.stringify(d) }).catch(() => {}),
    attach: async (file) => { // a file for a comment, kept in the session for Claude
      const r = await fetch(`/attach?doc=${encodeURIComponent(D.doc)}`, { method: 'POST', body: file, headers: { 'Content-Type': file.type || 'application/octet-stream',
        'X-Prep-Token': D.token, 'X-Prep-Name': encodeURIComponent(file.name || 'pasted image.png') } });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || `${file.name} could not be attached.`);
      return j;
    },
    url: (id) => `/a/${encodeURIComponent(D.token)}/${encodeURIComponent(D.doc)}/${id}`,
    closed: () => {},
    leave: () => false,
    doneText: '',
  } : {
    answer: async (ans) => {
      const r = await fetch('/answer', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Prep-Token': D.token }, body: JSON.stringify(ans) });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || 'The answer could not be saved.');
    },
    draft: (d) => fetch('/draft', { method: 'POST', keepalive: true, headers: { 'Content-Type': 'application/json', 'X-Prep-Token': D.token },
      body: JSON.stringify(d) }).catch(() => {}),
    closed: () => navigator.sendBeacon('/closed', new Blob([D.token], { type: 'text/plain' })),
    leave: () => { if (D.after_answer === 'close') window.close(); return D.after_answer === 'close'; },
    doneText: 'There is nothing to do here… continue in the agent.',
  });
  const ATTR = 'data-prep';
  const RAIL = 64, DRAWER = 336, BAR = 600;
  const MAC = /Mac|iPhone|iPad/.test(navigator.platform);
  const MOD = MAC ? '⌘' : 'Ctrl ';
  const root = document.documentElement;
  const info = new Map(D.elements.map((e, i) => [e.id, Object.assign({ i }, e)]));
  const order = D.elements.map((e) => e.id);
  const kids = new Map();
  D.elements.forEach((e) => { if (e.parent) (kids.get(e.parent) || kids.set(e.parent, []).get(e.parent)).push(e.id); });
  // Claude's suggestions: parts that lean on something the person turned off (a total, a count, a reference)
  const SUG = new Map((D.suggestions || []).filter((x) => info.has(x.id)).map((x) => [x.id, x]));
  // files attached to comments or the note, to show Claude what is meant: {id: {name, type, size}}
  const ATT = new Map(Object.entries(D.attachments || {}));
  const SEE = 'See the attached reference.';
  const keepFiles = (ids) => (Array.isArray(ids) ? ids.filter((x) => ATT.has(x)) : []);
  const nodeOf = (id) => document.querySelector(`[${ATTR}="${CSS.escape(id)}"]`);
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const cut = (s, n) => (s.length <= n ? s : s.slice(0, n - 1).trimEnd() + '…');
  const byOrder = (a, b) => (info.get(a)?.i ?? -1) - (info.get(b)?.i ?? -1);
  const kindOf = (id) => { const e = info.get(id); return e.kind === 'block' && e.cls ? `block .${e.cls}` : e.kind; };
  const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
  // Lucide icons (lucide.dev, ISC licence), copied unchanged
  const ICON = {
    off: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.733 5.076a10.744 10.744 0 0 1 11.205 6.575 1 1 0 0 1 0 .696 10.747 10.747 0 0 1-1.444 2.49"/><path d="M14.084 14.158a3 3 0 0 1-4.242-4.242"/><path d="M17.479 17.499a10.75 10.75 0 0 1-15.417-5.151 1 1 0 0 1 0-.696 10.75 10.75 0 0 1 4.446-5.143"/><path d="m2 2 20 20"/></svg>', // eye-off
    up: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m5 12 7-7 7 7"/><path d="M12 19V5"/></svg>', // arrow-up
    down: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 5v14"/><path d="m19 12-7 7-7-7"/></svg>', // arrow-down
    chev: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg>', // chevron-down
    send: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m5 12 7-7 7 7"/><path d="M12 19V5"/></svg>', // arrow-up
    swap: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M8 3 4 7l4 4"/><path d="M4 7h16"/><path d="m16 21 4-4-4-4"/><path d="M20 17H4"/></svg>', // arrow-left-right
    undo: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 5.5 5.5a5.5 5.5 0 0 1-5.5 5.5H11"/></svg>', // undo-2
    eye: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0"/><circle cx="12" cy="12" r="3"/></svg>', // eye
    pen: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z"/><path d="m15 5 4 4"/></svg>', // pencil
    trash: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/><line x1="10" x2="10" y1="11" y2="17"/><line x1="14" x2="14" y1="11" y2="17"/></svg>', // trash-2
    list: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="3" rx="2"/><path d="M15 3v18"/></svg>', // panel-right
    round: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/></svg>', // history
    hash: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="4" x2="20" y1="9" y2="9"/><line x1="4" x2="20" y1="15" y2="15"/><line x1="10" x2="8" y1="3" y2="21"/><line x1="16" x2="14" y1="3" y2="21"/></svg>', // hash
    leave: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" x2="9" y1="12" y2="12"/></svg>', // log-out
    max: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" x2="14" y1="3" y2="10"/><line x1="3" x2="10" y1="21" y2="14"/></svg>', // maximize-2
    diff: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v14"/><path d="M5 10h14"/><path d="M5 21h14"/></svg>', // diff
    clip: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48"/></svg>', // paperclip
    file: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/></svg>', // file
    check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>', // check
    x: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>', // x
    preview: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="m9 15 2 2 4-4"/></svg>', // file-check
    msg: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>', // message-square
    cloud: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z"/></svg>', // cloud
    reply: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 17 4 12 9 7"/><path d="M20 18v-2a4 4 0 0 0-4-4H4"/></svg>', // reply
    stack: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z"/><path d="m22 17.65-9.17 4.16a2 2 0 0 1-1.66 0L2 17.65"/><path d="m22 12.65-9.17 4.16a2 2 0 0 1-1.66 0L2 12.65"/></svg>', // layers
  };

  // notes: the comments, several per part allowed: one per selection of words or area of an image, plus one on the whole part
  // ({n, id, text, quote, start, end, area}; start/end are offsets in the part's text, area is {x, y, w, h} in fractions of the
  // image from its top left; both null for the whole part). One comment on several parts is a note on each of them, sharing a
  // group number g; Claude gets it on each part, with the others named.
  const okArea = (a) => (a && ['x', 'y', 'w', 'h'].every((k) => typeof a[k] === 'number' && a[k] >= 0 && a[k] <= 1) && a.w > 0 && a.h > 0
    ? { x: a.x, y: a.y, w: a.w, h: a.h } : null);
  const isWhole = (c) => c.start == null && !c.area && c.g == null;
  const asSent = (c) => ({ id: c.id, text: c.text, quote: c.quote || '', ...(c.start != null ? { start: c.start, end: c.end } : {}),
    ...(c.area ? { area: c.area } : {}), ...(c.g != null ? { group: c.g } : {}), ...(c.files && c.files.length ? { files: c.files } : {}),
    ...(c.remote ? { remote: c.remote } : {}) });
  const S = { off: new Set(D.off), notes: [], restore: new Set(), note: '', ids: false, hide: false,
    drawer: Object.keys(D.changed).length > 0 || Object.keys(D.replies).length > 0 || SUG.size > 0, filter: 'all', diffs: true,
    accepted: new Set(), dismissed: new Set(), noteFiles: [], pend: [],
    sel: null, cur: null, range: null, hover: null, menu: false, sent: false, expired: false,
    pick: [], grp: null, anchor: null, pre: new Set(), lit: null, flash: null }; // several parts picked, the comment they share, ⇧-click's start
  let seq = 0, gseq = 0;
  const swapped = new Map(); // changed id -> Claude's element, while the original is shown in its place
  const shownDiff = new Map(); // changed id -> the markers of the words Claude removed, while its changes are shown

  // marks survive a reload, a closed or expired window, and a reopened one: the session keeps the draft
  // (each window has its own port, so the browser's storage alone would lose them)
  const KEY = `prep-page:${D.session}:${D.round}`;
  let saved = D.draft;
  if (!saved) { try { saved = JSON.parse(localStorage.getItem(KEY) || 'null'); } catch (e) { /* storage blocked */ } }
  if (saved) {
    const groups = new Map();
    S.off = new Set((saved.off || []).filter((id) => info.has(id)));
    S.notes = (saved.comments || []).map((c) => (Array.isArray(c) ? Object.assign({ id: c[0] }, c[1]) : c))
      .filter((c) => c && info.has(c.id) && c.text)
      .map((c) => ({ n: ++seq, id: c.id, text: c.text, quote: c.quote || '', files: keepFiles(c.files), area: okArea(c.area),
        start: Number.isInteger(c.start) ? c.start : null, end: Number.isInteger(c.end) ? c.end : null,
        remote: typeof c.remote === 'string' && c.remote ? c.remote : null,
        g: Number.isInteger(c.group) && c.group > 0 ? groups.get(c.group) || groups.set(c.group, ++gseq).get(c.group) : null }));
    S.noteFiles = keepFiles(saved.note_files);
    S.restore = new Set((saved.restore || []).filter((id) => D.changed[id]));
    S.note = saved.note || ''; S.ids = !!saved.ids; S.hide = !!saved.hide;
    if (typeof saved.diffs === 'boolean') S.diffs = saved.diffs;
    S.accepted = new Set((saved.accepted || []).filter((id) => SUG.has(id)));
    S.dismissed = new Set((saved.dismissed || []).filter((id) => SUG.has(id)));
    if (typeof saved.drawer === 'boolean') S.drawer = saved.drawer;
  }
  let draftTimer = 0;
  const draft = () => ({ off: [...S.off], comments: S.notes.map(asSent), restore: [...S.restore], note: S.note, note_files: S.noteFiles,
    ids: S.ids, hide: S.hide, drawer: S.drawer, diffs: S.diffs, accepted: [...S.accepted], dismissed: [...S.dismissed] });
  const flushDraft = () => {
    clearTimeout(draftTimer);
    if (S.sent || S.expired) return;
    T.draft(draft());
  };
  const persist = () => {
    try { localStorage.setItem(KEY, JSON.stringify(draft())); } catch (e) { /* fine */ }
    clearTimeout(draftTimer);
    draftTimer = setTimeout(flushDraft, 400);
  };

  // ------------------------------------------------------------ the UI, in a shadow root so the page's CSS can't reach it
  const host = document.createElement('prep-ui');
  host.setAttribute('style', 'all: initial; position: fixed; inset: 0; z-index: 2147483000; pointer-events: none; display: block;');
  root.appendChild(host);
  const R = host.attachShadow({ mode: 'open' });
  R.innerHTML = `<style>${D.ui_css}</style>
<div class="layer"></div>
<div class="phint" hidden></div>
<div class="zhead" hidden></div>
<div class="zfoot" hidden><p class="zhint"></p><div class="zrow"><label class="zwhole">${ICON.msg}<textarea rows="1"></textarea></label>
  <button class="zdone">Done <kbd>Esc</kbd></button></div></div>
<div class="bar" role="dialog" hidden></div>
<div class="menu" hidden></div>
<aside class="drawer" aria-label="Marks" hidden>
  <header><div><b class="doc"></b><span class="sub">Round ${Number(D.round)} · ${plural(order.length, 'part')}</span></div><button class="close" title="Close the list (L)">L close</button></header>
  <p class="help">Click a part of the page to comment on it or turn it off. Select words to comment on just those. ${MOD.trim()}-click more parts to give them one comment.</p>
  <div class="seg"></div>
  <ul class="rows"></ul>
  <p class="empty" hidden></p>
  <div class="notewrap"><textarea class="notefield" rows="2" placeholder="Note for Claude about the whole document"></textarea>
    ${T.attach ? `<div class="nrow"><button class="nclip" title="Attach an image or file to the note (or paste or drop it here)">${ICON.clip}Attach</button><div class="files nf"></div></div>` : ''}</div>
  <footer><p class="sum"></p><button class="send"></button>
    <button class="leave" title="Stop here without writing anything">${ICON.leave}Leave without changes</button>
    <div class="confirm" hidden><p>Leave without changes? Nothing is written, and you can pick it up again later.</p>
      <div class="cb"><button class="ghost" data-c="keep">Keep reviewing</button><button class="danger" data-c="abandon">Leave</button></div></div></footer>
</aside>
<nav class="rail" aria-label="prep">
  <button class="logo" title="The list of marks (L)">${ICON.list}<i hidden></i><kbd class="key">L</kbd></button>
  ${T.fullscreen ? `<button class="tg fs" title="Full screen">${ICON.max}</button>` : ''}
  <span class="rd" title="Round ${Number(D.round)}: each Send to Claude starts a new round">${ICON.round}<b>${Number(D.round)}</b></span>
  <button class="tg" data-t="ids" title="Show the ids of every part (I)">${ICON.hash}<kbd class="key">I</kbd></button>
  <button class="tg" data-t="hide" title="Preview without the parts that are off (H)">${ICON.preview}<kbd class="key">H</kbd></button>
  ${Object.keys(D.changed).length ? `<button class="tg" data-t="diffs" title="Show what Claude changed, word by word (C)">${ICON.diff}<kbd class="key">C</kbd></button>` : ''}
  ${EMB && D.sync ? `<button class="tg sy" title="Sync with others: Google Docs, Sheets, Slides (S)">${ICON.cloud}<i hidden></i><kbd class="key">S</kbd></button>` : ''}
  <div class="track" title="Click to scroll there"><div class="map"></div><div class="view"></div><div class="zview" hidden></div></div>
  <button class="go">${ICON.send}<kbd class="key">${MOD.trim()}⏎</kbd></button>
  <button class="quit" title="Leave without changes">${ICON.leave}</button>
</nav>
<div class="rconfirm" role="dialog" hidden><p>Leave without changes? Nothing is written, and you can pick it up again later.</p>
  <div class="cb"><button class="ghost" data-c="keep">Keep reviewing</button><button class="danger" data-c="abandon">Leave</button></div></div>
<div class="tip" hidden></div>
<input type="file" class="pick" multiple hidden>
<div class="done" hidden><div><h2></h2><p></p></div></div>
<div class="toast" hidden></div>`;
  const $ = (s) => R.querySelector(s);
  const layer = $('.layer'), bar = $('.bar'), menu = $('.menu'), drawer = $('.drawer'), rail = $('.rail');
  const track = $('.track'), mapEl = $('.map'), viewEl = $('.view'), tip = $('.tip');
  const doneEl = $('.done'), toastEl = $('.toast'), noteEl = $('.notefield'), sendBtn = $('.send'), goBtn = $('.go');
  const zhead = $('.zhead'), zfoot = $('.zfoot'), zfield = $('.zwhole textarea'), hint = $('.phint');
  $('.doc').textContent = D.title;
  noteEl.value = S.note;

  let toastTimer = 0;
  const toast = (msg) => {
    toastEl.textContent = msg; toastEl.hidden = false;
    clearTimeout(toastTimer); toastTimer = setTimeout(() => { toastEl.hidden = true; }, 2400);
  };

  // ------------------------------------------------------------ marks
  const offAbove = (id) => { for (let p = info.get(id)?.parent; p; p = info.get(p)?.parent) if (S.off.has(p)) return true; return false; };
  const outerOff = () => [...S.off].filter((id) => !offAbove(id));
  const notesOf = (id) => S.notes.filter((n) => n.id === id);
  const noteById = (n) => S.notes.find((x) => x.n === n) || null;
  const dropNotes = (id) => { const had = S.notes.some((n) => n.id === id); S.notes = S.notes.filter((n) => n.id !== id); return had; };
  const liveNotes = () => S.notes.filter((n) => !S.off.has(n.id) && info.has(n.id));
  const liveComments = () => [...new Set(liveNotes().map((n) => n.id))];
  const groupOf = (g) => S.notes.filter((x) => x.g === g);
  const liveGroup = (g) => liveNotes().filter((x) => x.g === g);
  const withOf = (c) => liveGroup(c.g).map((x) => x.id).filter((x) => x !== c.id);
  const asksCount = () => new Set(liveNotes().map((x) => (x.g != null ? `g${x.g}` : x.n))).size; // a shared comment counts once
  // the marks as the list shows them: a shared comment is one row
  const listed = (all) => { const seen = new Set(); return all.filter(([, , nn]) => { const g = nn != null ? noteById(nn)?.g : null; return g == null || (!seen.has(g) && seen.add(g)); }); };
  const openSugg = () => [...SUG.keys()].filter((id) => !S.accepted.has(id) && !S.dismissed.has(id) && !S.off.has(id));
  // every mark, as the rail and the drawer show it: [id, kind of mark, comment number]; each comment is its own mark
  const marks = () => {
    const out = [];
    Object.keys(D.changed).filter((id) => info.has(id)).forEach((id) => out.push([id, 'g']));
    Object.keys(D.replies).filter((id) => info.has(id)).forEach((id) => out.push([id, 'b']));
    outerOff().forEach((id) => out.push([id, 'r']));
    openSugg().forEach((id) => out.push([id, 's']));
    liveNotes().forEach((n) => out.push([n.id, 'a', n.n]));
    const at = (m) => (m[2] != null ? noteById(m[2]).start ?? -1 : -2);
    return out.sort((a, b) => byOrder(a[0], b[0]) || at(a) - at(b));
  };

  // ------------------------------------------------------------ words: selecting them, and painting the comments on them
  // As in vot: a drag across words selects whole words, a double-click one word; each selection is its own comment.
  const HL = typeof CSS !== 'undefined' && CSS.highlights && typeof Highlight === 'function';
  const isWord = (ch) => /[\p{L}\p{N}_'’-]/u.test(ch || '');
  const textNodes = (el) => { const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), out = []; for (let n = w.nextNode(); n; n = w.nextNode()) out.push(n); return out; };
  function domRange(el, start, end) {
    let pos = 0, started = false;
    const r = document.createRange();
    for (const n of textNodes(el)) {
      const len = n.data.length;
      if (!started && start <= pos + len) { r.setStart(n, start - pos); started = true; }
      if (started && end <= pos + len) { r.setEnd(n, end - pos); return r; }
      pos += len;
    }
    return null;
  }
  function offsetIn(el, node, off) {
    let pos = 0;
    for (const n of textNodes(el)) { if (n === node) return pos + off; pos += n.data.length; }
    return null;
  }
  function caretAt(x, y) {
    if (document.caretRangeFromPoint) { const r = document.caretRangeFromPoint(x, y); return r && { node: r.startContainer, off: r.startOffset }; }
    if (document.caretPositionFromPoint) { const p = document.caretPositionFromPoint(x, y); return p && { node: p.offsetNode, off: p.offset }; }
    return null;
  }
  function snap(T, a, b) {
    let s = Math.min(a, b), e = Math.max(a, b);
    while (s > 0 && isWord(T[s - 1]) && isWord(T[s])) s--;
    while (e < T.length && isWord(T[e]) && isWord(T[e - 1])) e++;
    while (s < e && /\s/.test(T[s])) s++;
    while (e > s && /\s/.test(T[e - 1])) e--;
    return e > s ? { start: s, end: e } : null;
  }
  function wordAt(T, i) {
    if (!isWord(T[i]) && isWord(T[i - 1])) i -= 1;
    if (!isWord(T[i])) return null;
    let s = i, e = i;
    while (s > 0 && isWord(T[s - 1])) s--;
    while (e < T.length && isWord(T[e])) e++;
    return { start: s, end: e };
  }
  let drag = null, hov = null; // a drag in progress; the comment under the pointer
  // on a line of text, rather than in the empty space around it
  function onText(x, y) {
    const c = caretAt(x, y);
    if (!c || c.node.nodeType !== 3) return false;
    const r = document.createRange();
    for (const off of [c.off, c.off - 1]) {
      if (off < 0 || off >= c.node.data.length) continue;
      r.setStart(c.node, off);
      r.setEnd(c.node, off + 1);
      for (const q of r.getClientRects()) if (x >= q.left - 2 && x <= q.right + 2 && y >= q.top - 2 && y <= q.bottom + 2) return true;
    }
    return false;
  }
  const rangeOf = (n) => { const el = !swapped.has(n.id) && nodeOf(n.id); return el && n.start != null ? domRange(el, n.start, n.end) : null; };
  function selRange() {
    if (drag && drag.r) return domRange(drag.el, drag.r.start, drag.r.end);
    if (!S.sel || swapped.has(S.sel)) return null;
    if (S.range) return S.range.area ? null : domRange(nodeOf(S.sel), S.range.start, S.range.end);
    const cur = S.cur != null && noteById(S.cur);
    return cur ? rangeOf(cur) : null;
  }
  function paintWords() {
    if (!HL) return redraw();
    const set = (name, rs) => CSS.highlights.set(name, new Highlight(...rs.filter(Boolean)));
    set('prep-note', liveNotes().map(rangeOf));
    set('prep-hov', hov ? [rangeOf(hov)] : []);
    set('prep-sel', [selRange()]);
    set('prep-ins', insRanges());
    set('prep-remote', remoteRanges());
    return undefined;
  }

  const syncOff = () => {
    order.forEach((id) => { const el = nodeOf(id); if (el) el.toggleAttribute('data-prep-off', S.off.has(id)); });
    root.classList.toggle('prep-hide', S.hide);
  };

  // ------------------------------------------------------------ boxes over the page
  let breaks = [];
  const findBreaks = () => {
    breaks = order.filter((id) => {
      const el = nodeOf(id);
      if (!el || !el.previousElementSibling) return false;
      const before = getComputedStyle(el).breakBefore, after = getComputedStyle(el.previousElementSibling).breakAfter;
      return /page|always|left|right/.test(before) || /page|always|left|right/.test(after);
    });
  };

  let raf = 0;
  const redraw = () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; draw(); }); };
  function draw() {
    if (Z && Z.anim) { layer.innerHTML = ''; return; } // the zoom is opening or closing: nothing stands still to mark yet
    const vh = innerHeight, boxes = [], chips = [], placed = [];
    const chipAt = (label, cls, left, top) => { // a name tag at a box's top left corner, clear of the ones before it
      const w = label.length * 6.1 + 12, y = Math.max(top - 18, 2);
      let x = Math.max(left - 3, 2);
      for (let k = 0; k < 30; k++) {
        const hit = placed.find((c) => Math.abs(c.y - y) < 15 && x < c.x + c.w + 2 && x + w > c.x);
        if (!hit) break;
        x = hit.x + hit.w + 3;
      }
      placed.push({ x, y, w });
      chips.push(`<span class="chip ${cls}" style="left:${x}px;top:${y}px">${esc(label)}</span>`);
    };
    const body = document.body.getBoundingClientRect();
    if (!Z) for (const id of breaks) {
      const el = nodeOf(id); if (!el) continue;
      const r = el.getBoundingClientRect();
      if (!r.height || r.top < -20 || r.top > vh + 20) continue;
      boxes.push(`<div class="brk" style="left:${body.left}px;width:${body.width}px;top:${r.top - 14}px"><span>page break</span></div>`);
    }
    const st = new Map();
    const add = (id, c) => { if (info.has(id)) (st.get(id) || st.set(id, new Set()).get(id)).add(c); };
    // a comment shared by parts that follow one another: one box around them all (a run) instead of a box on each
    const runs = groupRuns(), boxed = new Set(runs.flatMap(({ g, run }) => run.map((id) => `${g}:${id}`)));
    const own = (id) => liveNotes().filter((x) => x.id === id && !boxed.has(`${x.g}:${id}`));
    if (S.ids) order.forEach((id) => add(id, 'ids'));
    Object.keys(D.changed).forEach((id) => add(id, 'changed'));
    outerOff().forEach((id) => add(id, 'off'));
    liveComments().filter((id) => own(id).length).forEach((id) => add(id, 'note'));
    remoteOpen().forEach((c) => add(c.part, 'remote'));
    openSugg().forEach((id) => add(id, 'suggest'));
    if (S.lit != null) liveGroup(S.lit).filter((x) => !boxed.has(`${x.g}:${x.id}`)).forEach((x) => add(x.id, 'grp')); // the others of a shared comment
    if (S.hover && !(sweep && sweep.moved)) add(S.hover, 'hover');
    S.pre.forEach((id) => add(id, 'pre')); // what a click or a sweep would add
    if (S.sel) add(S.sel, 'sel');
    S.pick.forEach((id) => { add(id, 'sel'); if (S.flash === id) add(id, 'flash'); });
    const PRIO = ['sel', 'pre', 'hover', 'suggest', 'grp', 'note', 'remote', 'off', 'changed', 'ids', 'flash'];
    const rank = (id) => Math.min(...[...st.get(id)].map((c) => PRIO.indexOf(c)));
    const ids = [...st.keys()].filter((id) => !Z || inZoom(id)).sort((a, b) => rank(a) - rank(b) || byOrder(a, b));
    for (const id of ids) {
      const el = nodeOf(id); if (!el) continue;
      const r = el.getBoundingClientRect();
      if ((!r.width && !r.height) || r.bottom < -30 || r.top > vh + 30) continue;
      const cls = st.get(id), top = PRIO.find((c) => cls.has(c));
      boxes.unshift(`<div class="box ${[...cls].join(' ')}" style="left:${r.left}px;top:${r.top}px;width:${r.width}px;height:${r.height}px"></div>`);
      if (cls.has('sel') || (cls.size === 1 && cls.has('pre'))) continue; // the bar names it; a preview needs no name
      let label = id;
      if (cls.has('hover')) label += ' ' + kindOf(id);
      if (cls.has('off')) label += ' · off';
      if (cls.has('note')) { const ns = notesOf(id); label += ns.length > 1 ? ` · ${ns.length} comments` : ns[0].g != null ? ` · comment on ${liveGroup(ns[0].g).length} parts` : ' · comment'; }
      if (cls.has('suggest')) label += ' · Claude suggests';
      if (cls.has('remote')) { const rs = remoteOpen().filter((c) => c.part === id); label += ` · ${rs.length > 1 ? `${rs.length} comments` : `${rs[0].author.split(' ')[0]}`} in ${REMOTE.name}`; }
      if (cls.has('changed')) label += S.restore.has(id) ? ' · back to original' : swapped.has(id) ? ' · original' : shownDiff.has(id) ? ' · what changed' : ' · changed';
      chipAt(label, top, r.left, r.top);
    }
    for (const { g, run, size } of runs) {
      if (run.every((id) => S.pick.includes(id)) || (Z && !run.every(inZoom))) continue; // picked again to be edited: the bar has them
      const rs = run.map((id) => nodeOf(id)?.getBoundingClientRect()).filter((r) => r && (r.width || r.height));
      if (!rs.length) continue;
      const l = Math.min(...rs.map((r) => r.left)), t = Math.min(...rs.map((r) => r.top));
      const rt = Math.max(...rs.map((r) => r.right)), b = Math.max(...rs.map((r) => r.bottom));
      if (b < -30 || t > vh + 30) continue;
      boxes.unshift(`<div class="box run${S.lit === g ? ' lit' : ''}" style="left:${l}px;top:${t}px;width:${rt - l}px;height:${b - t}px"></div>`);
      chipAt(`${run[0]}–${run[run.length - 1]} · ${size > run.length ? `comment on ${size} parts` : 'one comment'}`, 'note', l - 2, t - 2);
    }
    if (sweep && sweep.box) {
      const { x1, y1, x2, y2 } = sweep.box;
      boxes.push(`<div class="sweep" style="left:${x1}px;top:${y1}px;width:${x2 - x1}px;height:${y2 - y1}px">${sweep.hits.length ? `<span>${plural(sweep.hits.length, 'part')}</span>` : ''}</div>`);
    }
    if (!HL) { // browsers without the highlight API: the same colours as boxes
      const add = (r, cls) => { if (r) for (const q of r.getClientRects()) boxes.push(`<div class="hl ${cls}" style="left:${q.left}px;top:${q.top}px;width:${q.width}px;height:${q.height}px"></div>`); };
      liveNotes().forEach((n) => add(rangeOf(n), 'note'));
      remoteRanges().forEach((r) => add(r, 'remote'));
      insRanges().forEach((r) => add(r, 'ins'));
      add(selRange(), 'sel');
    }
    // areas of images: the comments on them, the one being drawn, the one selected
    const area = (id, a, cls) => {
      const m = mediaOf(id), r = m && m.getBoundingClientRect();
      if (r && r.width) boxes.push(`<div class="area ${cls}" style="left:${r.left + a.x * r.width}px;top:${r.top + a.y * r.height}px;width:${a.w * r.width}px;height:${a.h * r.height}px"></div>`);
    };
    liveNotes().filter((n) => n.area && (!Z || inZoom(n.id))).forEach((n) => area(n.id, n.area, `note${n === hov ? ' hov' : ''}`));
    if (drag && drag.box) area(drag.id, drag.box, 'sel');
    else if (S.sel && S.range && S.range.area) area(S.sel, S.range.area, 'sel');
    else if (S.sel && S.cur != null && noteById(S.cur)?.area) area(S.sel, noteById(S.cur).area, 'sel');
    // a section or an image under the pointer: the way into its zoom, at its top right corner
    let zin = '';
    if (!Z && zoneHov && !S.sent && !S.expired) {
      const zel = nodeOf(zoneHov), r = zel && zel.getBoundingClientRect(), img = !!mediaOf(zoneHov);
      if (r && r.width > 48 && r.height > 28 && r.bottom > 0 && r.top < vh) {
        if (zoneHov !== S.hover && zoneHov !== S.sel) boxes.unshift(`<div class="box zone" style="left:${r.left}px;top:${r.top}px;width:${r.width}px;height:${r.height}px"></div>`);
        const y = img ? r.top + 6 : Math.max(r.top - 14, 4), x = Math.max(4, root.clientWidth - r.right + (img ? 6 : -8));
        zin = `<button class="zin" data-zoom="${zoneHov}" style="top:${y}px;right:${x}px" title="See ${img ? 'the image' : 'the whole section'} larger, to comment on it (Z)">${ICON.max}Zoom in<kbd>Z</kbd></button>`;
      }
    }
    layer.innerHTML = boxes.join('') + chips.join('') + zin;
    placeBar();
    drawView();
    const right = S.drawer ? RAIL + DRAWER : RAIL;
    $('.rconfirm').style.right = `${right + 10}px`;
  }

  // ------------------------------------------------------------ the rail: a skeleton of the page; marked parts light up in it
  const docH = () => Math.max(document.documentElement.scrollHeight, 1);
  let mapTimer = 0;
  const remap = () => { clearTimeout(mapTimer); mapTimer = setTimeout(drawMap, 120); };
  const leavesOf = (id) => (kids.has(id) ? kids.get(id).flatMap(leavesOf) : [id]);
  const RANK = { s: 5, a: 4, r: 3, g: 2, b: 1 }; // where marks overlap: a suggestion, then a comment, off, Claude's change
  function drawMap() {
    const H = track.clientHeight, total = docH(), bodyR = document.body.getBoundingClientRect();
    const lit = new Map();
    for (const [id, k] of marks()) {
      for (const leaf of leavesOf(id)) {
        const cur = lit.get(leaf);
        if (!cur || RANK[k] > RANK[cur.k]) lit.set(leaf, { id, k });
      }
    }
    const bars = [];
    for (const id of order) {
      if (kids.has(id)) continue;
      const el = (Z && Z.twin.get(id)) || nodeOf(id); if (!el) continue; // while zoomed, where it sits in the page
      const r = el.getBoundingClientRect();
      if (!r.height) continue;
      const y = ((r.top + scrollY) / total) * H;
      const w = Math.max(18, Math.min(100, (r.width / Math.max(bodyR.width, 1)) * 100));
      const k = info.get(id).kind;
      let cls = k === 'heading' ? 'h' : k === 'graphic' || k === 'image' || k === 'figure' ? 'f' : '';
      const h = cls === 'f' ? Math.max(4, (r.height / total) * H) : '';
      const m = lit.get(id);
      if (m) cls += ` m ${m.k}`;
      bars.push(`<i class="${cls}"${m ? ` data-id="${m.id}" data-k="${m.k}"` : ''} style="top:${y.toFixed(1)}px;width:${(w * 0.36).toFixed(1)}px${h ? `;height:${h.toFixed(1)}px` : ''}"></i>`);
    }
    mapEl.innerHTML = bars.join('');
    const n = listed(marks()).filter(([, k]) => k === 'r' || k === 'a' || k === 's').length;
    const badge = $('.logo i');
    badge.hidden = !n || S.drawer;
    badge.textContent = n;
    drawView();
  }
  function drawView() {
    const H = track.clientHeight, total = docH();
    viewEl.style.top = `${(scrollY / total) * H}px`;
    viewEl.style.height = `${Math.max(12, (innerHeight / total) * H)}px`;
    const zv = $('.zview'); // the zoomed part, framed where it sits in the page
    zv.hidden = !Z;
    if (Z) { const r = Z.ph.getBoundingClientRect(); zv.style.top = `${((r.top + scrollY) / total) * H - 3}px`; zv.style.height = `${Math.max(8, (r.height / total) * H + 6)}px`; }
  }
  track.addEventListener('click', (e) => {
    const t = e.target.closest('[data-id]');
    if (t) return jump(t.dataset.id);
    const r = track.getBoundingClientRect();
    scrollTo({ top: ((e.clientY - r.top) / r.height) * docH() - innerHeight / 2, behavior: 'smooth' });
  });
  track.addEventListener('mousemove', (e) => {
    const t = e.target.closest('[data-id]');
    if (!t) { tip.hidden = true; return; }
    const id = t.dataset.id, k = t.dataset.k;
    const what = { r: 'off', a: 'comment', g: 'changed by Claude', b: 'Claude left it as it was', s: 'Claude suggests' }[k];
    const ch = D.changed[id], ns = notesOf(id);
    let body = `<p>${esc(cut(info.get(id).text, 110))}</p>`;
    if (k === 'a' && ns.length) {
      body = ns.map((c) => `<p>${esc(cut(c.text, 120))}</p>${c.quote ? `<div class="q">on “${esc(cut(c.quote, 60))}”</div>` : c.area ? '<div class="q">on an area of the image</div>'
        : c.g != null ? `<div class="q">one comment, with ${esc(withOf(c).join(', '))}</div>` : ''}`).join('');
    }
    if (k === 'g' && ch) body = `<p>${esc(cut(info.get(id).text, 110))}</p>${ch.asked.length ? `<div class="q">You asked: “${esc(cut(ch.asked.join('; '), 100))}”</div>` : ''}`;
    if (k === 'b') body = `<p>${esc(cut(D.replies[id], 160))}</p>`;
    if (k === 's') body = `<p>${esc(cut(SUG.get(id).text, 160))}</p>`;
    tip.innerHTML = `<b class="${k}">${id} · ${esc(what)}</b>${body}`;
    tip.hidden = false;
    tip.style.right = `${(S.drawer ? RAIL + DRAWER : RAIL) + 10}px`;
    tip.style.top = `${Math.min(Math.max(8, e.clientY - 24), innerHeight - tip.offsetHeight - 8)}px`;
  });
  track.addEventListener('mouseleave', () => { tip.hidden = true; });

  function jump(id, n) {
    const el = nodeOf(id); if (!el) return;
    if (S.hide && S.off.has(id)) { S.hide = false; changed(); }
    el.scrollIntoView({ block: 'center', behavior: 'smooth' });
    setTimeout(() => select(id, n != null ? { note: n } : {}), 320);
  }

  // ------------------------------------------------------------ the drawer
  function renderDrawer() {
    drawer.hidden = !S.drawer;
    $('.logo').classList.toggle('on', S.drawer);
    root.classList.toggle('prep-drawer', S.drawer);
    R.querySelectorAll('.tg').forEach((b) => b.classList.toggle('on', b.dataset.t === 'diffs' ? shownDiff.size > 0 : !!S[b.dataset.t]));
    const all = listed(marks());
    const counts = { all: all.length, off: all.filter(([, k]) => k === 'r').length, notes: all.filter(([, k]) => k === 'a').length,
      claude: all.filter(([, k]) => k === 'g' || k === 'b' || k === 's').length };
    $('.seg').innerHTML = [['all', 'All'], ['off', 'Off'], ['notes', 'Notes'], ['claude', 'Claude']]
      .map(([f, l]) => `<button data-f="${f}" class="${S.filter === f ? 'on' : ''}">${l}<i>${counts[f]}</i></button>`).join('');
    const keep = { all: () => true, off: (k) => k === 'r', notes: (k) => k === 'a', claude: (k) => k === 'g' || k === 'b' || k === 's' }[S.filter];
    const rows = all.filter(([, k]) => keep(k));
    const btn = (act, icon, title, on) => `<button data-do="${act}" class="${on ? 'on' : ''}" title="${esc(title)}">${icon}</button>`;
    $('.rows').innerHTML = rows.map(([id, k, nn]) => {
      const e = info.get(id), c = nn != null ? noteById(nn) : null, ch = D.changed[id];
      if (c && c.g != null) return groupRow(c);
      let label = '', more = '', acts = '';
      if (k === 'r') { label = 'off'; acts = btn('on', ICON.eye, 'Turn back on'); }
      if (k === 'a') {
        label = 'comment';
        more = `${c.quote ? `on <i>“${esc(cut(c.quote, 50))}”</i>: ` : c.area ? 'on an area: ' : ''}${esc(cut(c.text, 140))}`
          + `${c.files && c.files.length ? ` <span class="att" title="${esc(c.files.map((x) => ATT.get(x)?.name).join(', '))}">${ICON.clip}${c.files.length}</span>` : ''}`;
        acts = btn('edit', ICON.pen, 'Edit the comment') + btn('remove', ICON.trash, 'Remove the comment');
      }
      if (k === 'g') {
        label = S.restore.has(id) ? 'back to the original' : 'by Claude';
        more = [ch.asked.length ? `You asked: “${esc(cut(ch.asked.join('; '), 120))}”` : '', ch.reply ? `Claude: “${esc(ch.reply)}”` : ''].filter(Boolean).join('<br>');
        acts = (S.restore.has(id) ? '' : btn('diff', ICON.diff, shownDiff.has(id) ? 'Hide what changed' : 'Show what changed, word by word', shownDiff.has(id)))
          + btn('restore', ICON.undo, S.restore.has(id) ? 'Keep Claude\'s version' : 'Restore the original', S.restore.has(id))
          + (S.restore.has(id) ? '' : btn('edit', ICON.pen, 'Comment on Claude\'s version'));
      }
      if (k === 'b') { label = 'left as it was'; more = `Claude: “${esc(D.replies[id])}”`; acts = btn('edit', ICON.pen, 'Comment again'); }
      if (k === 's') {
        const sg = SUG.get(id);
        label = 'Claude suggests';
        more = `“${esc(sg.text)}”${sg.because.length ? `<br><span class="why">because ${sg.because.join(', ')} ${sg.because.length === 1 ? 'is' : 'are'} off</span>` : ''}`;
        acts = btn('accept', ICON.check, 'Accept: it becomes your comment') + btn('dismiss', ICON.x, 'Dismiss');
      }
      const on = S.sel === id && (nn == null || nn === S.cur);
      return `<li data-id="${id}"${nn != null ? ` data-n="${nn}"` : ''} class="${on ? 'on' : ''}"><span class="dot ${k}"></span><div>
        <div class="l1"><code>${id}</code><span class="k">${esc(kindOf(id))}</span><em>${label}</em></div>
        <div class="l2">${esc(e.text)}</div>${more ? `<div class="l3">${more}</div>` : ''}</div><div class="ra">${acts}</div></li>`;
    }).join('') + (D.replies.note && S.filter !== 'off' && S.filter !== 'notes'
      ? `<li><span class="dot b"></span><div><div class="l1"><code>note</code><span class="k">your note</span></div><div class="l3">Claude: “${esc(D.replies.note)}”</div></div><div class="ra"></div></li>` : '');
    const empty = $('.empty');
    empty.hidden = rows.length > 0;
    empty.textContent = all.length ? 'Nothing here with this filter.' : 'Nothing marked yet.';

    const n = outerOff().length, parts = liveComments().length, asks = asksCount(), note = S.note.trim() || (S.noteFiles.length ? SEE : '');
    const shared = liveNotes().some((x) => x.g != null) ? ' Parts that share a comment are reworked together.' : '';
    renderNoteFiles();
    let sum;
    if (parts || note) {
      const what = [parts && `rework ${plural(parts, 'part')}${asks > parts ? ` (${plural(asks, 'comment')})` : ''}`, note && 'follow your note'].filter(Boolean).join(' and ');
      sum = `Claude will ${what}${n ? `, and leave out ${plural(n, 'part')}` : ''}.${shared} The next round shows the changes.`;
      sendBtn.innerHTML = `Send to Claude <kbd>${MOD}⏎</kbd>`;
    } else {
      sum = n ? `Nothing to rework. The final document leaves out ${plural(n, 'part')}.` : 'Nothing marked: the document stays as it is.';
      sendBtn.innerHTML = `Finish <kbd>${MOD}⏎</kbd>`;
    }
    if (S.restore.size) sum += ` ${plural(S.restore.size, 'part')} ${S.restore.size === 1 ? 'goes' : 'go'} back to the original.`;
    const open = openSugg().length;
    if (open) sum += open === 1 ? ' A suggestion from Claude is still open.' : ` ${open} suggestions from Claude are still open.`;
    $('.sum').textContent = sum;
    goBtn.title = `${parts || note ? 'Send to Claude' : 'Finish'} (${MOD}⏎). ${sum}`;
  }
  // a comment on several parts: one row, with their ids (e12–e14 for parts that follow one another)
  function groupRow(c) {
    const ids = liveGroup(c.g).map((x) => x.id).sort(byOrder), kinds = new Set(ids.map((x) => info.get(x).kind));
    const spans = runsOf(ids).flatMap((r) => (r.length > 2 ? [`${r[0]}–${r[r.length - 1]}`] : r));
    const codes = spans.slice(0, 3).map((x) => `<code>${x}</code>`).join('') + (spans.length > 3 ? `<code class="more">+${spans.length - 3}</code>` : '');
    return `<li data-id="${ids[0]}" data-n="${c.n}" data-lit="${c.g}" class="${S.grp === c.g ? 'on' : ''}"><span class="dot a"></span><div>
      <div class="l1">${codes}<span class="k">${esc(plural(ids.length, kinds.size === 1 ? [...kinds][0] : 'part'))}</span><em>one comment</em></div>
      <div class="l2">${esc(info.get(ids[0]).text)}</div><div class="l3">${esc(cut(c.text, 140))}</div></div>
      <div class="ra"><button data-do="edit" title="Edit the comment">${ICON.pen}</button><button data-do="remove" title="Remove the comment">${ICON.trash}</button></div></li>`;
  }

  drawer.addEventListener('click', (e) => {
    const f = e.target.closest('[data-f]');
    if (f) { S.filter = f.dataset.f; return renderDrawer(); }
    if (e.target.closest('.close')) return setDrawer(false);
    if (e.target.closest('.send')) return send();
    if (e.target.closest('.leave')) { $('.confirm').hidden = false; $('.leave').hidden = true; return undefined; }
    const c = e.target.closest('[data-c]');
    if (c) {
      $('.confirm').hidden = true; $('.leave').hidden = false;
      return c.dataset.c === 'abandon' ? abandon() : undefined;
    }
    const li = e.target.closest('li[data-id]');
    if (!li) return;
    const id = li.dataset.id, nn = li.dataset.n != null ? Number(li.dataset.n) : null;
    const act = e.target.closest('[data-do]');
    switch (act && act.dataset.do) {
      case 'on': S.off.delete(id); return changed();
      case 'remove': {
        const g = noteById(nn)?.g; // a shared comment goes from every part
        S.notes = S.notes.filter((x) => x.n !== nn && (g == null || x.g !== g));
        if (S.cur === nn) S.cur = null;
        if (g != null && S.grp === g) { unpick(); select(null); }
        changed(); paintWords();
        return S.sel === id ? renderBar() : undefined;
      }
      case 'diff': showDiff(id, !shownDiff.has(id)); changed(); return S.sel === id ? renderBar() : undefined;
      case 'restore': return toggleRestore(id);
      case 'accept': return acceptSugg(id);
      case 'dismiss': return dismissSugg(id);
      default: return jump(id, nn); // the row itself, or edit: go there with that comment open
    }
  });
  noteEl.addEventListener('input', () => { S.note = noteEl.value; renderDrawer(); persist(); tellWindow(); });
  rail.addEventListener('click', (e) => {
    if (e.target.closest('.logo')) return setDrawer(!S.drawer);
    if (e.target.closest('.fs')) return T.fullscreen();
    if (e.target.closest('.sy')) return parent.postMessage({ prep: 'sync', doc: D.doc }, location.origin);
    const t = e.target.closest('.tg');
    if (t && t.dataset.t === 'diffs') return allDiffs(shownDiff.size === 0);
    if (t) { S[t.dataset.t] = !S[t.dataset.t]; return changed(); }
    if (e.target.closest('.go')) return send();
    if (e.target.closest('.quit')) { const rc = $('.rconfirm'); rc.hidden = !rc.hidden; $('.quit').classList.toggle('on', !rc.hidden); return undefined; }
    return undefined;
  });
  $('.rconfirm').addEventListener('click', (e) => {
    const c = e.target.closest('[data-c]'); if (!c) return;
    $('.rconfirm').hidden = true;
    $('.quit').classList.remove('on');
    if (c.dataset.c === 'abandon') abandon();
  });
  function setDrawer(on) { S.drawer = on; changed(); fit(); fitZoom(); remap(); }

  const tellWindow = () => {
    if (EMB) parent.postMessage({ prep: 'marks', doc: D.doc, off: outerOff().length, parts: liveComments().length, asks: asksCount(),
      note: !!S.note.trim() || S.noteFiles.length > 0, open: openSugg().length }, location.origin);
  };
  // a shared comment left on one part (the others turned off) is that part's own comment again
  const normGroups = () => {
    for (const g of new Set(S.notes.map((x) => x.g).filter((x) => x != null))) { const ns = groupOf(g); if (ns.length < 2 && g !== S.grp) ns.forEach((x) => { x.g = null; }); }
  };
  const changed = () => { normGroups(); syncOff(); renderDrawer(); remap(); persist(); paintWords(); redraw(); tellWindow(); renderZoom(); };

  // ------------------------------------------------------------ the bar at the selected part
  const field = () => bar.querySelector('.in textarea');
  // the comment the bar edits: the one asked for, or the one on the whole part, or none yet (a new one)
  function barComment() {
    let c = S.cur != null ? noteById(S.cur) : null;
    if (!c && !S.range && S.sel) c = notesOf(S.sel).find(isWhole) || null;
    return c;
  }
  function select(id, o = {}) {
    const gn = o.note != null ? noteById(o.note) : null;
    if (gn && gn.g != null) { openGroup(gn.g, o); return; } // a shared comment opens with all its parts
    if (Z && id && info.has(id) && !inZoom(id)) { // a part outside the zoom: back to the page first
      closeZoom();
      setTimeout(() => select(id, o), 300);
      return;
    }
    if (S.sel || S.pick.length) keepDraft();
    unpick();
    S.sel = id && info.has(id) ? id : null;
    S.anchor = S.sel;
    S.range = o.range || null;
    S.cur = o.note != null ? o.note : null;
    const bc = barComment();
    S.pend = bc ? [...(bc.files || [])] : [];
    S.menu = false;
    menu.hidden = true;
    paintWords();
    if (!S.sel) { bar.hidden = true; renderDrawer(); redraw(); return; }
    if (o.scroll) nodeOf(S.sel)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    renderBar();
    renderDrawer();
    redraw();
    if (o.focus !== false) setTimeout(() => field()?.focus(), 0);
  }

  function renderBar() {
    if (S.pick.length) return renderGroupBar();
    bar.classList.remove('dock', 'enter');
    const id = S.sel, e = info.get(id), off = S.off.has(id), ch = D.changed[id];
    const restored = S.restore.has(id), reply = D.replies[id], notes = notesOf(id);
    const c = barComment();
    S.cur = c ? c.n : null;
    const quote = S.range ? S.range.quote : c ? c.quote : '', area = S.range ? S.range.area : c ? c.area : null;
    const others = notes.filter((x) => !c || x.n !== c.n);
    const whole = S.range || (c && !isWhole(c));
    let said = '';
    if (ch) {
      const d = !restored && diffOf(id);
      const counts = d ? ` <span class="dn">${plural(d.out, 'word')} out, ${d.ins} in</span>` : '';
      said = `<div class="said g"><b>${restored ? 'Goes back to the original.' : 'Claude changed this.'}</b>${counts}`
        + `${ch.asked.length ? ` You asked: “${esc(cut(ch.asked.join('; '), 140))}”` : ''}${ch.reply ? ` Claude: “${esc(ch.reply)}”` : ''}</div>`;
    } else if (reply) said = `<div class="said"><b>Claude left this as it was:</b> “${esc(reply)}”</div>`;
    const sg = SUG.get(id);
    if (sg && openSugg().includes(id)) {
      said += `<div class="said s"><b>Claude suggests:</b> “${esc(sg.text)}”`
        + `${sg.because.length ? ` <span class="dn">because ${sg.because.join(', ')} ${sg.because.length === 1 ? 'is' : 'are'} off</span>` : ''}`
        + `<div class="sb"><button data-a="accept">${ICON.check}Accept</button><button data-a="dismiss">${ICON.x}Dismiss</button></div></div>`;
    }
    said += remoteOpen().filter((x) => x.part === id).map(remoteHtml).join('');
    const hint = restored ? 'Keep Claude\'s version to comment on it' : off ? 'This part is off. Type to comment on it instead'
      : area ? 'What should change in this area?' : quote ? 'What should change in these words?' : 'Tell Claude what to change here';
    const chip = (x) => (x.g != null // a comment shared with other parts: it opens with all of them
      ? `<button data-g="${x.g}" data-lit="${x.g}" title="${esc(x.text)}">${ICON.stack}with ${esc(cut(withOf(x).join(', '), 24))}: ${esc(cut(x.text, 28))}</button>`
      : `<button data-note="${x.n}" title="${esc(x.text)}">${x.quote ? `“${esc(cut(x.quote, 26))}”` : x.area ? 'an area' : 'whole part'}: ${esc(cut(x.text, 28))}</button>`);
    const othersRow = others.length || whole ? `<div class="others"><span>${others.length ? 'Also here' : ''}</span>${others.map(chip).join('')}`
      + `${whole && !notes.some(isWhole) ? '<button data-note="whole">+ the whole part</button>' : ''}</div>` : '';
    const zone = !Z && zoneOf(id);
    bar.innerHTML = `${said}${othersRow}
      <div class="r1">
        <button class="id" data-a="menu" title="The parts around and inside it">${id} <span>${esc(kindOf(id))}</span>${ICON.chev}</button>
        <label class="in">${quote || area ? '<span class="qt"></span>' : ''}<textarea rows="1" placeholder="${esc(hint)}" ${restored ? 'disabled' : ''}></textarea></label>
        <span class="sep"></span>
        ${T.attach && !restored ? `<button class="ib" data-a="attach" title="Attach an image or file to show Claude what you mean (or paste or drop it here)">${ICON.clip}</button>` : ''}
        ${ch ? `<button class="ib g ${shownDiff.has(id) ? 'on' : ''}" data-a="diff" title="${shownDiff.has(id) ? 'Hide what changed' : 'Show what changed, word by word'} (C for every part)" ${restored ? 'disabled' : ''}>${ICON.diff}</button>
        <button class="ib g ${restored ? 'on' : ''}" data-a="restore" title="${restored ? 'Keep Claude\'s version' : 'Restore the original'}">${ICON.undo}</button>` : ''}
        ${zone ? `<button class="ib" data-a="zoom" title="${zone === id ? 'Zoom in' : `Zoom into ${mediaOf(zone) ? 'the image' : `its section, ${zone}`}`}: see it larger, to comment on it">${ICON.max}</button>` : ''}
        <button class="ib ${off ? 'on' : ''}" data-a="off" title="${off ? 'Turn back on' : 'Turn off'} (${MOD}⌫)">${ICON.off}</button>
        <button class="ib" data-a="up" title="The part around it (↑)" ${e.parent ? '' : 'disabled'}>${ICON.up}</button>
        <button class="ib" data-a="down" title="The first part inside (↓)" ${kids.has(id) ? '' : 'disabled'}>${ICON.down}</button>
      </div>
      <div class="files bf"></div>
      <div class="r2">${restored ? '' : ['Make it shorter', 'Make it clearer', 'Check the facts', 'Rewrite it'].map((t) => `<button data-q="${t}">${t}</button>`).join('')}
        ${c ? '<button class="rm" data-a="uncomment">Remove this comment</button>' : ''}<em>⏎ save · ${MOD.trim()}-click more parts · Esc</em></div>`;
    const q = bar.querySelector('.qt');
    if (q) {
      q.textContent = area ? `area ${Math.round(area.w * 100)}% × ${Math.round(area.h * 100)}%` : `“${quote}”`;
      q.title = area ? 'An area of the image, as wide and tall as that part of it' : quote;
    }
    const ta = field();
    ta.value = c ? c.text : '';
    renderFiles();
    bar.hidden = false;
    grow(ta);
    return undefined;
  }
  // the bar for several parts, docked at the bottom: the parts as chips (✕ takes one out) and one comment for all of them
  function renderGroupBar() {
    const ids = S.pick, n = ids.length, allOff = ids.every((x) => S.off.has(x));
    const pk = (id) => `<span class="pk" data-pk="${id}" title="${esc(cut(info.get(id).text, 90))}"><code>${id}</code>${esc(kindOf(id))}`
      + `<button data-out="${id}" title="Take ${id} out">${ICON.x}</button></span>`;
    bar.classList.add('dock');
    bar.innerHTML = `<div class="picks"><span class="cnt">${ICON.stack}${plural(n, 'part')}</span><div class="pl">${ids.map(pk).join('')}</div>
        <em class="how">${MOD.trim()}-click adds or takes out</em></div>
      <div class="r1">
        <label class="in"><textarea rows="1" placeholder="${n > 1 ? `One comment for all ${n}: what should change?` : 'Tell Claude what to change here'}"></textarea></label>
        <span class="sep"></span>
        <button class="ib ${allOff ? 'on' : ''}" data-a="off" title="${allOff ? 'Turn them back on' : n > 1 ? `Turn all ${n} off` : 'Turn it off'} (${MOD}⌫)">${ICON.off}</button>
        <button class="ib" data-a="close" title="Close (Esc)">${ICON.x}</button>
      </div>
      <div class="r2">${['Make them consistent', 'Merge them into one', 'Make each shorter', 'Put them in a better order'].map((t) => `<button data-q="${t}">${t}</button>`).join('')}
        ${S.grp != null ? '<button class="rm" data-a="ungroup">Remove this comment</button>' : ''}<em>⏎ save · Esc</em></div>`;
    const ta = field();
    ta.value = S.grp != null ? (groupOf(S.grp)[0] || {}).text || '' : '';
    bar.hidden = false;
    grow(ta);
  }
  const fileChips = (ids, where) => ids.filter((x) => ATT.has(x)).map((x) => {
    const a = ATT.get(x), img = /^image\/(png|jpeg|gif|webp)$/.test(a.type);
    return `<span class="fc" title="${esc(a.name)}">${img && T.url ? `<img src="${T.url(x)}" alt="">` : ICON.file}<span>${esc(cut(a.name, 24))}</span>`
      + `<button data-rm="${x}" data-in="${where}" title="Remove">${ICON.x}</button></span>`;
  }).join('');
  function renderFiles() { const f = bar.querySelector('.bf'); if (f) f.innerHTML = fileChips(S.pend, 'bar'); }
  function renderNoteFiles() { const f = $('.nf'); if (f) f.innerHTML = fileChips(S.noteFiles, 'note'); }

  // attaching: the paperclip, pasting (a screenshot), or dropping files on the bar, the note or a part
  async function upload(list, into) {
    if (!T.attach) return;
    if (into === 'bar' && S.pick.length) { toast('Files go with one part: click it on its own to attach them.'); return; }
    for (const f of [...list]) {
      if (f.size > 25 * 1024 * 1024) { toast(`${f.name} is too big: 25 MB at most.`); continue; }
      try {
        const a = await T.attach(f);
        ATT.set(a.id, a);
        if (into === 'note') S.noteFiles.push(a.id);
        else { S.pend.push(a.id); const c = barComment(); if (c && S.sel === c.id) c.files = [...S.pend]; }
      } catch (err) { toast(err.message || `${f.name} could not be attached.`); }
    }
    if (into === 'note') { renderNoteFiles(); noteEl.focus(); } else { renderFiles(); placeBar(); field()?.focus(); } // back to typing
    changed();
  }
  function unattach(x, where) {
    if (where === 'note') { S.noteFiles = S.noteFiles.filter((y) => y !== x); renderNoteFiles(); }
    else { S.pend = S.pend.filter((y) => y !== x); const c = barComment(); if (c) c.files = [...S.pend]; renderFiles(); }
    changed();
  }
  const pick = R.querySelector('.pick');
  const choose = (into) => { pick.dataset.into = into; pick.click(); };
  pick.addEventListener('change', () => { const fs = [...pick.files]; pick.value = ''; upload(fs, pick.dataset.into); });
  const hasFiles = (e) => T.attach && e.dataTransfer && [...e.dataTransfer.types].includes('Files');
  const dropZone = (el, into) => {
    el.addEventListener('dragover', (e) => { if (hasFiles(e)) { e.preventDefault(); el.classList.add('drop'); } });
    el.addEventListener('dragleave', () => el.classList.remove('drop'));
    el.addEventListener('drop', (e) => { if (!hasFiles(e)) return; e.preventDefault(); e.stopPropagation(); el.classList.remove('drop'); upload(e.dataTransfer.files, into); });
    el.addEventListener('paste', (e) => {
      const fs = [...((e.clipboardData && e.clipboardData.files) || [])];
      if (fs.length && T.attach) { e.preventDefault(); upload(fs, into); }
    });
  };
  const grow = (ta) => { ta.style.height = '21px'; ta.style.height = `${Math.min(ta.scrollHeight, 140)}px`; };

  function placeBar() {
    if (bar.hidden || (!S.sel && !S.pick.length)) return;
    const box = Z ? { l: Z.L.x + 10, t: Z.L.y + HEAD + 8, r: Z.L.x + Z.L.w - 10, b: Z.L.y + Z.L.h - FOOT - 8 } // inside the zoom, clear of its header and footer
      : { l: 12, t: 12, r: innerWidth - (S.drawer ? RAIL + DRAWER : RAIL) - 12, b: innerHeight - 12 };
    if (S.pick.length) { // several parts: docked at the bottom, where it stays while more are picked
      const w = Math.min(720, box.r - box.l);
      bar.style.width = `${w}px`;
      bar.style.left = `${box.l + (box.r - box.l - w) / 2}px`;
      bar.style.top = `${box.b - bar.offsetHeight}px`;
      return;
    }
    const el = nodeOf(S.sel); if (!el) return;
    const r = el.getBoundingClientRect();
    const w = Math.min(BAR, box.r - box.l);
    bar.style.width = `${w}px`;
    const h = bar.offsetHeight;
    let y = r.bottom + 10;
    if (y + h > box.b) y = r.top - h - 10;
    if (y < box.t) y = Math.min(Math.max(box.t, r.bottom + 10), box.b - h - 4);
    const x = Math.min(Math.max(box.l, r.left - 4), box.r - w);
    bar.style.left = `${x}px`;
    bar.style.top = `${y}px`;
    if (!menu.hidden) placeMenu();
  }

  // Saves what is typed in the bar: into the open comment, or as a new one for the selected words or the whole part.
  function store(text) {
    const id = S.sel, c = S.cur != null ? noteById(S.cur) : null, files = [...S.pend];
    text = text || (files.length ? SEE : '');
    if (c) { if (c.text === text && (c.files || []).join() === files.join()) return false; c.text = text; c.files = files; return true; }
    const r = S.range;
    S.notes.push({ n: ++seq, id, text, quote: (r && r.quote) || '', start: r && r.start != null ? r.start : null, end: r && r.end != null ? r.end : null,
      area: (r && r.area) || null, files });
    S.cur = seq;
    S.range = null;
    return true;
  }

  function keepDraft() {
    const ta = field();
    if (S.pick.length) { // the comment for several parts
      const text = ta && !bar.hidden ? ta.value.trim() : '', n = S.pick.length;
      if (text && storeGroup(text)) { toast(n > 1 ? `One comment saved on ${n} parts.` : `Comment on ${S.pick[0]} saved.`); changed(); }
      return;
    }
    if (!S.sel || !ta || bar.hidden) return;
    const text = ta.value.trim();
    if ((text || S.pend.length) && store(text)) {
      S.off.delete(S.sel);
      toast(`Comment on ${S.sel} saved.`);
      changed();
    }
  }

  function saveComment() {
    const id = S.sel, ta = field(); if (!id || !ta) return;
    const text = ta.value.trim(), c = S.cur != null ? noteById(S.cur) : null;
    if (!text && !S.pend.length) { if (c) { S.notes = S.notes.filter((x) => x !== c); toast(`Comment on ${id} removed.`); } }
    else if (store(text)) { S.off.delete(id); toast(`Comment on ${id} saved.`); }
    changed();
    ta.value = '';
    S.pend = []; // saved with the comment; closing the bar must not save them again
    select(null);
  }

  // ------------------------------------------------------------ several parts, one comment
  // ⌘-click (Ctrl elsewhere) adds a part or takes it out, ⇧-click adds every part up to the one clicked, a drag from the margin
  // sweeps across parts, ⇧→ ⇧← add the next or previous one. With two or more the bar docks at the bottom and lists them; what
  // is typed there is one comment, kept as a note on each part, all with the same group number.
  const LEAVES = order.filter((id) => !kids.has(id)), LEAF = new Map(LEAVES.map((id, i) => [id, i]));
  const span = (id) => { const l = leavesOf(id); return [LEAF.get(l[0]), LEAF.get(l[l.length - 1])]; };
  // parts that follow one another, nothing else between them
  const runsOf = (ids) => {
    const out = [];
    for (const id of [...ids].sort(byOrder)) {
      const last = out[out.length - 1];
      if (last && span(last[last.length - 1])[1] + 1 === span(id)[0]) last.push(id); else out.push([id]);
    }
    return out;
  };
  function groupRuns() {
    const gs = new Map();
    liveNotes().forEach((x) => { if (x.g != null) (gs.get(x.g) || gs.set(x.g, new Set()).get(x.g)).add(x.id); });
    return [...gs].flatMap(([g, ids]) => runsOf(ids).filter((r) => r.length > 1).map((run) => ({ g, run, size: ids.size })));
  }
  const picked = () => (S.pick.length ? S.pick : S.sel ? [S.sel] : []);
  const within = (a, b) => { for (let p = info.get(a)?.parent; p; p = info.get(p)?.parent) if (p === b) return true; return false; };
  // a part inside one picked already is refused; a part around picked ones takes their place
  function withPart(ids, id, quiet) {
    const outer = ids.find((x) => within(id, x));
    if (outer) { if (!quiet) toast(`${id} is inside ${outer}, which is picked already.`); return null; }
    return [...ids.filter((x) => x !== id && !within(x, id)), id];
  }
  // ⇧-click: from one part to another in reading order, every part in between, whole
  function runFrom(a, b) {
    const [s, e] = byOrder(a, b) <= 0 ? [a, b] : [b, a], last = leavesOf(e).pop(), out = [];
    for (let i = info.get(s).i; i <= info.get(last).i; i++) {
      const id = order[i];
      if (out.some((x) => within(id, x)) || (Z && !inZoom(id))) continue;
      if (id === s || id === e || !kids.has(id)) out.push(id);
    }
    return out;
  }
  function unpick() { S.pick = []; S.grp = null; S.pre = new Set(); bar.classList.remove('dock', 'enter', 'picking'); docked(false); }
  // while the bar is docked, the page gets room at its end, so its last parts can scroll above the bar
  const docked = (on) => { if (root.classList.contains('prep-docked') !== on) { root.classList.toggle('prep-docked', on); remap(); } };
  function pickParts(ids, o = {}) {
    let text = o.text;
    if (text == null) {
      const ta = field();
      if (o.fresh) { if (S.sel || S.pick.length) keepDraft(); text = ''; }
      else if (S.pick.length) text = ta ? ta.value : '';
      else if (S.sel) { // from one part's bar: a new comment on the whole part comes along; one saved already, or on words, stays
        const fresh = S.cur == null && !S.range && !S.pend.length;
        text = fresh && ta ? ta.value : '';
        if (!fresh) keepDraft();
      } else text = '';
    }
    ids = [...new Set(ids)].filter((x) => info.has(x) && (!Z || inZoom(x))).sort(byOrder);
    if (!ids.length || (ids.length < 2 && S.grp == null && o.grp == null)) { // one part left: its own bar, with what was typed
      S.sel = null;
      unpick();
      select(ids[0] || null);
      if (ids[0] && text && S.cur == null) { field().value = text; grow(field()); }
      return;
    }
    const was = !bar.hidden && bar.classList.contains('dock');
    S.sel = null; S.range = null; S.cur = null; S.pend = [];
    menu.hidden = true;
    if ('grp' in o) S.grp = o.grp;
    S.pick = ids;
    if (o.anchor) S.anchor = o.anchor; else if (!ids.includes(S.anchor)) S.anchor = ids[ids.length - 1];
    docked(true);
    renderBar();
    bar.classList.toggle('enter', !was);
    const ta = field();
    ta.value = text;
    grow(ta);
    paintWords();
    renderDrawer();
    redraw();
    if (o.focus !== false) setTimeout(() => field()?.focus(), 0);
  }
  function pickToggle(id) {
    if (Z && !inZoom(id)) return;
    const cur = picked();
    if (cur.includes(id)) { pickParts(cur.filter((x) => x !== id)); return; }
    const next = withPart(cur, id);
    if (next) pickParts(next, { anchor: id });
  }
  function pickRun(id) {
    if (Z && !inZoom(id)) return;
    const cur = picked(), from = cur.includes(S.anchor) ? S.anchor : cur[cur.length - 1];
    let ids = cur;
    for (const x of runFrom(from, id)) ids = withPart(ids, x, true) || ids;
    pickParts(ids);
  }
  // into view, clear of the docked bar
  function reveal(id) {
    const el = nodeOf(id); if (!el) return;
    if (Z) { el.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); return; }
    const r = el.getBoundingClientRect(), b = bar.hidden ? innerHeight : bar.getBoundingClientRect().top;
    if (r.bottom > b - 12) scrollBy({ top: r.bottom - b + 48, behavior: 'smooth' }); else if (r.top < 12) scrollBy({ top: r.top - 48, behavior: 'smooth' });
  }
  // ⇧→ ⇧←: the part after the last one picked, or before the first
  function extend(dir) {
    const cur = picked(); if (!cur.length) return;
    const sp = cur.map(span), next = LEAVES[dir > 0 ? Math.max(...sp.map((x) => x[1])) + 1 : Math.min(...sp.map((x) => x[0])) - 1];
    if (!next || (Z && !inZoom(next))) return;
    const ids = withPart(cur, next, true);
    if (!ids) return;
    pickParts(ids, { anchor: next });
    reveal(next);
  }
  function openGroup(g, o = {}) {
    if (S.sel || S.pick.length) keepDraft();
    const ns = liveGroup(g); if (!ns.length) return;
    if (Z && !ns.every((x) => inZoom(x.id))) { closeZoom(); setTimeout(() => openGroup(g, o), 300); return; }
    S.sel = null;
    unpick();
    pickParts(ns.map((x) => x.id), { grp: g, text: ns[0].text, anchor: ns[ns.length - 1].id });
    if (o.scroll) nodeOf(ns[0].id)?.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }
  // what the docked bar holds, as a note on each picked part; empty removes the comment it edits
  function storeGroup(text) {
    const ids = [...S.pick], old = S.grp != null ? groupOf(S.grp) : [];
    if (old.length && old.every((x) => x.text === text) && old.map((x) => x.id).sort(byOrder).join() === ids.join()) return '';
    if (!text && !old.length) return '';
    S.notes = S.notes.filter((x) => !old.includes(x));
    if (!text) { S.grp = null; return 'removed'; }
    const g = S.grp != null ? S.grp : ++gseq;
    for (const id of ids) { S.notes.push({ n: ++seq, id, g, text, quote: '', start: null, end: null, area: null, files: [] }); S.off.delete(id); }
    S.grp = g;
    return 'saved';
  }
  function saveGroup() {
    const n = S.pick.length, done = storeGroup(field().value.trim());
    if (done === 'saved') toast(n > 1 ? `One comment saved on ${n} parts.` : `Comment on ${S.pick[0]} saved.`);
    if (done === 'removed') toast('Comment removed.');
    unpick();
    changed();
    select(null);
  }
  function offMany() {
    const ids = [...S.pick], on = ids.every((x) => S.off.has(x));
    let gone = false;
    ids.forEach((x) => { if (on) S.off.delete(x); else { S.off.add(x); gone = dropNotes(x) || gone; } });
    unpick(); // what was typed goes too: it was for parts that are off now
    changed();
    select(null);
    toast(on ? `${plural(ids.length, 'part')} back on.` : `Turned off ${plural(ids.length, 'part')}${gone ? '; their comments are gone' : ''}.`);
  }

  function toggleOff(id) {
    if (S.off.has(id)) S.off.delete(id);
    else {
      S.off.add(id);
      if (dropNotes(id)) toast(`Turned off ${id}; its comments are gone.`);
    }
    changed();
    if (S.sel === id) { renderBar(); setTimeout(() => field()?.focus(), 0); }
  }

  // a suggestion accepted becomes the person's own comment on the whole part (added to one already there)
  function acceptSugg(id) {
    const sg = SUG.get(id); if (!sg) return;
    if (S.sel === id) keepDraft();
    S.accepted.add(id);
    const whole = notesOf(id).find(isWhole);
    if (whole) whole.text = `${whole.text}; ${sg.text}`;
    else S.notes.push({ n: ++seq, id, text: sg.text, quote: '', start: null, end: null, area: null });
    toast(`Accepted: it's your comment on ${id} now.`);
    changed();
    if (S.sel === id) { S.cur = null; renderBar(); }
  }
  function dismissSugg(id) {
    S.dismissed.add(id);
    toast(`Dismissed the suggestion on ${id}.`);
    changed();
    if (S.sel === id) renderBar();
  }

  function toggleRestore(id) {
    if (S.restore.has(id)) { S.restore.delete(id); showOriginal(id, false); if (S.diffs) showDiff(id, true); }
    else { showDiff(id, false); S.restore.add(id); dropNotes(id); showOriginal(id, true); }
    changed();
    if (S.sel === id) renderBar();
  }

  function showOriginal(id, on) {
    const ch = D.changed[id]; if (!ch) return;
    if (on && !swapped.has(id)) {
      const t = document.createElement('template');
      t.innerHTML = ch.original.trim();
      const orig = t.content.firstElementChild, mine = nodeOf(id);
      if (!orig || !mine) return;
      orig.setAttribute(ATTR, id);
      mine.replaceWith(orig);
      swapped.set(id, mine);
    } else if (!on && swapped.has(id) && !S.restore.has(id)) {
      nodeOf(id).replaceWith(swapped.get(id));
      swapped.delete(id);
    }
    findBreaks();
    remap();
    paintWords();
  }

  // ------------------------------------------------------------ what Claude changed, word by word
  // Added words are painted, like comments, without touching the page. Removed words come back struck through, as empty
  // <prep-del> markers whose text lives in CSS: the part's text, and every offset into it, stays exactly as it is.
  const wordsOf = (s) => { const out = [], re = /\S+/g; for (let m = re.exec(s); m; m = re.exec(s)) out.push({ w: m[0], a: m.index, b: m.index + m[0].length }); return out; };
  const diffs = new Map(); // id -> the diff, for the text it was made from
  function diffOf(id) {
    const ch = D.changed[id], el = nodeOf(id);
    if (!ch || !el || swapped.has(id)) return null;
    const cur = el.textContent, had = diffs.get(id);
    if (had && had.cur === cur) return had;
    const t = document.createElement('template');
    t.innerHTML = ch.original;
    const A = wordsOf(t.content.textContent), B = wordsOf(cur), n = A.length, m = B.length;
    const end = m ? B[m - 1].b : 0, added = [], removed = [];
    let gone = [], out = 0, ins = 0;
    const flush = (at, after) => { if (gone.length) removed.push({ at, after, text: gone.join(' ') }); gone = []; };
    if (n * m > 250000) { // too long to compare word by word: all of it changed
      if (m) added.push({ a: B[0].a, b: end });
      if (n) removed.push({ at: 0, after: false, text: A.map((x) => x.w).join(' ') });
      out = n; ins = m;
    } else {
      const L = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1)); // longest common run of words, from the end
      for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = A[i].w === B[j].w ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
      let i = 0, j = 0;
      while (i < n || j < m) {
        if (i < n && j < m && A[i].w === B[j].w) { flush(B[j].a, false); i++; j++; }
        else if (i < n && (j >= m || L[i + 1][j] >= L[i][j + 1])) { gone.push(A[i].w); out++; i++; }
        else {
          flush(B[j].a, false);
          const last = added[added.length - 1];
          if (last && last.j === j - 1) { last.b = B[j].b; last.j = j; } else added.push({ a: B[j].a, b: B[j].b, j });
          ins++; j++;
        }
      }
      flush(end, true);
    }
    const d = { cur, added, removed, out, ins };
    diffs.set(id, d);
    return d;
  }
  // puts a marker at a text offset: before the word that starts there, or after the last word
  function placeAt(el, at, after, mk) {
    const nodes = textNodes(el);
    let pos = 0;
    for (const nd of nodes) {
      const len = nd.data.length;
      if (after ? at > pos && at <= pos + len : at < pos + len) {
        const off = at - pos;
        if (off === 0) nd.before(mk); else if (off === len) nd.after(mk); else nd.splitText(off).before(mk);
        return;
      }
      pos += len;
    }
    el.appendChild(mk);
  }
  function showDiff(id, on) {
    const el = nodeOf(id);
    if (on && !shownDiff.has(id) && !S.restore.has(id)) {
      const d = diffOf(id); if (!d) return;
      shownDiff.set(id, d.removed.map((x) => {
        const mk = document.createElement('prep-del');
        mk.setAttribute('data-t', x.text);
        placeAt(el, x.at, x.after, mk);
        return mk;
      }));
    } else if (!on && shownDiff.has(id)) {
      shownDiff.get(id).forEach((mk) => mk.remove());
      shownDiff.delete(id);
      if (el) el.normalize();
    }
    findBreaks();
    remap();
    paintWords();
  }
  const changedIds = () => Object.keys(D.changed).filter((id) => info.has(id) && !S.restore.has(id));
  function allDiffs(on) {
    S.diffs = on;
    changedIds().forEach((id) => showDiff(id, on));
    changed();
    if (S.sel) renderBar();
  }
  const insRanges = () => [...shownDiff.keys()].flatMap((id) => {
    const el = nodeOf(id), d = el && diffOf(id);
    return d ? d.added.map((x) => domRange(el, x.a, x.b)) : [];
  });

  function openMenu() {
    const id = S.sel, up = [];
    for (let p = info.get(id).parent; p; p = info.get(p).parent) up.unshift(p);
    const inside = kids.get(id) || [];
    const row = (x) => `<button data-go="${x}" class="${x === id ? 'on' : ''}"><code>${x}</code><span class="k">${esc(kindOf(x))}</span><span class="t">${esc(info.get(x).text)}</span></button>`;
    menu.innerHTML = `${up.length ? '<h6>Around it</h6>' + up.map(row).join('') : ''}<h6>This part</h6>${row(id)}`
      + `${inside.length ? '<h6>Inside it</h6>' + inside.slice(0, 12).map(row).join('') : ''}`;
    menu.hidden = false;
    placeMenu();
  }
  function placeMenu() {
    const chip = bar.querySelector('.id'); if (!chip) return;
    const r = chip.getBoundingClientRect();
    const below = r.bottom + 6 + menu.offsetHeight < innerHeight;
    menu.style.left = `${r.left}px`;
    menu.style.top = `${below ? r.bottom + 6 : r.top - menu.offsetHeight - 6}px`;
  }

  bar.addEventListener('click', (e) => {
    const pk = e.target.closest('[data-pk]');
    if (pk && !e.target.closest('button')) { nodeOf(pk.dataset.pk)?.scrollIntoView({ block: 'center', behavior: 'smooth' }); return field()?.focus(); }
    const b = e.target.closest('button'); if (!b) return;
    const id = S.sel;
    if (b.dataset.ra) return remoteAct(b.dataset.ra, b.closest('[data-rid]').dataset.rid);
    if (b.dataset.out) return pickToggle(b.dataset.out);
    if (b.dataset.g) return openGroup(Number(b.dataset.g));
    if (b.dataset.rm) return unattach(b.dataset.rm, 'bar');
    if (b.dataset.note) {
      keepDraft();
      return b.dataset.note === 'whole' ? select(id) : select(id, { note: Number(b.dataset.note) });
    }
    if (b.dataset.q) {
      const ta = field();
      ta.value = ta.value.trim() ? `${ta.value.trim()}; ${b.dataset.q.toLowerCase()}` : b.dataset.q;
      grow(ta); ta.focus();
      return;
    }
    switch (b.dataset.a) {
      case 'menu': return menu.hidden ? openMenu() : (menu.hidden = true);
      case 'off': return S.pick.length ? offMany() : toggleOff(id);
      case 'close': keepDraft(); return select(null);
      case 'ungroup': S.notes = S.notes.filter((x) => x.g !== S.grp); S.grp = null; changed(); renderBar(); return field().focus();
      case 'up': return info.get(id).parent && select(info.get(id).parent, { scroll: true });
      case 'down': return kids.has(id) && select(kids.get(id)[0], { scroll: true });
      case 'uncomment': S.notes = S.notes.filter((x) => x.n !== S.cur); S.cur = null; S.range = null; S.pend = []; changed(); renderBar(); return field().focus();
      case 'attach': return choose('bar');
      case 'zoom': return zoomTo(zoneOf(id));
      case 'diff': showDiff(id, !shownDiff.has(id)); renderBar(); return changed();
      case 'restore': return toggleRestore(id);
      case 'accept': return acceptSugg(id);
      case 'dismiss': return dismissSugg(id);
      default: return undefined;
    }
  });
  bar.addEventListener('input', (e) => { if (e.target.tagName === 'TEXTAREA') grow(e.target); });
  menu.addEventListener('click', (e) => { const b = e.target.closest('[data-go]'); if (b) select(b.dataset.go, { scroll: true }); });

  // ------------------------------------------------------------ zoom: a section or an image, larger, in a dialog over the blurred page
  // The part itself moves into the dialog, so every comment, selection and mark works there as on the page. It moves inside
  // empty copies of the elements around it, so the document's own CSS still reaches it; a copy holds its place in the page.
  // A section keeps its width, so its lines break as they do in the page, and is scaled up to the dialog; one wider than the
  // dialog wraps to it instead. An image is scaled to fit.
  const HEAD = 52, FOOT = 94;
  const MEDIA = 'img, svg, canvas';
  const UNBOX = ['display:block', 'position:static', 'float:none', 'width:auto', 'min-width:0', 'max-width:none', 'height:auto', 'min-height:0',
    'max-height:none', 'margin:0', 'padding:0', 'border:0', 'box-shadow:none', 'transform:none', 'background:none', 'overflow:visible',
    'columns:auto', 'opacity:1', 'filter:none', 'zoom:1'].map((x) => `${x} !important`).join(';');
  let Z = null; // the zoomed part: {id, el, ph, outer, style, twin, img, w0, h0, bg, L, anim, closing}
  let zoneHov = null; // the section or image under the pointer, offered a zoom
  // an image part: an <img>, <svg> or <canvas> with an id, or a block that holds nothing but one
  const mediaOf = (id) => {
    const el = id && nodeOf(id);
    if (!el) return null;
    if (el.matches(MEDIA)) return el;
    if (el.textContent.trim()) return null;
    const m = el.querySelectorAll(MEDIA);
    return m.length === 1 ? m[0] : null;
  };
  const zoneOf = (id) => {
    if (!id || !info.has(id)) return null;
    if (mediaOf(id)) return id;
    for (let p = id; p; p = info.get(p)?.parent) if (info.get(p)?.kind === 'section') return p;
    return null;
  };
  const inZoom = (id) => { for (let p = id; Z && p; p = info.get(p)?.parent) if (p === Z.id) return true; return false; };
  const zoomables = (img) => order.filter((id) => (img ? !!mediaOf(id) : info.get(id).kind === 'section'));
  const headingIn = (id) => {
    for (const k of kids.get(id) || []) { if (info.get(k).kind === 'heading') return info.get(k).text; const h = headingIn(k); if (h) return h; }
    return '';
  };
  const titleOf = (id) => {
    const m = mediaOf(id);
    if (m) return m.getAttribute('alt') || (m.getAttribute('src') || '').split(/[/?#]/).filter(Boolean).pop() || 'Image';
    return cut(headingIn(id) || info.get(id).text || kindOf(id), 90);
  };
  const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
  const clear = (c) => !c || c === 'transparent' || (c.startsWith('rgba') && /,\s*0\)$/.test(c));

  const zhost = document.createElement('prep-zoom');
  const HOSTCSS = 'position:fixed !important;top:0;left:0;bottom:0;z-index:2147482000;margin:0;padding:0;border:0;transform:none;filter:none;';
  zhost.setAttribute('style', `${HOSTCSS}display:none;`);
  const ZR = zhost.attachShadow({ mode: 'open' });
  ZR.innerHTML = `<style>
.scrim { position: absolute; inset: 0; background: rgba(20, 20, 24, 0); transition: background .28s, backdrop-filter .28s, -webkit-backdrop-filter .28s; }
:host(.on) .scrim { background: rgba(20, 20, 24, .34); backdrop-filter: blur(8px) saturate(.9); -webkit-backdrop-filter: blur(8px) saturate(.9); }
.card { position: absolute; border-radius: 16px; overflow: hidden; transform-origin: 0 0; box-shadow: 0 30px 80px rgba(0, 0, 0, .35), 0 0 0 1px rgba(0, 0, 0, .06); }
.paper { position: absolute; left: 0; right: 0; top: ${HEAD}px; bottom: ${FOOT}px; overflow: auto; overscroll-behavior: contain; display: flex; flex-direction: column;
  padding: 44px 56px 140px; }
.paper.img { padding: 28px; }
.fit { flex: none; margin: 0 auto; }
.paper.img .fit { margin: auto; }
@media (prefers-reduced-motion: reduce) { .scrim, .card { transition: none !important; } }
</style><div class="scrim"></div><div class="card"><div class="paper"><div class="fit"><slot></slot></div></div></div>`;
  const zscrim = ZR.querySelector('.scrim'), zcard = ZR.querySelector('.card'), zpaper = ZR.querySelector('.paper'), zfit = ZR.querySelector('.fit');
  (document.body || root).appendChild(zhost);
  zpaper.addEventListener('scroll', redraw, { passive: true }); // its own scroll stays inside its shadow root
  zscrim.addEventListener('wheel', (e) => e.preventDefault(), { passive: false }); // the page behind stays put

  function mount(id) {
    const el = nodeOf(id); if (!el) return false;
    const bz = parseFloat(document.body.style.zoom) || 1, r = el.getBoundingClientRect();
    let bg = '';
    for (let a = el.parentElement; a && !bg; a = a.parentElement) { const c = getComputedStyle(a).backgroundColor; if (!clear(c)) bg = c; }
    const ph = el.cloneNode(true), twin = new Map();
    const fakes = [ph, ...ph.querySelectorAll(`[${ATTR}]`)];
    [el, ...el.querySelectorAll(`[${ATTR}]`)].forEach((x, i) => { if (fakes[i]) twin.set(x.getAttribute(ATTR), fakes[i]); });
    fakes.forEach((x) => x.removeAttribute(ATTR));
    ph.inert = true;
    ph.setAttribute('aria-hidden', 'true');
    let inner = null, outer = null;
    for (let a = el.parentElement; a && a !== document.body && a !== root; a = a.parentElement) {
      const s = document.createElement(a.tagName);
      for (const at of a.attributes) if (at.name !== 'style' && !at.name.startsWith(ATTR) && !/^on/i.test(at.name)) s.setAttribute(at.name, at.value);
      s.setAttribute('style', UNBOX);
      if (outer) s.appendChild(outer); else inner = s;
      outer = s;
    }
    const style = el.getAttribute('style');
    el.before(ph);
    (inner || zhost).appendChild(el);
    if (outer) zhost.appendChild(outer);
    Z = { id, el, ph, outer, style, twin, img: !!mediaOf(id), w0: r.width / bz, h0: r.height / bz, bg: bg || '#fff' };
    zfield.value = (notesOf(id).find(isWhole) || {}).text || '';
    zpaper.scrollTop = 0;
    fitZoom();
    return true;
  }
  function unmount() {
    const z = Z; if (!z) return;
    Z = null;
    const cur = nodeOf(z.id), now = cur && zhost.contains(cur) ? cur : z.el; // Claude's version and the original can swap while zoomed
    if (z.style == null) z.el.removeAttribute('style'); else z.el.setAttribute('style', z.style);
    z.ph.replaceWith(now);
    if (z.outer) z.outer.remove();
  }
  // the dialog's place in the window, and the scale of what's in it
  function fitZoom() {
    if (!Z) return;
    const right = S.drawer ? RAIL + DRAWER : RAIL, aw = innerWidth - right, bz = parseFloat(document.body.style.zoom) || 1;
    const w = Math.max(280, Math.min(1040, aw - 80)), h = Math.max(260, Math.min(900, innerHeight - 56));
    Z.L = { x: Math.round((aw - w) / 2), y: Math.round((innerHeight - h) / 2), w, h };
    zhost.style.right = `${right}px`;
    zhost.style.zoom = String(1 / bz); // undoes the page's own fit to the window
    Object.assign(zcard.style, { left: `${Z.L.x}px`, top: `${Z.L.y}px`, width: `${w}px`, height: `${h}px`, background: Z.bg });
    zpaper.classList.toggle('img', Z.img);
    const cw = w - (Z.img ? 56 : 112), ch = h - HEAD - FOOT - (Z.img ? 56 : 0);
    let k = 1, width = Z.w0;
    if (Z.img) { if (Z.w0 && Z.h0) k = Math.min(cw / Z.w0, ch / Z.h0, 4); }
    else if (Z.w0) { k = Math.min(Math.max(cw / Z.w0, 1), 1.5); width = Math.min(Z.w0, cw / k); }
    const set = (p, v) => Z.el.style.setProperty(p, v, 'important');
    set('margin', '0'); set('box-sizing', 'border-box'); set('width', `${width}px`); set('max-width', 'none'); set('min-width', '0');
    if (Z.img && Z.h0) set('height', `${Z.h0}px`);
    zfit.style.width = `${width}px`;
    zfit.style.zoom = String(k);
    renderZoom();
  }
  function renderZoom() {
    const on = !!Z && !Z.anim && !Z.closing;
    zhead.hidden = zfoot.hidden = !on;
    if (!on) return;
    const { x, y, w, h } = Z.L, id = Z.id, what = Z.img ? 'image' : 'section';
    Object.assign(zhead.style, { left: `${x}px`, top: `${y}px`, width: `${w}px` });
    Object.assign(zfoot.style, { left: `${x}px`, top: `${y + h - FOOT}px`, width: `${w}px` });
    const list = zoomables(Z.img), i = list.indexOf(id);
    const inside = order.filter((p) => p !== id && inZoom(p)).length;
    const n = marks().filter(([m, k]) => inZoom(m) && 'ars'.includes(k)).length;
    zhead.innerHTML = `<span class="id">${id} <span>${esc(kindOf(id))}</span></span><b>${esc(titleOf(id))}</b>`
      + `<span class="n">${[!Z.img && plural(inside, 'part'), n && `<i>${plural(n, 'mark')}</i>`].filter(Boolean).join(' · ')}</span>`
      + `<span class="znav"><button class="ib" data-z="-1" ${i > 0 ? '' : 'disabled'} title="The ${what} before (⇧↑)">${ICON.up}</button>`
      + `<span>${i + 1} of ${list.length}</span><button class="ib" data-z="1" ${i < list.length - 1 ? '' : 'disabled'} title="The ${what} after (⇧↓)">${ICON.down}</button></span>`
      + `<button class="close" data-z="close" title="Back to the document (Esc)">Esc ${ICON.x}</button>`;
    $('.zhint').innerHTML = Z.img ? 'Drag across the image to comment on an area of it, or click it to comment on all of it'
      : `Click a part to comment on it, or drag across words · <kbd>${MOD.trim()}⌫</kbd> turns a part off`;
    zfield.placeholder = `A comment on the whole ${what}…`;
  }

  function zoomTo(id) {
    if (!id || S.sent || S.expired || (Z && (Z.anim || Z.closing))) return;
    select(null);
    if (Z) unmount();
    zoneHov = null;
    const from = nodeOf(id)?.getBoundingClientRect();
    if (!from || !mount(id)) return;
    const z = Z;
    zhost.style.display = 'block';
    if (!still()) {
      z.anim = true;
      const to = zcard.getBoundingClientRect();
      zcard.style.transition = 'none';
      zcard.style.transform = `translate(${from.left - to.left}px, ${from.top - to.top}px) scale(${from.width / to.width})`;
      zcard.style.opacity = '0';
      zcard.getBoundingClientRect();
      requestAnimationFrame(() => {
        zhost.classList.add('on');
        zcard.style.transition = 'transform .34s cubic-bezier(.2, .8, .2, 1), opacity .18s';
        zcard.style.transform = '';
        zcard.style.opacity = '';
      });
      setTimeout(() => { if (Z === z) { z.anim = false; renderZoom(); redraw(); } }, 360);
    } else zhost.classList.add('on');
    changed();
  }
  function closeZoom() {
    if (!Z || Z.closing) return;
    select(null);
    const z = Z;
    z.closing = true;
    z.ph.scrollIntoView({ block: 'nearest' }); // the page behind, with its place in view
    const from = zcard.getBoundingClientRect(), to = z.ph.getBoundingClientRect();
    zhost.classList.remove('on');
    renderZoom();
    layer.innerHTML = '';
    const end = () => {
      if (Z !== z) return;
      unmount();
      zhost.style.display = 'none';
      zcard.style.transition = 'none';
      zcard.style.transform = '';
      zcard.style.opacity = '';
      changed();
    };
    if (still() || !to.width) return end();
    z.anim = true;
    zcard.style.transition = 'transform .26s cubic-bezier(.4, 0, .6, 1), opacity .26s';
    zcard.style.transform = `translate(${to.left - from.left}px, ${to.top - from.top}px) scale(${to.width / from.width})`;
    zcard.style.opacity = '0';
    return void setTimeout(end, 260);
  }
  function dropZoom() { if (Z) { unmount(); zhost.classList.remove('on'); zhost.style.display = 'none'; renderZoom(); } } // at once, without the animation
  // the section or image before or after, without leaving the zoom
  function stepZoom(dir) {
    if (!Z || Z.anim || Z.closing) return;
    const list = zoomables(Z.img), next = list[list.indexOf(Z.id) + dir];
    if (!next) return;
    select(null);
    unmount();
    mount(next);
    Z.ph.scrollIntoView({ block: 'center' }); // the page behind follows along
    changed();
  }
  // the field at the bottom: the comment on the whole section or image, the same one its bar edits
  function wholeSet(id, text) {
    const t = text.trim(), c = notesOf(id).find(isWhole);
    if (c && t) c.text = t;
    else if (c) S.notes = S.notes.filter((x) => x !== c);
    else if (t) S.notes.push({ n: ++seq, id, text: t, quote: '', start: null, end: null, area: null, files: [] });
    if (t) S.off.delete(id);
    changed();
  }
  zhead.addEventListener('click', (e) => {
    const b = e.target.closest('[data-z]'); if (!b) return;
    if (b.dataset.z === 'close') closeZoom(); else stepZoom(Number(b.dataset.z));
  });
  zfoot.addEventListener('click', (e) => { if (e.target.closest('.zdone')) closeZoom(); });
  zfield.addEventListener('input', () => { if (Z) wholeSet(Z.id, zfield.value); });
  layer.addEventListener('click', (e) => { const b = e.target.closest('[data-zoom]'); if (b) zoomTo(b.dataset.zoom); });
  // a comment on an area of an image, under the pointer
  function areaAt(id, x, y) {
    const m = mediaOf(id), r = m && m.getBoundingClientRect();
    if (!r || !r.width || !r.height) return null;
    const fx = (x - r.left) / r.width, fy = (y - r.top) / r.height;
    return liveNotes().filter((n) => n.id === id && n.area).reverse()
      .find((n) => fx >= n.area.x && fx <= n.area.x + n.area.w && fy >= n.area.y && fy <= n.area.y + n.area.h) || null;
  }

  // ------------------------------------------------------------ the page: hover, click, select words, keys
  const inUI = (e) => e.composedPath().includes(host);
  const partAt = (node) => {
    let el = node && (node.nodeType === 1 ? node : node.parentElement);
    while (el) {
      const c = el.closest(`[${ATTR}]`);
      if (!c) return null;
      if (info.has(c.getAttribute(ATTR))) return c.getAttribute(ATTR);
      el = c.parentElement;
    }
    return null;
  };
  const onZin = (e) => e.composedPath().some((n) => n.classList && n.classList.contains('zin'));
  const adding = (e) => !!e && (MAC ? e.metaKey : e.ctrlKey);
  let ptr = { x: 0, y: 0 }, sweep = null; // the pointer; a drag from the margin across parts
  // ⌘ or ⇧ held over the page with something picked: the bar steps aside, so the parts under it can be picked too, and what a
  // click would add is outlined, with a word by the pointer
  function preview(e) {
    const on = !!e && !S.sent && !S.expired && picked().length > 0 && (adding(e) || e.shiftKey);
    bar.classList.toggle('picking', on);
    root.classList.toggle('prep-picking', on);
    const pre = new Set(), id = on ? S.hover : null;
    let label = '';
    if (id && (!Z || inZoom(id))) {
      const cur = picked();
      if (adding(e)) {
        if (cur.includes(id)) label = `<b>−</b>take out <code>${id}</code>`;
        else if (!cur.some((x) => within(id, x))) { pre.add(id); label = `<b>+</b>add <code>${id}</code> ${esc(kindOf(id))}`; }
      } else {
        const from = cur.includes(S.anchor) ? S.anchor : cur[cur.length - 1];
        runFrom(from, id).filter((x) => !cur.includes(x) && !cur.some((y) => within(x, y))).forEach((x) => pre.add(x));
        if (pre.size) label = `<b>+</b>add ${plural(pre.size, 'part')} <code>${from} → ${id}</code>`;
      }
    }
    if (!sweep) S.pre = pre;
    hint.hidden = !label;
    if (label) { hint.innerHTML = label; hint.style.left = `${ptr.x + 14}px`; hint.style.top = `${ptr.y + 18}px`; }
    redraw();
  }
  document.addEventListener('mousemove', (e) => {
    const ui = inUI(e);
    const id = S.sent || ui ? null : partAt(e.target);
    if (id !== S.hover) { S.hover = id; redraw(); }
    const zone = Z || S.sent || S.expired ? null : ui ? (onZin(e) ? zoneHov : null) : zoneOf(id); // kept while the pointer is on its button
    if (zone !== zoneHov) { zoneHov = zone; redraw(); }
    let h = null; // the comment under the pointer lights up, and a click opens it
    if (id && !drag && notesOf(id).some((x) => x.area)) h = areaAt(id, e.clientX, e.clientY);
    else if (id && !drag && notesOf(id).some((x) => x.start != null)) {
      const c = caretAt(e.clientX, e.clientY), el = nodeOf(id);
      const at = c && el.contains(c.node) ? offsetIn(el, c.node, c.off) : null;
      if (at != null) h = notesOf(id).find((x) => x.start != null && x.start <= at && at < x.end) || null;
    }
    if (h !== hov) { hov = h; paintWords(); redraw(); }
    const path = e.composedPath(), l = path.find((x) => x.dataset && x.dataset.lit != null), pk = path.find((x) => x.dataset && x.dataset.pk);
    const gs = !l && id ? liveNotes().filter((x) => x.id === id && x.g != null) : [];
    const lit = l ? Number(l.dataset.lit) : gs.length ? gs[0].g : null, flash = pk ? pk.dataset.pk : null; // a shared comment lights up all its parts
    if (lit !== S.lit || flash !== S.flash) { S.lit = lit; S.flash = flash; redraw(); }
    ptr = { x: e.clientX, y: e.clientY };
    preview(e);
  }, true);
  document.addEventListener('mouseleave', () => { S.hover = null; zoneHov = null; S.lit = null; preview(null); });
  document.addEventListener('keyup', (e) => { if (e.key === 'Meta' || e.key === 'Control' || e.key === 'Shift') preview(e); }, true);
  addEventListener('blur', () => preview(null));

  let skipClick = false;
  const swallowClick = () => { skipClick = true; setTimeout(() => { skipClick = false; }, 0); };
  document.addEventListener('pointerdown', (e) => {
    drag = null;
    sweep = null;
    if (e.button !== 0 || inUI(e) || S.sent || S.expired) return;
    const id = partAt(e.target), el = id && nodeOf(id), m = el && mediaOf(id), mr = m && m.getBoundingClientRect();
    if (!id || (kids.has(id) && !m && !onText(e.clientX, e.clientY))) { // in the margin, or a part's empty space: a sweep across parts picks them
      if (!Z || e.composedPath().includes(zpaper)) sweep = { x: e.clientX, y: e.clientY, add: adding(e) || e.shiftKey, moved: false, hits: [], box: null };
      return;
    }
    if ((adding(e) || e.shiftKey) && picked().length) return; // a click that picks: no words, no area
    if (mr && mr.width && mr.height && e.clientX >= mr.left && e.clientX <= mr.right && e.clientY >= mr.top && e.clientY <= mr.bottom) {
      drag = { id, el, media: m, x: e.clientX, y: e.clientY, box: null, moved: false }; // across an image: an area of it
      return;
    }
    const c = el && caretAt(e.clientX, e.clientY);
    if (!c || c.node.nodeType !== 3 || !el.contains(c.node)) return;
    const at = offsetIn(el, c.node, c.off);
    drag = { id, el, T: el.textContent, a: at, x: e.clientX, y: e.clientY, r: null, moved: false };
  }, true);
  document.addEventListener('pointermove', (e) => {
    if (sweep) {
      if (!sweep.moved && Math.hypot(e.clientX - sweep.x, e.clientY - sweep.y) < 5) return;
      sweep.moved = true;
      const x1 = Math.min(sweep.x, e.clientX), x2 = Math.max(sweep.x, e.clientX), y1 = Math.min(sweep.y, e.clientY), y2 = Math.max(sweep.y, e.clientY);
      sweep.box = { x1, y1, x2, y2 };
      sweep.hits = LEAVES.filter((id) => {
        const r = (!Z || inZoom(id)) && nodeOf(id)?.getBoundingClientRect();
        return r && (r.width || r.height) && r.left < x2 && r.right > x1 && r.top < y2 && r.bottom > y1;
      });
      const cur = picked();
      S.pre = new Set(sweep.hits.filter((x) => !cur.includes(x)));
      hint.hidden = true;
      redraw();
      return;
    }
    if (!drag || (!drag.moved && Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 4)) return;
    if (drag.media) {
      drag.moved = true;
      const r = drag.media.getBoundingClientRect(), f = (v) => Math.min(1, Math.max(0, v)), rd = (v) => Math.round(v * 1000) / 1000;
      const x1 = f((drag.x - r.left) / r.width), y1 = f((drag.y - r.top) / r.height), x2 = f((e.clientX - r.left) / r.width), y2 = f((e.clientY - r.top) / r.height);
      drag.box = { x: rd(Math.min(x1, x2)), y: rd(Math.min(y1, y2)), w: rd(Math.abs(x2 - x1)), h: rd(Math.abs(y2 - y1)) };
      redraw();
      return;
    }
    const c = caretAt(e.clientX, e.clientY);
    if (!c || !drag.el.contains(c.node)) return;
    drag.moved = true;
    drag.r = snap(drag.T, drag.a, offsetIn(drag.el, c.node, c.off));
    paintWords();
  }, true);
  document.addEventListener('pointerup', () => {
    const sw = sweep;
    sweep = null;
    if (sw) {
      S.pre = new Set();
      if (!sw.moved || S.sent || S.expired) return redraw();
      swallowClick();
      if (!sw.hits.length) return redraw();
      let ids = sw.add ? picked() : [];
      for (const h of sw.hits) ids = withPart(ids, h, true) || ids;
      if (ids.length === 1 && !sw.add) return select(ids[0]);
      return pickParts(ids, { anchor: sw.hits[sw.hits.length - 1], fresh: !sw.add });
    }
    const d = drag;
    drag = null;
    if (!d || S.sent || S.expired) return;
    if (d.media) {
      if (d.moved) {
        swallowClick();
        if (d.box && d.box.w >= 0.02 && d.box.h >= 0.02) return select(d.id, { range: { area: d.box, quote: '' } });
        return redraw(); // too small to be an area
      }
      const hit = areaAt(d.id, d.x, d.y);
      if (hit) { swallowClick(); select(d.id, { note: hit.n }); }
      return undefined;
    }
    if (d.moved) {
      if (!d.r) return paintWords();
      swallowClick();
      return select(d.id, { range: { ...d.r, quote: cut(d.T.slice(d.r.start, d.r.end), 600) } });
    }
    const hit = notesOf(d.id).find((x) => x.start != null && x.start <= d.a && d.a < x.end);
    if (hit) { swallowClick(); select(d.id, { note: hit.n }); }
    return undefined;
  }, true);
  document.addEventListener('dblclick', (e) => {
    if (inUI(e) || S.sent || S.expired) return;
    const id = partAt(e.target), el = id && nodeOf(id), c = el && caretAt(e.clientX, e.clientY);
    if (!c || !el.contains(c.node)) return;
    const T = el.textContent, w = wordAt(T, offsetIn(el, c.node, c.off));
    if (w) select(id, { range: { ...w, quote: T.slice(w.start, w.end) } });
  }, true);
  document.addEventListener('click', (e) => {
    if (inUI(e)) { if (!e.composedPath().includes(menu) && !e.composedPath().some((n) => n.dataset && n.dataset.a === 'menu')) menu.hidden = true; return; }
    e.preventDefault();
    e.stopPropagation();
    if (S.sent || S.expired || skipClick) return;
    if (Z && e.composedPath()[0] === zscrim) return closeZoom(); // a click beside the zoom: back to the page
    const id = partAt(e.target);
    if (id && (adding(e) || e.shiftKey) && picked().length) return adding(e) ? pickToggle(id) : pickRun(id);
    if (!id || id === S.sel) { keepDraft(); return select(null); }
    return select(id);
  }, true);
  ['auxclick', 'submit', 'dragstart'].forEach((t) => document.addEventListener(t, (e) => { if (!inUI(e)) e.preventDefault(); }, true));

  document.addEventListener('keydown', (e) => {
    if (S.sent || S.expired) return;
    const t = e.composedPath()[0];
    const mod = MAC ? e.metaKey : e.ctrlKey;
    if (e.key === 'Meta' || e.key === 'Control' || e.key === 'Shift') { if (!(t && t.tagName === 'TEXTAREA' && t.value.trim())) preview(e); return undefined; }
    const shiftSide = e.shiftKey && !e.altKey && !e.metaKey && !e.ctrlKey && (e.key === 'ArrowLeft' || e.key === 'ArrowRight');
    if (mod && e.key === 'Enter') { e.preventDefault(); keepDraft(); return EMB ? parent.postMessage({ prep: 'send', doc: D.doc }, location.origin) : send(); }
    if (EMB && e.altKey && /^Arrow(Left|Right|Up|Down)$/.test(e.key)) {
      e.preventDefault(); keepDraft();
      return parent.postMessage({ prep: 'switch', dir: /Right|Down/.test(e.key) ? 1 : -1 }, location.origin);
    }
    if (t === noteEl) { if (e.key === 'Escape') noteEl.blur(); return; }
    const shiftUpDown = Z && e.shiftKey && !e.altKey && !e.metaKey && !e.ctrlKey && (e.key === 'ArrowUp' || e.key === 'ArrowDown');
    if (t === zfield) { // the comment on the whole zoomed part: saved as it is typed
      if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); zfield.blur(); if (Z && zfield.value.trim()) toast(`Comment on ${Z.id} saved.`); }
      else if (e.key === 'Escape') { e.preventDefault(); zfield.blur(); }
      return undefined;
    }
    if (t && t.classList && t.classList.contains('rr')) { // a reply to their thread
      if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); return remoteAct('send', t.closest('[data-rid]').dataset.rid); }
      if (e.key === 'Escape') { e.preventDefault(); replying = null; return renderBar(); }
      return undefined;
    }
    const inBar = t && t.tagName === 'TEXTAREA' && bar.contains(t);
    if (inBar) {
      const empty = !t.value.trim();
      if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); return S.pick.length ? saveGroup() : saveComment(); }
      if (e.key === 'Escape') { e.preventDefault(); if (!menu.hidden) { menu.hidden = true; return undefined; } keepDraft(); return select(null); }
      if (mod && e.key === 'Backspace') { e.preventDefault(); return S.pick.length ? offMany() : toggleOff(S.sel); }
      if (shiftUpDown && empty) { e.preventDefault(); return stepZoom(e.key === 'ArrowUp' ? -1 : 1); }
      if (shiftSide && empty) { e.preventDefault(); return extend(e.key === 'ArrowRight' ? 1 : -1); }
      if (!empty || e.shiftKey || e.altKey || e.metaKey || e.ctrlKey) return undefined;
      return navigate(e);
    }
    if (t && (t.tagName === 'TEXTAREA' || t.tagName === 'INPUT' || t.isContentEditable)) return undefined;
    if (t && t.tagName === 'BUTTON' && (e.key === 'Enter' || e.key === ' ')) return undefined;
    if (shiftUpDown) { e.preventDefault(); return stepZoom(e.key === 'ArrowUp' ? -1 : 1); }
    if (shiftSide && picked().length) { e.preventDefault(); return extend(e.key === 'ArrowRight' ? 1 : -1); }
    if (e.metaKey || e.ctrlKey || e.altKey) return undefined;
    const k = e.key.toLowerCase();
    if (k === 'i') { S.ids = !S.ids; changed(); }
    else if (k === 'h') { S.hide = !S.hide; changed(); }
    else if (k === 'l') setDrawer(!S.drawer);
    else if (k === 'c' && changedIds().length) allDiffs(shownDiff.size === 0);
    else if (k === 'd' && EMB) parent.postMessage({ prep: 'dock' }, location.origin);
    else if (k === 's' && EMB && D.sync) parent.postMessage({ prep: 'sync', doc: D.doc }, location.origin);
    else if (k === 'escape') {
      if (!$('.rconfirm').hidden) { $('.rconfirm').hidden = true; $('.quit').classList.remove('on'); } else if (!menu.hidden) menu.hidden = true;
      else if (S.sel || S.pick.length || !Z) select(null); else closeZoom();
    } else if (k === 'z' && !Z) {
      const z = zoneOf(S.sel) || zoneHov;
      if (z) zoomTo(z); else toast('Point at a section or an image, then press Z to see it larger.');
    } else if (!S.sel && (k === 'arrowdown' || k === 'arrowright')) select(Z ? (kids.get(Z.id) || [Z.id])[0] : order[0], { scroll: true });
    else if (S.sel) return navigate(e);
    else return undefined;
    e.preventDefault();
    return undefined;
  }, true);

  function navigate(e) {
    const id = S.sel; if (!id) return undefined;
    let next = null;
    if (e.key === 'ArrowUp') next = info.get(id).parent;
    else if (e.key === 'ArrowDown') next = (kids.get(id) || [])[0];
    else if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') next = order[order.indexOf(id) + (e.key === 'ArrowRight' ? 1 : -1)];
    else return undefined;
    e.preventDefault();
    if (next && (!Z || inZoom(next))) select(next, { scroll: true }); // the keys stay inside the zoom
    return undefined;
  }

  // ------------------------------------------------------------ comments from the synced copy (Google Docs, Sheets, Slides)
  // The window hands them over ({id, author, at, text, quote, replies, part, start, end, placed, state}) whenever they change.
  // Each sits on its words when they are still there, else on its part; the person can make one their own comment to Claude
  // (it goes with the next Send, and Claude answers on their thread there), reply there, or dismiss it.
  let REM = [], REMOTE = { name: '' }, replying = null;
  const norm = (s) => String(s || '').replace(/[‘’‚‛]/g, "'").replace(/[“”„]/g, '"').replace(/[–—]/g, '-').replace(/\s+/g, ' ').trim().toLowerCase();
  const remoteOpen = () => REM.filter((c) => c.part && info.has(c.part) && !S.notes.some((n) => n.remote === c.id) && !S.off.has(c.part));
  function locate(c) { // its words in its part, now: where it said, or found again
    c.r = null;
    const el = c.part && info.has(c.part) && nodeOf(c.part);
    if (!el || !c.quote) return;
    const text = el.textContent;
    if (Number.isInteger(c.start) && Number.isInteger(c.end) && c.end <= text.length && norm(text.slice(c.start, c.end)) === norm(c.quote)) { c.r = { start: c.start, end: c.end }; return; }
    const words = norm(c.quote).split(' ').filter(Boolean);
    if (!words.length) return;
    const re = new RegExp(words.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('\\s+'), 'i');
    const flat = text.replace(/[‘’‚‛]/g, "'").replace(/[“”„]/g, '"').replace(/[–—]/g, '-'); // one character for one: offsets stay right
    const m = re.exec(flat);
    if (m) c.r = { start: m.index, end: m.index + m[0].length };
  }
  const remoteRanges = () => remoteOpen().filter((c) => c.r && !swapped.has(c.part)).map((c) => domRange(nodeOf(c.part), c.r.start, c.r.end));
  const initials = (n) => String(n || '?').split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('');
  function remoteHtml(c) {
    const reps = (c.replies || []).map((r) => `<div class="rp"><b>${esc(r.author || 'Someone')}:</b> ${esc(cut(r.text || '', 200))}${r.pending ? ' <span class="dn">(goes with the next sync)</span>' : ''}</div>`).join('');
    const acts = replying === c.id
      ? `<textarea class="rr" rows="2" placeholder="Your reply, on their thread in ${esc(REMOTE.name)}"></textarea><div class="sb"><button data-ra="send">${ICON.reply}Reply</button><button data-ra="cancel">Cancel</button></div>`
      : `<div class="sb"><button data-ra="ask" title="Make it your comment: it goes to Claude with your next Send, and Claude answers on their thread">${ICON.check}Ask Claude to do it</button>`
        + `<button data-ra="reply">${ICON.reply}Reply there</button><button data-ra="dismiss">${ICON.x}Dismiss</button></div>`;
    return `<div class="said t" data-rid="${esc(c.id)}"><span class="av">${esc(initials(c.author))}</span><b>${esc(c.author)} in ${esc(REMOTE.name)}:</b> “${esc(cut(c.text, 300))}”`
      + `${c.quote ? ` <span class="dn">on “${esc(cut(c.quote, 60))}”${c.r ? '' : ', words since changed'}</span>` : ''}${reps}${acts}</div>`;
  }
  const syncPost = async (body) => {
    const r = await fetch(`/sync?doc=${encodeURIComponent(D.doc)}`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Prep-Token': D.token }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || 'prep could not do that.');
    return j;
  };
  function remoteAsk(id) { // their comment, made the person's own: a comment on its words or part, or a line in the note
    const c = REM.find((x) => x.id === id); if (!c) return false;
    const text = `${c.author} in ${REMOTE.name}: ${c.text}`;
    if (c.part && info.has(c.part)) {
      S.notes.push({ n: ++seq, id: c.part, text, quote: c.r ? c.quote : '', start: c.r ? c.r.start : null, end: c.r ? c.r.end : null, area: null, files: [], remote: c.id });
      S.off.delete(c.part);
    } else {
      S.note = S.note.trim() ? `${S.note.trim()}\n${text}` : text;
      noteEl.value = S.note;
    }
    syncPost({ action: 'comment', id, what: 'asked' }).catch(() => {});
    changed();
    return true;
  }
  async function remoteAct(what, id) {
    const c = REM.find((x) => x.id === id); if (!c) return undefined;
    if (what === 'ask') { remoteAsk(id); toast(`${c.author}'s comment is yours now: it goes to Claude with your next Send.`); return renderBar(); }
    if (what === 'reply') { replying = id; renderBar(); return setTimeout(() => bar.querySelector('.rr')?.focus(), 0); }
    if (what === 'cancel') { replying = null; return renderBar(); }
    try {
      if (what === 'send') {
        const ta = bar.querySelector('.rr'), text = ta ? ta.value.trim() : '';
        if (!text) return ta?.focus();
        await syncPost({ action: 'comment', id, what: 'reply', text });
        (c.replies = c.replies || []).push({ author: 'You (from prep)', text, pending: true });
        replying = null;
        toast(`Reply kept: it goes to ${REMOTE.name} with the next sync.`);
      } else if (what === 'dismiss') {
        await syncPost({ action: 'comment', id, what: 'dismissed' });
        REM = REM.filter((x) => x.id !== id);
        toast(`Dismissed here. ${c.author}'s comment stays in ${REMOTE.name}.`);
      }
    } catch (err) { toast(err.message === 'Failed to fetch' ? 'prep is not listening any more.' : err.message); }
    paintWords(); redraw(); remoteBadge();
    return S.sel ? renderBar() : undefined;
  }
  function remoteBadge() {
    const i = rail.querySelector('.sy i'); if (!i) return;
    const n = REM.filter((c) => c.state === 'new' && !S.notes.some((x) => x.remote === c.id)).length;
    i.hidden = !n; i.textContent = n;
  }
  window.__prepRemote = (list, sync) => {
    REMOTE = { name: (sync && sync.name) || 'the synced copy' };
    REM = (Array.isArray(list) ? list : []).filter((c) => c && c.id && c.state !== 'dismissed' && c.state !== 'resolved');
    REM.forEach(locate);
    remoteBadge();
    paintWords(); redraw();
    if (S.sel && !bar.contains(R.activeElement)) renderBar();
  };
  window.__prepRemoteAsk = (id) => remoteAsk(id); // from the window's sync panel, for a comment it lists
  window.__prepGoto = (id) => { if (info.has(id)) select(id, { scroll: true }); };

  // ------------------------------------------------------------ send, close, expire
  async function send() {
    if (S.sent || S.expired) return;
    keepDraft();
    if (EMB) { parent.postMessage({ prep: 'send', doc: D.doc }, location.origin); return; } // the window sends this document
    const note = S.note.trim();
    const comments = liveNotes().map(asSent);
    const finish = !comments.length && !note && !S.noteFiles.length;
    sendBtn.disabled = goBtn.disabled = true;
    try {
      const summary = $('.sum').textContent;
      await T.answer({ action: 'page', off: [...S.off], comments, restore: [...S.restore], note, note_files: S.noteFiles, finish,
        accepted: [...S.accepted], dismissed: [...S.dismissed] });
      S.sent = true;
      if (T.sent) T.sent({ finish, summary });
      try { localStorage.removeItem(KEY); } catch (e) { /* fine */ }
      done(finish ? 'Sent. Claude builds the final document now.' : 'Sent. Claude is working on your comments.');
    } catch (err) {
      toast(err.message === 'Failed to fetch' ? 'prep is not listening any more. Continue in the agent.' : err.message);
      sendBtn.disabled = goBtn.disabled = false;
    }
  }

  async function abandon() {
    if (S.sent || S.expired) return;
    if (EMB) { parent.postMessage({ prep: 'leave', doc: D.doc }, location.origin); return; }
    try {
      await T.answer({ action: 'abandon' });
    } catch (err) {
      toast(err.message === 'Failed to fetch' ? 'prep is not listening any more. Continue in the agent.' : err.message);
      return;
    }
    S.sent = true;
    try { localStorage.removeItem(KEY); } catch (e) { /* fine */ }
    if (T.sent) T.sent({ abandon: true });
    done('Left without changes.', 'Nothing was written. You can pick it up again later.');
  }

  function done(title, text = T.doneText) {
    dropZoom();
    unpick();
    bar.hidden = true; menu.hidden = true; tip.hidden = true; hint.hidden = true; S.sel = S.hover = null; redraw();
    const show = () => { doneEl.querySelector('h2').textContent = title; doneEl.querySelector('p').textContent = text; doneEl.hidden = false; };
    if (S.sent && T.leave && T.leave()) setTimeout(show, 400); else show();
  }

  window.__prepReveal = () => { if (S.sel) nodeOf(S.sel)?.scrollIntoView({ block: 'center' }); }; // after a resize to full screen
  // the window of several documents collects this page's marks for its one Send
  window.__prepCollect = () => {
    keepDraft();
    const note = S.note.trim();
    const comments = liveNotes().map(asSent);
    return { action: 'page', off: [...S.off], comments, restore: [...S.restore], note, note_files: S.noteFiles, finish: !comments.length && !note && !S.noteFiles.length,
      accepted: [...S.accepted], dismissed: [...S.dismissed] };
  };
  window.__prepFlush = () => { if (!S.sent) { keepDraft(); flushDraft(); } }; // the MCP App view calls it before teardown
  addEventListener('pagehide', () => {
    if (S.sent) return;
    keepDraft();
    flushDraft();
    T.closed();
  });
  const left = D.expires_at ? D.expires_at - Date.now() - 3000 : 0; // a little early, so the last draft still reaches prep
  if (left > 0) {
    setTimeout(() => {
      if (S.sent) return;
      keepDraft();
      flushDraft();
      S.expired = true;
      done('This window expired.', 'Continue in the agent. Your marks are kept for when it opens again.');
    }, left);
  }

  // ------------------------------------------------------------ start
  function fit() {
    if (!D.paper) return;
    document.body.style.zoom = '';
    const avail = innerWidth - (S.drawer ? RAIL + DRAWER : RAIL) - 40, w = document.body.offsetWidth;
    if (w > avail && avail > 240) document.body.style.zoom = String(avail / w);
  }
  if (D.paper) {
    const bg = getComputedStyle(document.body).backgroundColor;
    if (bg === 'transparent' || bg === 'rgba(0, 0, 0, 0)') document.body.style.backgroundColor = '#fff';
  }
  if (EMB) { // in the shared window, Send and Leave act on this document alone; the others stay in review
    for (const p of R.querySelectorAll('.confirm p, .rconfirm p')) p.textContent = 'Leave this document without changes? Nothing is written for it, and you can pick it up again later.';
  }
  if (T.attach) {
    dropZone(bar, 'bar');
    dropZone($('.notewrap'), 'note');
    $('.nclip').addEventListener('click', () => choose('note'));
    $('.nf').addEventListener('click', (e) => { const b = e.target.closest('[data-rm]'); if (b) unattach(b.dataset.rm, 'note'); });
    document.addEventListener('dragover', (e) => { if (hasFiles(e) && !inUI(e)) e.preventDefault(); }, true);
    document.addEventListener('drop', (e) => { // a file dropped on a part: a comment on it, with the file
      if (!hasFiles(e) || inUI(e)) return;
      e.preventDefault();
      const id = partAt(e.target);
      if (!id) return;
      if (S.sel !== id) select(id);
      upload(e.dataTransfer.files, 'bar');
    }, true);
  }
  root.classList.add('prep-live', 'prep-rail');
  addEventListener('scroll', redraw, { passive: true, capture: true });
  addEventListener('resize', () => { fit(); fitZoom(); remap(); redraw(); });
  if (window.ResizeObserver) new ResizeObserver(() => { remap(); redraw(); }).observe(document.body);
  syncOff();
  renderDrawer();
  fit();
  findBreaks();
  if (S.diffs) changedIds().forEach((id) => showDiff(id, true));
  drawMap();
  changed();
})();
