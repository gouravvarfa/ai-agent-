/* Agent Office front-end. No framework, no external scripts.
   The page is built once and then updated in place every few seconds, so nothing flickers. */
'use strict';
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var SVGNS = 'http://www.w3.org/2000/svg';
  var POLL_MS = 4000;
  var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  var STATUS_LABEL = { on_duty: 'Duty par', working: 'Kaam kar raha', warning: 'Dhyan do', alert: 'Problem', off: 'Jald duty par' };

  var S = {
    data: null, offset: 0, selected: null, chats: {}, pollTimer: null, built: false,
    units: {}, cards: {}, feedIds: {}, feedCount: 0, wall: null, meetRoom: null,
    pillSig: null, bannerSig: null, taskSig: null, taskIds: null, incidentSig: null, drawerFeedSig: null,
    offline: null, summaryOpen: false, chatBusy: false, pending: null
  };

  // ------------------------------------------------------------------ helpers
  function svg(tag, attrs, parent) {
    var node = document.createElementNS(SVGNS, tag);
    if (attrs) { for (var k in attrs) { if (Object.prototype.hasOwnProperty.call(attrs, k)) node.setAttribute(k, attrs[k]); } }
    if (parent) parent.appendChild(node);
    return node;
  }
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }
  function setText(node, text) { if (node && node.textContent !== text) node.textContent = text; }
  function setClass(node, cls) { if (node && node.getAttribute('class') !== cls) node.setAttribute('class', cls); }
  function clip(text, n) { text = String(text || ''); return text.length > n ? text.slice(0, n - 1) + '…' : text; }
  function hhmm(at) { if (!at) return ''; var s = String(at); var t = s.indexOf(' ') >= 0 ? s.split(' ')[1] : s; return t.slice(0, 5); }
  function fmtDate(iso) {
    if (!iso) return '';
    var p = String(iso).slice(0, 10).split('-');
    if (p.length !== 3) return iso;
    return parseInt(p[2], 10) + ' ' + MONTHS[parseInt(p[1], 10) - 1];
  }
  function fmtWhen(at) { if (!at) return ''; return fmtDate(at) + ', ' + hhmm(at); }
  function fmtDur(sec) { sec = Math.max(0, Math.round(sec)); var m = Math.floor(sec / 60); var s = sec % 60; return m + ':' + (s < 10 ? '0' : '') + s; }
  function serverNow() { return Date.now() / 1000 + S.offset; }
  function nextIn(a) { return a && a.next_at ? fmtDur(a.next_at - serverNow()) : ''; }
  function agentMap() { var m = {}; var list = (S.data && S.data.agents) || []; for (var i = 0; i < list.length; i++) m[list[i].id] = list[i]; return m; }
  function agentById(id) { return agentMap()[id]; }
  function ownerInitials() {
    var name = (S.data && S.data.owner) || 'CEO';
    if (name.toUpperCase() === 'CEO') return 'CEO';
    var parts = name.trim().split(/\s+/);
    return (parts[0][0] + (parts[1] ? parts[1][0] : '')).toUpperCase();
  }

  var toastTimer = null;
  function toast(text, isErr) {
    var t = $('toast');
    t.textContent = text;
    t.className = 'toast' + (isErr ? ' err' : '');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.classList.add('hidden'); }, 4200);
  }

  // ------------------------------------------------------------------ API
  function api(path, opts) {
    opts = opts || {};
    var init = { method: opts.method || 'GET', credentials: 'same-origin', headers: {} };
    if (opts.json !== undefined) { init.method = opts.method || 'POST'; init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(opts.json); }
    if (opts.form) { init.method = 'POST'; init.body = opts.form; }
    return fetch(path, init).then(function (res) {
      return res.json().catch(function () { return null; }).then(function (data) {
        if (res.status === 401 && path !== '/api/login') showLogin('');
        if (!res.ok) {
          var msg = data && typeof data.detail === 'string' ? data.detail : ('Server error (' + res.status + '). Dobara try kijiye.');
          var err = new Error(msg); err.status = res.status; throw err;
        }
        return data;
      });
    }, function () {
      var err = new Error('Server se connect nahi ho paya. Internet check kijiye.'); err.status = 0; throw err;
    });
  }

  // ------------------------------------------------------------------ boot + login
  function boot() {
    bindUI();
    api('/api/session').then(function (s) {
      $('btn-logout').classList.toggle('hidden', !s.pin_required);
      if (s.misconfigured) { showLogin('Server par APP_PIN set nahi hai. Render ki Environment settings mein APP_PIN daaliye.', true); return; }
      if (s.logged_in) showApp(); else showLogin('');
    }, function (err) { showLogin(err.message); });
    setInterval(tick, 1000);
  }

  function showLogin(message, lock) {
    stopPolling();
    closeDrawer();
    if (M.open) closeMeeting();
    $('app').classList.add('hidden');
    $('login').classList.remove('hidden');
    $('login-error').textContent = message || '';
    $('pin').disabled = !!lock;
    if (!lock) setTimeout(function () { $('pin').focus(); }, 60);
  }

  function showApp() {
    $('login').classList.add('hidden');
    $('app').classList.remove('hidden');
    if (!S.built) { buildOffice(); S.built = true; }
    refresh();
    loadMeetings();
    startPolling();
  }

  function login(e) {
    e.preventDefault();
    var pin = $('pin').value.trim();
    if (!pin) return;
    $('login-error').textContent = '';
    api('/api/login', { json: { pin: pin } }).then(function () { $('pin').value = ''; showApp(); },
      function (err) { $('login-error').textContent = err.message; });
  }

  function logout() { api('/api/logout', { json: {} }).then(function () { showLogin(''); }, function () { showLogin(''); }); }

  // ------------------------------------------------------------------ polling
  var refreshing = false;
  function startPolling() { stopPolling(); S.pollTimer = setInterval(function () { if (!document.hidden) refresh(); }, POLL_MS); }
  function stopPolling() { if (S.pollTimer) clearInterval(S.pollTimer); S.pollTimer = null; }
  function refresh() {
    if (refreshing) return;
    refreshing = true;
    api('/api/state').then(function (d) {
      S.data = d;
      S.offset = d.server_time - Date.now() / 1000;
      S.offline = null;
      render(d);
    }, function (err) {
      if (err.status === 401) return;
      S.offline = 'Server se connection toota (' + err.message + '). Dobara jod raha hoon…';
      if (S.data) renderBanners(S.data);
    }).then(function () { refreshing = false; });
  }
  document.addEventListener('visibilitychange', function () { if (!document.hidden && S.pollTimer) refresh(); });

  function tick() {
    var now = new Date(serverNow() * 1000);
    var t;
    try { t = now.toLocaleTimeString('en-GB', { timeZone: 'Asia/Kolkata', hour12: false }); } catch (e) { t = now.toTimeString().slice(0, 8); }
    var c = $('clock');
    if (c && c.firstChild) setText(c.firstChild, t);
    if (S.data) {
      var list = S.data.agents;
      for (var i = 0; i < list.length; i++) { var card = S.cards[list[i].id]; if (card) setText(card.when, whenText(list[i])); }
      if (S.selected) { var a = agentById(S.selected); if (a) setText($('d-next'), nextIn(a) || '-'); }
    }
    if (M.open && M.active && M.startedAt) setText($('meet-timer'), fmtDur((Date.now() - M.startedAt) / 1000));
  }

  // ------------------------------------------------------------------ render
  function render(d) {
    renderPills(d.scanner);
    renderBanners(d);
    ensureUnits(d.agents);
    renderOffice(d);
    renderTeam(d.agents);
    renderIncidents(d.incidents);
    renderFeed(d.activity);
    renderTasks(d.tasks);
    renderMeetingButton(d.meeting);
    if (S.selected) renderDrawer();
    var on = 0; for (var i = 0; i < d.agents.length; i++) if (d.agents[i].active) on++;
    setText($('office-sub'), on + ' agent duty par · update ' + hhmm(d.now_ist) + ' IST');
  }

  function renderPills(s) {
    var pills = [];
    if (!s) {
      pills.push(['neutral', 'Scanner', 'Watchman pehla check kar raha hai…']);
    } else {
      var srv = s.server || {};
      pills.push([srv.ok ? 'ok' : 'alert', 'Server', srv.ok ? ('chal raha' + (srv.response_seconds != null ? ' · ' + srv.response_seconds + 's' : '')) : 'band']);
      var live = s.live || {};
      if (live.connection_state) {
        var good = live.connection_state === 'CONNECTED';
        pills.push([good ? 'ok' : (s.market_open ? 'alert' : 'neutral'), 'Live data', live.connection_state + (live.subscribed_symbols ? ' · ' + live.subscribed_symbols + ' symbols' : '')]);
      }
      var mem = s.memory || {};
      if (mem.memory_mb != null) pills.push([mem.memory_mb > 450 ? 'warning' : 'ok', 'Memory', Math.round(mem.memory_mb) + ' / 512 MB']);
      var eod = s.eod || {};
      if (eod.data_as_of) pills.push([eod.fresh ? 'ok' : 'warning', 'EOD', fmtDate(eod.data_as_of) + (eod.fresh ? ' · taaza' : ' · purana')]);
      pills.push([s.market_open ? 'ok' : 'neutral', 'Market', s.market_open ? 'khula' : 'band']);
    }
    var sig = JSON.stringify(pills);
    if (sig === S.pillSig) return;
    S.pillSig = sig;
    var box = $('pills');
    box.textContent = '';
    for (var i = 0; i < pills.length; i++) {
      var p = el('span', 'pill');
      p.appendChild(el('i', 'dot ' + pills[i][0]));
      p.appendChild(document.createTextNode(pills[i][1] + ' '));
      p.appendChild(el('b', null, pills[i][2]));
      box.appendChild(p);
    }
  }

  function renderBanners(d) {
    var list = [];
    if (S.offline) list.push({ cls: 'alert', text: S.offline });
    var inc = d.incidents || [];
    for (var i = 0; i < inc.length; i++) list.push({ cls: 'alert', text: 'Incident #' + inc[i].id + ': ' + inc[i].title + ' (' + hhmm(inc[i].opened_at) + ' se khula)' });
    if (!d.ai_ready) list.push({ cls: '', text: 'Claude ki API key abhi nahi lagi. Agents apne check karte rahenge, par baat-cheet aur meeting key lagne ke baad chalegi.' });
    var pending = d.meeting && d.meeting.pending;
    if (pending && pending.tasks && pending.tasks.length && !S.summaryOpen) {
      list.push({ cls: 'info', text: 'Pichli meeting ke ' + pending.tasks.length + ' task aapki haan ka intezaar kar rahe hain.', action: 'Dekho' });
    }
    S.pending = pending || null;
    var sig = JSON.stringify(list);
    if (sig === S.bannerSig) return;
    S.bannerSig = sig;
    var box = $('banners');
    box.textContent = '';
    for (var j = 0; j < list.length; j++) {
      var b = el('div', 'banner ' + list[j].cls);
      b.appendChild(el('span', 'grow', list[j].text));
      if (list[j].action) {
        var btn = el('button', 'btn small', list[j].action);
        btn.type = 'button';
        btn.addEventListener('click', function () { if (S.pending) openSummary(S.pending); });
        b.appendChild(btn);
      }
      box.appendChild(b);
    }
  }

  // ------------------------------------------------------------------ office floor (SVG)
  var ROOMS = [
    { id: 'cabin', x: 24, y: 24, w: 300, h: 330, label: 'CEO CABIN' },
    { id: 'meet', x: 340, y: 24, w: 420, h: 330, label: 'MEETING ROOM', glass: true },
    { id: 'ops', x: 776, y: 24, w: 400, h: 330, label: 'OPERATIONS' },
    { id: 'front', x: 24, y: 374, w: 300, h: 362, label: 'FRONT OFFICE' },
    { id: 'eng', x: 340, y: 374, w: 420, h: 362, label: 'ENGINEERING' },
    { id: 'biz', x: 776, y: 374, w: 400, h: 362, label: 'BUSINESS' }
  ];
  var SEATS = {
    pa: [84, 410], manager: [84, 574], watchman: [796, 186], incident: [976, 186],
    developer: [380, 416], tester: [560, 416], support: [796, 410], content: [976, 410],
    sales: [796, 574], accounts: [976, 574]
  };

  function buildOffice() {
    var root = svg('svg', { viewBox: '0 0 1200 760', role: 'img', 'aria-label': 'Agent Office ka naksha' });
    var defs = svg('defs', null, root);
    var pat = svg('pattern', { id: 'grid', width: 40, height: 40, patternUnits: 'userSpaceOnUse' }, defs);
    svg('path', { d: 'M40 0H0V40', 'class': 'grid-line', fill: 'none' }, pat);
    svg('rect', { x: 0, y: 0, width: 1200, height: 760, rx: 16, 'class': 'floor-bg' }, root);
    svg('rect', { x: 0, y: 0, width: 1200, height: 760, rx: 16, fill: 'url(#grid)' }, root);

    var rooms = {};
    for (var i = 0; i < ROOMS.length; i++) {
      var r = ROOMS[i];
      var g = svg('g', null, root);
      rooms[r.id] = { g: g, rect: svg('rect', { x: r.x, y: r.y, width: r.w, height: r.h, rx: 18, 'class': 'room' + (r.glass ? ' glass' : '') }, g) };
      svg('text', { x: r.x + 18, y: r.y + 26, 'class': 'room-label' }, g).textContent = r.label;
    }
    drawCabin(rooms.cabin.g);
    drawMeetingRoom(rooms.meet);
    drawOps(rooms.ops.g);
    drawEngineering(rooms.eng.g);
    S.bizSub = svg('text', { x: 1160, y: 400, 'class': 'room-sub', 'text-anchor': 'end' }, rooms.biz.g);
    S.unitLayer = svg('g', null, root);
    $('office').appendChild(root);
  }

  function plant(parent, x, y, size) {
    var s = size || 1;
    svg('circle', { cx: x, cy: y + 8 * s, r: 9 * s, 'class': 'plant-pot' }, parent);
    svg('circle', { cx: x - 6 * s, cy: y - 2 * s, r: 9 * s, 'class': 'plant-a' }, parent);
    svg('circle', { cx: x + 6 * s, cy: y - 4 * s, r: 10 * s, 'class': 'plant-b' }, parent);
    svg('circle', { cx: x, cy: y - 10 * s, r: 8 * s, 'class': 'plant-a' }, parent);
  }

  function drawCabin(g) {
    svg('rect', { x: 44, y: 64, width: 150, height: 18, rx: 4, 'class': 'shelf' }, g);
    var books = ['book-a', 'book-b', 'book-c', 'book-d', 'book-a', 'book-c', 'book-b', 'book-d', 'book-a'];
    for (var i = 0; i < books.length; i++) svg('rect', { x: 52 + i * 15, y: 67 + (i % 3), width: 10, height: 12 - (i % 3), rx: 1.5, 'class': books[i] }, g);
    plant(g, 290, 78, 1.1);
    svg('rect', { x: 144, y: 112, width: 60, height: 36, rx: 4, 'class': 'monitor' }, g);
    svg('rect', { x: 148, y: 116, width: 52, height: 28, rx: 2, 'class': 'screen' }, g);
    svg('polyline', { points: '152,138 162,130 171,134 181,122 196,126', fill: 'none', stroke: '#7c6cf6', 'stroke-width': 2, 'stroke-linecap': 'round' }, g);
    svg('rect', { x: 170, y: 148, width: 8, height: 5, 'class': 'stand' }, g);
    svg('rect', { x: 84, y: 152, width: 180, height: 46, rx: 10, 'class': 'desk exec' }, g);
    svg('rect', { x: 154, y: 166, width: 40, height: 9, rx: 2, 'class': 'keyboard' }, g);
    svg('circle', { cx: 240, cy: 172, r: 5, 'class': 'mug' }, g);
    svg('circle', { cx: 174, cy: 228, r: 22, 'class': 'chair' }, g);
    svg('circle', { cx: 174, cy: 228, r: 24, 'class': 'ring', stroke: '#7c6cf6' }, g);
    svg('circle', { cx: 174, cy: 228, r: 17, fill: '#334155', 'class': 'avatar-dot' }, g);
    S.ceoText = svg('text', { x: 174, y: 232, 'class': 'avatar-txt' }, g);
    S.ceoText.textContent = 'CEO';
    S.ceoName = svg('text', { x: 174, y: 272, 'class': 'name' }, g);
    S.ceoName.textContent = 'Aap (CEO)';
    svg('text', { x: 174, y: 288, 'class': 'status' }, g).textContent = 'Online';
    svg('rect', { x: 44, y: 304, width: 116, height: 32, rx: 12, 'class': 'sofa' }, g);
    plant(g, 292, 318, 0.9);
  }

  function drawMeetingRoom(room) {
    var g = room.g;
    g.setAttribute('class', 'clickable');
    g.setAttribute('tabindex', '0');
    g.setAttribute('role', 'button');
    g.setAttribute('aria-label', 'Meeting Room kholo');
    svg('rect', { x: 480, y: 46, width: 140, height: 10, rx: 3, 'class': 'tv' }, g);
    svg('ellipse', { cx: 550, cy: 196, rx: 150, ry: 58, 'class': 'table' }, g);
    var chairs = [[470, 122], [550, 118], [630, 122], [470, 270], [550, 274], [630, 270], [382, 196], [718, 196]];
    for (var i = 0; i < chairs.length; i++) svg('circle', { cx: chairs[i][0], cy: chairs[i][1], r: 15, 'class': 'chair' }, g);
    var people = svg('g', { 'class': 'hidden' }, g);
    svg('circle', { cx: 382, cy: 196, r: 13, fill: '#8b7cf6', 'class': 'avatar-dot' }, people);
    svg('text', { x: 382, y: 200, 'class': 'avatar-txt' }, people).textContent = 'PA';
    svg('circle', { cx: 718, cy: 196, r: 13, fill: '#334155', 'class': 'avatar-dot' }, people);
    var ceo = svg('text', { x: 718, y: 200, 'class': 'avatar-txt' }, people);
    ceo.textContent = 'CEO';
    var t1 = svg('text', { x: 550, y: 192, 'class': 'table-txt' }, g);
    var t2 = svg('text', { x: 550, y: 210, 'class': 'table-txt' }, g);
    var badge = svg('g', { 'class': 'hidden live-blink' }, g);
    svg('rect', { x: 690, y: 36, width: 52, height: 18, rx: 9, 'class': 'badge-live' }, badge);
    svg('text', { x: 716, y: 49, 'class': 'badge-live-txt' }, badge).textContent = 'LIVE';
    S.meetRoom = { rect: room.rect, people: people, ceo: ceo, t1: t1, t2: t2, badge: badge, live: null };
    var open = function () { openMeeting(); };
    g.addEventListener('click', open);
    g.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); } });
  }

  function drawOps(g) {
    svg('rect', { x: 800, y: 50, width: 352, height: 116, rx: 10, 'class': 'wall' }, g);
    svg('text', { x: 816, y: 72, 'class': 'wall-title' }, g).textContent = 'SCANNER · LIVE STATUS';
    var labels = ['Server', 'Live data', 'EOD data'];
    var dots = [], values = [];
    for (var i = 0; i < 3; i++) {
      var x = 816 + i * 112;
      dots.push(svg('circle', { cx: x + 5, cy: 98, r: 5, 'class': 'wall-dot' }, g));
      svg('text', { x: x + 16, y: 102, 'class': 'wall-label' }, g).textContent = labels[i];
      var v = svg('text', { x: x, y: 132, 'class': 'wall-value' }, g);
      v.textContent = '…';
      values.push(v);
    }
    S.wall = { dots: dots, values: values };
  }

  function drawEngineering(g) {
    var leds = ['led', 'led b', 'led c', 'led b', 'led'];
    for (var i = 0; i < 3; i++) {
      var x = 384 + i * 64;
      svg('rect', { x: x, y: 604, width: 52, height: 112, rx: 4, 'class': 'rack' }, g);
      for (var r = 0; r < 5; r++) {
        svg('rect', { x: x + 18, y: 614 + r * 20, width: 26, height: 5, rx: 1.5, 'class': 'paper' }, g);
        svg('circle', { cx: x + 10, cy: 616.5 + r * 20, r: 2.6, 'class': leds[(r + i) % 5] }, g);
      }
    }
    svg('rect', { x: 590, y: 610, width: 150, height: 98, rx: 6, 'class': 'board' }, g);
    svg('path', { d: 'M604 690 L630 662 L656 674 L684 640 L720 654', 'class': 'board-line' }, g);
    svg('path', { d: 'M604 626 H664 M604 640 H644', 'class': 'board-line' }, g);
    plant(g, 742, 404, 0.8);
  }

  function ensureUnits(agents) {
    for (var i = 0; i < agents.length; i++) {
      var a = agents[i];
      if (S.units[a.id] || !SEATS[a.id]) continue;
      S.units[a.id] = makeUnit(a, SEATS[a.id][0], SEATS[a.id][1]);
    }
    if (S.ceoText) { S.ceoText.textContent = ownerInitials(); S.meetRoom.ceo.textContent = ownerInitials(); }
  }

  function makeUnit(a, x, y) {
    var g = svg('g', { transform: 'translate(' + x + ' ' + y + ')', 'class': 'unit ' + a.status, tabindex: '0', role: 'button' }, S.unitLayer);
    var title = svg('title', null, g);
    svg('rect', { x: 0, y: 0, width: 180, height: 156, rx: 12, 'class': 'hit' }, g);
    svg('rect', { x: 20, y: 48, width: 140, height: 36, rx: 8, 'class': 'desk' }, g);
    svg('rect', { x: 30, y: 54, width: 18, height: 24, rx: 2, 'class': 'paper' }, g);
    svg('circle', { cx: 144, cy: 64, r: 5, 'class': 'mug' }, g);
    svg('rect', { x: 70, y: 62, width: 40, height: 9, rx: 2, 'class': 'keyboard' }, g);
    svg('rect', { x: 86, y: 43, width: 8, height: 7, 'class': 'stand' }, g);
    svg('rect', { x: 60, y: 8, width: 60, height: 36, rx: 4, 'class': 'monitor' }, g);
    svg('rect', { x: 64, y: 12, width: 52, height: 28, rx: 2, 'class': 'screen' }, g);
    svg('rect', { x: 69, y: 17, width: 34, height: 3, rx: 1.5, 'class': 'code' }, g);
    svg('rect', { x: 69, y: 24, width: 42, height: 3, rx: 1.5, 'class': 'code' }, g);
    svg('rect', { x: 69, y: 31, width: 26, height: 3, rx: 1.5, 'class': 'code' }, g);
    var typing = svg('g', { 'class': 'typing', transform: 'translate(124 -4)' }, g);
    svg('rect', { x: 0, y: 0, width: 36, height: 18, rx: 9 }, typing);
    svg('circle', { cx: 10, cy: 9, r: 2.6 }, typing);
    svg('circle', { cx: 18, cy: 9, r: 2.6 }, typing);
    svg('circle', { cx: 26, cy: 9, r: 2.6 }, typing);
    svg('circle', { cx: 90, cy: 102, r: 19, 'class': 'chair' }, g);
    svg('circle', { cx: 90, cy: 102, r: 22, 'class': 'halo' }, g);
    svg('circle', { cx: 90, cy: 102, r: 22, 'class': 'ring' }, g);
    svg('circle', { cx: 90, cy: 102, r: 15.5, fill: a.color, 'class': 'avatar-dot' }, g);
    svg('text', { x: 90, y: 106, 'class': 'avatar-txt' }, g).textContent = a.initials;
    svg('text', { x: 90, y: 142, 'class': 'name' }, g).textContent = a.name;
    var status = svg('text', { x: 90, y: 157, 'class': 'status' }, g);
    var open = function () { openDrawer(a.id); };
    g.addEventListener('click', open);
    g.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); } });
    return { g: g, status: status, title: title };
  }

  function renderOffice(d) {
    var offBiz = 0;
    for (var i = 0; i < d.agents.length; i++) {
      var a = d.agents[i];
      var u = S.units[a.id];
      if (a.zone === 'biz' && !a.active) offBiz++;
      if (!u) continue;
      setClass(u.g, 'unit ' + a.status + (S.selected === a.id ? ' selected' : ''));
      setText(u.status, a.active ? clip(a.bubble, 27) : 'Jald duty par');
      setText(u.title, a.name + ': ' + (a.active ? (a.bubble || STATUS_LABEL[a.status]) : a.duty));
    }
    if (S.bizSub) setText(S.bizSub, offBiz ? offBiz + ' agents jald join karenge' : '');
    var live = !!(d.meeting && d.meeting.active);
    var room = S.meetRoom;
    if (room && room.live !== live) {
      room.live = live;
      setClass(room.rect, 'room glass' + (live ? ' live' : ''));
      room.people.classList.toggle('hidden', !live);
      room.badge.classList.toggle('hidden', !live);
      setClass(room.t1, 'table-txt' + (live ? ' live' : ''));
      setText(room.t1, live ? 'Meeting chal rahi hai' : 'Meeting shuru karne ke liye');
      setText(room.t2, live ? 'Wapas jaane ke liye click kijiye' : 'yahan click kijiye');
    }
    renderWall(d.scanner);
  }

  function renderWall(s) {
    var w = S.wall;
    if (!w) return;
    function put(i, cls, value) { setClass(w.dots[i], 'wall-dot ' + cls); setText(w.values[i], value); }
    if (!s) { put(0, '', '…'); put(1, '', '…'); put(2, '', '…'); return; }
    var srv = s.server || {};
    put(0, srv.ok ? 'ok' : 'alert', srv.ok ? 'OK' + (srv.response_seconds != null ? ' · ' + srv.response_seconds + 's' : '') : 'BAND');
    var live = s.live || {};
    var cs = live.connection_state || '-';
    put(1, cs === 'CONNECTED' ? 'ok' : (s.market_open ? 'alert' : ''), cs);
    var eod = s.eod || {};
    put(2, eod.data_as_of ? (eod.fresh ? 'ok' : 'warning') : '', eod.data_as_of ? fmtDate(eod.data_as_of) + (eod.fresh ? ' ✓' : ' !') : '-');
  }

  // ------------------------------------------------------------------ team cards
  function renderTeam(agents) {
    var grid = $('team-grid');
    var on = 0;
    for (var i = 0; i < agents.length; i++) {
      var a = agents[i];
      if (a.active) on++;
      var c = S.cards[a.id];
      if (!c) { c = makeCard(a); S.cards[a.id] = c; grid.appendChild(c.root); }
      var cls = 'agent-card' + (a.active ? '' : ' off');
      if (c.root.className !== cls) c.root.className = cls;
      setText(c.chip, STATUS_LABEL[a.status] || a.status);
      if (c.chip.className !== 'chip ' + a.status) c.chip.className = 'chip ' + a.status;
      var acls = 'avatar' + (a.active ? ' ring-' + a.status : ' off');
      if (c.avatar.className !== acls) c.avatar.className = acls;
      setText(c.bubble, a.active ? (a.bubble || 'Taiyaar') : a.duty);
      setText(c.when, whenText(a));
    }
    setText($('team-sub'), on + ' agent duty par · ' + (agents.length - on) + ' jald join karenge');
  }

  function makeCard(a) {
    var root = el('button', 'agent-card');
    root.type = 'button';
    var avatar = el('div', 'avatar', a.initials);
    avatar.style.setProperty('--c', a.color);
    var meta = el('div', 'meta');
    var row = el('div', 'row');
    var chip = el('span', 'chip');
    row.appendChild(el('strong', null, a.name));
    row.appendChild(chip);
    meta.appendChild(row);
    meta.appendChild(el('div', 'title', a.title));
    var bubble = el('div', 'bubble');
    var when = el('div', 'when');
    meta.appendChild(bubble);
    meta.appendChild(when);
    root.appendChild(avatar);
    root.appendChild(meta);
    root.addEventListener('click', function () { openDrawer(a.id); });
    return { root: root, avatar: avatar, chip: chip, bubble: bubble, when: when };
  }

  function whenText(a) {
    if (!a.active) return 'Kaam banne ke baad duty par aayega';
    var bits = [];
    if (a.last_at) bits.push('Aakhri: ' + a.last_at.slice(0, 5));
    var n = nextIn(a);
    if (n) bits.push('Agla check ' + n);
    return bits.length ? bits.join(' · ') : 'Taiyaar';
  }

  // ------------------------------------------------------------------ sidebar lists
  function feedItem(item, byId, animate) {
    var a = byId[item.agent] || { initials: '?', color: '#64748b', name: item.agent };
    var li = el('li', (item.level || 'info') + (animate ? ' new' : ''));
    var av = el('div', 'avatar xs', a.initials);
    av.style.setProperty('--c', a.color);
    var body = el('div');
    body.appendChild(el('div', 'text', item.text));
    body.appendChild(el('div', 'sub', a.name + ' · ' + hhmm(item.at)));
    li.appendChild(av);
    li.appendChild(body);
    return li;
  }

  function renderFeed(items) {
    var ul = $('feed');
    var byId = agentMap();
    if (!items.length) {
      if (!ul.firstChild) ul.appendChild(el('li', 'empty', 'Abhi koi activity nahi'));
      return;
    }
    var empty = ul.querySelector('.empty');
    if (empty) ul.removeChild(empty);
    var animate = S.feedCount > 0;
    var fresh = [];
    for (var i = 0; i < items.length; i++) if (!S.feedIds[items[i].id]) fresh.push(items[i]);
    for (var k = fresh.length - 1; k >= 0; k--) {
      ul.insertBefore(feedItem(fresh[k], byId, animate), ul.firstChild);
      S.feedIds[fresh[k].id] = true;
      S.feedCount++;
    }
    while (ul.children.length > 40) ul.removeChild(ul.lastChild);
  }

  function taskItem(t, animate) {
    var li = el('li', animate ? 'new' : '');
    li.appendChild(el('span', 'p ' + t.priority));
    var body = el('div', 'grow', t.text);
    body.appendChild(el('span', 'who', t.agent + ' · ' + (t.priority === 'high' ? 'zaroori' : t.priority === 'medium' ? 'normal' : 'aaram se')));
    li.appendChild(body);
    if (t.id) {
      var done = el('button', 'done', '✓');
      done.type = 'button';
      done.title = 'Pura ho gaya';
      done.setAttribute('aria-label', 'Task pura mark karo');
      done.addEventListener('click', function () {
        done.disabled = true;
        api('/api/tasks/' + t.id + '/done', { json: {} }).then(function () { toast('Task pura mark ho gaya'); refresh(); },
          function (err) { done.disabled = false; toast(err.message, true); });
      });
      li.appendChild(done);
    }
    return li;
  }

  function renderTasks(tasks) {
    setText($('task-count'), String(tasks.length));
    var sig = tasks.map(function (t) { return t.id; }).join(',');
    if (sig === S.taskSig) return;
    var prev = S.taskIds;
    S.taskSig = sig;
    S.taskIds = {};
    var ul = $('tasks');
    ul.textContent = '';
    if (!tasks.length) ul.appendChild(el('li', 'empty', 'Koi khula task nahi'));
    for (var i = 0; i < tasks.length; i++) {
      ul.appendChild(taskItem(tasks[i], !!prev && !prev[tasks[i].id]));
      S.taskIds[tasks[i].id] = true;
    }
  }

  function renderIncidents(list) {
    var sig = list.map(function (i) { return i.id; }).join(',');
    if (sig === S.incidentSig) return;
    S.incidentSig = sig;
    $('incidents-card').classList.toggle('hidden', !list.length);
    setText($('incident-count'), String(list.length));
    var box = $('incidents');
    box.textContent = '';
    for (var i = 0; i < list.length; i++) {
      var d = el('div', 'incident');
      d.appendChild(el('span', 'dot alert'));
      var body = el('div');
      body.appendChild(el('div', 't', '#' + list[i].id + ' · ' + list[i].title));
      body.appendChild(el('div', 's', 'Khula: ' + fmtWhen(list[i].opened_at) + ' · Incident Manager dekh raha hai'));
      d.appendChild(body);
      box.appendChild(d);
    }
  }

  function loadMeetings() {
    api('/api/meetings').then(function (list) {
      var ul = $('meetings');
      ul.textContent = '';
      if (!list.length) { ul.appendChild(el('li', 'empty', 'Abhi tak koi meeting nahi hui')); return; }
      for (var i = 0; i < list.length; i++) {
        var li = el('li');
        li.appendChild(el('div', 'when', fmtWhen(list[i].started_at) + ' – ' + hhmm(list[i].ended_at)));
        li.appendChild(el('div', 'sum', list[i].summary || 'Summary nahi bana'));
        ul.appendChild(li);
      }
    }, function () { /* the banner already says if the server is unreachable */ });
  }

  function renderMeetingButton(m) {
    var active = !!(m && m.active);
    setText($('btn-meeting-label'), active ? 'Meeting mein wapas' : 'Meeting shuru');
    $('btn-meeting').classList.toggle('live', active);
  }

  // ------------------------------------------------------------------ agent drawer + chat
  function greeting(a) {
    if (a.id === 'pa') return 'Namaste! Main aapka PA hoon. Scanner, team ya tasks ke baare mein kuch bhi poochhiye.';
    return 'Namaste! Main ' + a.name + ' hoon. ' + a.duty + ' Mujhse mere kaam ke baare mein poochhiye.';
  }

  function openDrawer(id) {
    var a = agentById(id);
    if (!a) return;
    S.selected = id;
    S.drawerFeedSig = null;
    $('scrim').classList.remove('hidden');
    $('drawer').classList.remove('hidden');
    $('drawer').setAttribute('aria-hidden', 'false');
    var av = $('d-avatar');
    av.textContent = a.initials;
    av.style.setProperty('--c', a.color);
    setText($('d-name'), a.name);
    setText($('d-title'), a.title);
    setText($('d-duty'), a.duty);
    $('d-input').placeholder = a.name + ' se poochhiye…';
    setText($('d-chat-title'), a.name + ' se baat');
    renderDrawer();
    renderChat(id, true);
    if (S.data) renderOffice(S.data);
    if (a.active && window.matchMedia && window.matchMedia('(min-width: 760px)').matches) setTimeout(function () { $('d-input').focus(); }, 150);
  }

  function closeDrawer() {
    var was = S.selected;
    S.selected = null;
    $('drawer').classList.add('hidden');
    $('scrim').classList.add('hidden');
    $('drawer').setAttribute('aria-hidden', 'true');
    if (was && S.data) renderOffice(S.data);
  }

  function renderDrawer() {
    var a = agentById(S.selected);
    if (!a) return;
    var chip = $('d-status');
    setText(chip, STATUS_LABEL[a.status] || a.status);
    chip.className = 'chip ' + a.status;
    $('d-avatar').className = 'avatar lg' + (a.active ? ' ring-' + a.status : ' off');
    setText($('d-last'), a.last_at ? a.last_at.slice(0, 5) : '-');
    setText($('d-checks'), a.checks ? String(a.checks) : '-');
    setText($('d-next'), nextIn(a) || '-');
    setText($('d-bubble'), a.active ? (a.bubble || 'Taiyaar') : 'Ye agent abhi duty par nahi hai. Jab iska kaam ban jayega, ye yahin kaam karta dikhega.');
    var items = ((S.data && S.data.activity) || []).filter(function (i) { return i.agent === a.id; }).slice(0, 15);
    var sig = a.id + ':' + items.map(function (i) { return i.id; }).join(',');
    if (sig !== S.drawerFeedSig) {
      S.drawerFeedSig = sig;
      var ul = $('d-feed');
      ul.textContent = '';
      if (!items.length) ul.appendChild(el('li', 'empty', 'Abhi tak koi activity nahi'));
      var byId = agentMap();
      for (var i = 0; i < items.length; i++) ul.appendChild(feedItem(items[i], byId, false));
    }
    $('d-chat').classList.toggle('hidden', !a.active);
  }

  function renderChat(id, quiet) {
    var a = agentById(id);
    var log = $('d-log');
    log.textContent = '';
    if (quiet) log.classList.add('quiet');
    var msgs = S.chats[id] || [];
    if (!msgs.length && a) log.appendChild(el('div', 'msg agent', greeting(a)));
    for (var i = 0; i < msgs.length; i++) log.appendChild(el('div', 'msg ' + msgs[i].who, msgs[i].text));
    log.scrollTop = log.scrollHeight;
    if (quiet) requestAnimationFrame(function () { log.classList.remove('quiet'); });
  }

  function addMsg(id, who, text) {
    var list = S.chats[id] || (S.chats[id] = []);
    list.push({ who: who, text: text });
    if (S.selected !== id) return;
    var log = $('d-log');
    if (list.length === 1) log.textContent = '';
    var wait = log.querySelector('.wait');
    if (wait) log.removeChild(wait);
    log.appendChild(el('div', 'msg ' + who, text));
    log.scrollTop = log.scrollHeight;
  }

  function sendChat(e) {
    e.preventDefault();
    var id = S.selected;
    var input = $('d-input');
    var text = input.value.trim();
    if (!id || !text || S.chatBusy) return;
    input.value = '';
    addMsg(id, 'me', text);
    S.chatBusy = true;
    var log = $('d-log');
    var wait = el('div', 'msg agent wait', 'Soch raha hoon…');
    log.appendChild(wait);
    log.scrollTop = log.scrollHeight;
    api('/api/agents/' + id + '/chat', { json: { text: text } }).then(function (r) { addMsg(id, 'agent', r.reply); },
      function (err) { addMsg(id, 'err', err.message); }).then(function () {
      S.chatBusy = false;
      var w = log.querySelector('.wait');
      if (w) log.removeChild(w);
    });
  }

  function resetChat() {
    var id = S.selected;
    if (!id) return;
    S.chats[id] = [];
    renderChat(id, true);
    api('/api/agents/' + id + '/reset', { json: {} }).then(null, function () {});
  }

  // ------------------------------------------------------------------ audio helpers
  function encodeWav(chunks, inRate, outRate) {
    var length = 0, i, j;
    for (i = 0; i < chunks.length; i++) length += chunks[i].length;
    var data = new Float32Array(length);
    var o = 0;
    for (i = 0; i < chunks.length; i++) { data.set(chunks[i], o); o += chunks[i].length; }
    var ratio = inRate / outRate;
    var outLen = Math.floor(length / ratio);
    var buf = new ArrayBuffer(44 + outLen * 2);
    var view = new DataView(buf);
    function str(off, s) { for (var k = 0; k < s.length; k++) view.setUint8(off + k, s.charCodeAt(k)); }
    str(0, 'RIFF'); view.setUint32(4, 36 + outLen * 2, true); str(8, 'WAVE');
    str(12, 'fmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
    view.setUint32(24, outRate, true); view.setUint32(28, outRate * 2, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
    str(36, 'data'); view.setUint32(40, outLen * 2, true);
    for (i = 0; i < outLen; i++) {
      var start = Math.floor(i * ratio), end = Math.min(length, Math.floor((i + 1) * ratio));
      var sum = 0, n = 0;
      for (j = start; j < end; j++) { sum += data[j]; n++; }
      var v = n ? sum / n : 0;
      v = Math.max(-1, Math.min(1, v));
      view.setInt16(44 + i * 2, v < 0 ? v * 0x8000 : v * 0x7fff, true);
    }
    return new Blob([buf], { type: 'audio/wav' });
  }

  function Recorder(onLevel) {
    this.onLevel = onLevel;
    this.ready = false;
    this.recording = false;
  }
  Recorder.prototype.init = function () {
    var self = this;
    if (this.ready) return Promise.resolve();
    var Ctx = window.AudioContext || window.webkitAudioContext;
    if (!this.ctx) this.ctx = new Ctx();
    if (this.ctx.state === 'suspended' && this.ctx.resume) this.ctx.resume();
    return navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } })
      .then(function (stream) {
        self.stream = stream;
        self.source = self.ctx.createMediaStreamSource(stream);
        self.node = self.ctx.createScriptProcessor(4096, 1, 1);
        self.node.onaudioprocess = function (e) { self.onAudio(e); };
        self.source.connect(self.node);
        self.node.connect(self.ctx.destination);
        self.rate = self.ctx.sampleRate;
        self.ready = true;
      });
  };
  Recorder.prototype.start = function (onDone) {
    this.chunks = []; this.elapsed = 0; this.speech = false; this.silence = 0; this.noise = 0; this.noiseN = 0;
    this.onDone = onDone;
    this.recording = true;
    if (this.ctx && this.ctx.state === 'suspended' && this.ctx.resume) this.ctx.resume();
  };
  Recorder.prototype.onAudio = function (e) {
    if (!this.recording) return;
    var input = e.inputBuffer.getChannelData(0);
    var sum = 0;
    for (var i = 0; i < input.length; i++) sum += input[i] * input[i];
    var rms = Math.sqrt(sum / input.length);
    if (this.onLevel) this.onLevel(rms);
    this.chunks.push(new Float32Array(input));
    var dt = input.length / this.rate;
    this.elapsed += dt;
    if (this.elapsed < 0.35) { this.noise += rms; this.noiseN++; return; }
    var floor = this.noiseN ? this.noise / this.noiseN : 0.004;
    var thr = Math.min(0.05, Math.max(0.012, floor * 2.5));
    if (rms > thr) { this.speech = true; this.silence = 0; } else if (this.speech) { this.silence += dt; }
    if (this.speech && this.silence > 1.2) this.stop('done');
    else if (!this.speech && this.elapsed > 8) this.stop('nothing');
    else if (this.elapsed > 27) this.stop('done');
  };
  Recorder.prototype.stop = function (reason) {
    if (!this.recording) return;
    this.recording = false;
    if (this.onLevel) this.onLevel(0);
    var cb = this.onDone;
    this.onDone = null;
    var wav = null;
    var hasAudio = this.speech || (reason === 'manual' && this.elapsed > 0.6);
    if ((reason === 'done' || reason === 'manual') && hasAudio) wav = encodeWav(this.chunks, this.rate, 16000);
    else if (reason !== 'cancel') reason = 'nothing';
    this.chunks = [];
    if (cb) cb(wav, reason);
  };
  Recorder.prototype.close = function () {
    this.recording = false;
    try { if (this.node) this.node.disconnect(); if (this.source) this.source.disconnect(); } catch (e) { /* already gone */ }
    if (this.stream) this.stream.getTracks().forEach(function (t) { t.stop(); });
    if (this.ctx && this.ctx.close) { var p = this.ctx.close(); if (p && p.catch) p.catch(function () {}); }
    this.ready = false; this.ctx = null; this.stream = null; this.node = null; this.source = null;
  };

  function cleanForSpeech(text) {
    return String(text || '')
      .replace(/https?:\/\/\S+/g, '')
      .replace(/[*#`_>|~]/g, '')
      .replace(/[\u2600-\u27BF]/g, '')
      .replace(/[\uD83C-\uDBFF][\uDC00-\uDFFF]/g, '')
      .replace(/·/g, ',')
      .replace(/\s+/g, ' ')
      .trim();
  }
  function sentences(text) {
    var parts = text.match(/[^.!?।]+[.!?।]*/g) || [];
    var out = [], cur = '';
    for (var i = 0; i < parts.length; i++) {
      var p = parts[i].trim();
      if (!p) continue;
      if ((cur + ' ' + p).length > 180 && cur) { out.push(cur); cur = p; } else { cur = cur ? cur + ' ' + p : p; }
    }
    if (cur) out.push(cur);
    return out;
  }
  function pickVoice() {
    var synth = window.speechSynthesis;
    var voices = synth && synth.getVoices ? synth.getVoices() : [];
    function find(test) { for (var i = 0; i < voices.length; i++) if (test(voices[i])) return voices[i]; return null; }
    var natural = /natural|online|neural|enhanced|premium/i;
    return find(function (v) { return /en[-_]IN/i.test(v.lang) && natural.test(v.name); }) ||
      find(function (v) { return /hi[-_]IN/i.test(v.lang) && natural.test(v.name); }) ||
      find(function (v) { return /en[-_]IN/i.test(v.lang); }) ||
      find(function (v) { return /^hi/i.test(v.lang); }) || null;
  }
  if (window.speechSynthesis && window.speechSynthesis.getVoices) window.speechSynthesis.getVoices();

  // ------------------------------------------------------------------ meeting room
  var M = {
    open: false, active: false, busy: false, listening: false, speaking: false, startedAt: 0,
    mode: 'text', rec: null, recog: null, audio: null, unlockUrl: null, finishSpeak: null, emptyTries: 0
  };

  function voiceMode() {
    var canRecord = !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && (window.AudioContext || window.webkitAudioContext));
    if (S.data && S.data.voice === 'sarvam' && canRecord) return 'sarvam';
    if (window.SpeechRecognition || window.webkitSpeechRecognition) return 'browser';
    return 'text';
  }
  function setMode() {
    var text = M.mode === 'sarvam' ? 'Awaaz: Hindi (Sarvam)' : M.mode === 'browser' ? 'Awaaz: browser ki' : 'Sirf likh kar';
    setText($('meet-mode'), text);
  }
  function setPa(text, mode) {
    setText($('pa-state'), text);
    var tile = $('tile-pa');
    tile.classList.toggle('speaking', mode === 'speaking');
    tile.classList.toggle('thinking', mode === 'thinking');
  }
  function setMe(text, mode) {
    setText($('me-state'), text);
    $('tile-me').classList.toggle('listening', mode === 'listening');
  }
  function setLevel(rms) {
    var pct = Math.min(100, Math.round(rms * 600));
    $('mic-level').style.width = pct + '%';
  }
  function updateMic() { $('btn-mic').classList.toggle('on', M.listening); }

  function caption(kind, text) {
    var box = $('captions');
    var div = el('div', 'cap ' + kind);
    if (kind === 'me' || kind === 'pa' || kind === 'interim') {
      div.appendChild(el('b', null, kind === 'pa' ? 'PA' : 'Aap'));
      div.appendChild(document.createTextNode(text));
    } else {
      div.textContent = text;
    }
    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
    while (box.children.length > 80) box.removeChild(box.firstChild);
    return div;
  }

  function unlockAudio() {
    try {
      if (!M.audio) { M.audio = new Audio(); M.audio.preload = 'auto'; }
      if (!M.unlockUrl) M.unlockUrl = URL.createObjectURL(encodeWav([new Float32Array(1600)], 16000, 16000));
      M.audio.src = M.unlockUrl;
      var p = M.audio.play();
      if (p && p.catch) p.catch(function () {});
    } catch (e) { /* playback will fall back to the browser voice */ }
    try {
      if (window.speechSynthesis && window.SpeechSynthesisUtterance) {
        var u = new SpeechSynthesisUtterance(' ');
        u.volume = 0;
        window.speechSynthesis.speak(u);
      }
    } catch (e) { /* no browser voice */ }
  }

  function ensureMic() {
    if (M.rec && M.rec.ready) return Promise.resolve(true);
    if (!M.rec) M.rec = new Recorder(setLevel);
    return M.rec.init().then(function () { return true; }, function () {
      caption('err', 'Mic ki permission nahi mili. Browser mein mic allow kijiye, ya likh kar baat kijiye.');
      M.mode = (window.SpeechRecognition || window.webkitSpeechRecognition) ? 'browser' : 'text';
      setMode();
      return false;
    });
  }

  function openMeeting() {
    unlockAudio();  // inside the click, so phones allow the PA's voice later
    M.mode = voiceMode();
    var micReady = M.mode === 'sarvam' ? ensureMic() : Promise.resolve(true);
    M.open = true;
    $('meeting').classList.remove('hidden');
    setText($('me-avatar'), ownerInitials());
    setText($('me-label'), 'Aap (' + ((S.data && S.data.owner) || 'CEO') + ')');
    setMode();
    updateMic();
    var st = S.data && S.data.meeting;
    if (st && st.active) {
      M.active = true;
      if (!M.startedAt) M.startedAt = Date.now() - elapsedMs(st.started_at, S.data.now_ist);
      $('captions').textContent = '';
      var lines = st.transcript || [];
      for (var i = 0; i < lines.length; i++) caption(lines[i].speaker === 'ceo' ? 'me' : 'pa', lines[i].text);
      caption('sys', 'Meeting jaari hai. Boliye ya likhiye.');
      setPa('Taiyaar');
      setMe('Mic band');
      return;
    }
    $('captions').textContent = '';
    M.startedAt = 0;
    setText($('meet-timer'), '00:00');
    caption('sys', 'Meeting shuru ho rahi hai… PA aapke liye brief taiyaar kar raha hai.');
    setPa('Soch raha hai…', 'thinking');
    setMe('Mic band');
    M.busy = true;
    micReady.then(function () {
      return api('/api/meeting/start', { json: { voice: M.mode !== 'text' } });
    }).then(function (r) {
      M.active = true;
      M.busy = false;
      M.startedAt = Date.now();
      refresh();
      caption('pa', r.text);
      return speak(r.text, r.audio).then(afterTurn);
    }, function (err) {
      M.busy = false;
      setPa('Taiyaar');
      caption('err', 'Meeting shuru nahi ho payi: ' + err.message);
    });
  }

  function elapsedMs(startedAt, nowIst) {
    var a = Date.parse(String(startedAt || '').replace(' ', 'T'));
    var b = Date.parse(String(nowIst || '').replace(' ', 'T'));
    return isNaN(a) || isNaN(b) ? 0 : Math.max(0, b - a);
  }

  function afterTurn() {
    if (M.speaking) return;
    if (!M.open || !M.active || M.busy) { if (!M.listening) setMe('Mic band'); return; }
    if ($('auto-listen').checked && M.mode !== 'text') startListening();
    else setMe('Mic band');
  }

  function startListening() {
    if (!M.open || !M.active || M.busy || M.listening) return;
    stopSpeaking();
    if (M.mode === 'sarvam') {
      if (!(M.rec && M.rec.ready)) { ensureMic().then(function (ok) { if (ok) startListening(); }); return; }
      M.listening = true;
      updateMic();
      setMe('Sun raha hoon… boliye', 'listening');
      M.rec.start(function (wav, reason) {
        M.listening = false;
        updateMic();
        if (!M.open) return;
        if (reason === 'cancel') { setMe('Mic band'); return; }
        if (!wav) { nothingHeard(false); return; }
        sendVoice(wav);
      });
    } else if (M.mode === 'browser') {
      listenBrowser();
    }
  }

  function stopListening(cancel) {
    if (M.rec && M.listening && M.mode === 'sarvam') M.rec.stop(cancel ? 'cancel' : 'manual');
    if (M.recog) { try { if (cancel) M.recog.abort(); else M.recog.stop(); } catch (e) { /* already stopped */ } }
  }

  function nothingHeard(fromServer) {
    M.emptyTries++;
    if (fromServer) caption('sys', 'Awaaz saaf nahi aayi, dobara boliye.');
    if (M.emptyTries >= 3) { M.emptyTries = 0; setMe('Mic band · bolne ke liye mic dabaiye'); return; }
    afterTurn();
  }

  function sendVoice(wav) {
    M.busy = true;
    setMe('Mic band');
    setPa('Sun kar samajh raha hai…', 'thinking');
    var form = new FormData();
    form.append('audio', wav, 'speech.wav');
    api('/api/meeting/voice', { form: form }).then(function (r) {
      M.busy = false;
      if (!r.heard) { setPa('Taiyaar'); nothingHeard(true); return; }
      M.emptyTries = 0;
      caption('me', r.heard);
      caption('pa', r.reply);
      return speak(r.reply, r.audio).then(afterTurn);
    }, function (err) {
      M.busy = false;
      setPa('Taiyaar');
      caption('err', err.message);
      setMe('Mic band');
    });
  }

  function sendText(text, fromVoice) {
    if (!M.active) { toast('Meeting abhi shuru nahi hui.'); return; }
    if (M.busy) { toast('PA abhi jawab de raha hai, ek second…'); return; }
    stopSpeaking();
    stopListening(true);
    M.busy = true;
    caption('me', text);
    setPa('Soch raha hai…', 'thinking');
    setMe('Mic band');
    api('/api/meeting/say', { json: { text: text, voice: M.mode !== 'text' } }).then(function (r) {
      M.busy = false;
      caption('pa', r.reply);
      return speak(r.reply, r.audio).then(function () { if (fromVoice) afterTurn(); });
    }, function (err) {
      M.busy = false;
      setPa('Taiyaar');
      caption('err', err.message);
    });
  }

  function listenBrowser() {
    var SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    var rec;
    try { rec = new SR(); } catch (e) { M.mode = 'text'; setMode(); return; }
    M.recog = rec;
    rec.lang = 'hi-IN';
    rec.interimResults = true;
    rec.continuous = false;
    rec.maxAlternatives = 1;
    var finalText = '', interimEl = null, denied = false;
    rec.onresult = function (e) {
      var interim = '';
      for (var i = e.resultIndex; i < e.results.length; i++) {
        var r = e.results[i];
        if (r.isFinal) finalText += r[0].transcript + ' '; else interim += r[0].transcript;
      }
      var live = (finalText + interim).trim();
      if (!live) return;
      if (!interimEl) interimEl = caption('interim', live);
      else interimEl.lastChild.textContent = live;
    };
    rec.onerror = function (e) {
      if (e.error === 'not-allowed' || e.error === 'service-not-allowed') {
        denied = true;
        caption('err', 'Mic ki permission nahi mili. Browser mein mic allow kijiye, ya likh kar baat kijiye.');
      }
    };
    rec.onend = function () {
      M.listening = false;
      M.recog = null;
      updateMic();
      if (interimEl && interimEl.parentNode) interimEl.parentNode.removeChild(interimEl);
      if (!M.open || !M.active) return;
      var text = finalText.trim();
      if (text) { M.emptyTries = 0; sendText(text, true); } else if (denied) { setMe('Mic band'); } else { nothingHeard(false); }
    };
    try {
      rec.start();
      M.listening = true;
      updateMic();
      setMe('Sun raha hoon… boliye', 'listening');
    } catch (e) {
      M.recog = null;
      M.listening = false;
      updateMic();
    }
  }

  function speak(text, audioB64) {
    stopSpeaking();
    return new Promise(function (resolve) {
      var finished = false;
      var finish = function () {
        if (finished) return;
        finished = true;
        if (M.finishSpeak === finish) { M.finishSpeak = null; M.speaking = false; setPa('Taiyaar'); }
        resolve();
      };
      if (!M.open) { finish(); return; }
      M.finishSpeak = finish;
      M.speaking = true;
      setPa('Bol raha hai…', 'speaking');
      var fallback = function () { if (!finished) speakBrowser(text, finish); };
      if (audioB64 && M.audio) {
        M.audio.onended = finish;
        M.audio.onerror = fallback;
        M.audio.src = 'data:audio/mpeg;base64,' + audioB64;
        var p = M.audio.play();
        if (p && p.catch) p.catch(fallback);
      } else {
        speakBrowser(text, finish);
      }
    });
  }

  function speakBrowser(text, finish) {
    var synth = window.speechSynthesis;
    if (!synth || !window.SpeechSynthesisUtterance) { finish(); return; }
    var parts = sentences(cleanForSpeech(text));
    if (!parts.length) { finish(); return; }
    var voice = pickVoice();
    var left = parts.length;
    for (var i = 0; i < parts.length; i++) {
      var u = new SpeechSynthesisUtterance(parts[i]);
      if (voice) { u.voice = voice; u.lang = voice.lang; } else { u.lang = 'hi-IN'; }
      u.onend = u.onerror = function () { left--; if (left <= 0) finish(); };
      synth.speak(u);
    }
    setTimeout(finish, Math.min(90000, 3000 + text.length * 110));  // some browsers never send "end"
  }

  function stopSpeaking() {
    if (M.audio) {
      M.audio.onended = null;
      M.audio.onerror = null;
      try { M.audio.pause(); } catch (e) { /* nothing playing */ }
    }
    if (window.speechSynthesis) { try { window.speechSynthesis.cancel(); } catch (e) { /* no voice */ } }
    var f = M.finishSpeak;
    if (f) f();
  }

  function micClick() {
    if (!M.active) { toast(M.busy ? 'Meeting shuru ho rahi hai, ek second…' : 'Meeting abhi shuru nahi hui.'); return; }
    if (M.speaking) { stopSpeaking(); startListening(); return; }
    if (M.listening) { stopListening(false); return; }
    if (M.busy) { toast('PA abhi jawab de raha hai, ek second…'); return; }
    if (M.mode === 'text') { toast('Is browser mein awaaz nahi chalegi. Likh kar baat kijiye, ya Chrome/Safari kholiye.'); $('meet-input').focus(); return; }
    M.emptyTries = 0;
    startListening();
  }

  function closeMeeting() {
    M.open = false;
    stopSpeaking();
    stopListening(true);
    if (M.rec) { M.rec.close(); M.rec = null; }
    M.listening = false;
    updateMic();
    setLevel(0);
    $('meeting').classList.add('hidden');
  }

  function endMeeting() {
    if (!M.active) { closeMeeting(); return; }
    if (M.busy) { toast('PA abhi jawab de raha hai, ek second…'); return; }
    stopSpeaking();
    stopListening(true);
    M.busy = true;
    setPa('Summary bana raha hai…', 'thinking');
    caption('sys', 'Meeting khatam ho rahi hai… summary aur tasks ban rahe hain.');
    api('/api/meeting/end', { json: {} }).then(function (r) {
      M.busy = false;
      M.active = false;
      M.startedAt = 0;
      closeMeeting();
      openSummary(r);
      refresh();
    }, function (err) {
      M.busy = false;
      setPa('Taiyaar');
      caption('err', err.message);
    });
  }

  function openSummary(r) {
    S.summaryOpen = true;
    setText($('summary-text'), r.summary || 'Summary nahi bana.');
    var tasks = r.tasks || [];
    var ul = $('summary-tasks');
    ul.textContent = '';
    for (var i = 0; i < tasks.length; i++) ul.appendChild(taskItem({ text: tasks[i].text, agent: tasks[i].agent, priority: tasks[i].priority }, false));
    $('summary-tasks-title').classList.toggle('hidden', !tasks.length);
    $('btn-save').classList.toggle('hidden', !tasks.length);
    setText($('btn-discard'), tasks.length ? 'Nahi, chhod do' : 'Theek hai');
    $('summary').classList.remove('hidden');
    S.bannerSig = null;
  }

  function confirmSummary(save) {
    $('btn-save').disabled = true;
    $('btn-discard').disabled = true;
    api('/api/meeting/confirm', { json: { save: save } }).then(function (r) {
      toast(r.saved ? r.saved + ' task save ho gaye' : 'Theek hai, tasks save nahi kiye');
    }, function (err) { toast(err.message, true); }).then(function () {
      $('btn-save').disabled = false;
      $('btn-discard').disabled = false;
      $('summary').classList.add('hidden');
      S.summaryOpen = false;
      S.bannerSig = null;
      loadMeetings();
      refresh();
    });
  }

  // ------------------------------------------------------------------ wiring
  function bindUI() {
    $('login-form').addEventListener('submit', login);
    $('btn-logout').addEventListener('click', logout);
    $('btn-meeting').addEventListener('click', openMeeting);
    $('d-close').addEventListener('click', closeDrawer);
    $('scrim').addEventListener('click', closeDrawer);
    $('d-form').addEventListener('submit', sendChat);
    $('d-reset').addEventListener('click', resetChat);
    $('btn-mic').addEventListener('click', micClick);
    $('btn-end').addEventListener('click', endMeeting);
    $('btn-minimize').addEventListener('click', function () { closeMeeting(); refresh(); });
    $('btn-save').addEventListener('click', function () { confirmSummary(true); });
    $('btn-discard').addEventListener('click', function () { confirmSummary(false); });
    $('meet-form').addEventListener('submit', function (e) {
      e.preventDefault();
      var input = $('meet-input');
      var text = input.value.trim();
      if (!text) return;
      input.value = '';
      sendText(text, false);
    });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && S.selected) closeDrawer(); });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
})();
