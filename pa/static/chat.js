/* Agent Chat front-end. No framework, no external scripts, separate from the office (app.js).
   Sending goes through the normal API (so it works even while the live connection is down); everything new
   arrives over /ws/chat/{id}. All text from people is put on the page as text, never as HTML. */
'use strict';
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var SVGNS = 'http://www.w3.org/2000/svg';
  var STATUS = { on_duty: 'On duty', working: 'Working', warning: 'Needs attention', alert: 'Problem', off: 'Joining soon' };
  var POLL_MS = 10000, PING_MS = 25000, TYPING_MS = 6000;
  var MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  var DAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];

  var S = {
    me: null, agents: [], byId: {}, convs: [], filter: 'all', query: '', results: null,
    room: null,        // the open conversation, see enter()
    drafts: {}, typing: {}, panel: null,
    ai: { ready: true, providers: [] }   // which AI is set up on the server
  };

  // ------------------------------------------------------------------ small helpers
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }
  function icon(name, cls) {
    var s = document.createElementNS(SVGNS, 'svg'), u = document.createElementNS(SVGNS, 'use');
    if (cls) s.setAttribute('class', cls);
    s.setAttribute('aria-hidden', 'true');
    u.setAttribute('href', '#i-' + name);
    s.appendChild(u);
    return s;
  }
  function button(cls, onClick) { var b = el('button', cls); b.type = 'button'; b.addEventListener('click', onClick); return b; }
  function pref(key, value) {
    try {
      if (value === undefined) return localStorage.getItem('chat-' + key);
      localStorage.setItem('chat-' + key, value);
    } catch (e) { /* private window: settings last until it is closed */ }
    return null;
  }
  function pad(n) { return (n < 10 ? '0' : '') + n; }
  function clock(ms) { var d = new Date(ms); return (d.getHours() % 12 || 12) + ':' + pad(d.getMinutes()) + (d.getHours() < 12 ? ' am' : ' pm'); }
  function daysAgo(ms) {
    var a = new Date(), b = new Date(ms);
    return Math.round((new Date(a.getFullYear(), a.getMonth(), a.getDate()) - new Date(b.getFullYear(), b.getMonth(), b.getDate())) / 864e5);
  }
  function fullDate(ms) { var d = new Date(ms); return d.getDate() + ' ' + MONTHS[d.getMonth()] + ' ' + d.getFullYear(); }
  function dayName(ms) { var n = daysAgo(ms); return n <= 0 ? 'Today' : n === 1 ? 'Yesterday' : n < 7 ? DAYS[new Date(ms).getDay()] : fullDate(ms); }
  function shortTime(ms) {
    var n = daysAgo(ms), d = new Date(ms);
    return n <= 0 ? clock(ms) : n < 7 ? dayName(ms) : pad(d.getDate()) + '/' + pad(d.getMonth() + 1) + '/' + String(d.getFullYear()).slice(2);
  }
  function newId() {
    var a = new Uint8Array(16); crypto.getRandomValues(a);
    return Array.from(a, function (b) { return ('0' + b.toString(16)).slice(-2); }).join('');
  }
  var toastTimer;
  function toast(text) {
    $('toast').textContent = text; $('toast').hidden = false;
    clearTimeout(toastTimer); toastTimer = setTimeout(function () { $('toast').hidden = true; }, 4000);
  }
  function complain(err) { toast(err.message); }

  // ------------------------------------------------------------------ API
  function toLogin() { location.replace('/'); }
  function api(path, method, body) {
    var init = { method: method || 'GET', credentials: 'same-origin' };
    if (body) { init.headers = { 'Content-Type': 'application/json' }; init.body = JSON.stringify(body); }
    return fetch(path, init).then(function (res) {
      if (res.status === 401 || res.status === 403) { toLogin(); return new Promise(function () {}); }
      return res.json().catch(function () { return null; }).then(function (data) {
        if (res.ok) return data;
        var err = new Error(data && typeof data.detail === 'string' ? data.detail : 'Server error (' + res.status + '). Please try again.');
        err.status = res.status;
        throw err;
      });
    }, function () { throw new Error('Couldn’t connect to the server. Please check your internet.'); });
  }
  function convPath(id, rest) { return '/api/chat/conversations' + (id ? '/' + id : '') + (rest || ''); }

  // ------------------------------------------------------------------ names and faces
  function avatar(agent, size, dot) {
    var box = el('div', 'av' + (size ? ' ' + size : ''));
    if (agent.color) box.style.setProperty('--c', agent.color);
    if (agent.avatar) { var im = el('img'); im.src = agent.avatar; im.alt = ''; box.append(im); }
    else box.textContent = initials(agent.name);
    if (dot) box.append(el('span', 'dot ' + agent.status));
    return box;
  }
  function initials(name) {
    var words = name.trim().split(/\s+/);
    return (words.length > 1 ? words[0][0] + words[words.length - 1][0] : name.slice(0, 2)).toUpperCase();
  }
  function iconAvatar(name, size) { var box = el('div', 'av' + (size ? ' ' + size : '')); box.append(icon(name)); return box; }
  function peer(conv) { return conv.type === 'direct' ? S.byId[conv.agent_ids[0]] : null; }
  function convName(conv) { return conv.type === 'group' ? conv.title : peer(conv).name; }
  function convAvatar(conv, size, dot) { return conv.type === 'group' ? iconAvatar('group', size) : avatar(peer(conv), size, dot); }
  function people(ids) { return ids.map(function (id) { return S.byId[id]; }).filter(Boolean); }
  function typingText(conv) {
    var now = Date.now(), t = S.typing[conv.id] || {};
    var names = people(Object.keys(t).filter(function (id) { return t[id] > now; })).map(function (a) { return a.name; });
    if (!names.length) return '';
    return conv.type === 'direct' ? 'typing…' : names.join(', ') + (names.length > 1 ? ' are' : ' is') + ' typing…';
  }
  function tick(m) {
    if (m.failed) return null;
    var kind = m.pending ? 'wait' : m.status === 'sent' ? 'tick' : 'ticks';
    var s = icon(kind, 'tick' + (m.status === 'read' ? ' read' : ''));
    s.removeAttribute('aria-hidden'); s.setAttribute('role', 'img');
    s.setAttribute('aria-label', m.pending ? 'Sending' : { sent: 'Sent', delivered: 'Delivered', read: 'Read' }[m.status]);
    return s;
  }

  // ------------------------------------------------------------------ left column
  function row(open, face, name, time, sub, unread, onClick) {
    var b = button('row' + (open ? ' open' : '') + (unread ? ' unread' : ''), onClick);
    var main = el('div', 'row-main'), top = el('div', 'row-line'), low = el('div', 'row-line');
    top.append(typeof name === 'string' ? el('span', 'row-name', name) : name);
    if (time) top.append(el('span', 'row-time', time));
    low.append(sub);
    if (unread) { var n = el('span', 'badge', unread > 99 ? '99+' : unread); n.setAttribute('aria-label', unread + ' unread'); low.append(n); }
    main.append(top, low);
    b.append(face, main);
    if (open) b.setAttribute('aria-current', 'true');
    return b;
  }
  function sub(text, cls) { return el('span', 'row-sub' + (cls ? ' ' + cls : ''), text); }

  function convRow(c) {
    var m = c.last_message, line = typingText(c), s;
    if (line) s = sub(line, 'typing');
    else if (!m) s = sub(people(c.agent_ids).map(function (a) { return a.name; }).join(', '));
    else {
      s = sub('');
      if (m.agent_id === null) { s.append(tick(m)); if (c.type === 'group') s.append('You: '); }
      else if (c.type === 'group' && S.byId[m.agent_id]) s.append(S.byId[m.agent_id].name + ': ');
      s.append((m.agent_id ? m.body.replace(/\*\*|`/g, '') : m.body).replace(/\s+/g, ' ').slice(0, 160));
    }
    return row(isOpen(c), convAvatar(c, '', true), convName(c), shortTime(c.last_message_at || c.created_at), s, c.unread,
      function () { go(c.id); });
  }
  function agentRow(a, onClick, open) {
    return row(open, avatar(a, '', true), a.name, '', sub(a.role + ' · ' + (a.active ? a.status_text || STATUS[a.status] : 'Joining soon')), 0, onClick);
  }
  function isOpen(c) { return !!S.room && S.room.conv.id === c.id; }
  function directWith(id) { return S.convs.find(function (c) { return c.type === 'direct' && c.agent_ids[0] === id; }); }
  function openAgent(id) {
    var known = directWith(id);
    if (known) { go(known.id); return Promise.resolve(); }
    return api(convPath(), 'POST', { type: 'direct', agent_id: id }).then(function (c) { putConv(c); go(c.id); }).catch(complain);
  }

  var listShown = '';
  function renderList() {
    var q = S.query.toLowerCase(), box = $('list'), nodes = [];
    var hit = function (text) { return text.toLowerCase().indexOf(q) >= 0; };
    // a direct chat with nothing in it yet is shown as the person, further down
    var convs = S.convs.filter(function (c) { return c.type === 'group' || c.last_message; });
    var seen = {};
    convs.forEach(function (c) { if (c.type === 'direct') seen[c.agent_ids[0]] = true; });
    var rest = S.agents.filter(function (a) { return !seen[a.id]; });
    if (q) {
      convs = convs.filter(function (c) { return hit(convName(c)) || (c.type === 'direct' ? hit(peer(c).role + ' ' + peer(c).department.name) : people(c.agent_ids).some(function (a) { return hit(a.name); })); });
      rest = rest.filter(function (a) { return hit(a.name + ' ' + a.role + ' ' + a.department.name); });
    }
    if (S.filter === 'unread') { convs = convs.filter(function (c) { return c.unread || isOpen(c) && S.room.fresh; }); rest = []; }
    if (S.filter === 'groups') { convs = convs.filter(function (c) { return c.type === 'group'; }); rest = []; }
    // draw again only when something on it changed, so nothing jumps under the pointer
    var now = JSON.stringify([convs, rest, S.query, S.results, S.filter, S.room && S.room.conv.id, convs.map(typingText), new Date().getDate(),
      convs.map(function (c) { return c.type === 'direct' && peer(c).status; })]);
    if (now === listShown) return;
    listShown = now;

    if (q && convs.length + rest.length) nodes.push(el('h3', '', 'Chats'));
    convs.forEach(function (c) { nodes.push(convRow(c)); });
    if (rest.length && convs.length && !q) nodes.push(el('h3', '', 'Your team'));
    rest.forEach(function (a) { var d = directWith(a.id); nodes.push(agentRow(a, function () { openAgent(a.id); }, d && isOpen(d))); });
    if (q && S.results && S.results.length) {
      nodes.push(el('h3', '', 'Messages'));
      S.results.forEach(function (m) {
        var c = S.convs.find(function (x) { return x.id === m.conversation_id; });
        if (c) nodes.push(resultRow(m, convAvatar(c), convName(c)));
      });
    }
    if (!nodes.length) {
      nodes.push(el('p', 'none', q ? (S.results ? 'Nothing found for “' + S.query + '”.' : 'Searching…')
        : S.filter === 'unread' ? 'No unread messages.' : 'No groups yet. Create one with the group button above.'));
    }
    var focused = Array.prototype.indexOf.call(box.children, document.activeElement), top = box.scrollTop;
    box.replaceChildren.apply(box, nodes);
    box.scrollTop = top;
    if (focused >= 0 && nodes[focused] && nodes[focused].focus) nodes[focused].focus({ preventScroll: true });
  }
  function resultRow(m, face, name) {
    var s = sub(''), at = m.body.toLowerCase().indexOf(S.findText.toLowerCase());
    var from = Math.max(0, at - 24);
    s.append((from ? '…' : ''));
    marked(s, m.body.slice(from, from + 160).replace(/\s+/g, ' '), S.findText);
    return row(false, face, name, shortTime(m.created_at), s, 0, function () { go(m.conversation_id, m.id); });
  }
  function marked(parent, text, term) {
    var low = text.toLowerCase(), t = (term || '').toLowerCase(), i = 0, at;
    if (low.length !== text.length) t = '';   // some letters change length in lower case
    while (t && (at = low.indexOf(t, i)) >= 0) { parent.append(text.slice(i, at), el('mark', '', text.slice(at, at + t.length))); i = at + t.length; }
    parent.append(text.slice(i));
  }
  function finder(show) {   // waits for a pause in the typing, and drops answers that come too late
    var timer, turn = 0;
    return function (text, convId) {
      var mine = ++turn;
      clearTimeout(timer);
      if (!text) { show(null, text); return; }
      timer = setTimeout(function () {
        api('/api/chat/search?q=' + encodeURIComponent(text) + (convId ? '&conversation_id=' + convId : '')).then(function (r) {
          if (mine === turn) show(r, text);
        }, function (err) { if (mine === turn) { show([], text); complain(err); } });
      }, 220);
    };
  }
  var findAll = finder(function (r, text) { S.results = r; S.findText = text; renderList(); });

  function putConv(c) {
    S.convs = S.convs.filter(function (x) { return x.id !== c.id; });
    S.convs.push(c);
    sortConvs();
  }
  function sortConvs() { S.convs.sort(function (a, b) { return (b.last_message_at || b.created_at) - (a.last_message_at || a.created_at) || b.id - a.id; }); }
  function setTeam(agents) { S.agents = agents; S.byId = {}; agents.forEach(function (a) { S.byId[a.id] = a; }); }

  var polling = false;
  function poll() {   // agents' live status, and news from conversations that aren't open
    if (polling || document.hidden) return;
    polling = true;
    Promise.all([api('/api/chat/agents'), api(convPath()), api('/api/chat/ai')]).then(function (r) {
      setTeam(r[0]);
      S.convs = r[1]; S.ai = r[2];
      var room = S.room, now = room && S.convs.find(isOpen);
      if (now) {
        room.conv = now;
        if (now.last_message && now.last_message.id > room.synced) catchUp(room);   // the live connection missed it
        renderHead(); renderTail(room);
        if (S.panel === 'info') renderInfo();
      }
      renderList();
    }).catch(function () {}).then(function () { polling = false; });
  }

  // ------------------------------------------------------------------ opening a conversation
  // The address (#12) says which conversation is open, so reload and the back button work.
  var jumpTo = null;
  function go(id, messageId) {
    jumpTo = messageId || null;
    if (location.hash === '#' + id) enter(id); else location.hash = id;
  }
  function route() {
    var id = Number(location.hash.slice(1));
    if (id && S.convs.some(function (c) { return c.id === id; })) enter(id);
    else { leave(); renderList(); }
  }
  function leave() {
    var room = S.room;
    if (room) { S.drafts[room.conv.id] = $('text').value; room.closed = true; dropSocket(room); }
    S.room = null;
    showPanel(null);
    $('room').hidden = true; $('empty').hidden = false; $('offline').hidden = true;
    $('app').dataset.view = 'list';
    document.title = 'Agent Chat';
  }
  function enter(id) {
    var target = jumpTo; jumpTo = null;
    if (S.room && S.room.conv.id === id) { $('app').dataset.view = 'room'; if (target) reveal(S.room, target); return; }
    var panel = S.panel === 'info' && matchMedia('(min-width: 1101px)').matches ? 'info' : null;
    leave();
    var conv = S.convs.find(function (c) { return c.id === id; });
    // synced: every message up to this id is here for certain. messages: what the page has, by id.
    var room = S.room = { conv: conv, messages: new Map(), pending: [], synced: 0, more: false, loaded: false,
      fresh: conv.unread, freshFrom: 0, below: 0, tries: 0, readTo: 0,
      tasks: new Map(),   // engineering tasks that were started here, by id
      writing: {} };   // answers that are being written now: agent id -> text so far
    $('empty').hidden = true; $('room').hidden = false;
    $('app').dataset.view = 'room';
    document.title = convName(conv) + ' · Agent Chat';
    $('messages').replaceChildren();
    $('text').value = S.drafts[id] || '';
    fitText(); renderHead(); renderList(); showPanel(panel);
    if (matchMedia('(pointer: fine)').matches) $('text').focus();
    loadTasks(room);
    load(room).then(function () { if (!room.closed && target) return reveal(room, target); }).catch(complain);
    connect(room);
  }
  function add(room, list) { list.forEach(function (m) { room.messages.set(m.id, m); settle(room, m); }); }
  function settle(room, m) { if (m.client_id) room.pending = room.pending.filter(function (p) { return p.client_id !== m.client_id; }); }
  function ordered(room) { return Array.from(room.messages.values()).sort(function (a, b) { return a.id - b.id; }); }

  function load(room) {
    return api(convPath(room.conv.id, '/messages')).then(function (r) {
      if (room.closed) return;
      add(room, r.messages);
      room.more = r.more; room.loaded = true;
      if (r.messages.length) room.synced = Math.max(room.synced, r.messages[r.messages.length - 1].id);
      if (room.fresh) {
        var theirs = r.messages.filter(function (m) { return m.agent_id; });
        room.freshFrom = theirs.length ? theirs[Math.max(0, theirs.length - room.fresh)].id : 0;
      }
      renderMessages(room, 'bottom');
      markRead(room);
      if (room.live) catchUp(room);   // something may have come in between the page and the live connection
    });
  }
  function loadOlder(room) {
    if (!room.more || room.loadingOlder || !room.messages.size) return Promise.resolve();
    room.loadingOlder = true;
    return api(convPath(room.conv.id, '/messages?before=' + ordered(room)[0].id)).then(function (r) {
      if (room.closed) return;
      add(room, r.messages); room.more = r.more;
      renderMessages(room, 'keep');
    }).then(function () { room.loadingOlder = false; }, function (err) { room.loadingOlder = false; throw err; });
  }
  function catchUp(room) {   // after a break: first everything newer, then the last page again for its ticks
    if (room.catching || !room.loaded) return Promise.resolve();
    room.catching = true;
    var step = function () {
      return api(convPath(room.conv.id, '/messages?limit=200&after=' + room.synced)).then(function (r) {
        if (room.closed) return;
        add(room, r.messages);
        if (r.messages.length) room.synced = r.messages[r.messages.length - 1].id;
        if (r.more) return step();
        return api(convPath(room.conv.id, '/messages')).then(function (last) {
          if (room.closed) return;
          add(room, last.messages); renderMessages(room, 'follow'); markRead(room);
        });
      });
    };
    return step().catch(function () {}).then(function () { room.catching = false; });
  }
  function reveal(room, messageId) {   // a search result: go back as far as needed, then show it
    if (room.closed) return;
    if (!room.messages.has(messageId) && room.more) return loadOlder(room).then(function () { return reveal(room, messageId); });
    var node = $('messages').querySelector('[data-id="' + messageId + '"]');
    if (!node) return;
    node.scrollIntoView({ block: 'center' });
    node.classList.remove('found'); void node.offsetWidth; node.classList.add('found');
  }

  // ------------------------------------------------------------------ live connection
  function connect(room) {
    if (room.closed || room.socket) return;
    clearTimeout(room.retry);
    room.socket = 'asking';
    api('/api/chat/ws-ticket', 'POST').then(function (t) {
      if (room.closed) return;
      var base = t.base || location.origin.replace(/^http/, 'ws');
      var ws = room.socket = new WebSocket(base + '/ws/chat/' + room.conv.id + '?ticket=' + encodeURIComponent(t.ticket));
      ws.onmessage = function (e) { if (!room.closed) receive(room, JSON.parse(e.data)); };
      ws.onclose = function () { if (room.socket === ws) lost(room); };
    }).catch(function () { lost(room); });
  }
  function lost(room) {
    clearInterval(room.ping);
    room.socket = null; room.live = false;
    if (room.closed) return;
    // a turned-away ticket is handled here too: asking for the next one leads to the login if need be
    var wait = Math.min(30000, 1000 * Math.pow(2, room.tries++)) * (0.7 + Math.random() * 0.6);
    room.retry = setTimeout(function () { connect(room); }, wait);
    if (room.tries > 1) $('offline').hidden = false;
  }
  function dropSocket(room) {
    clearInterval(room.ping); clearTimeout(room.retry);
    var ws = room.socket;
    room.socket = null; room.live = false;
    if (ws && ws.close) { ws.onclose = null; ws.close(); }
  }
  function tell(room, event) { if (room && room.live && room.socket.readyState === 1) room.socket.send(JSON.stringify(event)); }

  function receive(room, e) {
    if (e.type === 'ready') {
      room.tries = 0; room.writing = {};   // whatever is still being written comes again at once
      $('offline').hidden = true;
      room.ping = setInterval(function () {
        if (Date.now() - room.heard > PING_MS * 2.5) { dropSocket(room); lost(room); return; }   // silently dead
        tell(room, { type: 'ping' });
      }, PING_MS);
      room.live = true;
      catchUp(room); loadTasks(room);
    } else if (e.type === 'message') {
      var had = room.messages.has(e.message.id);
      add(room, [e.message]);
      if (e.message.agent_id) delete room.writing[e.message.agent_id];
      if (room.loaded && !room.catching) room.synced = Math.max(room.synced, e.message.id);
      if (!had && e.message.agent_id && !atBottom()) room.below++;
      noteLast(e.message);
      renderMessages(room, 'follow'); markRead(room);
    } else if (e.type === 'typing' && e.agent_id) {
      var t = S.typing[e.conversation_id] = S.typing[e.conversation_id] || {};
      if (e.typing) t[e.agent_id] = Date.now() + TYPING_MS; else delete t[e.agent_id];
      setTimeout(showTyping, TYPING_MS + 100); showTyping();
    } else if (e.type === 'draft') {
      if (e.text) room.writing[e.agent_id] = e.text; else delete room.writing[e.agent_id];
      renderTail(room);
    } else if (e.type === 'task') {
      showTask(room, e.task);
    } else if (e.type === 'problem') {
      room.conv.problem = e.problem; renderTail(room);
    } else if (e.type === 'status') {
      Object.keys(e.statuses).forEach(function (id) { var m = room.messages.get(Number(id)); if (m) { m.status = e.statuses[id]; if (m.id === (room.conv.last_message || {}).id) room.conv.last_message = m; } });
      renderMessages(room, 'follow'); renderList();
    } else if (e.type === 'read' && e.user_id === S.me.id) {
      room.readTo = Math.max(room.readTo, e.message_id || 0);
      if (!room.conv.last_message || room.readTo >= room.conv.last_message.id) { room.conv.unread = 0; renderList(); }
    } else if (e.type === 'conversation') {
      putConv(e.conversation); room.conv = e.conversation;
      renderHead(); renderList();
      if (S.panel === 'info') renderInfo();
    }
    room.heard = Date.now();
  }
  function showTyping() { renderHead(); renderList(); if (S.room) renderStop(S.room); }
  function noteLast(m) {
    var c = S.convs.find(function (x) { return x.id === m.conversation_id; });
    if (!c || (c.last_message && c.last_message.id > m.id)) return;
    if (m.agent_id && (!c.last_message || c.last_message.id < m.id)) c.unread++;
    c.last_message = m; c.last_message_at = m.created_at;
    sortConvs(); renderList();
  }
  function markRead(room) {
    if (room.closed || document.hidden || !document.hasFocus() || !atBottom()) return;
    var last = ordered(room).filter(function (m) { return m.agent_id; }).pop();
    if (!last || last.id <= room.readTo || !room.conv.unread) return;
    var before = room.readTo;
    room.readTo = last.id; room.conv.unread = 0; room.below = 0;
    renderList(); renderDown();
    api(convPath(room.conv.id, '/read'), 'POST', { message_id: last.id }).catch(function () { room.readTo = before; });
  }

  // ------------------------------------------------------------------ the conversation on screen
  function renderHead() {
    if (!S.room) return;
    var c = S.room.conv, who = $('who'), text = el('div'), line = typingText(c), a = peer(c);
    text.append(el('strong', '', convName(c)),
      el('span', line ? 'typing' : '', line || (a ? a.role + ' · ' + STATUS[a.status] : people(c.agent_ids).map(function (x) { return x.name; }).concat('You').join(', '))));
    who.replaceChildren(convAvatar(c, 's', true), text);
  }
  function styled(parent, text) {   // **bold** and `code`, as the models like to write; anything else stays as it is
    text.split(/(\*\*[^*\n]+\*\*|`[^`\n]+`)/).forEach(function (part, i) {
      if (i % 2) parent.append(part[0] === '`' ? el('code', '', part.slice(1, -1)) : el('strong', '', part.slice(2, -2)));
      else parent.append(part);
    });
  }
  function body(parent, m, group) {
    var names = group ? S.agents.filter(function (a) { return m.mentions.indexOf(a.id) >= 0; }).map(function (a) { return a.name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }) : [];
    var parts = m.body.split(new RegExp('(https?:\\/\\/[^\\s<>"]+' + (names.length ? '|@(?:' + names.join('|') + ')(?!\\w)' : '') + ')', 'gi'));
    parts.forEach(function (part, i) {
      if (i % 2 === 0) { if (m.agent_id) styled(parent, part); else parent.append(part); return; }
      if (part[0] === '@') { parent.append(el('span', 'at', part)); return; }
      var tail = (/[.,;:!?)\]]+$/.exec(part) || [''])[0], link = el('a', '', part.slice(0, part.length - tail.length));
      link.href = link.textContent; link.target = '_blank'; link.rel = 'noopener noreferrer';
      parent.append(link, tail);
    });
  }
  function atBottom() { var b = $('messages'); return b.scrollHeight - b.scrollTop - b.clientHeight < 60; }

  function renderMessages(room, scroll) {   // scroll: bottom / keep (older ones came in above) / follow (stay at the bottom if there)
    if (room !== S.room) return;
    var box = $('messages'), stick = scroll === 'bottom' || (scroll === 'follow' && atBottom());
    var fromEnd = box.scrollHeight - box.scrollTop, top = box.scrollTop;
    var c = room.conv, group = c.type === 'group', nodes = [], prev = null, day = '';
    if (room.loaded && !room.more) nodes.push(intro(c));
    ordered(room).concat(room.pending).forEach(function (m) {
      var today = dayName(m.created_at), own = !m.agent_id;
      if (today !== day) { var d = el('div', 'day'); d.append(el('span', '', today)); nodes.push(d); day = today; prev = null; }
      if (m.id && m.id === room.freshFrom) { nodes.push(el('div', 'fresh', room.fresh + (room.fresh > 1 ? ' unread messages' : ' unread message'))); prev = null; }
      var first = !prev || prev.agent_id !== m.agent_id || m.created_at - prev.created_at > 5 * 60000;
      var line = el('div', 'msg' + (own ? ' own' : '') + (first ? ' first' : '') + (group && !own && !first ? ' grouped' : ''));
      if (m.id) line.dataset.id = m.id;
      var bubble = el('div', 'bubble'), meta = el('span', 'meta', clock(m.created_at)), a = S.byId[m.agent_id];
      if (group && !own && first && a) {
        line.append(avatar(a, 'xs'));
        var s = el('span', 'sender', a.name); s.style.setProperty('--c', a.color); bubble.append(s);
      }
      body(bubble, m, group);
      if (own) { var t = tick(m); if (t) meta.append(t); }
      bubble.append(meta);
      if (m.failed) { var again = button('retry', function () { post(room, m); }); again.textContent = 'Not sent. Try again'; bubble.append(again); }
      line.append(bubble); nodes.push(line);
      prev = m;
      room.tasks.forEach(function (t) { if (own && m.id && t.message_id === m.id) { nodes.push(taskCard(t)); prev = null; } });
    });
    box.replaceChildren.apply(box, nodes.concat(tail(room)));
    renderStop(room);
    box.scrollTop = stick ? box.scrollHeight : scroll === 'keep' ? box.scrollHeight - fromEnd : top;
    renderDown();
  }
  // ------------------------------------------------------------------ Isha's engineering tasks, under the message that started them
  var TASK = { queued: ['Waiting', 'wait'], running: ['Working', 'wait'], waiting_approval: ['Your decision', 'wait'], completed: ['Done', 'good'], failed: ['Failed', 'bad'], cancelled: ['Cancelled', ''] };
  function loadTasks(room) {   // a server without the Engineering Agent doesn't know this address: then there are none
    fetch('/api/eng/tasks?conversation_id=' + room.conv.id, { credentials: 'same-origin' }).then(function (r) { return r.ok ? r.json() : []; }).then(function (all) {
      if (room.closed || !all.length) return;
      all.forEach(function (t) { room.tasks.set(t.id, t); });
      renderMessages(room, 'follow');
    }).catch(function () {});
  }
  function showTask(room, t) {
    var known = room.tasks.get(t.id);
    if (known && known.updated_at > t.updated_at) return;
    room.tasks.set(t.id, t);
    var old = $('messages').querySelector('[data-task="' + t.id + '"]'), stick = atBottom();
    if (!old) { renderMessages(room, 'follow'); return; }
    old.replaceWith(taskCard(t));
    if (stick) $('messages').scrollTop = $('messages').scrollHeight;
  }
  function taskCard(t) {
    var card = el('section', 'task'), head = el('header'), steps = el('ul', 'steps'), live = t.status === 'queued' || t.status === 'running', foot = el('div');
    card.dataset.task = t.id; card.setAttribute('aria-label', 'Task ' + t.id);
    head.append(el('strong', '', '#' + t.id + ' ' + t.title), el('span', 'pill ' + TASK[t.status][1], TASK[t.status][0]));
    var said = t.events.filter(function (e) { return e.kind !== 'plan'; });
    said.slice(live ? -7 : -3).forEach(function (e, i, all) { steps.append(el('li', live && i === all.length - 1 && e.kind === 'phase' ? 'now' : e.kind, e.text.slice(0, 200))); });
    var link = el('a', '', t.status === 'waiting_approval' ? 'Review and decide' : 'Details'); link.href = '/engineering#task-' + t.id; foot.append(link);
    if (live) { var stop = button('', function () { stop.disabled = true; api('/api/eng/tasks/' + t.id + '/cancel', 'POST').catch(complain); }); stop.textContent = 'Cancel'; foot.append(stop); }
    card.append(head, el('small', 'soft', t.project + (t.files ? ' · ' + t.files + (t.files === 1 ? ' file' : ' files') + ', +' + t.added + ' −' + t.removed : '')), steps, foot);
    return card;
  }
  function intro(c) {
    var a = peer(c), on = people(c.agent_ids).some(function (x) { return x.active; });
    return el('p', 'note', a && !a.active ? a.name + ' hasn’t joined yet. Your messages will wait for her.'
      : !on ? 'Nobody in this group has joined yet. Your messages will wait for them.'
      : c.type === 'group' ? 'The agent whose field it is answers. Use @name to ask someone directly.'
      : 'Messages with ' + a.name + '. Answers are written by AI and can contain mistakes.');
  }
  // below the messages: answers being written, and what went wrong
  function tail(room) {
    var c = room.conv, group = c.type === 'group', out = [];
    Object.keys(room.writing).forEach(function (id) {
      var a = S.byId[id], line = el('div', 'msg first tail'), bubble = el('div', 'bubble writing');
      if (!a) return;
      if (group) { line.append(avatar(a, 'xs')); var s = el('span', 'sender', a.name); s.style.setProperty('--c', a.color); bubble.append(s); }
      body(bubble, { body: room.writing[id], mentions: [], agent_id: id }, group);
      line.append(bubble); out.push(line);
    });
    var active = people(c.agent_ids).some(function (x) { return x.active; });
    var text = !S.ai.ready && active ? S.ai.message : c.problem;
    if (text && room.loaded) {
      var p = el('div', 'problem tail'); p.append(el('span', '', text));
      if (S.ai.ready) {
        var again = button('', function () { c.problem = null; renderTail(room); api(convPath(c.id, '/retry'), 'POST').catch(complain); });
        again.textContent = 'Try again'; p.append(again);
      }
      out.push(p);
    }
    return out;
  }
  function renderTail(room) {   // several times a second while an answer is written, so only this part is drawn again
    if (room !== S.room) return;
    var box = $('messages'), stick = atBottom(), nodes = tail(room);
    if (nodes.length || box.querySelector('.tail')) {
      var now = JSON.stringify([room.writing, room.conv.problem, S.ai.ready, S.ai.message]);
      if (now !== room.tailShown || !box.querySelector('.tail') !== !nodes.length) {
        room.tailShown = now;
        box.querySelectorAll('.tail').forEach(function (n) { n.remove(); });
        box.append.apply(box, nodes);
        if (stick) box.scrollTop = box.scrollHeight;
      }
    }
    renderStop(room); renderDown();
  }
  function renderStop(room) { $('btn-stop').hidden = !Object.keys(room.writing).length && !typingText(room.conv); }
  function renderDown() {
    var down = $('btn-down'), n = S.room ? S.room.below : 0;
    down.hidden = atBottom();
    down.lastElementChild.hidden = !n; down.lastElementChild.textContent = n || '';
  }

  // ------------------------------------------------------------------ writing
  function fitText() {
    var t = $('text');
    t.style.height = 'auto';
    t.style.height = Math.min(148, Math.max(44, t.scrollHeight + 2)) + 'px';
    $('btn-send').disabled = !t.value.trim();
  }
  function sendText(e) {
    if (e) e.preventDefault();
    var room = S.room, text = $('text').value.trim();
    if (!room || !text) return;
    var m = { client_id: newId(), body: text, created_at: Date.now(), agent_id: null, mentions: room.conv.type === 'group' ? mentioned(room.conv, text) : [], pending: true };
    room.pending.push(m);
    room.freshFrom = 0;
    $('text').value = ''; S.drafts[room.conv.id] = '';
    fitText(); closeMentions(); sayTyping(false);
    renderMessages(room, 'bottom');
    post(room, m);
    $('text').focus();
  }
  function post(room, m) {   // the same client_id each time: a second try is never saved twice
    m.failed = false; m.pending = true;
    renderMessages(room, 'follow');
    room.queue = (room.queue || Promise.resolve()).then(function () {   // one at a time keeps them in order
      return api(convPath(room.conv.id, '/messages'), 'POST', { body: m.body, client_id: m.client_id });
    }).then(function (saved) {
      if (!room.messages.has(saved.id)) add(room, [saved]); else settle(room, saved);
      noteLast(saved);
    }, function () { m.pending = false; m.failed = true; }).then(function () { renderMessages(room, 'follow'); });
  }
  function mentioned(conv, text) {
    return people(conv.agent_ids).filter(function (a) { return text.toLowerCase().indexOf('@' + a.name.toLowerCase()) >= 0; }).map(function (a) { return a.id; });
  }
  var typingSent = 0;
  function sayTyping(on) {
    if (on && Date.now() - typingSent < 3000) return;
    if (!on && !typingSent) return;
    typingSent = on ? Date.now() : 0;
    tell(S.room, { type: 'typing', typing: on });
  }

  // @name in a group
  var M = { list: [], at: 0, from: 0 };
  function findMention() {
    var t = $('text'), m = /(^|\s)@([^\s@]*)$/.exec(t.value.slice(0, t.selectionStart));
    if (!m || !S.room || S.room.conv.type !== 'group') { closeMentions(); return; }
    var q = m[2].toLowerCase();
    M.from = t.selectionStart - m[2].length - 1; M.at = 0;
    M.list = people(S.room.conv.agent_ids).filter(function (a) { return a.name.toLowerCase().indexOf(q) === 0; });
    showMentions();
  }
  function showMentions() {
    var box = $('mentions');
    box.hidden = !M.list.length;
    box.replaceChildren.apply(box, M.list.map(function (a, i) {
      var b = button('', function () { pickMention(i); }), text = el('span');
      b.setAttribute('role', 'option'); b.setAttribute('aria-selected', String(i === M.at));
      text.append(a.name + ' ', el('small', '', a.role));
      b.append(avatar(a, 'xs'), text);
      return b;
    }));
    if (box.children[M.at]) box.children[M.at].scrollIntoView({ block: 'nearest' });
  }
  function pickMention(i) {
    var t = $('text'), name = '@' + M.list[i].name + ' ';
    t.setRangeText(name, M.from, t.selectionStart, 'end');
    closeMentions(); fitText(); t.focus();
  }
  function closeMentions() { M.list = []; $('mentions').hidden = true; }
  function textKey(e) {
    if (M.list.length) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); M.at = (M.at + (e.key === 'ArrowDown' ? 1 : M.list.length - 1)) % M.list.length; showMentions(); return; }
      if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); pickMention(M.at); return; }
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeMentions(); return; }
    }
    if (e.key !== 'Enter' || e.isComposing) return;
    var enterSends = pref('enter') !== 'off' && matchMedia('(pointer: fine)').matches;   // a phone's Enter makes a new line
    if (enterSends ? !e.shiftKey : e.ctrlKey || e.metaKey) sendText(e);
  }

  // ------------------------------------------------------------------ right column
  function showPanel(kind) {
    S.panel = kind;
    $('info').hidden = !kind;
    $('app').classList.toggle('with-info', !!kind);
    infoShown = '';
    if (kind === 'info') renderInfo();
    if (kind === 'find') renderFind();
  }
  var infoShown = '';
  function renderInfo() {
    var c = S.room.conv, a = peer(c), box = $('info-body'), card = el('div', 'card'), nodes = [card];
    var now = JSON.stringify([c.title, c.agent_ids, S.agents, S.convs.length]);
    if (now === infoShown) return;
    infoShown = now;
    $('info-title').textContent = a ? 'Contact info' : 'Group info';
    var facts = function (pairs) {
      var dl = el('dl', 'facts');
      pairs.forEach(function (p) { dl.append(el('dt', '', p[0]), el('dd', '', p[1])); });
      nodes.push(dl);
    };
    if (a) {
      card.append(avatar(a, 'xl', true), el('h3', '', a.name), el('p', '', a.role));
      facts([['Status', STATUS[a.status] + (a.active && a.status_text && a.status_text !== STATUS[a.status] ? ' · ' + a.status_text : '')],
        ['Department', a.department.name], ['About', a.description], ['Conversation started', fullDate(c.created_at)]]);
      var shared = S.convs.filter(function (x) { return x.type === 'group' && x.agent_ids.indexOf(a.id) >= 0; });
      if (shared.length) nodes.push(el('h3', '', 'Groups with ' + a.name));
      shared.forEach(function (g) { nodes.push(row(false, iconAvatar('group', 's'), g.title, '', sub(people(g.agent_ids).map(function (x) { return x.name; }).join(', ')), 0, function () { go(g.id); })); });
    } else {
      var title = el('h3', '', c.title), edit = button('icon', renameGroup);
      edit.title = 'Rename group'; edit.setAttribute('aria-label', 'Rename group'); edit.append(icon('edit'));
      title.append(edit);
      card.append(iconAvatar('group', 'xl'), title, el('p', '', 'Group · ' + (c.agent_ids.length + 1) + ' members'));
      facts([['Created', fullDate(c.created_at)]]);
      nodes.push(el('h3', '', 'Members'));
      if (c.agent_ids.length < S.agents.length) {
        var plus = button('link', addMembers); plus.append(iconAvatar('plus', 's'), 'Add member'); nodes.push(plus);
      }
      var me = el('div', 'member'), mine = el('div', 'row'), mineText = el('div', 'row-main');
      mineText.append(el('div', 'row-name', 'You'), sub('Group owner')); mine.append(avatar(S.me, 's'), mineText); me.append(mine); nodes.push(me);
      people(c.agent_ids).forEach(function (x) {
        var line = el('div', 'member');
        line.append(row(false, avatar(x, 's', true), x.name, '', sub(x.role + ' · ' + x.department.name), 0, function () { openAgent(x.id); }));
        if (c.agent_ids.length > 1) {
          var out = button('icon', function () { removeMember(c, x); });
          out.title = 'Remove from group'; out.setAttribute('aria-label', 'Remove ' + x.name + ' from the group'); out.append(icon('close'));
          line.append(out);
        }
        nodes.push(line);
      });
    }
    var top = box.scrollTop;
    box.replaceChildren.apply(box, nodes);
    box.scrollTop = top;
  }
  function renderFind() {
    var room = S.room, wrap = el('div', 'find'), input = el('input'), out = el('div');
    $('info-title').textContent = 'Search messages';
    input.type = 'search'; input.placeholder = 'Search in this chat'; input.maxLength = 100; input.setAttribute('aria-label', 'Search in this chat');
    wrap.append(icon('search'), input);
    var find = finder(function (r, text) {
      if (S.room !== room || S.panel !== 'find') return;
      S.findText = text;
      out.replaceChildren.apply(out, !r ? [] : r.length ? r.map(function (m) {
        var a = m.agent_id ? S.byId[m.agent_id] : S.me;
        return resultRow(m, avatar(a, 's'), m.agent_id ? a.name : 'You');
      }) : [el('p', 'none', 'No messages found for “' + text + '”.')]);
    });
    input.addEventListener('input', function () { find(input.value.trim(), room.conv.id); });
    $('info-body').replaceChildren(wrap, out);
    input.focus();
  }
  function changed(c) {
    putConv(c);
    if (S.room && isOpen(c)) { S.room.conv = c; renderHead(); if (S.panel === 'info') renderInfo(); }
    renderList();
  }
  function removeMember(c, a) {
    ask({ title: 'Remove ' + a.name + '?', ok: 'Remove', build: function (box) { box.append(el('p', 'label', a.name + ' won’t get new messages from “' + c.title + '”. The messages so far stay.')); },
      submit: function () { return api(convPath(c.id, '/members/' + a.id), 'DELETE').then(changed); } });
  }

  // ------------------------------------------------------------------ dialogs
  function ask(o) {   // o: title, ok (button text, none: no button), build(body, check), ready(), submit()
    var d = $('dialog'), ok = $('dialog-ok');
    var check = function () { ok.disabled = !!o.ready && !o.ready(); };
    $('dialog-title').textContent = o.title; $('dialog-error').textContent = '';
    $('dialog-foot').hidden = !o.ok; ok.textContent = o.ok || '';
    $('dialog-body').replaceChildren();
    o.build($('dialog-body'), check);
    check();
    $('dialog-form').onsubmit = function (e) {
      e.preventDefault();
      if (!o.submit || ok.disabled) return;
      ok.disabled = true;
      o.submit().then(function () { d.close(); }, function (err) { $('dialog-error').textContent = err.message; check(); });
    };
    if (!d.open) d.showModal();
    var first = $('dialog-body').querySelector('input[type="text"], input[type="search"]');
    if (first) first.focus();
  }
  function field(box, label, max, value) {
    var l = el('label', 'label', label), i = el('input', 'input');
    i.type = 'text'; i.maxLength = max; i.value = value || ''; i.id = 'field-' + newId().slice(0, 8); l.htmlFor = i.id; i.autocomplete = 'off';
    box.append(l, i);
    return i;
  }
  function picker(box, agents, picked, check) {
    var wrap = el('div', 'find'), input = el('input'), list = el('div');
    input.type = 'search'; input.placeholder = 'Search your team'; input.setAttribute('aria-label', 'Search your team');
    wrap.append(icon('search'), input); box.append(wrap, list);
    agents.forEach(function (a) {
      var l = el('label', 'row'), c = el('input'), main = el('div', 'row-main');
      c.type = 'checkbox';
      c.addEventListener('change', function () { if (c.checked) picked.push(a.id); else picked.splice(picked.indexOf(a.id), 1); check(); });
      main.append(el('div', 'row-name', a.name), sub(a.role + ' · ' + a.department.name));
      l.append(avatar(a, 's', true), main, c);
      l.dataset.text = (a.name + ' ' + a.role + ' ' + a.department.name).toLowerCase();
      list.append(l);
    });
    input.addEventListener('keydown', function (e) { if (e.key === 'Enter') e.preventDefault(); });
    input.addEventListener('input', function () {
      var q = input.value.trim().toLowerCase();
      Array.from(list.children).forEach(function (l) { l.hidden = l.dataset.text.indexOf(q) < 0; });
    });
  }
  function newChat() {
    ask({ title: 'New chat', build: function (box) {
      var g = button('link', newGroup); g.append(iconAvatar('group', 's'), 'New group'); box.append(g);
      S.agents.forEach(function (a) { box.append(agentRow(a, function () { $('dialog').close(); openAgent(a.id); })); });
    } });
  }
  function newGroup() {
    var picked = [], name;
    ask({ title: 'New group', ok: 'Create group',
      build: function (box, check) { name = field(box, 'Group name', 60); name.placeholder = 'For example: Engineering Team'; name.addEventListener('input', check); picker(box, S.agents, picked, check); },
      ready: function () { return name.value.trim() && picked.length; },
      submit: function () { return api(convPath(), 'POST', { type: 'group', title: name.value.trim(), agent_ids: picked }).then(function (c) { putConv(c); go(c.id); }); } });
  }
  function renameGroup() {
    var c = S.room.conv, name;
    ask({ title: 'Rename group', ok: 'Save', build: function (box, check) { name = field(box, 'Group name', 60, c.title); name.addEventListener('input', check); },
      ready: function () { return name.value.trim() && name.value.trim() !== c.title; },
      submit: function () { return api(convPath(c.id), 'PATCH', { title: name.value.trim() }).then(changed); } });
  }
  function addMembers() {
    var c = S.room.conv, picked = [];
    ask({ title: 'Add members', ok: 'Add',
      build: function (box, check) { picker(box, S.agents.filter(function (a) { return c.agent_ids.indexOf(a.id) < 0; }), picked, check); },
      ready: function () { return picked.length; },
      submit: function () {
        return picked.slice().reduce(function (p, id) { return p.then(function () { return api(convPath(c.id, '/members'), 'POST', { agent_id: id }).then(changed); }); }, Promise.resolve());
      } });
  }
  function settings() {
    ask({ title: 'Settings', build: function (box) {
      var card = el('div', 'card'); card.append(avatar(S.me, 'xl'), el('h3', '', S.me.name), el('p', '', 'CEO')); box.append(card);
      box.append(el('div', 'label', 'Theme'));
      [['system', 'Same as this device'], ['light', 'Light'], ['dark', 'Dark']].forEach(function (t) {
        var l = el('label', 'row'), r = el('input'); r.type = 'radio'; r.name = 'theme'; r.checked = (pref('theme') || 'system') === t[0];
        r.addEventListener('change', function () { pref('theme', t[0]); applyTheme(); });
        l.append(r, t[1]); box.append(l);
      });
      box.append(el('div', 'label', 'Writing'));
      var e = el('label', 'row'), c = el('input'); c.type = 'checkbox'; c.checked = pref('enter') !== 'off';
      c.addEventListener('change', function () { pref('enter', c.checked ? 'on' : 'off'); });
      e.append(c, 'Enter sends the message (Shift + Enter: new line)'); box.append(e);
      box.append(el('div', 'label', 'The agents’ AI')); var ai = el('div', 'ai'); box.append(ai); aiSettings(ai);
    } });
  }
  function aiSettings(box) {
    var STATE = { ready: ['Ready', 'good'], ok: ['Works', 'good'], limit: ['Limit used up', 'bad'], key: ['Key refused', 'bad'], model: ['Model not found', 'bad'], down: ['Not reachable', 'bad'] };
    var set = S.ai.providers.filter(function (p) { return p.configured; }), nodes = [];
    if (!set.length) nodes.push(el('p', '', S.ai.message));
    if (set.length > 1) {
      var pick = el('select'); pick.setAttribute('aria-label', 'Which AI is asked first');
      [['', 'Automatic: ' + set[0].label + ' first']].concat(set.map(function (p) { return [p.name, p.label + ' first']; })).forEach(function (o) {
        var x = el('option', '', o[1]); x.value = o[0]; x.selected = S.ai.preferred === o[0]; pick.append(x);
      });
      pick.addEventListener('change', function () { api('/api/chat/ai', 'PUT', { provider: pick.value }).then(function (r) { S.ai = r; aiSettings(box); }, complain); });
      nodes.push(pick);
    }
    set.forEach(function (p) {
      p.models.forEach(function (m) {
        var line = el('div', 'ai-line'), text = el('div', '', p.label), state = STATE[m.checked && m.checked !== 'ok' ? m.checked : m.state !== 'ready' ? m.state : m.checked || 'ready'];
        text.append(el('small', '', m.model + (m.answered ? ' · ' + m.answered + (m.answered === 1 ? ' answer' : ' answers') + ' since the start' : '')));
        line.append(text, el('b', state[1], state[0])); nodes.push(line);
      });
    });
    S.ai.providers.forEach(function (p) {
      if (p.configured) return;
      var line = el('div', 'ai-line'), text = el('div', '', p.label);
      text.append(el('small', '', 'Set ' + p.variable + ' on the server to use it')); line.append(text, el('b', '', 'Not set up')); nodes.push(line);
    });
    if (set.length) {
      var check = button('check', function () {
        check.disabled = true; check.textContent = 'Checking…';
        api('/api/chat/ai/check', 'POST').then(function (r) { S.ai = r; aiSettings(box); if (S.room) renderTail(S.room); }, function (err) { complain(err); aiSettings(box); });
      });
      check.textContent = 'Check the connection'; nodes.push(check);
    }
    box.replaceChildren.apply(box, nodes);
  }
  var darkDevice = matchMedia('(prefers-color-scheme: dark)');
  function applyTheme() {
    var t = pref('theme') || 'system', dark = t === 'dark' || (t === 'system' && darkDevice.matches);
    document.documentElement.dataset.theme = dark ? 'dark' : 'light';
    document.querySelector('meta[name="theme-color"]').content = dark ? '#172328' : '#f7f8f8';
  }
  function logout() { api('/api/logout', 'POST').then(toLogin, complain); }

  // ------------------------------------------------------------------ wiring
  function menu(open) {
    $('menu').hidden = !open; $('btn-menu').setAttribute('aria-expanded', String(open));
    if (open) $('menu').firstElementChild.focus();
  }
  function bind() {
    $('btn-new-chat').addEventListener('click', newChat);
    $('btn-new-group').addEventListener('click', newGroup);
    $('btn-me').addEventListener('click', settings);
    $('btn-menu').addEventListener('click', function (e) { e.stopPropagation(); menu($('menu').hidden); });
    $('menu').addEventListener('click', function (e) {
      var what = e.target.dataset.do;
      if (what) { menu(false); ({ group: newGroup, settings: settings, logout: logout, engineering: function () { location.href = '/engineering'; } })[what](); }
    });
    document.addEventListener('click', function (e) { if (!$('menu').contains(e.target)) menu(false); });
    $('search').addEventListener('input', function () { S.query = $('search').value.trim(); S.results = null; renderList(); findAll(S.query); });
    document.querySelectorAll('.chip').forEach(function (chip) {
      chip.addEventListener('click', function () {
        S.filter = chip.dataset.filter;
        document.querySelectorAll('.chip').forEach(function (x) { x.setAttribute('aria-pressed', String(x === chip)); });
        renderList();
      });
    });
    $('btn-back').addEventListener('click', function () { location.hash = ''; });
    $('who').addEventListener('click', function () { showPanel(S.panel === 'info' ? null : 'info'); });
    $('btn-info').addEventListener('click', function () { showPanel(S.panel === 'info' ? null : 'info'); });
    $('btn-find').addEventListener('click', function () { showPanel(S.panel === 'find' ? null : 'find'); });
    $('btn-info-close').addEventListener('click', function () { showPanel(null); });
    $('messages').addEventListener('scroll', function () {
      var room = S.room;
      if (!room || !room.loaded) return;
      if ($('messages').scrollTop < 200) loadOlder(room).catch(complain);
      if (atBottom()) room.below = 0;
      renderDown(); markRead(room);
    }, { passive: true });
    $('btn-stop').addEventListener('click', function () { api(convPath(S.room.conv.id, '/stop'), 'POST').catch(complain); });
    $('btn-down').addEventListener('click', function () { $('messages').scrollTop = $('messages').scrollHeight; });
    $('composer').addEventListener('submit', sendText);
    $('btn-send').addEventListener('mousedown', function (e) { e.preventDefault(); });   // keeps the phone keyboard open
    $('mentions').addEventListener('mousedown', function (e) { e.preventDefault(); });
    $('text').addEventListener('input', function () { fitText(); findMention(); sayTyping(!!$('text').value.trim()); });
    $('text').addEventListener('keydown', textKey);
    $('text').addEventListener('blur', closeMentions);
    $('dialog-close').addEventListener('click', function () { $('dialog').close(); });
    $('dialog').addEventListener('click', function (e) { if (e.target === $('dialog')) $('dialog').close(); });
    document.addEventListener('keydown', function (e) {
      if (e.key !== 'Escape' || $('dialog').open) return;
      if (!$('menu').hidden) { menu(false); $('btn-menu').focus(); } else if (S.panel) showPanel(null);
    });
    var back = function () {
      if (document.hidden) return;
      poll();
      if (S.room) { markRead(S.room); if (!S.room.socket) { S.room.tries = 0; connect(S.room); } }
    };
    window.addEventListener('online', back);
    window.addEventListener('focus', back);
    document.addEventListener('visibilitychange', back);
    window.addEventListener('hashchange', route);
    darkDevice.addEventListener('change', applyTheme);
  }

  function boot() {
    Promise.all([api('/api/chat/me'), api('/api/chat/agents'), api(convPath()), api('/api/chat/ai')]).then(function (r) {
      S.me = r[0]; setTeam(r[1]); S.convs = r[2]; S.ai = r[3]; sortConvs();
      $('btn-me').append(avatar(S.me, 's')); $('btn-me').setAttribute('aria-label', S.me.name + ': profile and settings');
      $('menu-logout').hidden = !S.me.can_log_out;
      $('app').hidden = false;
      route();
      setInterval(poll, POLL_MS);
    }).catch(function (err) { toast(err.message + ' Trying again…'); setTimeout(boot, 5000); });
  }

  applyTheme();
  bind();
  boot();
})();
