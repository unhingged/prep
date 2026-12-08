// prep as an MCP App (MCP Apps 2026-01-26): JSON-RPC 2.0 with the host over postMessage. The tool result
// carries the tagged document; the view mounts it in place of this shell and starts the same review layer
// as the browser window, with marks going back through the server's app-only tools.
(() => {
  'use strict';
  const VERSION = '2026-01-26';
  const HEIGHT = 760; // inline in the chat; the document scrolls inside, and full screen is one click away
  let next = 1, started = false;
  const waiting = new Map();
  const post = (m) => window.parent.postMessage(m, '*');
  const request = (method, params) => new Promise((resolve, reject) => {
    const id = next++;
    waiting.set(id, { resolve, reject });
    post({ jsonrpc: '2.0', id, method, params: params || {} });
  });
  const notify = (method, params) => post({ jsonrpc: '2.0', method, params: params || {} });
  const say = (t) => { const m = document.getElementById('prep-msg'); if (m) m.textContent = t; };
  const textOf = (r) => ((r && r.content) || []).filter((c) => c.type === 'text').map((c) => c.text).join('\n');
  const size = () => notify('ui/notifications/size-changed', { width: document.documentElement.clientWidth, height: HEIGHT });

  async function call(name, args) {
    const r = await request('tools/call', { name, arguments: args });
    if (r && r.isError) throw new Error(textOf(r) || 'prep could not save it.');
    return r;
  }

  // The document is data: none of its own scripts, frames or inline handlers come along.
  function mount(html) {
    const doc = new DOMParser().parseFromString(html, 'text/html');
    doc.querySelectorAll('script, iframe, frame, object, embed, base, meta[http-equiv]').forEach((n) => n.remove());
    doc.querySelectorAll('*').forEach((el) => {
      for (const a of [...el.attributes]) if (/^on/i.test(a.name) || /^\s*javascript:/i.test(a.value)) el.removeAttribute(a.name);
    });
    for (const a of [...doc.documentElement.attributes]) document.documentElement.setAttribute(a.name, a.value);
    document.head.replaceWith(document.adoptNode(doc.head));
    document.body.replaceWith(document.adoptNode(doc.body));
  }

  function start(sc) {
    if (started) return;
    started = true;
    const data = sc.data;
    mount(sc.html);
    const tag = `[prep session ${data.session}]`;
    window.__prepData = data;
    window.__prepTransport = {
      answer: (ans) => call('prep_submit', { session: data.session, answer: ans }),
      draft: (d) => { call('prep_draft', { session: data.session, draft: d }).catch(() => {}); },
      closed: () => {},
      sent: ({ finish, abandon, summary }) => request('ui/message', { role: 'user', content: { type: 'text', text: abandon
        ? `I've stopped the review of “${data.title}” without changes. ${tag}`
        : finish ? `I've finished reviewing “${data.title}” (round ${data.round}). ${summary} ${tag}`
          : `I've sent my review of “${data.title}” (round ${data.round}). ${summary} ${tag}` } }).catch(() => {}),
      leave: () => false,
      doneText: 'Claude picks it up in the chat.',
      fullscreen: () => request('ui/request-display-mode', { mode: 'fullscreen' })
        .then(() => setTimeout(() => window.__prepReveal && window.__prepReveal(), 150)).catch(() => {}),
    };
    window.__prepStart();
    size();
  }

  addEventListener('message', (e) => {
    if (e.source !== window.parent) return;
    const m = e.data;
    if (!m || m.jsonrpc !== '2.0') return;
    if (m.id !== undefined && !m.method) {
      const w = waiting.get(m.id);
      if (!w) return;
      waiting.delete(m.id);
      if (m.error) w.reject(new Error(m.error.message || 'The host refused it.')); else w.resolve(m.result);
      return;
    }
    switch (m.method) {
      case 'ui/notifications/tool-input': say('Opening the document…'); break;
      case 'ui/notifications/tool-result': {
        const p = m.params || {};
        if (p.structuredContent && p.structuredContent.html) start(p.structuredContent);
        else say(textOf(p) || 'There is nothing to show.');
        break;
      }
      case 'ui/notifications/tool-cancelled': if (!started) say('Cancelled.'); break;
      case 'ui/resource-teardown':
        if (window.__prepFlush) window.__prepFlush();
        post({ jsonrpc: '2.0', id: m.id, result: {} });
        break;
      case 'ping': post({ jsonrpc: '2.0', id: m.id, result: {} }); break;
      default:
        if (m.id !== undefined) post({ jsonrpc: '2.0', id: m.id, error: { code: -32601, message: `Unknown method ${m.method}` } });
    }
  });

  request('ui/initialize', { protocolVersion: VERSION, appInfo: { name: 'prep', version: '0.1.0' },
    appCapabilities: { availableDisplayModes: ['inline', 'fullscreen'] } })
    .then(() => { notify('ui/notifications/initialized'); size(); })
    .catch(() => say('This host could not start the view.'));
})();
