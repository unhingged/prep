/* prep · the look of a page as it renders, for a copy elsewhere that should look the same (Google Docs, Sheets, Slides).
   Runs in headless Chrome once the page and its fonts have loaded, and leaves the result in
   <script type="application/json" id="prep-look"> for --dump-dom to carry out. Sizes are CSS pixels from the page's
   top-left corner; colors are #rrggbb as painted, transparency mixed with what's behind. */
(() => {
  const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'HEAD', 'TITLE', 'META', 'LINK', 'BUTTON', 'INPUT', 'SELECT', 'TEXTAREA', 'DIALOG', 'PREP-UI']);
  const MEDIA = new Set(['IMG', 'SVG', 'CANVAS', 'VIDEO', 'IFRAME', 'OBJECT', 'EMBED']);
  const SIDES = ['Top', 'Right', 'Bottom', 'Left'];
  const TARGET = 24000;  // bytes an image may take on its way there; bigger ones are made smaller, then left for Python to judge
  const T = el => el.tagName.toUpperCase();
  const px = v => parseFloat(v) || 0;
  const r1 = v => Math.round(v * 10) / 10;
  const CS = new Map();
  const css = el => { let c = CS.get(el); if (!c) { c = getComputedStyle(el); CS.set(el, c); } return c; };
  const images = [];

  // ---------------------------------------------------------------- colors, as painted
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const cx = cv.getContext('2d', {willReadFrequently: true});
  const seen = new Map();
  function rgba(s) {  // any CSS color (rgb, oklch, color-mix…) as [r, g, b, alpha]: the canvas reads them all
    if (!s || s === 'transparent') return [0, 0, 0, 0];
    let v = seen.get(s);
    if (!v) {
      cx.clearRect(0, 0, 1, 1); cx.fillStyle = '#000'; cx.fillStyle = s; cx.fillRect(0, 0, 1, 1);
      const d = cx.getImageData(0, 0, 1, 1).data;
      v = [d[0], d[1], d[2], d[3] / 255]; seen.set(s, v);
    }
    return v;
  }
  const mix = (c, b) => [0, 1, 2].map(i => c[i] * c[3] + b[i] * (1 - c[3]));
  const hex = c => '#' + [0, 1, 2].map(i => Math.max(0, Math.min(255, Math.round(c[i]))).toString(16).padStart(2, '0')).join('');
  const far = (a, b) => Math.abs(a[0] - b[0]) + Math.abs(a[1] - b[1]) + Math.abs(a[2] - b[2]) > 6;
  const BEHIND = new Map();
  function under(el) {  // the solid color behind el's content
    if (!el || el.nodeType !== 1) return [255, 255, 255];
    let v = BEHIND.get(el);
    if (!v) { const c = rgba(css(el).backgroundColor); v = c[3] > 0.995 ? c.slice(0, 3) : mix(c, under(el.parentElement)); BEHIND.set(el, v); }
    return v;
  }
  const own = el => far(under(el), under(el.parentElement)) ? hex(under(el)) : null;  // a background that shows

  function edge(el, s) {
    const c = css(el), w = px(c[`border${s}Width`]), st = c[`border${s}Style`];
    if (!w || st === 'none' || st === 'hidden') return null;
    const col = rgba(c[`border${s}Color`]);
    return col[3] < 0.05 ? null : {w: r1(w), c: hex(mix(col, under(el.parentElement))), s: st};
  }
  function edges(el) {
    const o = {};
    for (const s of SIDES) { const e = edge(el, s); if (e) o[s[0].toLowerCase()] = e; }
    return Object.keys(o).length ? o : null;
  }
  const pads = el => { const c = css(el); return SIDES.map(s => r1(px(c[`padding${s}`]))); };

  // ---------------------------------------------------------------- boxes
  const box = r => ({x: r.left + scrollX, y: r.top + scrollY, w: r.width, h: r.height});
  const rect = el => box(el.getBoundingClientRect());
  function inner(el) {  // the content box
    const r = rect(el), c = css(el);
    const l = px(c.borderLeftWidth) + px(c.paddingLeft), t = px(c.borderTopWidth) + px(c.paddingTop);
    return {x: r.x + l, y: r.y + t, w: r.w - l - px(c.borderRightWidth) - px(c.paddingRight), h: r.h - t - px(c.borderBottomWidth) - px(c.paddingBottom)};
  }
  function span(nodes) {  // the box of some inline content
    const rg = document.createRange();
    rg.setStartBefore(nodes[0]); rg.setEndAfter(nodes[nodes.length - 1]);
    return box(rg.getBoundingClientRect());
  }
  function textOf(el) {  // where el's text sits: across its content box, as tall as its lines
    const cb = inner(el), rg = document.createRange();
    rg.selectNodeContents(el);
    const t = box(rg.getBoundingClientRect());
    return t.h > 0 ? {x: cb.x, y: t.y, w: cb.w, h: t.h} : cb;
  }
  const part = el => { const p = el.closest && el.closest('[data-prep]'); return p ? p.getAttribute('data-prep') : null; };
  function shown(el) {
    const c = css(el);
    if (c.display === 'none' || c.visibility === 'hidden' || c.visibility === 'collapse' || +c.opacity === 0) return false;
    if (c.display === 'contents') return true;
    const r = el.getBoundingClientRect();
    if (c.position === 'absolute' && r.width <= 2 && r.height <= 2) return false;  // text kept for screen readers only
    return r.width > 0 || r.height > 0 || el.getClientRects().length > 0;
  }
  const loose = el => ['absolute', 'fixed'].includes(css(el).position);
  const blockKids = el => [...el.children].filter(k => !SKIP.has(T(k)) && shown(k) && !loose(k) && !/^inline/.test(css(k).display));
  const inlineish = el => { const d = css(el).display; return d === 'inline' || (/^inline/.test(d) && !blockKids(el).length); };

  // ---------------------------------------------------------------- text
  function cased(t, tt) {
    if (tt === 'uppercase') return t.toUpperCase();
    if (tt === 'lowercase') return t.toLowerCase();
    if (tt === 'capitalize') return t.replace(/(^|[\s(\[{"'«“‘-])(\p{L})/gu, (m, a, b) => a + b.toUpperCase());
    return t;
  }
  function style(el, para) {  // what a run of text in el looks like
    const c = css(el);
    let size = px(c.fontSize), va = null, hl = null, u = false, k = false;
    for (let e = el; e && e.nodeType === 1; e = e.parentElement) {
      const ec = css(e), line = ec.textDecorationLine || '';
      if (!va && (ec.verticalAlign === 'super' || ec.verticalAlign === 'sub')) { va = ec.verticalAlign; size = px(css(e.parentElement || e).fontSize); }
      if (line.includes('underline')) u = true;
      if (line.includes('line-through')) k = true;
      if (e === para) break;
      if (!hl && /^inline/.test(ec.display)) hl = own(e);
    }
    const st = {f: c.fontFamily, s: r1(size), w: Math.round((+c.fontWeight || 400) / 100) * 100, c: hex(mix(rgba(c.color), under(el)))};
    if (c.fontStyle !== 'normal') st.i = 1;
    if (u) st.u = 1;
    if (k) st.k = 1;
    if (hl) st.h = hl;
    if (va) st.v = va;
    if (/small-caps/.test(c.fontVariantCaps || '')) st.sc = 1;
    const a = el.closest('a[href]');
    if (a && /^(https?|mailto|tel):/i.test(a.href)) st.a = a.href;
    return st;
  }
  const same = (a, b) => { const ka = Object.keys(a); return ka.length === Object.keys(b).length && ka.every(k => a[k] === b[k]); };
  function align(c) {
    const a = c.textAlign, rtl = c.direction === 'rtl';
    if (a === 'center' || a === '-webkit-center') return 'center';
    if (a === 'justify') return 'justify';
    return a === 'right' || a === '-webkit-right' || (a === 'end' && !rtl) || (a === 'start' && rtl) ? 'right' : 'left';
  }
  function media(el) {
    const r = rect(el), t = T(el);
    const m = {img: t === 'IMG' ? (el.currentSrc || el.src || '') : t === 'VIDEO' ? (el.poster || '') : '', w: r1(r.w), h: r1(r.h),
               alt: el.getAttribute('alt') || el.getAttribute('aria-label') || el.getAttribute('title') || '', kind: t.toLowerCase()};
    images.push([m, el]);
    return m;
  }

  function para(nodes, el) {  // a paragraph: some inline nodes, styled by the block they belong to (el)
    const runs = [], justified = css(el).textAlign === 'justify';
    let tail = null;  // where the text so far ends on its line
    const add = (x, st, pre) => {
      const last = runs[runs.length - 1];
      if (last && last.x !== undefined && last.pre === pre && same(last.st, st)) last.x += x;
      else runs.push({x, st, pre});
    };
    const space = (n, st) => {  // room the page leaves between two pieces of text (a margin, a label's width) becomes spaces
      const rg = document.createRange();
      rg.selectNodeContents(n);
      const rs = [...rg.getClientRects()].filter(r => r.width > 0);
      if (!rs.length) return;
      const fs = px(css(n.parentElement).fontSize), a = rs[0], b = rs[rs.length - 1];
      if (tail && !justified && Math.abs(a.top - tail.top) < 3 && a.left - tail.right > 0.45 * fs)
        runs.push({x: ' '.repeat(Math.min(16, Math.max(1, Math.round((a.left - tail.right) / (0.28 * fs))))), st: tail.st, pre: 2});
      tail = {top: b.top, right: b.right, st};
    };
    const walk = n => {
      if (n.nodeType === 3) {
        const pe = n.parentElement, c = css(pe), ws = c.whiteSpace;
        const pre = /^pre|break-spaces/.test(ws) ? 2 : ws === 'pre-line' ? 1 : 0;
        let t = pre === 2 ? n.data.replace(/\t/g, ' '.repeat(+c.tabSize || 8)) : pre === 1 ? n.data.replace(/[ \t\f\r]+/g, ' ') : n.data.replace(/[ \t\n\f\r]+/g, ' ');
        t = cased(t, c.textTransform);
        const st = style(pe, el);
        if (t.trim()) space(n, st);
        t.split('\n').forEach((piece, i) => { if (i) runs.push({br: 1}); if (piece) add(piece, st, pre); });
        return;
      }
      if (n.nodeType !== 1 || SKIP.has(T(n)) || !shown(n)) return;
      if (T(n) === 'BR') { runs.push({br: 1}); tail = null; return; }
      if (MEDIA.has(T(n))) { runs.push(media(n)); tail = null; return; }
      const block = !/^inline/.test(css(n).display) && css(n).display !== 'contents';
      if (block && runs.length) runs.push({br: 1});
      n.childNodes.forEach(walk);
      if (block) runs.push({br: 1});
    };
    nodes.forEach(walk);
    // white space the way the browser lays it out: none at the start or end of a line, one between words
    let lead = true;
    for (const r of runs) {
      if (r.br) { lead = true; continue; }
      if (r.img !== undefined) { lead = false; continue; }
      if (!r.pre && lead) r.x = r.x.replace(/^ +/, '');
      if (r.x) lead = !r.pre && r.x.endsWith(' ');
    }
    let end = true;
    for (let i = runs.length - 1; i >= 0; i--) {
      const r = runs[i];
      if (r.br) { end = true; continue; }
      if (r.img !== undefined) { end = false; continue; }
      if (end && !r.pre) r.x = r.x.replace(/ +$/, '');
      if (r.x) end = false;
    }
    const out = runs.filter(r => r.br || r.img !== undefined || r.x);
    while (out.length && out[0].br) out.shift();
    while (out.length && out[out.length - 1].br) out.pop();
    if (!out.length) return null;
    const c = css(el), fs = px(c.fontSize), t = T(el);
    const level = /^H[1-6]$/.test(t) ? +t[1] : el.getAttribute('role') === 'heading' ? +(el.getAttribute('aria-level') || 2) : 0;
    return {t: 'p', tag: level ? 'h' + Math.min(level, 6) : t === 'PRE' ? 'pre' : 'p', part: part(el),
            runs: out.map(r => r.x !== undefined ? {x: r.x, st: r.st} : r),
            ps: {al: align(c), lh: c.lineHeight === 'normal' ? 0 : r1(px(c.lineHeight) / fs * 100) / 100, fs: r1(fs), ff: c.fontFamily, ti: r1(px(c.textIndent))}};
  }
  function paraOf(el, ctx) {
    const p = para([...el.childNodes], el);
    if (!p) return null;
    const cb = inner(el);
    p.box = rect(el);
    p.ps.il = r1(cb.x - ctx.left); p.ps.ir = r1(ctx.right - cb.x - cb.w);
    return p;
  }

  // ---------------------------------------------------------------- the flow of a document: paragraphs, lists, tables, boxes, columns
  function flow(container, ctx) {
    const out = [];
    let group = [];
    const flush = () => {
      if (group.some(n => n.nodeType === 1 || n.data.trim())) {
        const p = para(group, container);
        if (p) {
          const cb = inner(container);
          p.box = span(group); p.ps.il = r1(cb.x - ctx.left); p.ps.ir = r1(ctx.right - cb.x - cb.w);
          out.push(p);
        }
      }
      group = [];
    };
    for (const n of container.childNodes) {
      if (n.nodeType === 3) { group.push(n); continue; }
      if (n.nodeType !== 1 || SKIP.has(T(n)) || !shown(n)) continue;
      if (loose(n)) { ctx.loose.push(part(n)); continue; }  // out of the flow: badges, overlays
      if (css(n).display === 'contents') { flush(); out.push(...flow(n, ctx)); continue; }
      if (inlineish(n)) { group.push(n); continue; }
      flush();
      out.push(...block(n, ctx));
    }
    flush();
    return out;
  }
  function gaps(blocks, cb) {  // the space above each block, and below the last one, as laid out
    let prev = cb.y;
    for (const b of blocks) { b.gap = r1(Math.max(0, b.box.y - prev)); prev = Math.max(prev, b.box.y + b.box.h); }
    if (blocks.length) blocks[blocks.length - 1].after = r1(Math.max(0, cb.y + cb.h - prev));
    return blocks;
  }
  function cellOf(el, ctx) {  // a container that becomes one table cell: its look and what's in it
    const cb = inner(el), sub = {...ctx, left: cb.x, right: cb.x + cb.w, level: 0};
    const inside = blockKids(el).length ? flow(el, sub) : [paraOf(el, sub)].filter(Boolean);
    return {box: rect(el), bg: own(el), b: edges(el), pad: pads(el), va: 'top', rad: r1(px(css(el).borderTopLeftRadius)), flow: gaps(inside, cb)};
  }
  function beside(el, kids) {  // children laid side by side (flex, grid, floats): lines of them
    if (kids.length < 2) return null;
    if (!/flex|grid/.test(css(el).display) && !kids.some(k => css(k).float !== 'none')) return null;
    const lines = [];
    for (const [k, r] of kids.map(k => [k, rect(k)]).sort((a, b) => a[1].y - b[1].y || a[1].x - b[1].x)) {
      const line = lines.find(l => r.y < l.bottom - 2 && r.y + r.h > l.top + 2);
      if (line) { line.items.push([k, r]); line.bottom = Math.max(line.bottom, r.y + r.h); }
      else lines.push({top: r.y, bottom: r.y + r.h, items: [[k, r]]});
    }
    return lines.some(l => l.items.length > 1) ? lines.map(l => l.items.sort((a, b) => a[1].x - b[1].x).map(x => x[0])) : null;
  }
  function block(el, ctx) {
    const t = T(el);
    if (t === 'HR') {
      const r = rect(el);
      return [{t: 'hr', part: part(el), box: r, e: edge(el, 'Top') || edge(el, 'Bottom') || {w: 1, c: hex(mix(rgba(css(el).color), under(el))), s: 'solid'},
               il: r1(r.x - ctx.left), ir: r1(ctx.right - r.x - r.w)}];
    }
    if (t === 'TABLE') return [table(el, ctx)];
    if (t === 'UL' || t === 'OL' || t === 'MENU') return list(el, ctx);
    if (MEDIA.has(t)) {  // an image on its own line: a paragraph of its own, centered when its margins center it
      const r = rect(el), cb = inner(el.parentElement), m = media(el);
      const mid = r.w < cb.w - 8 && Math.abs((r.x - cb.x) - (cb.x + cb.w - r.x - r.w)) < 4;
      return [{t: 'p', tag: 'p', part: part(el), runs: [m], box: r,
               ps: {al: mid ? 'center' : 'left', lh: 0, fs: px(css(el).fontSize), ff: css(el).fontFamily, ti: 0, il: mid ? 0 : r1(r.x - ctx.left), ir: 0}}];
    }
    const kids = blockKids(el);
    const lines = beside(el, kids);
    if (lines) {  // a row with a look of its own (a dark band, a bordered strip) keeps it around its columns
      const fbg = own(el), fe = edges(el), fr = rect(el);
      const frame = fbg || fe ? {bg: fbg, b: fe, box: fr} : null;
      return lines.flatMap(line => {
        if (line.length === 1 && !frame) return block(line[0], ctx);
        const rs = line.map(rect), y = Math.min(...rs.map(r => r.y)), x = Math.min(...rs.map(r => r.x));
        return [{t: 'cols', part: part(el), box: {x, y, w: Math.max(...rs.map(r => r.x + r.w)) - x, h: Math.max(...rs.map(r => r.y + r.h)) - y},
                 il: r1((frame ? fr.x : x) - ctx.left), frame, cells: line.map(k => cellOf(k, ctx))}];
      });
    }
    const bg = own(el), e = edges(el), p = pads(el), leaf = !kids.length;
    const tall = rect(el).h > 0.6 * ctx.H;
    if (!tall && ((e && Object.keys(e).length >= 3) || (bg && (!leaf || Math.max(...p) >= 6)))) {
      const r = rect(el);
      return [{t: 'box', part: part(el), il: r1(r.x - ctx.left), w: r1(r.w), ...cellOf(el, ctx)}];
    }
    const inside = leaf ? [paraOf(el, ctx)].filter(Boolean) : flow(el, ctx);
    if (leaf && bg && inside[0]) inside[0].ps.bg = bg;
    if (e) {  // a rule on one side passes to the paragraphs: a bar down the left, a line under the last
      const ps = inside.filter(b => b.t === 'p');
      const put = (b, k, pad) => { b.ps.b = b.ps.b || {}; b.ps.b[k] = {...e[k], p: pad}; };
      if (ps.length) {
        if (e.l) ps.forEach(b => put(b, 'l', p[3]));
        if (e.r) ps.forEach(b => put(b, 'r', p[1]));
        if (e.t) put(ps[0], 't', p[0]);
        if (e.b) put(ps[ps.length - 1], 'b', p[2]);
      }
    }
    return inside;
  }
  let lists = 0;
  function list(el, ctx) {
    const out = [], id = ++lists, level = ctx.level || 0;
    let n = T(el) === 'OL' ? (el.start || 1) : 1;
    for (const li of el.children) {
      if (SKIP.has(T(li)) || !shown(li)) continue;
      const sub = {...ctx, level: level + 1};
      const inside = blockKids(li).length ? flow(li, sub) : [paraOf(li, sub)].filter(Boolean);
      const first = inside.find(b => b.t === 'p');
      const type = css(li).listStyleType;
      if (first && !first.li && css(li).display === 'list-item' && type !== 'none') first.li = {type, level, list: id, n};
      if (T(li) === 'LI') n++;
      out.push(...inside);
    }
    return out;
  }
  function table(el, ctx) {
    const rows = [], te = edges(el), collapse = css(el).borderCollapse === 'collapse';
    for (const tr of el.rows) {
      if (!shown(tr)) continue;
      const cells = [];
      for (const td of tr.cells) {
        if (!shown(td)) continue;
        const cb = inner(td), sub = {...ctx, left: cb.x, right: cb.x + cb.w, level: 0};
        const inside = blockKids(td).length ? flow(td, sub) : [paraOf(td, sub)].filter(Boolean);
        const b = {};
        for (const s of SIDES) {
          const e = edge(td, s) || (collapse && (s === 'Top' || s === 'Bottom') ? edge(tr, s) : null);
          if (e) b[s[0].toLowerCase()] = e;
        }
        cells.push({cs: td.colSpan || 1, rs: td.rowSpan || 1, th: T(td) === 'TH' ? 1 : 0, box: rect(td), b,
                    bg: far(under(td), under(el.parentElement)) ? hex(under(td)) : null, pad: pads(td),
                    va: css(td).verticalAlign, ws: css(td).whiteSpace, flow: gaps(inside, cb)});
      }
      if (cells.length) rows.push({h: r1(rect(tr).h), head: T(tr.parentElement) === 'THEAD' ? 1 : 0, cells});
    }
    if (te && collapse && rows.length) {  // the table's own outer border, drawn on the cells at its edges
      const put = (c, k) => { if (te[k] && !c.b[k]) c.b[k] = te[k]; };
      rows[0].cells.forEach(c => put(c, 't'));
      rows[rows.length - 1].cells.forEach(c => put(c, 'b'));
      rows.forEach(r => { put(r.cells[0], 'l'); put(r.cells[r.cells.length - 1], 'r'); });
    }
    rows.forEach(r => r.cells.forEach(c => { if (!Object.keys(c.b).length) c.b = null; }));
    let cols = null;
    for (const r of rows) if (r.cells.every(c => c.cs === 1) && (!cols || r.cells.length > cols.length)) cols = r.cells.map(c => r1(c.box.w));
    const r = rect(el);
    return {t: 'table', part: part(el), box: r, il: r1(r.x - ctx.left), w: r1(r.w), cols, rows};
  }

  // ---------------------------------------------------------------- slides: everything on each, where it sits
  function slides() {
    const marked = [...document.querySelectorAll('.slide, .deck-page, .reveal .slides > section')];
    const list = marked.filter(e => !marked.some(o => o !== e && o.contains(e)) && shown(e));
    return list.length ? list.map(slide) : null;
  }
  function slide(S) {
    const R = rect(S), items = [];
    const rel = b => ({x: r1(b.x - R.x), y: r1(b.y - R.y), w: r1(b.w), h: r1(b.h)});
    const ctxOf = el => { const cb = inner(el); return {left: cb.x, right: cb.x + cb.w, H: 1e9, level: 0, loose: []}; };
    function visit(el) {
      const t = T(el), c = css(el);
      const bg = own(el), e = edges(el);
      if ((bg || e) && el !== S) items.push({k: 'box', ...rel(rect(el)), bg, b: e, rad: r1(px(c.borderTopLeftRadius))});
      const url = ((c.backgroundImage || '').match(/url\(["']?([^"')]+)/) || [])[1];
      if (url && el !== S) items.push({k: 'img', ...rel(rect(el)), src: url, alt: 'background', cover: 1});
      if (MEDIA.has(t)) { const m = media(el); items.push({k: 'img', ...rel(rect(el)), m}); return; }
      if (t === 'HR') { items.push({k: 'line', ...rel(rect(el)), e: edge(el, 'Top') || edge(el, 'Bottom')}); return; }
      if (t === 'TABLE') { items.push({k: 'table', ...rel(rect(el)), table: table(el, ctxOf(el))}); return; }
      if (t === 'UL' || t === 'OL') {  // the box starts where the markers hang, so the bullets fit inside it
        const r = rect(el), tb = textOf(el);
        const ps = list(el, {left: r.x, right: r.x + r.w, H: 1e9, level: 0, loose: []});
        if (ps.length) items.push({k: 'text', ...rel({x: r.x, y: tb.y, w: r.w, h: tb.h}), ps: gaps(ps, inner(el))});
        return;
      }
      if (!blockKids(el).length) {
        const p = paraOf(el, ctxOf(el));
        if (p) items.push({k: 'text', ...rel(textOf(el)), ps: [p]});
        return;
      }
      walk(el);
    }
    function walk(el) {
      let group = [];
      const flush = () => {
        if (group.some(n => n.nodeType === 1 || n.data.trim())) {
          const p = para(group, el), cb = inner(el), tb = span(group);
          if (p) { p.ps.il = 0; p.ps.ir = 0; items.push({k: 'text', ...rel({x: cb.x, y: tb.y, w: cb.w, h: tb.h}), ps: [p]}); }
        }
        group = [];
      };
      for (const n of el.childNodes) {
        if (n.nodeType === 3) { group.push(n); continue; }
        if (n.nodeType !== 1 || SKIP.has(T(n)) || !shown(n)) continue;
        if (inlineish(n)) { group.push(n); continue; }
        flush();
        visit(n);
      }
      flush();
    }
    const c = css(S), url = ((c.backgroundImage || '').match(/url\(["']?([^"')]+)/) || [])[1];
    if (blockKids(S).length) walk(S); else visit(S);
    return {part: part(S), w: r1(R.w), h: r1(R.h), bg: hex(under(S)), bgimg: url || null, items};
  }

  // ---------------------------------------------------------------- images, made small enough to travel
  async function encode(m, el) {
    try {
      let src = el;
      const t = T(el);
      if (t === 'IMG') { await el.decode().catch(() => {}); if (!el.naturalWidth) return; }
      else if (t === 'SVG') {
        const s = el.cloneNode(true);
        s.setAttribute('xmlns', 'http://www.w3.org/2000/svg'); s.setAttribute('width', m.w); s.setAttribute('height', m.h);
        s.style.color = css(el).color;
        src = new Image();
        src.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(new XMLSerializer().serializeToString(s));
        await src.decode();
      } else if (t !== 'CANVAS') return;
      for (const [scale, q] of [[2, 0.82], [1.5, 0.8], [1, 0.75], [1, 0.6], [0.75, 0.6]]) {
        const c = document.createElement('canvas');
        c.width = Math.max(1, Math.round(m.w * scale)); c.height = Math.max(1, Math.round(m.h * scale));
        const g = c.getContext('2d');
        g.drawImage(src, 0, 0, c.width, c.height);
        const a = g.getImageData(0, 0, c.width, c.height).data;
        let clear = false;
        for (let i = 3; i < a.length; i += 4) if (a[i] < 250) { clear = true; break; }
        const url = clear ? c.toDataURL('image/png') : c.toDataURL('image/jpeg', q);
        m.data = url; m.bytes = Math.round((url.length - url.indexOf(',') - 1) * 3 / 4);
        if (m.bytes <= TARGET) break;
      }
    } catch (e) { m.err = String((e && e.message) || e).slice(0, 80); }
  }

  // ---------------------------------------------------------------- which of the fonts the page names this machine really has
  function fonts(json) {  // a font is there when text set in it measures differently from the fallbacks alone
    const names = new Set();
    for (const m of json.matchAll(/"(?:f|ff)":"((?:[^"\\]|\\.)*)"/g))
      for (const n of JSON.parse(`"${m[1]}"`).split(',')) names.add(n.trim().replace(/^["']|["']$/g, ''));
    const probe = 'mmmmmmmmmmlli1WQ@#&gÁő';
    return [...names].filter(n => n && !/^(-apple-system|blinkmacsystemfont|system-ui|ui-[a-z-]+|sans-serif|serif|monospace|cursive|fantasy|math|emoji|inherit|initial)$/i.test(n))
      .filter(n => ['monospace', 'serif', 'sans-serif'].some(g => {
        cx.font = `72px ${g}`; const a = cx.measureText(probe).width;
        cx.font = `72px "${n.replace(/"/g, '')}", ${g}`; return cx.measureText(probe).width !== a;
      }));
  }

  // ---------------------------------------------------------------- the page: the column the text sits in, and what's around it
  function root() {  // down through wrappers that hold everything (a sheet on a desk, a main column) to the column itself
    const H = document.documentElement.scrollHeight;
    let el = document.body;
    for (let i = 0; i < 12; i++) {
      const kids = blockKids(el).filter(k => k.textContent.trim() || k.querySelector('img,svg,canvas,video'));
      if (kids.length !== 1 || [...el.childNodes].some(n => n.nodeType === 3 && n.data.trim())) break;
      const k = kids[0];
      if (['TABLE', 'UL', 'OL', 'PRE'].includes(T(k)) || !blockKids(k).length || rect(k).h < 0.5 * H || beside(k, blockKids(k))) break;
      el = k;
    }
    return el;
  }

  (async () => {
    const R = root(), cb = inner(R), ctx = {left: cb.x, right: cb.x + cb.w, H: document.documentElement.scrollHeight, level: 0, loose: []};
    const look = {v: 1, page: {bg: hex(under(R)), w: r1(cb.w), pad: pads(R), sheet: R !== document.body && !!own(R), desk: hex(under(document.body))},
                  flow: gaps(flow(R, ctx), cb), slides: slides(), loose: ctx.loose.filter(Boolean)};
    await Promise.all(images.map(([m, el]) => encode(m, el)));
    look.have = fonts(JSON.stringify(look));
    const s = document.createElement('script');
    s.type = 'application/json'; s.id = 'prep-look';
    s.textContent = JSON.stringify(look).replace(/</g, '\\u003c');
    document.body.appendChild(s);
  })();
})();
