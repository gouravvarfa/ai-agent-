/* Agent Office front-end. No framework, no external scripts.
   The page is built once and then updated in place every few seconds, so nothing flickers.
   Everyone in the office (the agents and the CEO) is an illustrated person drawn here in SVG. */
'use strict';
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var SVGNS = 'http://www.w3.org/2000/svg';
  var XLINK = 'http://www.w3.org/1999/xlink';
  var POLL_MS = 4000;
  var EXIT_MS = 180;  // must match the .closing animations in app.css
  var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  var STATUS_LABEL = { on_duty: 'On duty', working: 'Working', warning: 'Needs attention', alert: 'Problem', off: 'Joining soon' };
  var LOGIN_TEAM = ['pa', 'watchman', 'incident', 'developer', 'tester'];
  var reduceMotion = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;

  var S = {
    data: null, offset: 0, selected: null, chats: {}, pollTimer: null, built: false,
    units: {}, cards: {}, teamBuilt: false,
    meetRoom: null, ops: null, ceo: null, ceoOwner: null, bizSub: null, clockHands: null, handSig: '', signs: [],
    defs: null, rooms: null,
    bannerSig: null, drawerFeedSig: null, dPres: null,
    offline: null, summaryOpen: false, chatBusy: false, pending: null
  };

  // ------------------------------------------------------------------ helpers
  function svg(tag, attrs, parent) {
    var node = document.createElementNS(SVGNS, tag);
    if (attrs) { for (var k in attrs) { if (Object.prototype.hasOwnProperty.call(attrs, k)) node.setAttribute(k, attrs[k]); } }
    if (parent) parent.appendChild(node);
    return node;
  }
  function text(parent, x, y, cls, value) {
    var t = svg('text', { x: x, y: y, 'class': cls }, parent);
    t.textContent = value;
    return t;
  }
  function el(tag, cls, value) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (value !== undefined && value !== null) node.textContent = value;
    return node;
  }
  function setText(node, value) { if (node && node.textContent !== value) node.textContent = value; }
  function setClass(node, cls) { if (node && node.getAttribute('class') !== cls) node.setAttribute('class', cls); }
  function clip(value, n) { value = String(value || ''); return value.length > n ? value.slice(0, n - 1) + '…' : value; }
  function hhmm(at) { if (!at) return ''; var s = String(at); var t = s.indexOf(' ') >= 0 ? s.split(' ')[1] : s; return t.slice(0, 5); }
  function fmtDate(iso) {
    if (!iso) return '';
    var p = String(iso).slice(0, 10).split('-');
    if (p.length !== 3) return iso;
    return parseInt(p[2], 10) + ' ' + MONTHS[parseInt(p[1], 10) - 1];
  }
  function fmtDur(sec) { sec = Math.max(0, Math.round(sec)); var m = Math.floor(sec / 60); var s = sec % 60; return m + ':' + (s < 10 ? '0' : '') + s; }
  function serverNow() { return Date.now() / 1000 + S.offset; }
  function nextIn(a) { return a && a.next_at ? fmtDur(a.next_at - serverNow()) : ''; }
  function agentMap() { var m = {}; var list = (S.data && S.data.agents) || []; for (var i = 0; i < list.length; i++) m[list[i].id] = list[i]; return m; }
  function agentById(id) { return agentMap()[id]; }
  function ownerName() { return (S.data && S.data.owner) || 'CEO'; }
  function personOf(a) { return (a && (a.person || a.name)) || ''; }   // her own name; a.name is the role
  function paName() { return personOf(agentById('pa')) || 'PA'; }
  function exitMs() { return reduceMotion && reduceMotion.matches ? 0 : EXIT_MS; }
  function istParts(date) {
    var t;
    try { t = date.toLocaleTimeString('en-GB', { timeZone: 'Asia/Kolkata', hour12: false }); } catch (e) { t = date.toTimeString().slice(0, 8); }
    var p = t.split(':');
    return { text: t, h: parseInt(p[0], 10) || 0, m: parseInt(p[1], 10) || 0, s: parseInt(p[2], 10) || 0 };
  }
  function nowHHMM() { return istParts(new Date(serverNow() * 1000)).text.slice(0, 5); }
  function prettyState(s) { s = String(s || '-'); return s.length > 1 ? s.charAt(0) + s.slice(1).toLowerCase() : s; }

  function hexToRgb(hex) { var n = parseInt(String(hex).slice(1), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; }
  function mix(hex, other, t) {
    var a = hexToRgb(hex), b = hexToRgb(other), out = '#';
    for (var i = 0; i < 3; i++) { var v = Math.round(a[i] + (b[i] - a[i]) * t); out += (v < 16 ? '0' : '') + v.toString(16); }
    return out;
  }
  function darker(hex, t) { return mix(hex, '#000000', t); }
  function lighter(hex, t) { return mix(hex, '#ffffff', t); }
  function rand(n) { var x = Math.sin(n * 12.9898) * 43758.5453; return x - Math.floor(x); }

  // ------------------------------------------------------------------ layers: open softly, close a little quicker
  var layerTimers = {};
  function showLayer(node) {
    if (layerTimers[node.id]) { clearTimeout(layerTimers[node.id]); layerTimers[node.id] = null; }
    node.classList.remove('closing');
    node.classList.remove('hidden');
  }
  function hideLayer(node) {
    if (node.classList.contains('hidden') || layerTimers[node.id]) return;
    node.classList.add('closing');
    layerTimers[node.id] = setTimeout(function () {
      layerTimers[node.id] = null;
      node.classList.add('hidden');
      node.classList.remove('closing');
    }, exitMs());
  }
  function syncLock() {
    var root = document.documentElement;
    root.classList.toggle('locked', !!(S.selected || M.open || S.summaryOpen));
    root.classList.toggle('meeting-open', !!M.open);
    syncWorld();
  }

  var toastTimer = null;
  function toast(message, isErr) {
    var t = $('toast');
    t.textContent = message;
    t.className = 'toast' + (isErr ? ' err' : '');
    showLayer(t);
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { hideLayer(t); }, 4200);
  }

  // ------------------------------------------------------------------ people
  // Each look is a plain description; change a line here to change how someone looks.
  // Every agent is a woman with her own name (it comes from the server); the CEO is drawn as before.
  // Faces differ the way the illustration guides advise: hair, skin, lips and accessories, not one copied face.
  var LOOKS = {
    ceo:       { skin: '#c68b5e', hair: '#1c1714', style: 'side', outfit: 'blazer', top: '#1f3a5f', shirt: '#ffffff', pants: '#1c2f4d', props: ['lamp', 'papers'] },
    // the CEO asked for fair skin; the tones still differ a little so no two women look the same
    pa:        { fem: true, skin: '#f6d3bd', hair: '#2a1813', style: 'wavy', outfit: 'blazer', top: '#6d5bd0', shirt: '#f5f3ff', lips: '#d14d6b', iris: '#5a3a28', shadow: '#e2a1b4', acc: ['earrings', 'necklace'], props: ['plant'] },
    manager:   { fem: true, skin: '#f1c7a6', hair: '#1d1512', style: 'bun', outfit: 'blazer', top: '#3f4a5c', shirt: '#fff7ed', lips: '#b8325a', iris: '#4a2e1f', shadow: '#c9a0c8', acc: ['glasses', 'earrings'], props: ['papers', 'mug'] },
    watchman:  { fem: true, skin: '#f3cbb0', hair: '#151112', style: 'braid', outfit: 'shirt', top: '#0f9f6e', lips: '#c94a63', iris: '#3f2a1d', shadow: '#e6ad8f', acc: ['headset', 'bindi', 'studs'], props: ['mug'] },
    incident:  { fem: true, skin: '#f8dcc8', hair: '#5a2a17', style: 'long', outfit: 'tee', top: '#e5484d', lips: '#d9506a', iris: '#6b4a2b', shadow: '#e9a9a0', acc: ['headset', 'studs'], props: ['papers'] },
    developer: { fem: true, skin: '#efc19f', hair: '#161214', style: 'curls', outfit: 'hoodie', top: '#2563eb', lips: '#b84a5e', iris: '#4a2e1f', shadow: '#c8a2d6', acc: ['glasses', 'studs'], props: ['mug'] },
    tester:    { fem: true, skin: '#f5d0b5', hair: '#2b1a12', style: 'ponytail', outfit: 'shirt', top: '#0891b2', lips: '#d14d6b', iris: '#5a3a28', shadow: '#e8b48a', acc: ['earrings'], props: ['plant'] },
    support:   { fem: true, skin: '#f2c8aa', hair: '#1c1917', style: 'bangs', outfit: 'tee', top: '#db2777', lips: '#c43c5c', iris: '#3f2a1d', shadow: '#e3a3b5', acc: ['headset'] },
    content:   { fem: true, skin: '#fae0cf', hair: '#6b3a1a', style: 'bob', outfit: 'tee', top: '#9333ea', lips: '#e05a7a', iris: '#7a5230', shadow: '#e9b3c2', acc: ['earrings'] },
    sales:     { fem: true, skin: '#f0c3a2', hair: '#1b1416', style: 'sweep', outfit: 'blazer', top: '#27303f', shirt: '#fde7ef', lips: '#b8304f', iris: '#3f2a1d', shadow: '#d2a0b0', acc: ['hoops'] },
    accounts:  { fem: true, skin: '#f4cdb2', hair: '#231a17', style: 'sleek', outfit: 'kurti', top: '#0d9488', trim: '#f2c94c', dupatta: '#fde68a', lips: '#c94a63', iris: '#4a2e1f', shadow: '#e6ad8f', acc: ['glasses', 'bindi', 'earrings'] }
  };
  function tintFor(id) {
    if (id === 'ceo') return '#e0e7ff';
    var a = agentById(id);
    return lighter((a && a.color) || (LOOKS[id] && LOOKS[id].top) || '#6366f1', 0.84);
  }

  // Coordinates: the face is centred at (0,-73); y=0 is the desk top for people sitting at a desk.
  var TORSO = 'M -27 6 L -27 -30 C -27 -43 -20 -50.5 -9 -51.5 L 9 -51.5 C 20 -50.5 27 -43 27 -30 L 27 6 Z';
  var HAIR = {
    short: 'M -14.2 -70.5 C -15.6 -83 -9.5 -91.6 0.5 -91.6 C 10.5 -91.6 15.8 -83.5 14.2 -70.5 C 13.2 -76.4 11.6 -79.8 8.6 -81.4 C 4 -79.6 -3.5 -80 -8.8 -82.4 C -11.6 -79.8 -13.5 -75.8 -14.2 -70.5 Z',
    side: 'M -14.3 -70 C -15.8 -84 -8.5 -92.2 1.5 -92 C 11 -91.8 16.2 -84 14.3 -70 C 13.4 -75.6 12 -79 9.8 -80.6 C 5 -83 -2.5 -83.2 -7.8 -80 C -10.6 -78 -13 -75 -14.3 -70 Z',
    buzz: 'M -13.9 -72 C -14.6 -84.5 -8 -90 0 -90 C 8 -90 14.6 -84.5 13.9 -72 C 12.6 -78.6 8 -82.6 0 -82.6 C -8 -82.6 -12.6 -78.6 -13.9 -72 Z',
    long: 'M -15.4 -43.6 C -17.4 -74 -11 -92 0 -92 C 11 -92 17.4 -74 15.4 -43.6 C 14.6 -42 12.6 -42 11.8 -43.6 C 12 -52 12.4 -60 12.2 -66 C 12 -72 11 -77 8.2 -80.4 C 4.5 -78.6 -1.5 -78 -6.5 -80.2 C -10 -77 -12 -72 -12.2 -66 C -12.4 -60 -12 -52 -11.8 -43.6 C -12.6 -42 -14.6 -42 -15.4 -43.6 Z',
    wavy: 'M -18 -37 C -21 -44 -17.5 -48 -19.5 -54 C -21.5 -60 -17.6 -64 -18.6 -70 C -19.6 -84 -10.5 -93.5 1 -93.2 C 12 -93 18.8 -85 18.2 -71 C 18 -64 21.8 -60 19.6 -54 C 17.6 -48 21 -44 17.6 -37 C 16 -35.4 13.2 -35.6 12.4 -37.6 C 13.8 -44 11.4 -48 12.8 -55 C 13.4 -62 12.6 -70 11.6 -75 C 10.4 -79.6 6.4 -82.4 2.2 -82.8 C -3.6 -82.6 -8.8 -80 -11.2 -75.4 C -12.6 -70 -13.4 -62 -12.8 -55 C -11.6 -48 -14 -44 -12.6 -37.6 C -13.6 -35.6 -16.6 -35.4 -18 -37 Z',
    bangs: 'M -15.8 -41.6 C -18 -70 -13.2 -92.6 0 -92.6 C 13.2 -92.6 18 -70 15.8 -41.6 C 14.8 -40.2 12.8 -40.2 12 -41.6 C 12.6 -55.6 13 -67.6 12.3 -77 C 7.2 -76.2 -7.2 -76.2 -12.3 -77 C -13 -67.6 -12.6 -55.6 -12 -41.6 C -12.8 -40.2 -14.8 -40.2 -15.8 -41.6 Z',
    sweep: 'M 14.8 -64 C 16.4 -84 8.6 -93 -1.4 -92.6 C -12.6 -92.2 -19 -83 -18.4 -69.6 C -18.2 -60 -21 -51.6 -18.8 -40.2 C -17.4 -38 -14 -37.8 -13 -40.6 C -13.6 -50 -12.8 -60 -12.4 -66.4 C -11.8 -72.6 -9.6 -77.6 -5.4 -80.6 C -0.8 -83.4 6 -83.2 10 -80.2 C 12.8 -78.2 14.2 -72 14.8 -64 Z',
    sleek: 'M -14.3 -68 C -15.7 -84.2 -8.6 -91.6 0 -91.6 C 8.6 -91.6 15.7 -84.2 14.3 -68 C 13.3 -76 9.8 -81 0.9 -81.4 L 0 -80 L -0.9 -81.4 C -9.8 -81 -13.3 -76 -14.3 -68 Z',
    braid: 'M -14.4 -69 C -15.8 -84 -8.8 -91.8 0.4 -91.6 C 9.4 -91.4 15.8 -84.4 14.6 -69 C 13.6 -75.6 10.6 -80.2 4.4 -81.6 C -2.4 -82.4 -10.4 -78.6 -14.4 -69 Z',
    curls: 'M -14.8 -67 C -15.6 -84.6 -8 -91.2 0.4 -91.2 C 8.8 -91.2 15.6 -84.6 14.8 -67 C 13.6 -74.6 10 -80 1 -80.4 C -8 -80.2 -13.2 -75 -14.8 -67 Z',
    bun: 'M -14 -70 C -15.4 -84 -8.6 -91 0 -91 C 8.6 -91 15.4 -84 14 -70 C 12.8 -76.8 9 -81.4 0 -81.8 C -9 -81.4 -12.8 -76.8 -14 -70 Z',
    bob: 'M -15.4 -62 C -17.4 -80 -10.5 -92 0 -92 C 10.5 -92 17.4 -80 15.4 -62 C 15 -60.6 13.4 -60.4 12.4 -61.4 C 12.8 -69 12.4 -75.5 11 -78.8 C 6 -77.2 -6 -77.2 -11 -78.8 C -12.4 -75.5 -12.8 -69 -12.4 -61.4 C -13.4 -60.4 -15 -60.6 -15.4 -62 Z'
  };
  HAIR.ponytail = HAIR.bun;
  var HAIR_BACK = {   // the hair that falls behind the shoulders; the body is drawn over it
    long: 'M -16.6 -78 C -18.8 -62 -19.2 -48 -16.8 -38 L 16.8 -38 C 19.2 -48 18.8 -62 16.6 -78 Z',
    wavy: 'M -19 -76 C -22 -62 -22.5 -50 -19.6 -40 L 19.6 -40 C 22.5 -50 22 -62 19 -76 Z',
    bangs: 'M -17 -76 C -19.4 -60 -19.6 -48 -17.4 -38 L 17.4 -38 C 19.6 -48 19.4 -60 17 -76 Z',
    sweep: 'M -18 -76 C -20.6 -62 -21 -50 -18.6 -40 L 14.6 -46 C 16.4 -54 16.6 -62 15.4 -72 Z',
    sleek: 'M -14.2 -68 C -16.6 -62 -14.6 -56.4 -9 -55.6 L 9 -55.6 C 14.6 -56.4 16.6 -62 14.2 -68 Z'
  };
  // curly hair is a cloud of circles: one ring behind the shoulders, one framing the face
  var CURLS_BACK = [[-17.4, -66, 6], [17.4, -66, 6], [-18.4, -57, 5.8], [18.4, -57, 5.8], [-17.6, -48.4, 5.2], [17.6, -48.4, 5.2], [-13.6, -44.6, 4.2], [13.6, -44.6, 4.2]];
  var CURLS_FRONT = [[-12.8, -80.4, 5.4], [-8.6, -87, 6.2], [-1.6, -90.4, 6.6], [5.8, -89.4, 6.4], [11.6, -84.6, 5.8], [14.8, -77.4, 5], [-15.4, -73, 5], [16, -69.6, 4.6],
    [-16.2, -65, 4.6], [16.4, -61.6, 4.4], [-16.6, -57, 4.4], [16.6, -53.6, 4.2], [-16.4, -49.6, 4.2], [16.2, -46.6, 4], [-6.4, -83.6, 3.4], [-0.4, -84.6, 3.6], [5.8, -83.4, 3.4]];
  // a few strokes give hair its fall and its shine: [path, 1 for a highlight or 0 for a darker strand]
  var HAIR_LINES = {
    wavy: [['M -15.6 -66 C -17 -58 -14.6 -52 -16 -44 M 15.6 -66 C 17 -58 14.6 -52 16 -44', 0], ['M -6 -90.4 C -11.4 -88 -14.6 -82 -15.6 -74', 1]],
    long: [['M -4 -90.6 C -9.6 -89 -13.4 -83.4 -14.2 -74', 1]],
    bangs: [['M -7 -77 L -6.2 -81.6 M -1.2 -76.6 L -0.8 -81.8 M 4.6 -76.8 L 4 -81.4', 0], ['M -4 -90.8 C -9.6 -89.2 -13 -84.8 -14.2 -79', 1]],
    sweep: [['M -15.4 -70 C -16.4 -60 -14.6 -52 -16.2 -43 M 6.4 -82.6 C -2 -80 -8.6 -75.4 -11.4 -67', 0], ['M 2 -91.4 C -7.4 -90.6 -14.4 -84.6 -16.4 -75', 1]],
    sleek: [['M -2 -81 C -7.6 -80.4 -11.6 -76.6 -13.2 -70.6 M 2 -81 C 7.6 -80.4 11.6 -76.6 13.2 -70.6', 0], ['M -3.6 -90 C -9 -88.4 -12.6 -84 -13.6 -78', 1]],
    braid: [['M -3.2 -90.6 C -9.4 -88.6 -13 -83 -13.8 -76', 1]],
    bob: [['M -4 -90.6 C -9.6 -89 -13.4 -84 -14.4 -76', 1]],
    bun: [['M -3.6 -89.6 C -8.8 -88 -12.2 -84 -13 -77.6', 1]]
  };
  HAIR_LINES.ponytail = HAIR_LINES.bun;
  var BRAID = [[13.6, -64], [14.4, -58.6], [14.9, -53.2], [15.1, -47.8], [15, -42.4]];
  // a woman's face: a softer chin, lined eyes with a lash flick, thin arched brows and coloured lips
  var TORSO_F = 'M -25 6 L -25 -29.5 C -25 -42.5 -18.6 -50.5 -8.6 -51.5 L 8.6 -51.5 C 18.6 -50.5 25 -42.5 25 -29.5 L 25 6 Z';
  var FACE_F = 'M -13.4 -75.2 C -13.5 -84.6 -7.4 -88.4 0 -88.4 C 7.4 -88.4 13.5 -84.6 13.4 -75.2 C 13.3 -67.2 9.7 -60.6 4.4 -58.6 C 1.6 -57.7 -1.6 -57.7 -4.4 -58.6 C -9.7 -60.6 -13.3 -67.2 -13.4 -75.2 Z';
  // the left eye and brow; the right ones are the same shapes mirrored
  var EYE_WHITE = 'M -8.4 -73.1 Q -5.6 -76.4 -2.4 -72.6 Q -5.4 -70.4 -8.4 -73.1 Z';
  var LID_LINE = 'M -2.3 -72.7 Q -5.6 -76.6 -8.5 -73.2 L -9.8 -74.3';
  var LASH_FLICKS = 'M -7.2 -74.5 L -8.2 -75.6 M -6 -74.8 L -6.5 -76';
  var LID_SHADOW = 'M -2.4 -72.8 Q -5.6 -78.9 -8.9 -73.6 Q -5.6 -76.1 -2.4 -72.8 Z';
  var BROW_F = 'M -2.9 -79.3 C -4.6 -80.6 -7.2 -81.4 -9.6 -78.7 C -7.2 -80.2 -4.8 -79.9 -2.9 -78.5 Z';
  var LIP_TOP = 'M -3.9 -64 C -2.7 -65 -1.2 -65.1 0 -64.3 C 1.2 -65.1 2.7 -65 3.9 -64 Q 0 -63 -3.9 -64 Z';
  var LIP_BOTTOM = 'M -3.9 -64 Q 0 -63 3.9 -64 C 2.8 -61.2 -2.8 -61.2 -3.9 -64 Z';
  var CURLS = [[-12.4, -79.2, 5.4], [-8.6, -86.6, 6.2], [-1.6, -90.2, 6.6], [6, -89.2, 6.4], [11.4, -83.6, 5.8], [13.6, -76.6, 4.6], [-13.8, -73.6, 4]];
  var BEARD = 'M -13 -72 C -13.4 -62 -7.5 -56.6 0 -56.6 C 7.5 -56.6 13.4 -62 13 -72 C 11.8 -66.6 8.6 -63.6 4.6 -64.2 C 2.6 -61.8 -2.6 -61.8 -4.6 -64.2 C -8.6 -63.6 -11.8 -66.6 -13 -72 Z';
  var MUSTACHE = 'M -5 -65.4 C -2.5 -67 2.5 -67 5 -65.4 C 2.6 -64.4 -2.6 -64.4 -5 -65.4 Z';
  var personCount = 0;

  function drawPerson(parent, look, opts) {
    opts = opts || {};
    var skin = look.skin, shade = darker(skin, 0.12), hair = look.hair, style = look.style || 'short', fem = !!look.fem, i;
    var g = svg('g', { 'class': 'person' + (opts.alive ? ' alive' : '') }, parent);
    if (opts.alive) {  // everyone blinks and breathes on their own rhythm
      personCount++;
      g.style.setProperty('--blink', (4.8 + rand(personCount) * 2.6).toFixed(2) + 's');
      g.style.setProperty('--blink-delay', '-' + (rand(personCount + 7.1) * 6).toFixed(2) + 's');
      g.style.setProperty('--breathe-delay', '-' + (rand(personCount + 3.3) * 4.8).toFixed(2) + 's');
    }
    if (opts.legs) drawLegs(g, look);
    if (HAIR_BACK[style]) svg('path', { d: HAIR_BACK[style], fill: darker(hair, 0.1) }, g);
    if (style === 'ponytail') svg('ellipse', { cx: 13.4, cy: -64.5, rx: 4.6, ry: 10.5, fill: darker(hair, 0.1), transform: 'rotate(-14 13.4 -64.5)' }, g);
    if (style === 'curls') curlCloud(g, CURLS_BACK, darker(hair, 0.1));

    var upper = svg('g', { 'class': 'upper' }, g);
    svg('rect', { x: fem ? -5 : -5.6, y: -61.5, width: fem ? 10 : 11.2, height: 13, rx: 3, fill: shade }, upper);
    svg('path', { d: fem ? TORSO_F : TORSO, fill: look.top }, upper);
    outfit(upper, look, shade);
    svg('ellipse', { cx: 0, cy: -58.6, rx: fem ? 5.4 : 6.2, ry: 2.1, fill: darker(skin, 0.3), 'fill-opacity': 0.28 }, upper);

    var head = svg('g', { 'class': 'head' }, upper);
    svg('ellipse', { cx: -13.6, cy: -72, rx: 2.8, ry: 3.6, fill: shade }, head);
    svg('ellipse', { cx: 13.6, cy: -72, rx: 2.8, ry: 3.6, fill: shade }, head);
    if (style === 'bun') svg('circle', { cx: 0, cy: -93.4, r: 6.6, fill: hair }, head);
    if (fem) svg('path', { d: FACE_F, fill: skin }, head);
    else svg('ellipse', { cx: 0, cy: -73, rx: 13.6, ry: 15.2, fill: skin }, head);
    if (look.beard) {
      svg('path', { d: BEARD, fill: hair, 'fill-opacity': 0.92 }, head);
      svg('path', { d: MUSTACHE, fill: hair }, head);
    }
    if (fem) {   // rosy blush on fair skin
      svg('ellipse', { cx: -8.8, cy: -66.8, rx: 2.9, ry: 1.7, fill: '#f47a9b', 'fill-opacity': 0.26 }, head);
      svg('ellipse', { cx: 8.8, cy: -66.8, rx: 2.9, ry: 1.7, fill: '#f47a9b', 'fill-opacity': 0.26 }, head);
    } else {
      svg('circle', { cx: -8.4, cy: -66.4, r: 2.4, fill: '#fb7185', 'fill-opacity': 0.16 }, head);
      svg('circle', { cx: 8.4, cy: -66.4, r: 2.4, fill: '#fb7185', 'fill-opacity': 0.16 }, head);
    }
    if (style === 'curly') {
      svg('path', { d: HAIR.buzz, fill: hair }, head);
      for (i = 0; i < CURLS.length; i++) svg('circle', { cx: CURLS[i][0], cy: CURLS[i][1], r: CURLS[i][2], fill: hair }, head);
    } else if (style === 'curls') {
      svg('path', { d: HAIR.curls, fill: hair }, head);
      curlCloud(head, CURLS_FRONT, hair);
    } else {
      svg('path', { d: HAIR[style] || HAIR.short, fill: hair }, head);
    }
    if (style === 'braid') drawBraid(head, hair);
    var strands = HAIR_LINES[style] || [];
    for (i = 0; i < strands.length; i++) {
      var shine = strands[i][1];
      svg('path', { d: strands[i][0], fill: 'none', stroke: shine ? lighter(hair, 0.32) : darker(hair, 0.3), 'stroke-width': shine ? 1.4 : 0.9, 'stroke-opacity': shine ? 0.5 : 0.6, 'stroke-linecap': 'round' }, head);
    }
    if (fem) {
      femFace(head, look, style);
    } else {
      if (style !== 'bob') {
        svg('path', { d: 'M -8.2 -77.2 Q -5.2 -79 -2.4 -77.5 M 2.4 -77.5 Q 5.2 -79 8.2 -77.2', fill: 'none', stroke: darker(hair, 0.05), 'stroke-width': 1.25, 'stroke-linecap': 'round' }, head);
      }
      var gaze = svg('g', { 'class': 'gaze' }, head);
      var eyes = svg('g', { 'class': 'eyes' }, gaze);
      svg('ellipse', { cx: -5, cy: -72.6, rx: 1.75, ry: 2.2, fill: '#1f1b2d' }, eyes);
      svg('ellipse', { cx: 5, cy: -72.6, rx: 1.75, ry: 2.2, fill: '#1f1b2d' }, eyes);
      svg('circle', { cx: -4.4, cy: -73.4, r: 0.6, fill: '#ffffff' }, eyes);
      svg('circle', { cx: 5.6, cy: -73.4, r: 0.6, fill: '#ffffff' }, eyes);
      svg('path', { d: 'M 0.3 -70.4 Q -1.6 -67.2 0.5 -66.6', fill: 'none', stroke: darker(skin, 0.24), 'stroke-width': 1.05, 'stroke-linecap': 'round' }, head);
      svg('path', { d: 'M -3.9 -63.6 Q 0 -60.6 3.9 -63.6', 'class': 'mouth', fill: 'none', stroke: '#8a3f35', 'stroke-width': 1.35, 'stroke-linecap': 'round' }, head);
    }
    if (opts.talk) svg('ellipse', { cx: 0, cy: -62.6, rx: 2.9, ry: 2, 'class': 'mouth-talk', fill: fem ? darker(look.lips || '#c0475f', 0.45) : '#7a2c25' }, head);
    accessories(head, look);
    if (opts.arms) drawArms(g, look);
    return g;
  }
  // A woman's face, the way flat-illustration guides draw it: almond eyes with a coloured iris, a lined lid
  // with a small wing and lashes, soft eyeshadow, shaped brows, a small nose and two-tone lips with a little gloss.
  function femFace(head, look, style) {
    var ink = '#1d120d', s;
    if (style !== 'bob' && style !== 'bangs') {   // a fringe covers the brows
      var brow = darker(look.hair, 0.04);
      svg('path', { d: BROW_F, fill: brow }, head);
      svg('path', { d: BROW_F, fill: brow, transform: 'scale(-1 1)' }, head);
    }
    var gaze = svg('g', { 'class': 'gaze' }, head);
    var eyes = svg('g', { 'class': 'eyes' }, gaze);   // everything in here blinks together
    for (s = -1; s <= 1; s += 2) {
      var side = svg('g', s > 0 ? { transform: 'scale(-1 1)' } : null, eyes);
      svg('path', { d: LID_SHADOW, fill: look.shadow || '#e3a3b5', 'fill-opacity': 0.55 }, side);
      svg('path', { d: EYE_WHITE, fill: '#ffffff' }, side);
      svg('ellipse', { cx: -5.3, cy: -72.9, rx: 1.45, ry: 1.25, fill: look.iris || '#4a2e1f' }, side);
      svg('circle', { cx: -5.3, cy: -72.9, r: 0.62, fill: '#120a06' }, side);
      svg('path', { d: LID_LINE, fill: 'none', stroke: ink, 'stroke-width': 0.95, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }, side);
      svg('path', { d: LASH_FLICKS, fill: 'none', stroke: ink, 'stroke-width': 0.6, 'stroke-linecap': 'round' }, side);
    }
    svg('circle', { cx: -4.75, cy: -73.4, r: 0.45, fill: '#ffffff' }, eyes);   // the light catches both eyes on the same side
    svg('circle', { cx: 5.85, cy: -73.4, r: 0.45, fill: '#ffffff' }, eyes);
    svg('path', { d: 'M 0.5 -71.6 Q -0.5 -69.6 0.1 -68.2', fill: 'none', stroke: darker(look.skin, 0.12), 'stroke-width': 0.6, 'stroke-opacity': 0.6, 'stroke-linecap': 'round' }, head);
    svg('path', { d: 'M -0.7 -67.7 Q 0.1 -66.9 1 -67.6', fill: 'none', stroke: darker(look.skin, 0.22), 'stroke-width': 0.75, 'stroke-linecap': 'round' }, head);
    var lips = look.lips || '#c0475f', mouth = svg('g', { 'class': 'mouth' }, head);
    svg('path', { d: LIP_TOP, fill: darker(lips, 0.12) }, mouth);
    svg('path', { d: LIP_BOTTOM, fill: lips }, mouth);
    svg('path', { d: 'M -3.8 -64 Q 0 -62.95 3.8 -64', fill: 'none', stroke: darker(lips, 0.38), 'stroke-width': 0.45, 'stroke-linecap': 'round' }, mouth);
    svg('ellipse', { cx: 0.8, cy: -62.5, rx: 1.2, ry: 0.42, fill: '#ffffff', 'fill-opacity': 0.45 }, mouth);
    svg('path', { d: 'M -4.1 -64.3 q -0.55 0.2 -0.6 0.8 M 4.1 -64.3 q 0.55 0.2 0.6 0.8', fill: 'none', stroke: darker(look.skin, 0.2), 'stroke-width': 0.4, 'stroke-opacity': 0.55, 'stroke-linecap': 'round' }, mouth);   // the corners lift into a smile
  }
  function curlCloud(parent, list, fill) {
    var c = svg('g', { fill: fill }, parent);
    for (var i = 0; i < list.length; i++) svg('circle', { cx: list[i][0], cy: list[i][1], r: list[i][2] }, c);
  }
  function drawBraid(head, hair) {   // a side braid over the right shoulder, tied with a small band
    var b = svg('g', null, head), edge = darker(hair, 0.32);
    svg('path', { d: 'M 11.4 -71.4 C 15.4 -70.4 16.4 -66.6 15.6 -63.4 L 11.6 -63.4 Z', fill: hair }, b);
    for (var i = 0; i < BRAID.length; i++) {
      var p = BRAID[i];
      svg('ellipse', { cx: p[0], cy: p[1], rx: 3.6, ry: 3.3, fill: hair, stroke: edge, 'stroke-width': 0.6, transform: 'rotate(' + (i % 2 ? 14 : -14) + ' ' + p[0] + ' ' + p[1] + ')' }, b);
    }
    svg('rect', { x: 12.9, y: -39.4, width: 4.2, height: 2, rx: 1, fill: '#f59e0b' }, b);
    svg('path', { d: 'M 13.1 -37.6 Q 15 -31.8 16.9 -37.6 Z', fill: hair }, b);
  }

  function outfit(p, look, shade) {
    var top = look.top, deep = darker(top, 0.2);
    if (look.outfit === 'blazer') {
      svg('path', { d: 'M -8.6 -51.5 L 0 -25 L 8.6 -51.5 Z', fill: look.shirt || '#ffffff' }, p);
      svg('path', { d: 'M -5.2 -51.5 L 0 -46 L 5.2 -51.5 Z', fill: shade }, p);
      if (look.tie) {
        svg('path', { d: 'M -1.8 -45.6 L 1.8 -45.6 L 2.8 -32.5 L 0 -28 L -2.8 -32.5 Z', fill: look.tie }, p);
        svg('path', { d: 'M -2.3 -48.4 L 2.3 -48.4 L 1.7 -45.4 L -1.7 -45.4 Z', fill: darker(look.tie, 0.18) }, p);
      }
      svg('path', { d: 'M -8.6 -51.5 L -2.2 -33 L -7.4 -36.4 L -12.4 -48.8 Z', fill: darker(top, 0.14) }, p);
      svg('path', { d: 'M 8.6 -51.5 L 2.2 -33 L 7.4 -36.4 L 12.4 -48.8 Z', fill: darker(top, 0.14) }, p);
      svg('circle', { cx: 0, cy: -19.5, r: 1.1, fill: darker(top, 0.35) }, p);
    } else if (look.outfit === 'shirt') {
      svg('path', { d: 'M -6 -51.5 L 0 -43.5 L 6 -51.5 Z', fill: shade }, p);
      svg('path', { d: 'M 0 -43.5 V 6', fill: 'none', stroke: deep, 'stroke-width': 0.9 }, p);
      svg('circle', { cx: 0, cy: -36, r: 0.9, fill: deep }, p);
      svg('circle', { cx: 0, cy: -26, r: 0.9, fill: deep }, p);
      svg('path', { d: 'M -6.6 -52.4 L -1.1 -44.2 L -9.6 -46.8 Z', fill: lighter(top, 0.22) }, p);
      svg('path', { d: 'M 6.6 -52.4 L 1.1 -44.2 L 9.6 -46.8 Z', fill: lighter(top, 0.22) }, p);
    } else if (look.outfit === 'hoodie') {
      svg('path', { d: 'M -13 -50.5 C -9 -41.5 9 -41.5 13 -50.5 C 9 -46.5 -9 -46.5 -13 -50.5 Z', fill: deep }, p);
      svg('path', { d: 'M -6 -51.5 Q 0 -46.8 6 -51.5 Z', fill: shade }, p);
      svg('path', { d: 'M -3.6 -44.4 L -4 -34.5 M 3.6 -44.4 L 4 -34.5', fill: 'none', stroke: lighter(top, 0.55), 'stroke-width': 1.1, 'stroke-linecap': 'round' }, p);
    } else if (look.outfit === 'kurti') {   // a kurti with an embroidered collar and yoke, and a dupatta over one shoulder
      var trim = look.trim || '#f2c94c';
      svg('path', { d: 'M -4.4 -51.5 L 0 -43.4 L 4.4 -51.5 Z', fill: shade }, p);
      svg('path', { d: 'M -7.4 -51.3 Q 0 -48.6 7.4 -51.3', fill: 'none', stroke: trim, 'stroke-width': 1.5, 'stroke-linecap': 'round' }, p);
      svg('path', { d: 'M 0 -43.4 V -28', fill: 'none', stroke: trim, 'stroke-width': 1, 'stroke-dasharray': '1.6 1.4' }, p);
      svg('path', { d: 'M -18.5 -45.4 Q 0 -35 18.5 -45.4', fill: 'none', stroke: trim, 'stroke-width': 1.3, 'stroke-dasharray': '0.1 2.6', 'stroke-linecap': 'round' }, p);
      if (look.dupatta) {
        svg('path', { d: 'M -25 -38 C -19.6 -45.6 -13 -50.4 -7.4 -51.5 L -3 -51.5 C -9.6 -46 -16 -35.6 -19.2 -20 L -25 -12 Z', fill: look.dupatta }, p);
        svg('path', { d: 'M -3 -51.5 C -9.6 -46 -16 -35.6 -19.2 -20', fill: 'none', stroke: darker(look.dupatta, 0.22), 'stroke-width': 0.8 }, p);
      }
    } else {
      svg('path', { d: 'M -7.4 -51.5 Q 0 -43.6 7.4 -51.5 Z', fill: shade }, p);
      svg('path', { d: 'M -7.4 -51.5 Q 0 -43.6 7.4 -51.5', fill: 'none', stroke: deep, 'stroke-width': 1.3 }, p);
    }
  }

  function accessories(head, look) {
    var acc = look.acc || [], s;
    if (acc.indexOf('bindi') >= 0) svg('circle', { cx: 0, cy: -78.4, r: 0.95, fill: '#c81e3a' }, head);
    if (acc.indexOf('necklace') >= 0) {
      svg('path', { d: 'M -6.4 -51.3 Q 0 -44.6 6.4 -51.3', fill: 'none', stroke: '#e2b65c', 'stroke-width': 0.8 }, head);
      svg('circle', { cx: 0, cy: -45.6, r: 1.2, fill: '#f4d27a', stroke: '#d4a24c', 'stroke-width': 0.4 }, head);
    }
    for (s = -1; s <= 1; s += 2) {
      if (acc.indexOf('studs') >= 0) svg('circle', { cx: 13.6 * s, cy: -67.4, r: 1, fill: '#f8fafc', stroke: '#cbd5e1', 'stroke-width': 0.4 }, head);
      if (acc.indexOf('hoops') >= 0) svg('circle', { cx: 13.9 * s, cy: -65, r: 2.6, fill: 'none', stroke: '#d4a017', 'stroke-width': 0.95 }, head);
    }
    if (acc.indexOf('glasses') >= 0) {
      var gl = svg('g', { fill: 'none', stroke: '#1f2937', 'stroke-width': 1 }, head);
      svg('circle', { cx: -5, cy: -72.6, r: 3.8, fill: '#ffffff', 'fill-opacity': 0.14 }, gl);
      svg('circle', { cx: 5, cy: -72.6, r: 3.8, fill: '#ffffff', 'fill-opacity': 0.14 }, gl);
      svg('path', { d: 'M -1.2 -73 Q 0 -74 1.2 -73 M -8.8 -73.2 L -13.4 -74.4 M 8.8 -73.2 L 13.4 -74.4' }, gl);
    }
    if (acc.indexOf('earrings') >= 0) {   // small gold drops
      for (s = -1; s <= 1; s += 2) {
        svg('circle', { cx: 13.6 * s, cy: -67.8, r: 1, fill: '#f59e0b' }, head);
        svg('ellipse', { cx: 13.6 * s, cy: -65.4, rx: 1.05, ry: 1.5, fill: '#fbbf24' }, head);
      }
    }
    if (acc.indexOf('headset') >= 0) {
      svg('path', { d: 'M -15 -73 C -16.4 -95 16.4 -95 15 -73', fill: 'none', stroke: '#334155', 'stroke-width': 2.3, 'stroke-linecap': 'round' }, head);
      svg('rect', { x: -18.6, y: -78.4, width: 5.6, height: 10, rx: 2.8, fill: '#334155' }, head);
      svg('rect', { x: 13, y: -78.4, width: 5.6, height: 10, rx: 2.8, fill: '#334155' }, head);
      svg('path', { d: 'M -15.6 -70 C -15 -62.5 -10.5 -60.4 -5.6 -61', fill: 'none', stroke: '#334155', 'stroke-width': 1.4, 'stroke-linecap': 'round' }, head);
      svg('circle', { cx: -4.8, cy: -61.1, r: 1.7, fill: '#475569' }, head);
    }
  }

  // Under an open desk you see the shins and shoes of whoever sits there; the floor is at y=44.6.
  function drawLegs(g, look) {
    var formal = look.outfit === 'blazer' || look.outfit === 'shirt';
    var pants = look.pants || (look.outfit === 'blazer' ? '#2f3747' : look.outfit === 'shirt' ? '#4b5563' : '#3f5f8f');
    var shoes = formal ? '#1f2430' : '#334155';
    var legs = svg('g', { 'class': 'legs' }, g);
    svg('rect', { x: -9.8, y: 4, width: 7.2, height: 37.5, rx: 2.6, fill: pants }, legs);
    svg('rect', { x: 2.6, y: 4, width: 7.2, height: 37.5, rx: 2.6, fill: pants }, legs);
    svg('path', { d: 'M -11.4 44.6 C -11.6 40.4 -9.4 39.2 -6.2 39.2 C -3 39.2 -0.9 40.4 -1.1 44.6 Z', fill: shoes }, legs);
    svg('path', { d: 'M 1.1 44.6 C 0.9 40.4 3 39.2 6.2 39.2 C 9.4 39.2 11.6 40.4 11.4 44.6 Z', fill: shoes }, legs);
  }

  function drawArms(g, look) {   // women get slimmer arms on their narrower shoulders
    var f = look.fem, a = f ? 22.6 : 24.5, b = f ? 28.8 : 31, c = f ? 30.4 : 32.5, e = f ? 25 : 26.5, hx = f ? 23.4 : 24.6;
    var arms = svg('g', { 'class': 'arms' }, g);
    svg('path', { d: 'M ' + -a + ' -41 C ' + -b + ' -31 ' + -c + ' -15 ' + -e + ' -3.6 M ' + a + ' -41 C ' + b + ' -31 ' + c + ' -15 ' + e + ' -3.6',
      fill: 'none', stroke: darker(look.top, 0.2), 'stroke-width': f ? 7.6 : 8.5, 'stroke-linecap': 'round' }, arms);
    svg('ellipse', { cx: -hx, cy: -1.8, rx: f ? 4.2 : 4.6, ry: f ? 3.1 : 3.3, fill: look.skin }, svg('g', { 'class': 'hand-l' }, arms));
    svg('ellipse', { cx: hx, cy: -1.8, rx: f ? 4.2 : 4.6, ry: f ? 3.1 : 3.3, fill: look.skin }, svg('g', { 'class': 'hand-r' }, arms));
  }

  // One drawing per person in a hidden sprite; small portraits reuse it with <use>.
  function buildSprite() {
    var sp = $('sprite');
    if (!sp || sp.firstChild) return;
    for (var id in LOOKS) {
      if (!Object.prototype.hasOwnProperty.call(LOOKS, id)) continue;
      drawPerson(svg('symbol', { id: 'pf-' + id, viewBox: '-32 -101 64 64' }, sp), LOOKS[id], {});
    }
  }
  function portrait(id, cls, status) {
    var wrap = el('div', 'pf' + (cls ? ' ' + cls : ''));
    var inner = el('div', 'pf-in');
    inner.style.setProperty('--tint', tintFor(id));
    var s = svg('svg', { viewBox: '0 0 64 64', 'aria-hidden': 'true', focusable: 'false' }, inner);
    svg('use', { href: '#pf-' + id, width: 64, height: 64 }, s);
    wrap.appendChild(inner);
    if (status) { wrap.pres = el('span', 'pres ' + status); wrap.appendChild(wrap.pres); }
    return wrap;
  }
  function livePortrait(box, id, talk) {  // a full drawing that blinks, breathes and can talk
    box.textContent = '';
    var inner = el('div', 'pf-in');
    inner.style.setProperty('--tint', tintFor(id));
    var s = svg('svg', { viewBox: '-32 -101 64 64', 'aria-hidden': 'true', focusable: 'false' }, inner);
    drawPerson(s, LOOKS[id] || LOOKS.pa, { alive: true, talk: !!talk });
    box.appendChild(inner);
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
          var msg = data && typeof data.detail === 'string' ? data.detail : ('Server error (' + res.status + '). Please try again.');
          var err = new Error(msg); err.status = res.status; throw err;
        }
        return data;
      });
    }, function () {
      var err = new Error('Couldn’t connect to the server. Please check your internet.'); err.status = 0; throw err;
    });
  }

  // ------------------------------------------------------------------ boot + login
  // Auto update: the page knows which version it is (index.html loads app.js?v=N). Every 15 seconds it asks the
  // server for version.json; when a newer one is live it reloads itself, but never during a meeting, an open
  // chat or while you are typing, and never more than once for the same version.
  var APP_VERSION = (function () {
    var el = document.querySelector('script[src*="app.js?v="]');
    var m = el && /[?&]v=([\w.-]+)/.exec(el.getAttribute('src'));
    return m ? m[1] : '';
  })();
  var VQ = APP_VERSION ? '?v=' + APP_VERSION : '';   // the drawings' addresses carry the version, so a new one is never taken from an old cache
  function checkForUpdate() {
    if (!APP_VERSION || !window.fetch) return;
    fetch('/static/version.json?t=' + Date.now(), { cache: 'no-store' }).then(function (r) { return r.ok ? r.json() : null; }).then(function (v) {
      if (!v || !v.version || String(v.version) === APP_VERSION) return;
      var busy = M.open || S.selected || S.summaryOpen || (document.activeElement && /INPUT|TEXTAREA/.test(document.activeElement.tagName));
      var tried = null; try { tried = sessionStorage.getItem('ao-updated-to'); } catch (e) {}
      if (busy || tried === String(v.version)) return;   // try again next minute; never loop on the same version
      try { sessionStorage.setItem('ao-updated-to', String(v.version)); } catch (e) {}
      toast('Updating to the new version\u2026');
      setTimeout(function () { location.reload(); }, 1200);
    }, function () {});
  }

  function boot() {
    setInterval(checkForUpdate, 15000);
    window.addEventListener('focus', checkForUpdate);
    document.addEventListener('visibilitychange', function () { if (!document.hidden) checkForUpdate(); });
    buildSprite();
    bindUI();
    api('/api/session').then(function (s) {
      $('btn-logout').classList.toggle('hidden', !s.pin_required);
      if (s.misconfigured) { showLogin('APP_PIN is not set on the server. Add APP_PIN in the Environment settings on Render.', true); return; }
      if (s.logged_in) showApp(); else showLogin('');
    }, function (err) { showLogin(err.message); });
    setInterval(tick, 1000);
    tick();
  }

  function showLogin(message, lock) {
    stopPolling();
    closeDrawer();
    if (M.open) closeMeeting();
    $('app').classList.add('hidden');
    $('login').classList.remove('hidden');
    var box = $('login-team');
    if (!box.firstChild) for (var i = 0; i < LOGIN_TEAM.length; i++) box.appendChild(portrait(LOGIN_TEAM[i]));
    $('login-error').textContent = message || '';
    $('pin').disabled = !!lock;
    if (!lock) setTimeout(function () { $('pin').focus(); }, 60);
  }

  function showApp() {
    $('login').classList.add('hidden');
    $('app').classList.remove('hidden');
    if (PHOTO && !P.built) { buildPhoto(); renderSkeletons(); fitOffice(); }
    else if (!PHOTO && !S.built) { buildOffice(); renderSkeletons(); S.built = true; fitOffice(); }
    refresh();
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
      S.offline = 'Lost the connection to the server (' + err.message + '). Reconnecting…';
      if (S.data) renderBanners(S.data);
    }).then(function () { refreshing = false; });
  }
  document.addEventListener('visibilitychange', function () {
    document.documentElement.classList.toggle('tab-hidden', document.hidden);
    syncWorld();
    if (!document.hidden && S.pollTimer) refresh();
  });

  // The whole office in one screen: on an iPad, a laptop or a desktop the drawing is sized to the space left below
  // the top of the office, so nothing of it needs scrolling. Phones keep the wide drawing that scrolls sideways.
  function fitOffice() {
    var box = $('office'), el = box && box.querySelector('svg');
    if (!el) return;
    if (!PHOTO && window.innerWidth < 700) { el.style.removeProperty('max-height'); return; }
    var side = window.matchMedia && window.matchMedia('(min-width: 1000px) and (min-aspect-ratio: 5/4)').matches;
    if (PHOTO) { photoLayout(el); return; }
    var top = box.getBoundingClientRect().top + window.scrollY;
    var room = Math.max(380, Math.round(window.innerHeight - top - 22));
    el.style.setProperty('max-height', room + 'px');
    if (side) {   // office beside the team: the drawing takes the full height, its own width, and the team gets the rest
      var vb = el.viewBox && el.viewBox.baseVal, ar = vb && vb.width ? vb.width / vb.height : SCENE_W / SCENE_H;
      var w = Math.min(Math.round(room * ar), Math.round(window.innerWidth * (PHOTO ? 0.74 : 0.66)));
      el.style.setProperty('width', w + 'px');
      el.style.setProperty('height', Math.round(w / ar) + 'px');
      var team = document.querySelector('.team-side');
      if (team) team.style.setProperty('max-height', (window.innerHeight - team.getBoundingClientRect().top - window.scrollY - 16) + 'px');
    } else {
      el.style.removeProperty('width'); el.style.removeProperty('height');
      var t2 = document.querySelector('.team-side'); if (t2) t2.style.removeProperty('max-height');
    }
  }
  window.addEventListener('resize', fitOffice);
  window.addEventListener('orientationchange', function () { setTimeout(fitOffice, 300); });

  function tick() {
    var t = istParts(new Date(serverNow() * 1000));
    var c = $('clock');
    if (c && c.firstChild) setText(c.firstChild, t.text);
    moveClockHands(t);
    if (S.built) { setDaylight(t); worldTick(t); }
    setUiDark(t);
    if (PHOTO && P.built) {
      W.force = W.force || ((/[?&]tod=(night|dawn|day|dusk)\b/.exec(location.search) || [])[1]) || null;
      W.tod = W.force || timeOfDay(t.h, t.m);
      if (UI.dark >= 0) photoLight(UI.dark); photoCars(); photoWalkers(); photoPaths(); photoBirds(); photoTrees(); photoClouds(); photoPlanes();   // light waits for the real sun times, so the page opens at the right light
    }
    if (S.data) {
      var list = S.data.agents;
      for (var i = 0; i < list.length; i++) { var card = S.cards[list[i].id]; if (card) setText(card.when, whenText(list[i])); }
      if (S.selected) { var a = agentById(S.selected); if (a) setText($('d-next'), nextIn(a) || '-'); }
    }
    if (M.open && M.active && M.startedAt) setText($('meet-timer'), fmtDur((Date.now() - M.startedAt) / 1000));
  }

  // ------------------------------------------------------------------ render
  function render(d) {
    renderHeader(d);
    renderBanners(d);
    if (PHOTO) renderPhoto(d); else { ensureUnits(d.agents); renderOffice(d); }
    renderTeam(d.agents);
    renderMeetingButton(d.meeting);
    applyWeather(d.weather);
    if (S.selected) renderDrawer();
  }

  function renderHeader(d) {
    var h = parseInt(String(d.now_ist || '').slice(11, 13), 10);
    var word = isNaN(h) ? 'Welcome' : h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening';
    setText($('greet'), word + ', ' + ownerName());
    var on = 0;
    for (var i = 0; i < d.agents.length; i++) if (d.agents[i].active) on++;
    setText($('page-sub'), 'Your AI office · ' + on + (on === 1 ? ' agent' : ' agents') + ' on duty · updated ' + hhmm(d.now_ist) + ' IST');
    var pill = $('ai-status');   // a quiet status pill instead of a warning strip; it goes away once the key is set
    if (pill.hidden !== !!d.ai_ready) pill.hidden = !!d.ai_ready;
  }

  function renderSkeletons() {
    var grid = $('team-grid');
    for (var i = 0; i < 4; i++) {
      var c = el('div', 'card-skeleton');
      c.appendChild(el('div', 'sk-av'));
      var g = el('div', 'grow');
      g.appendChild(el('span', 'sk w60'));
      g.appendChild(el('span', 'sk w80'));
      c.appendChild(g);
      grid.appendChild(c);
    }
  }

  function renderBanners(d) {
    var list = [];
    if (S.offline) list.push({ cls: 'alert', text: S.offline });
    var inc = d.incidents || [];
    for (var i = 0; i < inc.length; i++) list.push({ cls: 'alert', text: 'Incident #' + inc[i].id + ': ' + inc[i].title + ' (open since ' + hhmm(inc[i].opened_at) + ')' });
    var pending = d.meeting && d.meeting.pending;
    if (pending && pending.tasks && pending.tasks.length && !S.summaryOpen) {
      list.push({ cls: 'info', text: 'Tasks from your last meeting are waiting for your OK (' + pending.tasks.length + ').', action: 'Review' });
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

  // ------------------------------------------------------------------ office scene: one office building cut open, seen from the front
  // A drawn room reads as real when it has one clear light source (ceiling lights, windows), soft shadows where
  // things touch the floor, a floor in perspective, and furniture that stands on legs instead of floating boxes.
  // The building has its own coordinates (VB_W x VB_H). The scene around it adds sky above the roof, a little of
  // the neighbourhood at each side and the street in front, below the ground floor.
  var VB_W = 1204, VB_H = 1156, FLOOR_H = 118, DESK_UP = 90, CEIL_H = 12;
  var SIDE = 72, TOP = 96, STREET_H = 150, SCENE_W = VB_W + 2 * SIDE, SCENE_H = TOP + VB_H + STREET_H, GROUND = TOP + VB_H;
  var ROOMS = [
    { id: 'cabin', x: 20, y: 20, w: 300, h: 380, label: 'CEO CABIN', accent: '#b7791f', wall: '#f6f1ea', floor: 'wood', lights: [0.5] },
    { id: 'meet', x: 334, y: 20, w: 380, h: 380, label: 'MEETING ROOM', accent: '#4f46e5', wall: '#f2f4f9', floor: 'carpet', lights: [0.22, 0.78] },
    { id: 'ops', x: 728, y: 20, w: 456, h: 380, label: 'OPERATIONS', accent: '#059669', wall: '#eef2f6', floor: 'tiles', lights: [0.3, 0.7] },
    { id: 'front', x: 20, y: 420, w: 300, h: 380, label: 'FRONT OFFICE', accent: '#7c3aed', wall: '#f5f2f8', floor: 'stone', lights: [0.55] },
    { id: 'eng', x: 334, y: 420, w: 380, h: 380, label: 'ENGINEERING', accent: '#2563eb', wall: '#eff4f7', floor: 'carpet', lights: [0.3, 0.7] },
    { id: 'biz', x: 728, y: 420, w: 456, h: 380, label: 'BUSINESS', accent: '#ea580c', wall: '#f8f4ee', floor: 'wood', lights: [0.25, 0.5, 0.75] },
    // the ground floor, at street level: the entrance lobby, the office mandir and the pantry
    { id: 'lobby', x: 20, y: 820, w: 300, h: 320, label: 'LOBBY', accent: '#64748b', wall: '#f3f1ee', floor: 'stone', lights: [0.5] },
    { id: 'mandir', x: 334, y: 820, w: 380, h: 320, label: 'MANDIR', accent: '#ea7a0c', wall: '#f8efe1', floor: 'stone', lights: [0.16, 0.84] },
    { id: 'pantry', x: 728, y: 820, w: 456, h: 320, label: 'PANTRY', accent: '#0d9488', wall: '#f1f4f2', floor: 'tiles', lights: [0.3, 0.7] }
  ];
  var FLOORS = {
    wood: { base: '#dcc6a2', line: '#c4a87d', op: 0.8, spacing: 22, rows: [0.12, 0.3, 0.52, 0.8], seams: true },
    carpet: { base: '#dfe3ea', line: '#cbd2dd', op: 0.65, spacing: 34, rows: [0.15, 0.35, 0.6, 0.9] },
    tiles: { base: '#dce1e8', line: '#c4cbd6', op: 0.85, spacing: 40, rows: [0.17, 0.4, 0.68] },
    stone: { base: '#ece8e2', line: '#d6cfc3', op: 0.85, spacing: 54, rows: [0.22, 0.52, 0.88] }
  };
  var ROW_DESK = [400 - DESK_UP, 800 - DESK_UP];
  var SEATS = {
    pa: [98, 1], manager: [240, 1], watchman: [846, 0], incident: [1066, 0],
    developer: [412, 1], tester: [568, 1], support: [794, 1], content: [902, 1], sales: [1010, 1], accounts: [1118, 1]
  };
  var DESK_W = { pa: 112, support: 108, content: 108, sales: 108, accounts: 108 };  // the business desks touch: one long bench
  var BUBBLE_MAX = { pa: 22, manager: 22, watchman: 30, incident: 30, developer: 21, tester: 21, support: 14, content: 14, sales: 14, accounts: 14 };

  function addStops(g, stops) {
    for (var i = 0; i < stops.length; i++) svg('stop', { offset: stops[i][0], 'stop-color': stops[i][1], 'stop-opacity': stops[i][2] == null ? 1 : stops[i][2] }, g);
  }
  function gradient(defs, id, stops, dir) {  // dir: 'h' left to right, 'd' diagonal, otherwise top to bottom
    addStops(svg('linearGradient', { id: id, x1: 0, y1: 0, x2: dir === 'h' || dir === 'd' ? 1 : 0, y2: dir === 'h' ? 0 : 1 }, defs), stops);
  }
  function radial(defs, id, stops) { addStops(svg('radialGradient', { id: id, cx: 0.5, cy: 0.5, r: 0.5 }, defs), stops); }
  function link(node, href) {   // the SVG 2 href, plus xlink:href for older Safari
    node.setAttribute('href', href);
    node.setAttributeNS(XLINK, 'xlink:href', href);
    return node;
  }

  // ------------------------------------------------------------------ rendering: materials, reflections, bloom, colour grade
  // The tricks a 3D renderer uses to make a room look real, done in SVG because the office is an illustration:
  //  - materials (PBR): an albedo colour with subtle variation, a bump (normal) effect from noise lit by the one light
  //    from the top left, and a sheen where a surface is glossy. Each texture is a small SVG image made with
  //    feTurbulence and feDiffuseLighting; the browser rasterises it once and tiles it, so it costs nothing per frame.
  //  - planar reflection: a polished floor mirrors what stands on it about the line where it touches the floor,
  //    fading with distance and blurred more on a rougher floor. Carpet and rugs are matte and mirror nothing.
  //  - emissive bloom: lamps, windows and screens get a soft blurred halo, blended in like added light.
  //  - colour grade: warm highlights, cool lifted shadows, a touch of contrast and a soft vignette, all kept subtle.
  var GLOSS = {   // k: mirror strength where a thing meets the floor, blur: roughness, reach: how far its image fades out
    stone: { k: 0.34, blur: 0.6, reach: 70 },
    tiles: { k: 0.26, blur: 1, reach: 60 },
    wood: { k: 0.17, blur: 1.6, reach: 50 }
  };
  var FLOOR_TEX = {   // textures laid over each floor, foreshortened because the floor recedes
    wood: [['tex-floor-grain', 0.45]],
    carpet: [['tex-floor-carpet', 0.13]],
    tiles: [['tex-floor-cloud', 0.3]],
    stone: [['tex-floor-cloud', 0.22], ['tex-floor-marble', 0.55]]
  };
  var CONTACT = 44;    // a desk's feet touch the floor this far below its top
  var WOOD = [0.3, 0.19, 0.1], STONE = [0.42, 0.44, 0.5], VEIN = [0.5, 0.46, 0.43];

  function texture(defs, id, size, primitives, transform) {
    var src = "<svg xmlns='http://www.w3.org/2000/svg' width='" + size + "' height='" + size + "'>" +
      "<filter id='f' x='0' y='0' width='100%' height='100%' color-interpolation-filters='sRGB'>" + primitives + '</filter>' +
      "<rect width='100%' height='100%' filter='url(#f)'/></svg>";
    var p = svg('pattern', { id: id, patternUnits: 'userSpaceOnUse', width: size, height: size }, defs);
    if (transform) p.setAttribute('patternTransform', transform);
    link(svg('image', { width: size, height: size }, p), 'data:image/svg+xml,' + encodeURIComponent(src));
  }
  function noise(kind, freq, octaves, seed) {
    return "<feTurbulence type='" + kind + "' baseFrequency='" + freq + "' numOctaves='" + octaves + "' seed='" + seed + "' stitchTiles='stitch' result='n'/>";
  }
  function tint(rgb, a, b) {   // one colour whose alpha is a * noise + b: grain, veins and tone variation (the albedo)
    return "<feColorMatrix type='matrix' values='0 0 0 0 " + rgb[0] + ' 0 0 0 0 ' + rgb[1] + ' 0 0 0 0 ' + rgb[2] + ' ' + a + ' 0 0 0 ' + b + "'/>";
  }
  function bump(scale) {   // the noise as a height map lit from the top left: white where it faces the light, black where it turns away
    return "<feDiffuseLighting in='n' surfaceScale='" + scale + "' diffuseConstant='1' lighting-color='#ffffff'>" +
      "<feDistantLight azimuth='225' elevation='30'/></feDiffuseLighting>" +
      "<feColorMatrix type='matrix' values='0.33 0.33 0.33 0 0 0.33 0.33 0.33 0 0 0.33 0.33 0.33 0 0 0.33 0.33 0.33 0 0'/>" +
      "<feComponentTransfer><feFuncR type='discrete' tableValues='0 1'/><feFuncG type='discrete' tableValues='0 1'/>" +
      "<feFuncB type='discrete' tableValues='0 1'/><feFuncA type='table' tableValues='1 0 1'/></feComponentTransfer>";
  }
  function renderDefs(defs) {
    texture(defs, 'tex-grain-h', 160, noise('fractalNoise', '0.012 0.42', 3, 9) + tint(WOOD, 1.9, -0.84));   // along a desk top
    texture(defs, 'tex-grain-v', 160, noise('fractalNoise', '0.42 0.012', 3, 4) + tint(WOOD, 1.9, -0.84));   // down a board or slat
    texture(defs, 'tex-plaster', 192, noise('fractalNoise', '0.32', 2, 2) + bump(1));
    texture(defs, 'tex-fabric', 64, noise('fractalNoise', '0.9 0.5', 2, 3) + bump(1.4));
    texture(defs, 'tex-marble', 320, noise('turbulence', '0.006 0.02', 4, 11) + tint(VEIN, -7, 0.72));
    texture(defs, 'tex-floor-grain', 160, noise('fractalNoise', '0.42 0.012', 3, 6) + tint(WOOD, 1.9, -0.84), 'scale(1 0.6)');
    texture(defs, 'tex-floor-carpet', 96, noise('fractalNoise', '1.1', 2, 5) + bump(2.2), 'scale(1 0.55)');
    texture(defs, 'tex-floor-cloud', 256, noise('fractalNoise', '0.018', 3, 7) + tint(STONE, 1.4, -0.5), 'scale(1 0.5)');
    texture(defs, 'tex-floor-marble', 320, noise('turbulence', '0.006 0.02', 4, 13) + tint(VEIN, -7, 0.72), 'scale(1 0.45)');
    gradient(defs, 'metal', [[0, '#6f7a88'], [0.38, '#dde3ea'], [0.62, '#9aa5b4'], [1, '#6b7684']], 'h');   // a steel leg catches the light down its front
    radial(defs, 'lampStreak', [[0, '#fffaf0', 0.8], [0.45, '#fffaf0', 0.28], [1, '#fffaf0', 0]]);
    radial(defs, 'vignette', [[0, '#0f172a', 0], [0.72, '#0f172a', 0], [1, '#0f172a', 0.045]]);   // a whisper, not a frame
  }
  // A halo of light, blurred: the bloom of a lamp, a window or a screen. White light is added like light (screen
  // blending), which shows on anything darker than white. Coloured light on a pale wall is laid on as a soft tint
  // of its colour instead, because adding light to a wall that is already nearly white changes nothing.
  // Each halo gets its own filter region, three blur widths around the shape, so a thin lamp's glow is never cut off.
  var glowCount = 0;
  function glow(g, tag, attrs, wide, tinted) {
    var sd = wide ? 11 : 5, m = 3 * sd, id = 'glow-' + (++glowCount), b;
    if (tag === 'circle') b = { x: attrs.cx - attrs.r, y: attrs.cy - attrs.r, w: 2 * attrs.r, h: 2 * attrs.r };
    else { var sw = attrs['stroke-width'] || 0; b = { x: attrs.x - sw / 2, y: attrs.y - sw / 2, w: attrs.width + sw, h: attrs.height + sw }; }
    var f = svg('filter', { id: id, filterUnits: 'userSpaceOnUse', x: b.x - m, y: b.y - m, width: b.w + 2 * m, height: b.h + 2 * m }, S.defs);
    svg('feGaussianBlur', { stdDeviation: sd }, f);
    var cls = tinted ? 'halo' : 'bloom';
    attrs.filter = 'url(#' + id + ')';
    attrs['class'] = attrs['class'] ? cls + ' ' + attrs['class'] : cls;
    attrs['pointer-events'] = 'none';
    return svg(tag, attrs, g);
  }
  function overlay(g, x, y, w, h, tex, op, rx) {   // a material texture over a flat colour
    return svg('rect', { x: x, y: y, width: w, height: h, rx: rx || 0, fill: 'url(#' + tex + ')', opacity: op, 'pointer-events': 'none' }, g);
  }

  function mirrorAbout(y) { return 'matrix(1 0 0 -1 0 ' + 2 * y + ')'; }
  // One mirror image on a polished floor: only below the line where things touch the floor (the mask's region),
  // faded with distance from that line and blurred by the floor's roughness.
  function mirrorGroup(defs, parent, id, r, top, m) {
    var h = r.y + r.h - top;
    var fade = svg('linearGradient', { id: id + '-fade', gradientUnits: 'userSpaceOnUse', x1: 0, y1: top, x2: 0, y2: top + m.reach }, defs);
    addStops(fade, [[0, '#ffffff', m.k], [1, '#ffffff', 0]]);
    var mask = svg('mask', { id: id + '-mask', maskUnits: 'userSpaceOnUse', x: r.x, y: top, width: r.w, height: h }, defs);
    svg('rect', { x: r.x, y: top, width: r.w, height: h, fill: 'url(#' + id + '-fade)' }, mask);
    var blur = svg('filter', { id: id + '-blur', filterUnits: 'userSpaceOnUse', x: r.x, y: top, width: r.w, height: h }, defs);
    svg('feGaussianBlur', { stdDeviation: m.blur }, blur);
    return svg('g', { 'class': 'reflection', 'pointer-events': 'none', mask: 'url(#' + id + '-mask)', filter: 'url(#' + id + '-blur)' }, parent);
  }
  // The back wall and what stands against it, mirrored in the floor about the line where wall and floor meet.
  // It sits between the wall layer and the front layer, so a rug or a plant standing out on the floor covers it.
  function mirrorRoom(defs, wrap, room) {
    var r = room.r, m = GLOSS[r.floor];
    if (!m) return;   // carpet is matte: it mirrors nothing
    room.refl = { wall: mirrorGroup(defs, wrap, 'mw-' + r.id, r, room.fy, m), desks: mirrorGroup(defs, wrap, 'md-' + r.id, r, room.oy + CONTACT, m) };
    link(svg('use', { transform: mirrorAbout(room.fy) }, room.refl.wall), '#room-' + r.id);
  }
  var pieceCount = 0;
  function mirrorPiece(room, node, base) {   // something standing on the floor, mirrored about where it touches it
    if (!room.refl) return node;
    if (!node.id) node.setAttribute('id', 'piece-' + (++pieceCount));
    link(svg('use', { transform: mirrorAbout(base) }, room.refl.wall), '#' + node.id);
    return node;
  }
  function mirrorUnit(id, cx, oy) {   // a desk, its chair and whoever sits there, mirrored in a polished floor; it stays live
    var room = roomAt(cx, oy);
    if (room && room.refl) link(svg('use', { transform: mirrorAbout(oy + CONTACT) }, room.refl.desks), '#unit-' + id);
  }
  function roomAt(x, y) {
    for (var id in S.rooms) {
      var r = S.rooms[id].r;
      if (x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h) return S.rooms[id];
    }
    return null;
  }
  function colourGrade(root) {   // on top of everything, and clicks go straight through it
    var g = svg('g', { 'class': 'grade', 'pointer-events': 'none', 'aria-hidden': 'true' }, root);   // no clip: a clipped group would isolate the blending
    svg('rect', { x: 0, y: 0, width: SCENE_W, height: SCENE_H, rx: 14, 'class': 'grade-warm' }, g);   // highlights lean warm (multiply)
    svg('rect', { x: 0, y: 0, width: SCENE_W, height: SCENE_H, rx: 14, 'class': 'grade-cool' }, g);   // shadows lift towards blue (screen)
    svg('rect', { x: 0, y: 0, width: SCENE_W, height: SCENE_H, rx: 14, fill: 'url(#vignette)' }, g);
  }

  function buildOffice() {
    var root = svg('svg', { viewBox: '0 0 ' + SCENE_W + ' ' + SCENE_H, role: 'group', 'aria-label': 'Agent Office: a live view of the office building, every room and agent' });
    var defs = svg('defs', null, root);
    S.root = root;
    S.defs = defs;
    var winSky = svg('linearGradient', { id: 'sky', x1: 0, y1: 0, x2: 0, y2: 1 }, defs);   // the sky in every window follows the time of day (app.css)
    svg('stop', { offset: 0, 'class': 'win-a' }, winSky);
    svg('stop', { offset: 1, 'class': 'win-b' }, winSky);
    gradient(defs, 'brand', [[0, '#4f46e5'], [1, '#7c3aed']], 'd');
    gradient(defs, 'glass', [[0, '#ffffff', 0.26], [0.5, '#dbeafe', 0.08], [1, '#ffffff', 0.16]], 'd');
    gradient(defs, 'wallShade', [[0, '#ffffff', 0.4], [0.45, '#ffffff', 0], [0.86, '#0f172a', 0.015], [1, '#0f172a', 0.075]]);
    gradient(defs, 'floorShade', [[0, '#0f172a', 0.14], [0.22, '#0f172a', 0.04], [1, '#ffffff', 0.1]]);
    gradient(defs, 'cone', [[0, '#fff4dc', 0.55], [1, '#fff4dc', 0]]);   // warm lamps inside, cool daylight outside
    gradient(defs, 'sun', [[0, '#fff3d1', 0.62], [1, '#fff3d1', 0.05]]);
    gradient(defs, 'edgeL', [[0, '#0f172a', 0.07], [1, '#0f172a', 0]], 'h');
    gradient(defs, 'edgeR', [[0, '#0f172a', 0], [1, '#0f172a', 0.07]], 'h');
    radial(defs, 'pool', [[0, '#fff6e2', 0.8], [1, '#fff6e2', 0]]);
    renderDefs(defs);
    var scene = svg('g', { 'clip-path': 'url(#clip-scene)' }, root);
    svg('rect', { x: 0, y: 0, width: SCENE_W, height: SCENE_H, rx: 14 }, svg('clipPath', { id: 'clip-scene' }, defs));
    drawWorld(scene, defs);   // the sky and the neighbourhood behind the building
    var bld = svg('g', { transform: 'translate(' + SIDE + ' ' + TOP + ')' }, scene);   // the building, in its own coordinates
    S.bld = bld;
    drawRoof(bld);
    drawShell(bld, defs);
    var rooms = {};
    for (var i = 0; i < ROOMS.length; i++) rooms[ROOMS[i].id] = roomBase(bld, defs, ROOMS[i]);
    drawCabin(rooms.cabin);
    drawMeetingRoom(rooms.meet);
    drawOps(rooms.ops);
    drawFront(rooms.front);
    drawEng(rooms.eng);
    drawBiz(rooms.biz);
    drawLobby(rooms.lobby);
    drawMandir(rooms.mandir);
    drawPantry(rooms.pantry);
    S.staff = svg('g', { 'class': 'staff', 'aria-hidden': 'true' }, bld);   // housekeeping, the office boy, visitors (under the desks)
    S.rooms = rooms;
    for (i = 0; i < ROOMS.length; i++) {
      var r = ROOMS[i];
      svg('rect', { x: r.x + 0.5, y: r.y + 0.5, width: r.w - 1, height: r.h - 1, fill: 'none', stroke: '#c6cfda' }, bld);
      sign(rooms[r.id].g, r.x + 14, r.y + 20, r.label, r.accent);
    }
    drawEntrance(bld);
    S.unitLayer = svg('g', null, bld);
    drawStreet(scene);   // the footpath and the road in front of the building
    weatherLayer(scene, GROUND - 30, SCENE_H - GROUND + 30);
    colourGrade(root);
    $('office').appendChild(root);
    var tod = /[?&]tod=(night|dawn|day|dusk)\b/.exec(location.search);   // ?tod=night previews the evening look
    if (tod) W.force = tod[1];
    setDaylight(istParts(new Date(serverNow() * 1000)));
    // phones and small devices get a quieter street; nothing moves while the office is off the screen
    W.lite = (navigator.hardwareConcurrency || 8) <= 4 || !!(window.matchMedia && window.matchMedia('(max-width: 820px)').matches);
    if (window.IntersectionObserver) {
      new IntersectionObserver(function (e) {
        W.offscreen = !e[e.length - 1].isIntersecting;
        document.documentElement.classList.toggle('office-off', W.offscreen);
        syncWorld();
      }).observe($('office'));
    }
    startWorld();
    for (i = 0; i < S.signs.length; i++) {
      var sg = S.signs[i];
      sg.bg.setAttribute('width', String(Math.round(textWidth(sg.txt, 8.6) + 36)));
    }
    S.ceo = makeUnit(S.unitLayer, { id: 'ceo', name: 'You (CEO)', status: 'on_duty', active: true }, 150, ROW_DESK[0], { exec: true, deskW: 150, clickable: false });
  }

  // the concrete of the building, seen in section: roof edge, the slab between the two floors, the ground
  function drawShell(root, defs) {
    var g = svg('g', null, root), i;
    svg('rect', { x: 0, y: 0, width: VB_W, height: VB_H, fill: '#dde3ea' }, g);
    svg('rect', { x: 0, y: 0, width: VB_W, height: 5, fill: '#c7cfd9' }, g);
    var slabs = [400, 800];
    for (i = 0; i < slabs.length; i++) {
      svg('rect', { x: 0, y: slabs[i], width: VB_W, height: 20, fill: i ? '#ccd3dc' : '#d2d9e2' }, g);
      svg('rect', { x: 0, y: slabs[i], width: VB_W, height: 2, fill: i ? '#e2e7ed' : '#e8ecf1' }, g);
      svg('rect', { x: 0, y: slabs[i] + 17, width: VB_W, height: 3, fill: '#c2cbd6' }, g);
    }
    // the plinth the building stands on: dark granite, a little above the footpath
    svg('rect', { x: 0, y: 1140, width: VB_W, height: 16, fill: '#8f8a83' }, g);
    overlay(g, 0, 1140, VB_W, 16, 'tex-marble', 0.5);
    svg('rect', { x: 0, y: 1140, width: VB_W, height: 1.6, fill: '#ffffff', 'fill-opacity': 0.35 }, g);
    // the outer walls carry a thin light line where the facade turns the corner
    svg('rect', { x: 0, y: 0, width: 2, height: VB_H, fill: '#ffffff', 'fill-opacity': 0.5 }, g);
    svg('rect', { x: VB_W - 2, y: 0, width: 2, height: VB_H, fill: '#0f172a', 'fill-opacity': 0.08 }, g);
  }

  function roomBase(root, defs, r) {
    var cp = svg('clipPath', { id: 'clip-' + r.id }, defs);
    svg('rect', { x: r.x, y: r.y, width: r.w, height: r.h }, cp);
    var wrap = svg('g', { 'clip-path': 'url(#clip-' + r.id + ')' }, root);
    var g = svg('g', { id: 'room-' + r.id }, wrap);   // the walls, the floor and what hangs on or stands against the wall
    var fy = r.y + r.h - FLOOR_H;
    svg('rect', { x: r.x, y: r.y, width: r.w, height: r.h, fill: r.wall }, g);
    overlay(g, r.x, r.y, r.w, fy - r.y, 'tex-plaster', 0.06);   // painted plaster is never perfectly flat
    svg('rect', { x: r.x, y: r.y, width: r.w, height: fy - r.y, fill: 'url(#wallShade)' }, g);
    wallFittings(g, r, fy);
    drawFloor(g, r, fy);
    svg('rect', { x: r.x, y: fy - 6, width: r.w, height: 6, fill: '#ffffff' }, g);   // skirting board
    svg('rect', { x: r.x, y: fy - 6.7, width: r.w, height: 0.8, fill: '#0f172a', 'fill-opacity': 0.08 }, g);   // its top edge
    svg('rect', { x: r.x, y: fy - 2.4, width: r.w, height: 1.6, fill: '#0f172a', 'fill-opacity': 0.035 }, g);
    svg('rect', { x: r.x, y: fy - 0.5, width: r.w, height: 1, fill: '#0f172a', 'fill-opacity': 0.08 }, g);
    svg('rect', { x: r.x, y: r.y, width: r.w, height: CEIL_H, fill: '#e6eaf0' }, g);   // ceiling
    svg('rect', { x: r.x, y: r.y + CEIL_H, width: r.w, height: 1, fill: '#d5dbe4' }, g);
    svg('rect', { x: r.x, y: r.y + CEIL_H + 1, width: r.w, height: 2.4, fill: '#ffffff', 'fill-opacity': 0.9 }, g);   // cornice
    svg('rect', { x: r.x, y: r.y + CEIL_H + 3.4, width: r.w, height: 1.4, fill: '#0f172a', 'fill-opacity': 0.05 }, g);
    ceilingFittings(g, r);
    var room = { g: g, r: r, fy: fy, oy: r.y + r.h - DESK_UP };
    for (var i = 0; i < r.lights.length; i++) ceilingLight(room, r.x + r.w * r.lights[i]);
    svg('rect', { x: r.x, y: r.y, width: 26, height: r.h, fill: 'url(#edgeL)' }, g);   // the corners are a little darker
    svg('rect', { x: r.x + r.w - 26, y: r.y, width: 26, height: r.h, fill: 'url(#edgeR)' }, g);
    mirrorRoom(defs, wrap, room);
    room.front = svg('g', null, wrap);   // what stands out on the floor: drawn over the reflections
    return room;
  }

  // the floor in one-point perspective: boards and tiles run towards the back wall and get narrower there
  function drawFloor(g, r, fy) {
    var m = FLOORS[r.floor], H = r.y + r.h - fy, cx = r.x + r.w / 2, k = 0.7, span = r.w * 0.75, xs = [];
    svg('rect', { x: r.x, y: fy, width: r.w, height: H, fill: m.base }, g);
    var lines = svg('g', { stroke: m.line, 'stroke-width': 1, 'stroke-opacity': m.op }, g);
    for (var xf = cx - Math.ceil(span / m.spacing) * m.spacing; xf <= cx + span; xf += m.spacing) {
      xs.push(xf);
      svg('line', { x1: (cx + (xf - cx) * k).toFixed(1), y1: fy, x2: xf, y2: fy + H }, lines);
    }
    for (var i = 0; i < m.rows.length; i++) {
      var yy = fy + H * m.rows[i], t = k + (1 - k) * m.rows[i];
      if (!m.seams) { svg('line', { x1: r.x, y1: yy, x2: r.x + r.w, y2: yy }, lines); continue; }
      for (var j = 0; j + 1 < xs.length; j++) {   // wooden boards: short end joints, staggered
        if (rand(j * 7.3 + i * 3.1 + r.x) < 0.5) continue;
        svg('line', { x1: (cx + (xs[j] - cx) * t).toFixed(1), y1: yy, x2: (cx + (xs[j + 1] - cx) * t).toFixed(1), y2: yy }, lines);
      }
    }
    var tex = FLOOR_TEX[r.floor] || [];
    for (var q = 0; q < tex.length; q++) overlay(g, r.x, fy, r.w, H, tex[q][0], tex[q][1]);
    svg('rect', { x: r.x, y: fy, width: r.w, height: H, fill: 'url(#floorShade)' }, g);
  }

  function ceilingLight(room, x) {
    var g = room.g, y0 = room.r.y + 8, m = GLOSS[room.r.floor];
    svg('path', { d: 'M ' + (x - 22) + ' ' + y0 + ' L ' + (x + 22) + ' ' + y0 + ' L ' + (x + 66) + ' ' + (y0 + 120) + ' L ' + (x - 66) + ' ' + (y0 + 120) + ' Z', fill: 'url(#cone)' }, g);
    svg('path', { d: 'M ' + (x - 24) + ' ' + y0 + ' L ' + (x + 24) + ' ' + y0 + ' L ' + (x + 96) + ' ' + (y0 + 190) + ' L ' + (x - 96) + ' ' + (y0 + 190) + ' Z', fill: 'url(#cone)', 'class': 'night-lamp' }, g);   // after dark the lamps carry the room (app.css)
    svg('ellipse', { cx: x, cy: room.fy + 10, rx: 110, ry: 16, fill: 'url(#pool)', 'class': 'night-lamp' }, g);
    glow(g, 'rect', { x: x - 31, y: room.r.y + 1.5, width: 62, height: 9.6, rx: 4.8, fill: '#fff1d0', opacity: 0.9 });   // the lamp blooms
    svg('rect', { x: x - 25, y: room.r.y + 4.4, width: 50, height: 3.6, rx: 1.8, 'class': 'light-bar' }, g);
    svg('ellipse', { cx: x, cy: room.fy + 14, rx: 72, ry: 9, fill: 'url(#pool)' }, g);
    if (m) svg('ellipse', { cx: x, cy: room.fy + 42, rx: 15, ry: 34, fill: 'url(#lampStreak)', opacity: Math.min(0.75, m.k * 2.2) }, g);   // the lamp seen in a polished floor
  }
  // the ceiling: linear air diffusers between the lamps and a sprinkler head, as in a fitted-out office
  function ceilingFittings(g, r) {
    var at = [], L = r.lights, i;
    if (L.length === 1) at = [0.2, 0.82];
    else for (i = 0; i + 1 < L.length; i++) if (L[i + 1] - L[i] > 0.3) at.push((L[i] + L[i + 1]) / 2);
    for (i = 0; i < at.length; i++) {
      var x = Math.round(r.x + r.w * at[i]) - 18;
      svg('rect', { x: x, y: r.y + 4.6, width: 36, height: 4.2, rx: 1, fill: '#d6dce5' }, g);
      svg('path', { d: 'M ' + (x + 3) + ' ' + (r.y + 6) + ' h 30 M ' + (x + 3) + ' ' + (r.y + 7.6) + ' h 30', stroke: '#9aa5b4', 'stroke-width': 0.7 }, g);
    }
    var sx = r.x + r.w * 0.92, sy = r.y + CEIL_H + 3;
    svg('rect', { x: sx - 0.8, y: sy, width: 1.6, height: 2.6, fill: '#a3adba' }, g);
    svg('path', { d: 'M ' + (sx - 3) + ' ' + (sy + 3.4) + ' H ' + (sx + 3) + ' L ' + (sx + 1.6) + ' ' + (sy + 2.4) + ' H ' + (sx - 1.6) + ' Z', fill: '#c2cad5' }, g);
  }
  // a light switch at the side and two sockets above the skirting; furniture in front simply hides them
  function wallFittings(g, r, fy) {
    plate(g, r.x + 10, fy - 70, 8, 12);
    svg('rect', { x: r.x + 12.6, y: fy - 67, width: 2.8, height: 5.6, rx: 0.8, fill: '#e2e8f0', stroke: '#cbd5e1', 'stroke-width': 0.5 }, g);
    var xs = [0.36, 0.7];
    for (var i = 0; i < xs.length; i++) {
      var sx = Math.round(r.x + r.w * xs[i]);
      plate(g, sx, fy - 19, 10, 9);
      svg('circle', { cx: sx + 3.4, cy: fy - 14.5, r: 0.9, fill: '#94a3b8' }, g);
      svg('circle', { cx: sx + 6.6, cy: fy - 14.5, r: 0.9, fill: '#94a3b8' }, g);
    }
  }
  function plate(g, x, y, w, h) {
    svg('rect', { x: x + 0.6, y: y + 0.8, width: w, height: h, rx: 1.2, fill: '#0f172a', 'fill-opacity': 0.08 }, g);
    svg('rect', { x: x, y: y, width: w, height: h, rx: 1.2, fill: '#ffffff', stroke: '#d5dce5', 'stroke-width': 0.6 }, g);
  }
  function sunPatch(g, x1, x2, fy, bottom, skew) {   // daylight from a window lands on the floor in front of it
    svg('path', { d: 'M ' + x1 + ' ' + fy + ' L ' + x2 + ' ' + fy + ' L ' + (x2 + skew) + ' ' + bottom + ' L ' + (x1 + skew) + ' ' + bottom + ' Z', fill: 'url(#sun)' }, g);
  }
  function floorShadow(g, cx, y, rx) { svg('ellipse', { cx: cx, cy: y, rx: rx, ry: 2.6, 'class': 'shadow-strong' }, g); }

  function sign(g, x, y, label, accent) {
    var bg = svg('rect', { x: x, y: y, width: label.length * 8.6 + 36, height: 24, rx: 8, 'class': 'sign-bg' }, g);
    svg('circle', { cx: x + 13, cy: y + 12, r: 4, fill: accent }, g);
    S.signs.push({ bg: bg, txt: text(g, x + 24, y + 16, 'sign-txt', label) });
  }
  function textWidth(node, perChar) {
    var w = 0;
    try { w = node.getComputedTextLength(); } catch (e) { w = 0; }
    return w || node.textContent.length * (perChar || 6);
  }

  function windowPane(g, x, y, w, h) {
    svg('rect', { x: x, y: y, width: w, height: h, rx: 4, fill: 'url(#sky)' }, g);
    cloud(g, x + w * 0.3, y + h * 0.36, 1);
    cloud(g, x + w * 0.74, y + h * 0.28, 0.75);
    var far = svg('g', { fill: '#d3dfee', 'class': 'win-far' }, g), near = svg('g', { fill: '#c2d2e7', 'class': 'win-near' }, g);
    var fh = [0.42, 0.62, 0.36, 0.7, 0.5, 0.58, 0.4, 0.66], nh = [0.28, 0.46, 0.22, 0.52, 0.33, 0.42, 0.26, 0.48];
    var bx = x + 4, i = 0, bw;
    while (bx < x + w - 4) { bw = Math.min(14 + (i % 3) * 4, x + w - 4 - bx); svg('rect', { x: bx, y: y + h - fh[i % 8] * h, width: bw, height: fh[i % 8] * h }, far); bx += bw + 2; i++; }
    bx = x + 9; i = 0;
    while (bx < x + w - 6) { bw = Math.min(11 + (i % 3) * 5, x + w - 6 - bx); svg('rect', { x: bx, y: y + h - nh[i % 8] * h, width: bw, height: nh[i % 8] * h }, near); bx += bw + 7; i++; }
    var bh = Math.round(h * 0.17);   // roller blind, pulled a little way down
    svg('rect', { x: x, y: y, width: w, height: bh, fill: '#f1f4f8' }, g);
    svg('path', { d: 'M ' + x + ' ' + (y + bh * 0.4) + ' H ' + (x + w) + ' M ' + x + ' ' + (y + bh * 0.75) + ' H ' + (x + w), stroke: '#e2e8f0', 'stroke-width': 1 }, g);
    svg('rect', { x: x, y: y + bh - 2.5, width: w, height: 3, fill: '#cbd5e1' }, g);
    svg('rect', { x: x, y: y, width: w, height: h, rx: 4, fill: 'none', stroke: '#ffffff', 'stroke-width': 5 }, g);
    svg('rect', { x: x - 2.5, y: y - 2.5, width: w + 5, height: h + 5, rx: 6, fill: 'none', stroke: '#d5dce7' }, g);
    svg('line', { x1: x + w / 2, y1: y, x2: x + w / 2, y2: y + h, stroke: '#ffffff', 'stroke-width': 4 }, g);
    // the frame has depth: a thin shadow inside it, and a handle on the middle mullion
    svg('path', { d: 'M ' + (x + 2.5) + ' ' + (y + h - 2.5) + ' V ' + (y + bh) + ' H ' + (x + w - 2.5), fill: 'none', stroke: '#0f172a', 'stroke-opacity': 0.08, 'stroke-width': 1.6 }, g);
    svg('rect', { x: x + w / 2 - 4.6, y: y + h * 0.56, width: 2.2, height: 10, rx: 1.1, fill: '#cbd5e1' }, g);
    glow(g, 'rect', { x: x + 2, y: y + bh, width: w - 4, height: h - bh - 2, rx: 3, fill: 'none', stroke: '#ffffff', 'stroke-width': 6, opacity: 0.75 });   // daylight blooms over the frame
    svg('rect', { x: x - 6, y: y + h + 3, width: w + 12, height: 5, rx: 2, fill: '#ffffff', stroke: '#dde3ec' }, g);
    svg('rect', { x: x - 4, y: y + h + 8, width: w + 8, height: 3, fill: '#0f172a', 'fill-opacity': 0.05 }, g);
  }
  function cloud(g, cx, cy, s) {
    var c = svg('g', { fill: '#ffffff', 'fill-opacity': 0.85, 'class': 'win-cloud' }, g);
    svg('ellipse', { cx: cx, cy: cy, rx: 12 * s, ry: 4.6 * s }, c);
    svg('ellipse', { cx: cx - 5 * s, cy: cy - 3 * s, rx: 6 * s, ry: 4.4 * s }, c);
    svg('ellipse', { cx: cx + 4 * s, cy: cy - 4 * s, rx: 7 * s, ry: 5 * s }, c);
  }
  function plantFloor(g, x, y, s) {
    var p = svg('g', { transform: 'translate(' + x + ' ' + y + ') scale(' + s + ')' }, g);
    svg('ellipse', { cx: 0, cy: 0.6, rx: 13, ry: 2.8, 'class': 'shadow-strong' }, p);
    var leaves = [[-9, -36, -32, '#16a34a'], [9, -38, 30, '#22c55e'], [0, -46, 0, '#15803d'], [-5, -52, -14, '#22c55e'], [6, -54, 16, '#16a34a']];
    for (var i = 0; i < leaves.length; i++) {
      var L = leaves[i], turn = 'rotate(' + L[2] + ' ' + L[0] + ' ' + L[1] + ')';
      svg('ellipse', { cx: L[0], cy: L[1], rx: 5.6, ry: 14, fill: L[3], transform: turn }, p);
      svg('path', { d: 'M ' + L[0] + ' ' + (L[1] + 12) + ' V ' + (L[1] - 11), fill: 'none', stroke: '#14532d', 'stroke-opacity': 0.3, 'stroke-width': 0.7, transform: turn }, p);   // midrib
    }
    svg('path', { d: 'M -11 -22 H 11 L 8.5 0 H -8.5 Z', fill: '#ffffff', stroke: '#d5dce7', 'stroke-width': 1.2 }, p);
    svg('path', { d: 'M 5.8 -19.6 L 4.6 -2.4', stroke: '#0f172a', 'stroke-opacity': 0.06, 'stroke-width': 3, 'stroke-linecap': 'round' }, p);   // the pot is round
    svg('rect', { x: -12, y: -23.6, width: 24, height: 3.4, rx: 1.2, fill: '#f8fafc', stroke: '#d5dce7', 'stroke-width': 0.9 }, p);   // its rim
    return p;
  }
  function cabinet(parent, x, fy, w, h) {
    var base = fy + 10, y = base - h, dh = (h - 8) / 3, g = svg('g', null, parent);
    floorShadow(g, x + w / 2, base, w / 2 + 5);
    svg('rect', { x: x, y: y, width: w, height: h, rx: 2, fill: '#cbd5e1' }, g);
    svg('rect', { x: x, y: y, width: w, height: 1.6, rx: 0.8, fill: '#ffffff', 'fill-opacity': 0.55 }, g);   // light catches the top edge
    svg('rect', { x: x + w - 2.6, y: y + 1, width: 2.6, height: h - 2, fill: '#0f172a', 'fill-opacity': 0.06 }, g);   // and misses the side
    for (var i = 0; i < 3; i++) {
      var dy = y + 4 + i * dh;
      svg('rect', { x: x + 3, y: dy, width: w - 6, height: dh - 3, rx: 1.5, fill: '#e2e8f0' }, g);
      svg('rect', { x: x + w / 2 - 5, y: dy + 5, width: 10, height: 2.2, rx: 1.1, fill: '#94a3b8' }, g);
    }
    svg('rect', { x: x + 2, y: base - 3.2, width: w - 4, height: 3.2, fill: '#94a3b8' }, g);   // recessed plinth
    return g;
  }
  function waterCooler(parent, x, fy) {
    var b = fy + 10, g = svg('g', null, parent);
    floorShadow(g, x, b, 12);
    svg('rect', { x: x - 9, y: b - 46, width: 18, height: 46, rx: 2.5, fill: '#f1f5f9', stroke: '#cbd5e1' }, g);
    svg('rect', { x: x - 6, y: b - 40, width: 12, height: 7, rx: 1.5, fill: '#e2e8f0' }, g);
    svg('circle', { cx: x - 3, cy: b - 36.5, r: 1.4, fill: '#3b82f6' }, g);
    svg('circle', { cx: x + 3, cy: b - 36.5, r: 1.4, fill: '#ef4444' }, g);
    svg('rect', { x: x - 5, y: b - 26, width: 10, height: 2.6, rx: 1, fill: '#cbd5e1' }, g);
    svg('path', { d: 'M ' + (x - 7) + ' ' + (b - 46) + ' V ' + (b - 57) + ' Q ' + (x - 7) + ' ' + (b - 63) + ' ' + x + ' ' + (b - 63) + ' Q ' + (x + 7) + ' ' + (b - 63) + ' ' + (x + 7) + ' ' + (b - 57) + ' V ' + (b - 46) + ' Z', fill: '#bfdbfe', 'fill-opacity': 0.9, stroke: '#93c5fd', 'stroke-width': 0.8 }, g);
    svg('rect', { x: x - 3, y: b - 66, width: 6, height: 4, rx: 1, fill: '#60a5fa' }, g);
    svg('path', { d: 'M ' + (x - 4.6) + ' ' + (b - 58) + ' V ' + (b - 49), stroke: '#ffffff', 'stroke-opacity': 0.7, 'stroke-width': 1.4, 'stroke-linecap': 'round' }, g);   // light on the bottle
    return g;
  }
  function chairBase(g, x, oy) {   // the stem, star base and wheels show under the desk
    var b = svg('g', { 'class': 'chair-base', transform: 'translate(' + x + ' ' + oy + ')' }, g);
    svg('rect', { x: -1.8, y: 12, width: 3.6, height: 26, rx: 1 }, b);
    svg('path', { d: 'M -17 39.6 L 17 39.6', 'stroke-width': 3, 'stroke-linecap': 'round' }, b);
    svg('circle', { cx: -17, cy: 42.3, r: 2.1 }, b);
    svg('circle', { cx: 0, cy: 42.6, r: 2.1 }, b);
    svg('circle', { cx: 17, cy: 42.3, r: 2.1 }, b);
  }

  // A framed picture on a wall: a soft shadow, the frame, a white mount and the artwork clipped inside it.
  // Art is hung with its centre near eye level, above furniture, with some air around it.
  var artCount = 0;
  function painting(g, x, y, w, h, o, draw) {
    var fw = o.fw || 3, m = o.mat || 0;
    svg('rect', { x: x + 1.5, y: y + 3, width: w, height: h, rx: 1.5, fill: '#0f172a', 'fill-opacity': 0.12 }, g);
    svg('rect', { x: x, y: y, width: w, height: h, rx: 1.5, fill: o.frame || '#1e293b' }, g);
    svg('rect', { x: x + 0.8, y: y + 0.6, width: w - 1.6, height: 0.9, fill: '#ffffff', 'fill-opacity': 0.3 }, g);
    var ix = x + fw, iy = y + fw, iw = w - 2 * fw, ih = h - 2 * fw;
    if (m) svg('rect', { x: ix, y: iy, width: iw, height: ih, fill: '#fbfaf6' }, g);
    var ax = ix + m, ay = iy + m, aw = iw - 2 * m, ah = ih - 2 * m, id = 'art-' + (++artCount);
    svg('rect', { x: ax, y: ay, width: aw, height: ah }, svg('clipPath', { id: id }, g));
    draw(svg('g', { 'clip-path': 'url(#' + id + ')' }, g), ax, ay, aw, ah);
    if (m) svg('rect', { x: ax - 0.6, y: ay - 0.6, width: aw + 1.2, height: ah + 1.2, fill: 'none', stroke: '#e6e0d4', 'stroke-width': 1.2 }, g);
    if (o.glass) svg('path', { d: 'M ' + (x + w * 0.58) + ' ' + iy + ' h ' + (w * 0.2) + ' L ' + (x + w * 0.36) + ' ' + (iy + ih) + ' h ' + (-w * 0.2) + ' Z', fill: '#ffffff', 'fill-opacity': 0.08 }, g);
  }
  function pictureLight(g, cx, y, w, h) {   // a small brass lamp above the frame washes the picture with light
    svg('path', { d: 'M ' + (cx - 12) + ' ' + (y - 3) + ' L ' + (cx + 12) + ' ' + (y - 3) + ' L ' + (cx + w / 2 + 4) + ' ' + (y + h * 0.6) + ' L ' + (cx - w / 2 - 4) + ' ' + (y + h * 0.6) + ' Z', fill: 'url(#cone)', opacity: 0.8 }, g);
    svg('rect', { x: cx - 13, y: y - 7.4, width: 26, height: 3.6, rx: 1.8, fill: '#a8844f' }, g);
    svg('rect', { x: cx - 0.7, y: y - 4, width: 1.4, height: 4, fill: '#8c6d3f' }, g);
  }
  function artAbstract(a, x, y, w, h) {   // mid-century shapes in warm colours, for the CEO cabin
    svg('rect', { x: x, y: y, width: w, height: h, fill: '#f3ead9' }, a);
    svg('circle', { cx: x + w * 0.64, cy: y + h * 0.34, r: w * 0.3, fill: '#e0a43a' }, a);
    svg('circle', { cx: x + w * 0.2, cy: y + h * 1.02, r: w * 0.46, fill: '#1f3a5f' }, a);
    svg('rect', { x: x + w * 0.6, y: y + h * 0.62, width: w * 0.32, height: h * 0.4, fill: '#c4643a' }, a);
    svg('path', { d: 'M ' + (x + w * 0.08) + ' ' + (y + h * 0.36) + ' Q ' + (x + w * 0.36) + ' ' + (y + h * 0.06) + ' ' + (x + w * 0.66) + ' ' + (y + h * 0.2), fill: 'none', stroke: '#2b2b2b', 'stroke-width': 1.1 }, a);
    svg('circle', { cx: x + w * 0.3, cy: y + h * 0.52, r: 2.2, fill: '#2b2b2b' }, a);
  }
  function artHills(a, x, y, w, h) {   // a calm indigo landscape, for the meeting room
    svg('rect', { x: x, y: y, width: w, height: h, fill: '#e9ecfb' }, a);
    svg('circle', { cx: x + w * 0.7, cy: y + h * 0.3, r: h * 0.13, fill: '#a5b4fc' }, a);
    svg('path', { d: 'M ' + x + ' ' + (y + h) + ' V ' + (y + h * 0.66) + ' L ' + (x + w * 0.34) + ' ' + (y + h * 0.4) + ' L ' + (x + w * 0.58) + ' ' + (y + h * 0.64) + ' L ' + (x + w * 0.8) + ' ' + (y + h * 0.48) + ' L ' + (x + w) + ' ' + (y + h * 0.62) + ' V ' + (y + h) + ' Z', fill: '#818cf8' }, a);
    svg('path', { d: 'M ' + x + ' ' + (y + h) + ' V ' + (y + h * 0.8) + ' L ' + (x + w * 0.24) + ' ' + (y + h * 0.66) + ' L ' + (x + w * 0.52) + ' ' + (y + h * 0.84) + ' L ' + (x + w * 0.78) + ' ' + (y + h * 0.7) + ' L ' + (x + w) + ' ' + (y + h * 0.82) + ' V ' + (y + h) + ' Z', fill: '#4338ca' }, a);
  }
  function artArcs(a, x, y, w, h) {   // nested arcs: the pair to the landscape
    svg('rect', { x: x, y: y, width: w, height: h, fill: '#eef0fb' }, a);
    var cols = ['#c7d2fe', '#818cf8', '#4f46e5', '#312e81'];
    for (var i = 0; i < cols.length; i++) svg('circle', { cx: x + w / 2, cy: y + h * 0.98, r: h * (0.74 - i * 0.17), fill: cols[i] }, a);
    svg('circle', { cx: x + w * 0.24, cy: y + h * 0.22, r: 2.6, fill: '#f59e0b' }, a);
  }
  function artBlueprint(a, x, y, w, h) {   // a framed blueprint, for engineering
    svg('rect', { x: x, y: y, width: w, height: h, fill: '#1e40af' }, a);
    var grid = svg('g', { stroke: '#ffffff', 'stroke-opacity': 0.14, 'stroke-width': 0.6 }, a), i;
    for (i = 6; i < w; i += 6) svg('line', { x1: x + i, y1: y, x2: x + i, y2: y + h }, grid);
    for (i = 6; i < h; i += 6) svg('line', { x1: x, y1: y + i, x2: x + w, y2: y + i }, grid);
    var ink = svg('g', { fill: 'none', stroke: '#e0f2fe', 'stroke-width': 1, 'stroke-linejoin': 'round' }, a);
    var cx = x + w / 2, cy = y + h * 0.42, r = w * 0.3, pts = [];
    for (i = 0; i < 6; i++) { var t = Math.PI / 6 + i * Math.PI / 3; pts.push((cx + r * Math.cos(t)).toFixed(1) + ' ' + (cy + r * Math.sin(t)).toFixed(1)); }
    svg('path', { d: 'M ' + pts.join(' L ') + ' Z' }, ink);
    svg('circle', { cx: cx, cy: cy, r: r * 0.45 }, ink);
    svg('path', { d: 'M ' + (cx - r) + ' ' + (y + h * 0.8) + ' H ' + (cx + r) + ' M ' + (cx - r) + ' ' + (y + h * 0.77) + ' v 6 M ' + (cx + r) + ' ' + (y + h * 0.77) + ' v 6', 'stroke-width': 0.8 }, ink);
  }

  function drawCabin(room) {
    var g = room.g, front = room.front, fy = room.fy, bottom = room.r.y + room.r.h;
    // the rug is matte, so it covers the floor's reflections; it has a woven texture, a border and a little thickness
    var rug = 'M 78 ' + (fy + 14) + ' L 222 ' + (fy + 14) + ' L 252 ' + (bottom - 6) + ' L 48 ' + (bottom - 6) + ' Z';
    svg('path', { d: rug, 'class': 'rug' }, front);
    svg('path', { d: rug, fill: 'url(#tex-fabric)', opacity: 0.2 }, front);
    svg('path', { d: 'M 88 ' + (fy + 19) + ' L 212 ' + (fy + 19) + ' L 238 ' + (bottom - 11) + ' L 62 ' + (bottom - 11) + ' Z', fill: 'none', stroke: '#53627f', 'stroke-opacity': 0.28, 'stroke-width': 1 }, front);
    svg('path', { d: 'M 48 ' + (bottom - 6) + ' H 252 L 251.6 ' + (bottom - 4.4) + ' H 48.4 Z', fill: '#53627f', 'fill-opacity': 0.35 }, front);
    sunPatch(front, 52, 182, fy, bottom, 64);
    windowPane(g, 38, 74, 158, 98);
    // a low bookshelf against the back wall, with a painting above it under a picture light
    var sx = 214, sy = 162, sw = 90, sh = fy - sy, levels = 3;
    floorShadow(g, sx + sw / 2, fy + 1, sw / 2 + 4);
    svg('rect', { x: sx, y: sy, width: sw, height: sh, rx: 4, fill: '#c9a87c' }, g);
    overlay(g, sx, sy, sw, sh, 'tex-grain-v', 0.6, 4);
    svg('rect', { x: sx + 4, y: sy + 4, width: sw - 8, height: sh - 8, rx: 2, fill: '#8b6b48' }, g);
    overlay(g, sx + 4, sy + 4, sw - 8, sh - 8, 'tex-grain-v', 0.4, 2);
    var colors = ['#4f46e5', '#0ea5e9', '#f59e0b', '#ef4444', '#10b981', '#8b5cf6', '#f97316', '#64748b'];
    var level = (sh - 8) / levels;
    for (var i = 0; i < levels; i++) {
      var top = sy + 4 + i * level, by = top + level;
      svg('rect', { x: sx + 4, y: top, width: sw - 8, height: 4, fill: '#0f172a', 'fill-opacity': 0.16 }, g);   // the shelf above shades the back
      svg('rect', { x: sx + 4, y: by - 3, width: sw - 8, height: 3, fill: '#c9a87c' }, g);
      overlay(g, sx + 4, by - 3, sw - 8, 3, 'tex-grain-h', 0.6);
      svg('rect', { x: sx + 4, y: by - 3, width: sw - 8, height: 0.8, fill: '#ffffff', 'fill-opacity': 0.35 }, g);   // its lit front edge
      var bx = sx + 8, k = 0;
      while (bx < sx + sw - 14) {
        var bw = 4 + ((i * 3 + k) % 3) * 1.6, bh = level - 10 - ((i + k) % 3) * 3, bt = by - 3 - bh;
        svg('rect', { x: bx, y: bt, width: bw, height: bh, rx: 0.8, fill: colors[(i * 3 + k) % colors.length] }, g);
        svg('rect', { x: bx, y: bt + bh * 0.18, width: bw, height: 1, fill: '#ffffff', 'fill-opacity': 0.4 }, g);   // a band on the spine
        svg('rect', { x: bx + bw - 1, y: bt, width: 1, height: bh, fill: '#0f172a', 'fill-opacity': 0.18 }, g);   // the spine is rounded
        bx += bw + 1.2; k++;
        if (k === 4 + (i % 2)) bx += 9;
      }
    }
    svg('rect', { x: sx + 10, y: sy - 14, width: 14, height: 14, rx: 2, fill: '#f59e0b' }, g);   // a small award on top
    svg('circle', { cx: sx + 17, cy: sy - 18, r: 6, fill: '#fbbf24' }, g);
    svg('path', { d: 'M ' + (sx + 72) + ' ' + sy + ' L ' + (sx + 70.6) + ' ' + (sy - 9) + ' Q ' + (sx + 70.6) + ' ' + (sy - 13) + ' ' + (sx + 74) + ' ' + (sy - 13) + ' Q ' + (sx + 77.4) + ' ' + (sy - 13) + ' ' + (sx + 77.4) + ' ' + (sy - 9) + ' L ' + (sx + 76) + ' ' + sy + ' Z', fill: '#e2e8f0', stroke: '#cbd5e1', 'stroke-width': 0.8 }, g);
    svg('path', { d: 'M ' + (sx + 74) + ' ' + (sy - 13) + ' Q ' + (sx + 72) + ' ' + (sy - 22) + ' ' + (sx + 69) + ' ' + (sy - 27) + ' M ' + (sx + 74) + ' ' + (sy - 13) + ' Q ' + (sx + 76) + ' ' + (sy - 23) + ' ' + (sx + 79.6) + ' ' + (sy - 26), fill: 'none', stroke: '#4d7c0f', 'stroke-width': 0.9 }, g);
    svg('ellipse', { cx: sx + 69, cy: sy - 27.6, rx: 2.2, ry: 1.3, fill: '#65a30d', transform: 'rotate(-30 ' + (sx + 69) + ' ' + (sy - 27.6) + ')' }, g);
    svg('ellipse', { cx: sx + 79.6, cy: sy - 26.6, rx: 2.2, ry: 1.3, fill: '#65a30d', transform: 'rotate(30 ' + (sx + 79.6) + ' ' + (sy - 26.6) + ')' }, g);
    painting(g, sx + 10, 48, 70, 78, { frame: '#a8844f', fw: 3.4, mat: 5 }, artAbstract);
    pictureLight(g, sx + 45, 48, 70, 78);
    mirrorPiece(room, plantFloor(front, 44, fy + 8, 1.05), fy + 8);
  }

  function drawMeetingRoom(room) {
    var g = room.g, r = room.r, fy = room.fy, oy = room.oy, cx = r.x + r.w / 2, i;
    g.setAttribute('class', 'meet-room');
    g.setAttribute('tabindex', '0');
    g.setAttribute('role', 'button');
    g.setAttribute('aria-label', 'Open the Meeting Room');
    svg('rect', { x: cx - 8, y: r.y + 40, width: 16, height: 7, rx: 3.5, fill: '#334155' }, g);   // video camera
    svg('circle', { cx: cx, cy: r.y + 43.5, r: 2, fill: '#60a5fa' }, g);
    glow(g, 'rect', { x: cx - 74, y: r.y + 54, width: 148, height: 80, rx: 8, 'class': 'tv-glow' }, true, true);   // the screen lights the wall
    svg('rect', { x: cx - 72, y: r.y + 52, width: 144, height: 84, rx: 7, 'class': 'tv-bezel' }, g);
    svg('rect', { x: cx - 67, y: r.y + 57, width: 134, height: 74, rx: 4, 'class': 'tv-screen' }, g);
    svg('rect', { x: cx - 60, y: r.y + 136, width: 120, height: 4, fill: '#0f172a', 'fill-opacity': 0.06 }, g);
    var t0 = text(g, cx, r.y + 78, 'tv-title', 'MEETING ROOM');
    var t1 = text(g, cx, r.y + 101, 'tv-main', 'Start a meeting');
    var t2 = text(g, cx, r.y + 119, 'tv-sub', 'click here');
    svg('path', { d: 'M ' + (cx - 67) + ' ' + (r.y + 57) + ' h 58 l -36 74 h -22 Z', fill: '#ffffff', 'fill-opacity': 0.045, 'pointer-events': 'none' }, g);   // glare on the glass
    // a matching pair of framed prints either side of the screen
    painting(g, r.x + 32, r.y + 58, 62, 72, { frame: '#1e293b', fw: 2.2, mat: 5, glass: true }, artHills);
    painting(g, r.x + r.w - 94, r.y + 58, 62, 72, { frame: '#1e293b', fw: 2.2, mat: 5, glass: true }, artArcs);
    plantFloor(g, r.x + 24, fy + 6, 0.9);
    plantFloor(g, r.x + r.w - 24, fy + 6, 0.9);
    var chairs = [cx - 110, cx - 50, cx + 50, cx + 110];
    for (i = 0; i < chairs.length; i++) {
      svg('rect', { x: chairs[i] - 26, y: oy - 86, width: 52, height: 82, rx: 14, 'class': 'chair-back' }, g);
      overlay(g, chairs[i] - 26, oy - 86, 52, 82, 'tex-fabric', 0.12, 14);
      svg('rect', { x: chairs[i] - 20, y: oy - 80, width: 40, height: 66, rx: 10, 'class': 'chair-pad' }, g);
      chairBase(g, chairs[i], oy);
    }
    // the PA and the CEO sit here while a meeting is on
    var people = svg('g', { 'class': 'meet-people' }, g);
    var pa = svg('g', { transform: 'translate(' + (cx - 50) + ' ' + oy + ')' }, people);
    drawPerson(pa, LOOKS.pa, { arms: true, alive: true, legs: true });
    svg('rect', { x: -21, y: -29, width: 42, height: 28, rx: 3, 'class': 'lid' }, pa);
    svg('circle', { cx: 0, cy: -15, r: 3, fill: '#6366f1' }, pa);
    var ceo = svg('g', { transform: 'translate(' + (cx + 50) + ' ' + oy + ')' }, people);
    drawPerson(ceo, LOOKS.ceo, { arms: true, alive: true, legs: true });
    svg('rect', { x: -12, y: -3.4, width: 24, height: 3.4, rx: 0.8, fill: '#ffffff', stroke: '#e2e8f0' }, ceo);
    // conference table: a wooden top on two panel legs
    svg('ellipse', { cx: cx, cy: oy + 46, rx: 158, ry: 5, 'class': 'shadow' }, g);
    svg('rect', { x: cx - 141, y: oy + 5, width: 5, height: 39, rx: 1.5, 'class': 'desk-leg' }, g);
    svg('rect', { x: cx + 136, y: oy + 5, width: 5, height: 39, rx: 1.5, 'class': 'desk-leg' }, g);
    floorShadow(g, cx - 138.5, oy + 44.4, 6);
    floorShadow(g, cx + 138.5, oy + 44.4, 6);
    svg('rect', { x: cx - 134, y: oy + 6, width: 268, height: 21, 'class': 'desk-panel' }, g);
    svg('rect', { x: cx - 148, y: oy, width: 296, height: 7, rx: 2, fill: '#b38d64' }, g);
    overlay(g, cx - 148, oy, 296, 7, 'tex-grain-h', 0.65, 2);
    svg('rect', { x: cx - 148, y: oy, width: 296, height: 1.6, rx: 0.8, fill: '#ffffff', 'fill-opacity': 0.28 }, g);
    svg('rect', { x: cx - 146, y: oy + 5.8, width: 292, height: 1.2, fill: '#0f172a', 'fill-opacity': 0.14 }, g);   // the edge in shadow
    svg('ellipse', { cx: cx, cy: oy - 2.4, rx: 12, ry: 3, fill: '#334155' }, g);   // conference speaker
    svg('ellipse', { cx: cx, cy: oy - 4, rx: 8.5, ry: 1.8, fill: '#475569' }, g);
    svg('rect', { x: cx - 99.5, y: oy - 11, width: 7, height: 11, rx: 1.5, fill: '#e0f2fe', stroke: '#bae6fd' }, g);
    svg('rect', { x: cx + 92.5, y: oy - 11, width: 7, height: 11, rx: 1.5, fill: '#e0f2fe', stroke: '#bae6fd' }, g);
    // glass front wall with a frosted dot band, as real glass meeting rooms have
    svg('rect', { x: r.x, y: r.y, width: r.w, height: r.h, fill: 'url(#glass)', 'pointer-events': 'none' }, g);
    svg('path', { d: 'M ' + (r.x + 40) + ' ' + r.y + ' h 46 L ' + (r.x - 40) + ' ' + (r.y + r.h) + ' h -46 Z', 'class': 'streak' }, g);
    svg('path', { d: 'M ' + (r.x + 102) + ' ' + r.y + ' h 14 L ' + (r.x + 6) + ' ' + (r.y + r.h) + ' h -14 Z', 'class': 'streak' }, g);
    var dots = svg('g', { 'class': 'frost' }, g);
    for (var dx = r.x + 6; dx < r.x + r.w; dx += 9) svg('circle', { cx: dx, cy: r.y + 194, r: 1.3 }, dots);
    svg('rect', { x: r.x + 1, y: r.y + 1, width: r.w - 2, height: r.h - 2, 'class': 'glass-frame' }, g);
    var cta = svg('g', { 'class': 'cta' }, g);
    svg('rect', { x: cx - 82, y: r.y + 156, width: 164, height: 28, rx: 14, 'class': 'cta-bg' }, cta);
    svg('path', { d: 'M ' + (cx - 66) + ' ' + (r.y + 165) + ' l 8 5 l -8 5 Z', 'class': 'cta-play' }, cta);
    text(cta, cx + 7, r.y + 174.5, 'cta-txt', 'Start a meeting');
    var badge = svg('g', { 'class': 'live-badge' }, g);
    svg('rect', { x: r.x + r.w - 72, y: r.y + 21, width: 56, height: 22, rx: 11, 'class': 'badge-bg' }, badge);
    svg('circle', { cx: r.x + r.w - 60, cy: r.y + 32, r: 3, 'class': 'badge-dot' }, badge);
    text(badge, r.x + r.w - 40, r.y + 36, 'badge-txt', 'LIVE');
    S.meetRoom = { g: g, tvTitle: t0, tvMain: t1, tvSub: t2, live: null };
    var open = function () { openMeeting(); };
    g.addEventListener('click', open);
    g.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); } });
  }

  // the status board on the Operations wall; its limits are the Watchman's own (pa/scanner.py)
  var SLOW_SECONDS = 3, TICK_STALE_SECONDS = 120;
  var OPS_TILES = [
    { label: 'SERVER', icon: 'M -4.5 -4.2 h 9 v 3.6 h -9 Z M -4.5 0.6 h 9 v 3.6 h -9 Z M -2.4 -2.4 h 0.01 M -2.4 2.4 h 0.01' },   // two rack units
    { label: 'LIVE DATA', icon: 'M -5 0.4 h 2.2 l 1.5 -3.6 l 2.3 7 l 1.6 -3.4 h 2.4' },   // a pulse line
    { label: 'EOD DATA', icon: 'M -4.5 -3 h 9 v 7.3 h -9 Z M -4.5 -0.5 h 9 M -2.2 -4.6 v 2.4 M 2.2 -4.6 v 2.4' }   // a calendar
  ];

  function drawOps(room) {
    var g = room.g, r = room.r, fy = room.fy, x = r.x + 22, y = r.y + 50, w = r.w - 44, h = 112, i;
    // a wood-slat feature wall behind the screen, as modern offices have
    var sx = r.x + r.w / 2 - 150, sy = r.y + CEIL_H + 1, sh = fy - 6 - sy, lit = '', dark = '';
    svg('rect', { x: sx, y: sy, width: 300, height: sh, fill: '#4a423b' }, g);
    for (i = 0; i < 30; i++) {
      svg('rect', { x: sx + 2 + i * 10, y: sy, width: 6, height: sh, fill: i % 2 ? '#c9a073' : '#bd9367' }, g);
      lit += 'M ' + (sx + 2.5 + i * 10) + ' ' + sy + ' V ' + (sy + sh) + ' ';   // each slat is lit on the side towards the light
      dark += 'M ' + (sx + 7.5 + i * 10) + ' ' + sy + ' V ' + (sy + sh) + ' ';
    }
    overlay(g, sx, sy, 300, sh, 'tex-grain-v', 0.55);
    svg('path', { d: lit, stroke: '#ffffff', 'stroke-opacity': 0.22, 'stroke-width': 1 }, g);
    svg('path', { d: dark, stroke: '#0f172a', 'stroke-opacity': 0.14, 'stroke-width': 1 }, g);
    svg('rect', { x: sx, y: sy, width: 300, height: 7, fill: '#0f172a', 'fill-opacity': 0.12 }, g);   // shade under the ceiling
    mirrorPiece(room, cabinet(room.front, r.x + 14, fy, 34, 66), fy + 10);
    // the wall display: a small status board of the scanner, laid out like an ops dashboard, every value real.
    // It lights the wall around it, red when something is wrong.
    gradient(S.defs, 'dispBg', [[0, '#111b2f'], [1, '#0a111e']]);
    var grp = svg('g', null, g), right = x + w - 15, tw = (w - 46) / 3, ty = y + 33, th = 67, tiles = [];
    glow(grp, 'rect', { x: x - 2, y: y - 2, width: w + 4, height: h + 4, rx: 11, 'class': 'disp-glow' }, true, true);
    svg('rect', { x: x + 6, y: y + h, width: w - 12, height: 5, fill: '#0f172a', 'fill-opacity': 0.06 }, grp);
    svg('rect', { x: x, y: y, width: w, height: h, rx: 9, 'class': 'disp-bezel' }, grp);
    svg('rect', { x: x + 5, y: y + 5, width: w - 10, height: h - 10, rx: 5, 'class': 'disp-screen' }, grp);
    var title = text(grp, x + 15, y + 22, 'disp-title', 'Scanner');
    svg('tspan', { dx: 5, 'class': 'disp-title-sub' }, title).textContent = 'Live status';
    var pill = svg('g', { 'class': 'disp-pill' }, grp);   // the overall status, as the Watchman sees it
    var pillBg = svg('rect', { x: right - 60, y: y + 11, width: 60, height: 15, rx: 7.5, 'class': 'disp-pill-bg' }, pill);
    var pillDot = svg('circle', { cx: right - 50, cy: y + 18.5, r: 2.3, 'class': 'disp-pill-dot' }, pill);
    var pillTxt = text(pill, right - 8, y + 21.5, 'disp-pill-txt', '');
    var time = text(grp, right - 68, y + 21.5, 'disp-time', '');
    for (i = 0; i < 3; i++) {
      var tx = x + 15 + i * (tw + 8), chip;
      var box = svg('rect', { x: tx, y: ty, width: tw, height: th, rx: 5, 'class': 'disp-tile' }, grp);
      svg('path', { d: OPS_TILES[i].icon, transform: 'translate(' + (tx + 14) + ' ' + (ty + 13) + ')', 'class': 'disp-icon' }, grp);
      text(grp, tx + 24, ty + 16, 'disp-label', OPS_TILES[i].label);
      chip = svg('g', { 'class': 'disp-chip none' }, grp);
      tiles.push({
        box: box, chip: chip, right: tx + tw - 8,
        chipBg: svg('rect', { x: tx + tw - 30, y: ty + 6.5, width: 22, height: 13, rx: 3, 'class': 'disp-chip-bg' }, chip),
        chipTxt: text(chip, tx + tw - 19, ty + 15.7, 'disp-chip-txt', ''),
        val: text(grp, tx + 10, ty + 40, 'disp-val', '…'),
        sub: text(grp, tx + 10, ty + 56.5, 'disp-sub', '')
      });
    }
    svg('path', { d: 'M ' + (x + 5) + ' ' + (y + 5) + ' h 92 l -46 ' + (h - 10) + ' h -46 Z', fill: '#ffffff', 'fill-opacity': 0.018 }, grp);   // a faint glare on the glass
    S.ops = { g: grp, tiles: tiles, pill: pill, pillBg: pillBg, pillDot: pillDot, pillTxt: pillTxt, time: time, right: right };
    mirrorPiece(room, plantFloor(room.front, r.x + r.w - 18, fy + 6, 0.95), fy + 6);
  }

  function drawFront(room) {
    var g = room.g, r = room.r, fy = room.fy, x = r.x + 18, y = r.y + 58;
    // the company logo on a back-lit wall panel: the light behind it spills out around its edges
    glow(g, 'rect', { x: x - 4, y: y - 4, width: 170, height: 80, rx: 15, fill: '#a78bfa', opacity: 0.5 }, true, true);
    svg('rect', { x: x, y: y, width: 162, height: 72, rx: 12, fill: '#ffffff', stroke: '#e2e8f0' }, g);
    svg('rect', { x: x + 14, y: y + 16, width: 40, height: 40, rx: 11, fill: 'url(#brand)' }, g);
    svg('rect', { x: x + 16, y: y + 18, width: 36, height: 13, rx: 6.5, fill: '#ffffff', 'fill-opacity': 0.16 }, g);   // a glossy mark
    text(g, x + 34, y + 41, 'logo-mark', 'AO');
    text(g, x + 64, y + 34, 'logo-name', 'Agent Office');
    text(g, x + 64, y + 50, 'logo-sub', 'AI Agent Company');
    var c = svg('g', { transform: 'translate(' + (r.x + 246) + ' ' + (r.y + 92) + ')' }, g);
    svg('circle', { r: 20, 'class': 'clock-face' }, c);
    for (var i = 0; i < 12; i++) svg('line', { x1: 0, y1: -16, x2: 0, y2: i % 3 === 0 ? -12.5 : -14, 'class': 'clock-tick', transform: 'rotate(' + i * 30 + ')' }, c);
    S.clockHands = {
      h: svg('line', { x1: 0, y1: 2, x2: 0, y2: -9, 'class': 'hand-h' }, c),
      m: svg('line', { x1: 0, y1: 2.5, x2: 0, y2: -13.5, 'class': 'hand-m' }, c),
      s: svg('line', { x1: 0, y1: 3.5, x2: 0, y2: -15, 'class': 'hand-s' }, c)
    };
    svg('circle', { r: 1.7, fill: '#1e293b' }, c);
    svg('path', { d: 'M -14 -9 A 17 17 0 0 1 4 -16.5', fill: 'none', stroke: '#ffffff', 'stroke-opacity': 0.85, 'stroke-width': 2.2, 'stroke-linecap': 'round' }, c);   // light on the clock glass
    mirrorPiece(room, waterCooler(room.front, r.x + 18, fy), fy + 10);
    mirrorPiece(room, plantFloor(room.front, r.x + r.w - 14, fy + 8, 0.8), fy + 8);
  }
  function moveClockHands(t) {
    var hands = S.clockHands;
    if (!hands) return;
    var sig = t.h + ':' + t.m + ':' + t.s;
    if (sig === S.handSig) return;
    S.handSig = sig;
    hands.h.setAttribute('transform', 'rotate(' + (((t.h % 12) + t.m / 60) * 30).toFixed(1) + ')');
    hands.m.setAttribute('transform', 'rotate(' + ((t.m + t.s / 60) * 6).toFixed(1) + ')');
    hands.s.setAttribute('transform', 'rotate(' + (t.s * 6) + ')');
  }

  function drawEng(room) {
    var g = room.g, r = room.r, fy = room.fy, i;
    var x = r.x + 16, y = r.y + 50, w = 196, h = 104;
    svg('rect', { x: x + 4, y: y + h + 4, width: w - 8, height: 4, fill: '#0f172a', 'fill-opacity': 0.05 }, g);
    svg('rect', { x: x, y: y, width: w, height: h, rx: 5, fill: '#ffffff', stroke: '#cbd5e1', 'stroke-width': 1.4 }, g);
    svg('path', { d: 'M ' + (x + 14) + ' ' + (y + 18) + ' h 60 M ' + (x + 14) + ' ' + (y + 28) + ' h 40', stroke: '#94a3b8', 'stroke-width': 2, 'stroke-linecap': 'round' }, g);
    svg('path', { d: 'M ' + (x + 14) + ' ' + (y + 88) + ' L ' + (x + 42) + ' ' + (y + 66) + ' L ' + (x + 64) + ' ' + (y + 74) + ' L ' + (x + 90) + ' ' + (y + 46) + ' L ' + (x + 116) + ' ' + (y + 56) + ' L ' + (x + 140) + ' ' + (y + 36), fill: 'none', stroke: '#2563eb', 'stroke-width': 2.2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }, g);
    var notes = [[w - 40, 12, '#fde68a', -4], [w - 22, 18, '#bbf7d0', 5], [w - 38, 36, '#bfdbfe', 3], [w - 20, 42, '#fbcfe8', -5]];
    for (i = 0; i < notes.length; i++) {
      var n = notes[i];
      svg('rect', { x: x + n[0], y: y + n[1], width: 15, height: 15, rx: 1.5, fill: n[2], transform: 'rotate(' + n[3] + ' ' + (x + n[0] + 7.5) + ' ' + (y + n[1] + 7.5) + ')' }, g);
    }
    svg('rect', { x: x + 50, y: y + h, width: 96, height: 4, rx: 2, fill: '#cbd5e1' }, g);
    svg('rect', { x: x + 62, y: y + h - 3, width: 12, height: 3, rx: 1, fill: '#ef4444' }, g);
    svg('rect', { x: x + 78, y: y + h - 3, width: 12, height: 3, rx: 1, fill: '#2563eb' }, g);
    // a small wall screen with the build status, which engineering teams keep in view
    var tx = r.x + 228, ty = r.y + 54, bars = [0.55, 0.8, 0.45, 0.9, 0.65, 0.75];
    glow(g, 'rect', { x: tx - 2, y: ty - 2, width: 74, height: 50, rx: 6, fill: '#22c55e', opacity: 0.22 }, true, true);
    svg('rect', { x: tx, y: ty, width: 70, height: 46, rx: 4, fill: '#1e293b' }, g);
    svg('rect', { x: tx + 3, y: ty + 3, width: 64, height: 40, rx: 2, fill: '#0b1220' }, g);
    svg('rect', { x: tx + 8, y: ty + 8, width: 24, height: 2.4, rx: 1.2, fill: '#475569' }, g);
    for (i = 0; i < bars.length; i++) {
      var bh = 24 * bars[i];
      svg('rect', { x: tx + 9 + i * 9.4, y: ty + 38 - bh, width: 6, height: bh, rx: 1, fill: i === 2 ? '#f59e0b' : '#22c55e' }, g);
    }
    painting(g, r.x + r.w - 70, r.y + 50, 44, 68, { frame: '#0f172a', fw: 2.2, glass: true }, artBlueprint);
    // server rack
    var rx = r.x + r.w - 74, ry = fy - 124;
    floorShadow(g, rx + 29, fy + 10, 34);
    svg('rect', { x: rx, y: ry, width: 58, height: 134, rx: 4, fill: '#1f2937' }, g);
    svg('rect', { x: rx + 1, y: ry + 0.6, width: 56, height: 1.2, rx: 0.6, fill: '#ffffff', 'fill-opacity': 0.18 }, g);   // its lit top edge
    svg('path', { d: 'M ' + (rx + 54.5) + ' ' + (ry + 6) + ' V ' + (ry + 128), stroke: '#111827', 'stroke-width': 2, 'stroke-dasharray': '1.6 2.4' }, g);   // vents
    var leds = ['led', 'led b', 'led c', 'led b', 'led', 'led c'];
    for (i = 0; i < 6; i++) {
      var uy = ry + 8 + i * 20.5;
      svg('rect', { x: rx + 6, y: uy, width: 46, height: 15, rx: 2, fill: '#273449' }, g);
      svg('rect', { x: rx + 6, y: uy, width: 46, height: 0.8, fill: '#ffffff', 'fill-opacity': 0.1 }, g);
      svg('path', { d: 'M ' + (rx + 22) + ' ' + (uy + 5) + ' h 24 M ' + (rx + 22) + ' ' + (uy + 9.5) + ' h 24', stroke: '#1a2333', 'stroke-width': 1.4 }, g);
      glow(g, 'circle', { cx: rx + 12, cy: uy + 7.5, r: 4.4, 'class': leds[i] });   // each LED blooms on the dark rack, blinking with it
      svg('circle', { cx: rx + 12, cy: uy + 7.5, r: 2.2, 'class': leds[i] }, g);
    }
  }

  function drawBiz(room) {
    var g = room.g, r = room.r, fy = room.fy, cx = r.x + r.w / 2, bottom = r.y + r.h;
    sunPatch(g, r.x + 32, r.x + 144, fy, bottom, 56);
    sunPatch(g, r.x + r.w - 144, r.x + r.w - 32, fy, bottom, 56);
    windowPane(g, r.x + 20, r.y + 52, 136, 92);
    windowPane(g, r.x + r.w - 156, r.y + 52, 136, 92);
    svg('rect', { x: cx - 58, y: r.y + 56, width: 116, height: 72, rx: 10, fill: '#ffffff', stroke: '#e2e8f0' }, g);
    text(g, cx, r.y + 82, 'board-title', 'Joining soon');
    text(g, cx, r.y + 100, 'board-sub', 'Support · Content');
    text(g, cx, r.y + 114, 'board-sub', 'Sales · Accounts');
    S.bizSub = svg('text', { x: r.x + r.w - 16, y: r.y + 36, 'class': 'room-sub', 'text-anchor': 'end' }, g);
  }

  // ------------------------------------------------------------------ the building in its street
  // Scene coordinates: the building's top-left corner is at (SIDE, TOP), and the street starts at GROUND.
  function drawWorld(g, defs) {
    var sky = svg('linearGradient', { id: 'worldSky', x1: 0, y1: 0, x2: 0, y2: 1 }, defs), i, x, w, h;
    svg('stop', { offset: 0, 'class': 'sky-a' }, sky);   // the colours follow the time of day (app.css)
    svg('stop', { offset: 0.6, 'class': 'sky-b' }, sky);
    svg('stop', { offset: 1, 'class': 'sky-c' }, sky);
    svg('rect', { x: 0, y: 0, width: SCENE_W, height: GROUND + 4, fill: 'url(#worldSky)' }, g);
    S.world = { g: g, sky: svg('g', { 'class': 'sky-life', 'aria-hidden': 'true' }, g) };   // clouds, planes and birds
    drawSkyLife(S.world.sky, defs);
    // the city far behind: pale, hazy blocks that show beside the building and above the low roofs
    var far = svg('g', { 'class': 'city-far' }, g), near = svg('g', { 'class': 'city-near' }, g);
    var fh = [210, 300, 170, 380, 250, 330, 190, 280], nh = [120, 180, 90, 150, 200, 110, 160, 130];
    for (x = -6, i = 0; x < SCENE_W; i++) { w = 30 + (i % 4) * 10; h = fh[i % 8]; svg('rect', { x: x, y: GROUND - h, width: w, height: h }, far); x += w + 4; }
    for (x = 4, i = 0; x < SCENE_W; i++) {
      w = 26 + (i % 3) * 12; h = nh[i % 8];
      svg('rect', { x: x, y: GROUND - h, width: w, height: h }, near);
      for (var wy = GROUND - h + 10; wy < GROUND - 14; wy += 14) svg('rect', { x: x + 5, y: wy, width: w - 10, height: 4, 'class': 'city-win' }, near);   // rows of windows
      x += w + 10;
    }
    svg('rect', { x: 0, y: GROUND - 34, width: SCENE_W, height: 38, fill: '#9fbf86', 'class': 'lawn' }, g);   // the lawn of the compound
    svg('rect', { x: 0, y: GROUND - 34, width: SCENE_W, height: 2, fill: '#ffffff', 'fill-opacity': 0.25 }, g);
    S.world.trees = [tree(g, 22, GROUND, 0.82, 0), tree(g, SCENE_W - 30, GROUND, 1, 1)];
    svg('rect', { x: 0, y: 0, width: SCENE_W, height: GROUND, 'class': 'haze', 'aria-hidden': 'true' }, g);
    svg('rect', { x: 0, y: 0, width: SCENE_W, height: GROUND, 'class': 'flash', 'aria-hidden': 'true' }, g);
    weatherLayer(g, 0, GROUND);
  }
  function tree(g, x, base, s, n) {   // a street tree; the crown sways a little in the wind (app.css)
    var t = svg('g', { transform: 'translate(' + x + ' ' + base + ') scale(' + s + ')', 'class': 'tree' }, g);
    svg('ellipse', { cx: 0, cy: 0, rx: 24, ry: 4, 'class': 'shadow-strong' }, t);
    svg('path', { d: 'M -4 0 C -3 -40 -4 -80 -2 -110 L 3 -110 C 4 -80 4 -40 5 0 Z', fill: '#6b4f3a' }, t);
    svg('path', { d: 'M -1 -70 L -16 -96 M 1 -84 L 14 -104', stroke: '#6b4f3a', 'stroke-width': 3, 'stroke-linecap': 'round' }, t);
    var crown = svg('g', { 'class': 'sway' }, t);
    crown.style.setProperty('animation-delay', '-' + (n * 2.3).toFixed(1) + 's');
    var blobs = [[-22, -112, 22, '#4d8a3a'], [20, -118, 24, '#4d8a3a'], [0, -140, 28, '#5a9a44'], [-14, -130, 20, '#68a84f'], [14, -96, 18, '#3f7a31'], [-26, -92, 15, '#3f7a31'], [6, -122, 20, '#76b55a']];
    for (var i = 0; i < blobs.length; i++) svg('circle', { cx: blobs[i][0], cy: blobs[i][1], r: blobs[i][2], fill: blobs[i][3] }, crown);
    svg('circle', { cx: -8, cy: -146, r: 10, fill: '#ffffff', 'fill-opacity': 0.12 }, crown);   // sunlight on the top leaves
    return crown;
  }

  // on the roof: a parapet, the company sign, a water tank, AC units and solar panels, as on an Indian office block
  function drawRoof(b) {
    var i, cx = VB_W / 2;
    svg('rect', { x: 0, y: -12, width: VB_W, height: 12, fill: '#d0d7e0' }, b);
    svg('rect', { x: -2, y: -14, width: VB_W + 4, height: 3, rx: 1, fill: '#e9edf2' }, b);   // coping
    // the sign: lit white letters on a dark panel, standing on two steel posts
    svg('rect', { x: cx - 92, y: -40, width: 4, height: 28, fill: '#64748b' }, b);
    svg('rect', { x: cx + 88, y: -40, width: 4, height: 28, fill: '#64748b' }, b);
    glow(b, 'rect', { x: cx - 128, y: -74, width: 256, height: 40, rx: 6, fill: '#a5b4fc', opacity: 0.35 }, true, true);
    svg('rect', { x: cx - 124, y: -72, width: 248, height: 36, rx: 5, fill: '#1e2433' }, b);
    svg('rect', { x: cx - 112, y: -64, width: 20, height: 20, rx: 6, fill: 'url(#brand)' }, b);
    text(b, cx - 102, -50, 'roof-mark', 'AO');
    text(b, cx + 12, -48.5, 'roof-sign', 'AGENT OFFICE');
    // a black water tank on a stand
    svg('rect', { x: 92, y: -22, width: 54, height: 10, fill: '#94a3b8' }, b);
    svg('rect', { x: 96, y: -62, width: 46, height: 42, rx: 5, fill: '#1f2329' }, b);
    svg('ellipse', { cx: 119, cy: -62, rx: 23, ry: 4.5, fill: '#2d333b' }, b);
    svg('path', { d: 'M 98 -50 H 140 M 98 -38 H 140', stroke: '#2d333b', 'stroke-width': 1.5 }, b);
    svg('rect', { x: 100, y: -58, width: 5, height: 36, fill: '#ffffff', 'fill-opacity': 0.08 }, b);
    // solar panels tilted to the sun
    for (i = 0; i < 4; i++) {
      var px = 250 + i * 46;
      svg('path', { d: 'M ' + px + ' -14 L ' + (px + 40) + ' -14 L ' + (px + 34) + ' -40 L ' + (px + 6) + ' -40 Z', fill: '#1e3a8a' }, b);
      svg('path', { d: 'M ' + (px + 3) + ' -27 H ' + (px + 37) + ' M ' + (px + 20) + ' -14 L ' + (px + 20) + ' -40', stroke: '#93c5fd', 'stroke-opacity': 0.4, 'stroke-width': 0.7 }, b);
      svg('path', { d: 'M ' + (px + 6) + ' -40 L ' + (px + 34) + ' -40 L ' + (px + 33) + ' -37 L ' + (px + 7) + ' -37 Z', fill: '#ffffff', 'fill-opacity': 0.25 }, b);
    }
    // AC outdoor units with their fans
    for (i = 0; i < 3; i++) {
      var ax = 860 + i * 58;
      svg('rect', { x: ax, y: -40, width: 50, height: 28, rx: 2, fill: '#e5e7eb', stroke: '#cbd5e1' }, b);
      svg('circle', { cx: ax + 18, cy: -26, r: 10, fill: '#cbd5e1' }, b);
      svg('g', { 'class': 'ac-fan', transform: 'translate(' + (ax + 18) + ' -26)' }, b).appendChild(fanBlades());
      svg('path', { d: 'M ' + (ax + 34) + ' -34 h 12 M ' + (ax + 34) + ' -30 h 12 M ' + (ax + 34) + ' -26 h 12 M ' + (ax + 34) + ' -22 h 12', stroke: '#9ca3af', 'stroke-width': 1 }, b);
    }
    svg('rect', { x: 1150, y: -70, width: 2, height: 58, fill: '#64748b' }, b);   // a lightning rod
    svg('circle', { cx: 1151, cy: -71, r: 2, fill: '#ef4444' }, b);
  }
  function fanBlades() {
    var g = svg('g', { 'class': 'spin' });
    for (var i = 0; i < 3; i++) svg('ellipse', { cx: 0, cy: -4.6, rx: 2.6, ry: 5, fill: '#6b7280', transform: 'rotate(' + i * 120 + ')' }, g);
    svg('circle', { r: 1.6, fill: '#374151' }, g);
    return g;
  }

  // the way in: a glass door in the left outer wall, a canopy over it, and steps down to the footpath (drawStreet)
  function drawEntrance(b) {
    svg('rect', { x: -62, y: 930, width: 66, height: 5, rx: 1.5, fill: '#cbd5e1' }, b);   // a glass canopy on two steel ties
    svg('rect', { x: -62, y: 934, width: 66, height: 2, fill: '#0f172a', 'fill-opacity': 0.1 }, b);
    svg('path', { d: 'M -56 931 L -2 896 M -30 931 L -2 912', stroke: '#94a3b8', 'stroke-width': 1.2 }, b);
    svg('rect', { x: -1, y: 942, width: 22, height: 158, fill: '#2d3a4a' }, b);   // the opening in the wall
    svg('rect', { x: 2, y: 945, width: 16, height: 155, fill: '#bfd9ea', 'fill-opacity': 0.85 }, b);   // the glass door, seen edge on
    svg('rect', { x: 2, y: 945, width: 5, height: 155, fill: '#ffffff', 'fill-opacity': 0.35 }, b);
    svg('rect', { x: 9, y: 1010, width: 2, height: 22, rx: 1, fill: '#94a3b8' }, b);
    S.door = svg('rect', { x: 2, y: 945, width: 16, height: 155, 'class': 'door-glow', 'pointer-events': 'none' }, b);
  }

  function drawStreet(g) {
    var y = GROUND, i, road = y + 36, roadH = 84;
    // the footpath: square pavers with a kerb along the road
    svg('rect', { x: 0, y: y, width: SCENE_W, height: 30, fill: '#d8d1c4' }, g);
    var joints = '';
    for (i = 0; i < SCENE_W; i += 24) joints += 'M ' + i + ' ' + y + ' V ' + (y + 30) + ' ';
    svg('path', { d: joints + 'M 0 ' + (y + 15) + ' H ' + SCENE_W, stroke: '#c3baab', 'stroke-width': 0.8 }, g);
    svg('rect', { x: 0, y: y, width: SCENE_W, height: 2, fill: '#0f172a', 'fill-opacity': 0.12 }, g);   // the building's shadow at its foot
    svg('rect', { x: 0, y: y + 30, width: SCENE_W, height: 6, fill: '#b3ab9e' }, g);
    svg('rect', { x: 0, y: y + 30, width: SCENE_W, height: 1.4, fill: '#ffffff', 'fill-opacity': 0.45 }, g);
    // the road: asphalt with a dashed centre line and solid edge lines
    svg('rect', { x: 0, y: road, width: SCENE_W, height: roadH, fill: '#4b525e' }, g);
    overlay(g, 0, road, SCENE_W, roadH, 'tex-floor-cloud', 0.35);
    svg('path', { d: 'M 0 ' + (road + roadH / 2) + ' H ' + SCENE_W, stroke: '#f8fafc', 'stroke-width': 2, 'stroke-dasharray': '26 20', 'stroke-opacity': 0.85 }, g);
    svg('path', { d: 'M 0 ' + (road + 5) + ' H ' + SCENE_W + ' M 0 ' + (road + roadH - 5) + ' H ' + SCENE_W, stroke: '#f8fafc', 'stroke-width': 1.2, 'stroke-opacity': 0.5 }, g);
    svg('rect', { x: 0, y: y, width: SCENE_W, height: 36 + roadH, 'class': 'night-veil' }, g);   // the street darkens at night; cars keep their lights
    S.world.walk = svg('g', { 'class': 'walkers' }, g);   // people on the footpath, behind the traffic
    S.world.road = { far: svg('g', { 'class': 'lane far' }, g), near: svg('g', { 'class': 'lane near' }, g), y: road, h: roadH, farBase: road + 34, nearBase: road + 77 };
    // the near side: a kerb, a strip of footpath and a low hedge
    svg('rect', { x: 0, y: road + roadH, width: SCENE_W, height: 6, fill: '#b3ab9e' }, g);
    svg('rect', { x: 0, y: road + roadH + 6, width: SCENE_W, height: SCENE_H - road - roadH - 6, fill: '#cfc8bb' }, g);
    var hedge = svg('g', { fill: '#5b8f45' }, g);
    for (i = 10; i < SCENE_W; i += 34) svg('ellipse', { cx: i, cy: SCENE_H - 6, rx: 20, ry: 10 }, hedge);
    // short bollard lights along the footpath
    for (i = 150; i < SCENE_W - 100; i += 230) {
      svg('rect', { x: i, y: y + 6, width: 5, height: 18, rx: 2, fill: '#475569' }, g);
      svg('rect', { x: i, y: y + 7, width: 5, height: 3, fill: '#fde68a', 'class': 'bollard' }, g);
    }
    // the steps up to the entrance, with a handrail
    var top = TOP + 1100, steps = 4, sh = (y - top) / steps;
    for (i = 0; i < steps; i++) {
      var sy = y - (i + 1) * sh, sx = 4 + i * 13;
      svg('rect', { x: sx, y: sy, width: SIDE + 2 - sx, height: sh + 0.5, fill: i % 2 ? '#c9c1b3' : '#c2baac' }, g);
      svg('rect', { x: sx, y: sy, width: SIDE + 2 - sx, height: 1.4, fill: '#ffffff', 'fill-opacity': 0.5 }, g);
    }
    svg('path', { d: 'M 6 ' + (y - 28) + ' L ' + (SIDE - 6) + ' ' + (top - 26) + ' M 6 ' + (y - 28) + ' V ' + (y - 4) + ' M ' + (SIDE - 6) + ' ' + (top - 26) + ' V ' + top, stroke: '#94a3b8', 'stroke-width': 2, 'stroke-linecap': 'round', fill: 'none' }, g);
    // the parking gate at the right: a booth, a boom barrier and a P sign
    var px = SIDE + VB_W + 8;
    svg('rect', { x: px, y: y - 40, width: 26, height: 40, rx: 2, fill: '#e2e8f0', stroke: '#cbd5e1' }, g);
    svg('rect', { x: px + 4, y: y - 34, width: 18, height: 12, fill: '#bfdbfe' }, g);
    S.world.boom = svg('g', { 'class': 'boom', transform: 'translate(' + (px + 30) + ' ' + (y - 14) + ')' }, g);
    var arm = svg('g', { 'class': 'boom-arm' }, S.world.boom);   // it lifts for a car (app.css .boom.open)
    svg('rect', { x: 0, y: -2, width: 40, height: 4, rx: 2, fill: '#ffffff' }, arm);
    svg('path', { d: 'M 6 -2 v 4 M 16 -2 v 4 M 26 -2 v 4 M 36 -2 v 4', stroke: '#ef4444', 'stroke-width': 4 }, arm);
    svg('rect', { x: px + 28, y: y - 18, width: 5, height: 18, fill: '#475569' }, g);
    svg('rect', { x: SCENE_W - 16, y: y - 66, width: 2.4, height: 66, fill: '#64748b' }, g);
    svg('rect', { x: SCENE_W - 24, y: y - 82, width: 18, height: 18, rx: 3, fill: '#2563eb' }, g);
    text(g, SCENE_W - 15, y - 68.5, 'park-sign', 'P');
    svg('rect', { x: 0, y: road + roadH, width: SCENE_W, height: SCENE_H - road - roadH, 'class': 'night-veil' }, g);
    // street lamps on the near side; they light up after sunset
    for (i = 0; i < 3; i++) {
      var lx = 250 + i * 430, base = SCENE_H - 3, top = GROUND - 6;
      svg('ellipse', { cx: lx + 22, cy: road + 44, rx: 90, ry: 30, fill: 'url(#pool)', 'class': 'lamp-pool' }, g);
      svg('rect', { x: lx - 4, y: base - 12, width: 8, height: 12, rx: 1.5, fill: '#374151' }, g);   // the foot of the pole
      svg('rect', { x: lx - 2, y: top + 8, width: 4, height: base - top - 8, fill: '#4b5563' }, g);
      svg('path', { d: 'M ' + lx + ' ' + (top + 10) + ' Q ' + lx + ' ' + top + ' ' + (lx + 12) + ' ' + top + ' L ' + (lx + 20) + ' ' + top, fill: 'none', stroke: '#4b5563', 'stroke-width': 3, 'stroke-linecap': 'round' }, g);
      svg('path', { d: 'M ' + (lx + 14) + ' ' + (top - 2.5) + ' L ' + (lx + 34) + ' ' + (top - 2.5) + ' L ' + (lx + 32) + ' ' + (top + 3) + ' L ' + (lx + 16) + ' ' + (top + 3) + ' Z', fill: '#374151' }, g);
      svg('rect', { x: lx + 17, y: top + 2.6, width: 14, height: 2, rx: 1, 'class': 'lamp-head' }, g);
      svg('ellipse', { cx: lx + 24, cy: top + 5, rx: 22, ry: 12, fill: 'url(#pool)', 'class': 'lamp-pool' }, g);   // the glow round the lamp
    }
  }

  // ------------------------------------------------------------------ the photo office (stage 1 preview: ?photo=1)
  // A photographic day and night picture of the building (office-day.jpg / office-night.jpg, same size, same
  // positions) with everything that moves or changes drawn on top: the agents at their real desks with their real
  // status, the CEO, the sky and the road. Nothing here invents work: statuses come only from /api/state.
  var PHOTO = !/[?&]classic=1\b/.test(location.search);   // the building is the main screen; ?classic=1 keeps the old page
  document.documentElement.classList.toggle('photo', PHOTO);
  var PW = 1585, PH = 992;
  // where each person sits in the picture: x of the chair, y of the desk top (front-facing) or of the chair top
  // (seen from behind), and how big a person is there
  var P_SEATS = {
    ceo:       { x: 385, y: 350, s: 0.6 },
    watchman:  { x: 1127, y: 366, s: 0.5 },
    incident:  { x: 1337, y: 366, s: 0.5 },
    pa:        { x: 335, y: 578, s: 0.40 },
    developer: { x: 1005, y: 566, s: 0.44, back: true, compact: true, ty: 50 },
    tester:    { x: 1077, y: 566, s: 0.44, back: true, compact: true, ty: 68 },
    support:   { x: 1267, y: 577, s: 0.33, back: true },
    content:   { x: 1327, y: 577, s: 0.33, back: true },
    sales:     { x: 1387, y: 577, s: 0.33, back: true },
    accounts:  { x: 1447, y: 577, s: 0.33, back: true }
  };
  var P_MEET = { x: 775, y: 352, s: 0.42 };   // Ananya at the head of the table during a meeting
  // the real people (hq/*.webp, cut out of green screen): H = height drawn, f = where the desk top cuts the picture
  // (share of its height) for people facing us, top = where the chair top is for people seen from behind
  var P_IMG = {
    ceo:       { src: 'ceo', f: 0.47, H: 160, work: 'ceo-w' },
    watchman:  { src: 'kavya', f: 0.47, H: 130, work: 'kavya-w' },
    incident:  { src: 'neha', f: 0.49, H: 126, work: 'neha-w' },
    pa:        { src: 'ananya', f: 0.64, H: 112, work: 'ana-w', wn: 3, wf: 0.8, meet: { src: 'ananya-meet', f: 0.44, H: 112 } },
    developer: { src: 'isha', top: 0.255, H: 98 },   // her chair's wheels stand on the floor line (y 639)
    tester:    { src: 'riya', top: 0.255, H: 98 }
  };
  var P = { built: false, units: {} };

  function buildPhoto() {
    var root = svg('svg', { viewBox: '0 0 ' + PW + ' ' + PH, 'class': 'photo-office', role: 'group', 'aria-label': 'Agent Office: the building with every room and agent' });
    var defs = svg('defs', null, root);
    S.defs = defs;
    svg('rect', { x: -60, y: -125, width: 120, height: 125 }, svg('clipPath', { id: 'p-seat' }, defs));
    // the sky that shows in the picture: above the roof sign and at both sides of it
    var sky = svg('clipPath', { id: 'p-sky' }, defs);
    svg('rect', { x: 0, y: 0, width: PW, height: 46 }, sky);
    svg('rect', { x: 0, y: 0, width: 150, height: 140 }, sky);
    svg('rect', { x: 1436, y: 0, width: 149, height: 140 }, sky);
    var img = svg('g', { 'class': 'p-base' }, root);
    P.dayImg = svg('image', { x: 0, y: 0, width: PW, height: PH, preserveAspectRatio: 'none', 'class': 'p-day' }, img);
    link(P.dayImg, '/static/hq/vec/building-day.svg' + VQ);   // the building is drawn in code: sharp at any zoom
    P.night = svg('image', { x: 0, y: 0, width: PW, height: PH, preserveAspectRatio: 'none', 'class': 'p-night' }, img);
    link(P.night, '/static/hq/vec/building-night.svg' + VQ);
    P.sky = svg('g', { 'class': 'p-sky', 'aria-hidden': 'true' }, root);
    for (var i = 0; i < 0; i++) {   // soft high clouds drifting in the strip of sky
      var c = svg('g', { 'class': 'p-cloud drift' }, P.sky), dur = 300 + rand(i + 11) * 200;
      c.style.setProperty('--from', '-260px'); c.style.setProperty('--to', (PW + 260) + 'px');
      c.style.setProperty('animation-duration', dur.toFixed(0) + 's');
      c.style.setProperty('animation-timing-function', 'steps(' + Math.round(dur * 4) + ')');
      c.style.setProperty('animation-delay', '-' + (rand(i + 3) * dur).toFixed(0) + 's');
      var cy = 10 + rand(i + 5) * 26;
      svg('ellipse', { cx: 0, cy: cy, rx: 70, ry: 9 }, c);
      svg('ellipse', { cx: 18, cy: cy - 6, rx: 34, ry: 9 }, c);
    }
    photoLife(root, defs);
    P.road = svg('g', { 'class': 'p-road', 'aria-hidden': 'true' }, root);
    P.people = svg('g', { 'class': 'p-people' }, root);
    photoPlants();
    var dv = svg('image', { x: 662, y: 485, width: 68, height: 100, preserveAspectRatio: 'xMidYMid meet', 'class': 'p-deity' }); P.people.parentNode.insertBefore(dv, P.people);   // a clear picture of Shreenathji in the niche
    link(dv, '/static/hq/shreenathji.webp');
    photoStaff();
    photoCode();
    photoTV(null);
    var meet = svg('rect', { x: 585, y: 165, width: 355, height: 245, 'class': 'p-hot', tabindex: 0, role: 'button', 'aria-label': 'Meeting Room: start a meeting' }, root);
    meet.addEventListener('click', function () { if (!M.open) openMeeting(); });
    meet.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); if (!M.open) openMeeting(); } });
    var roof = svg('rect', { x: 150, y: 44, width: 1286, height: 96, 'class': 'p-roof', 'aria-label': 'Agent Office sign: press and hold, or right-click, for the menu' }, root);
    roof.addEventListener('contextmenu', function (e) { e.preventDefault(); openRoofMenu(e.clientX, e.clientY); });
    var hold = null;
    roof.addEventListener('pointerdown', function (e) {
      if (e.pointerType === 'mouse') return;
      var x = e.clientX, y = e.clientY;
      hold = setTimeout(function () { hold = null; openRoofMenu(x, y); }, 550);
    });
    ['pointerup', 'pointercancel', 'pointerleave'].forEach(function (n) { roof.addEventListener(n, function () { if (hold) { clearTimeout(hold); hold = null; } }); });
    $('office').appendChild(root);
    S.root = root;
    P.built = true;
    P.unit('ceo', null);
  }

  P.unit = function (id, a) {
    if (P.units[id]) return P.units[id];
    var seat = P_SEATS[id];
    if (!seat) return null;
    var g = svg('g', { 'class': 'p-unit' + (a && !a.active ? ' off' : ''), tabindex: id === 'ceo' ? -1 : 0, role: id === 'ceo' ? 'img' : 'button' }, P.people);
    var title = svg('title', null, g);
    var body = svg('g', { 'class': 'p-body' }, g);
    var look = LOOKS[id] || LOOKS.pa, pic = P_IMG[id];
    if (pic) {   // a real photo of the person, cut at the desk line so the desk in the picture stays in front
      var ch = Math.max(pic.H, pic.meet ? pic.meet.H : 0);
      var cp = svg('clipPath', { id: 'pc-' + id }, S.defs);
      svg('rect', { x: seat.x - ch, y: seat.y - ch * 1.2, width: ch * 2, height: pic.top != null ? ch * 2.2 : ch * 1.2 }, cp);
      var pg = svg('g', { 'clip-path': 'url(#pc-' + id + ')' }, body);
      var place = function (p, src) {
        var top = p.top != null ? seat.y - p.top * p.H : seat.y - p.f * p.H;
        var im = svg('image', { x: seat.x - p.H / 2, y: top, width: p.H, height: p.H, preserveAspectRatio: 'xMidYMin meet' }, pg);
        link(im, '/static/hq/' + src + '.webp');
        return im;
      };
      if (pic.work) {   // real working frames: typing on the laptop, then a pause to think, laptop bottom on the desk line
        var wh = pic.f * pic.H / (pic.wf || 0.926), ww = wh * 0.95, wy = pic.wf ? seat.y - pic.f * pic.H : seat.y + 3 - wh;
        body.seatImg = svg('image', { x: seat.x - ww / 2, y: wy, width: ww, height: wh, preserveAspectRatio: 'xMidYMax meet' }, pg);
        link(body.seatImg, '/static/hq/' + pic.work + '1.webp');
        (function (im, w) {
          var think = false, next = function () {
            think = !think && Math.random() < 0.5;
            link(im, '/static/hq/' + w + (think ? 2 + Math.floor(Math.random() * ((pic.wn || 2) - 1)) : 1) + '.webp');
            setTimeout(next, think ? 2500 + Math.random() * 2500 : 5000 + Math.random() * 7000);
          };
          setTimeout(next, 3000 + Math.random() * 6000);
        })(body.seatImg, pic.work);
      } else body.seatImg = place(pic, pic.src);
      breathe(pg, seat.y);
      if (pic.top == null && id !== 'pa' && !pic.work) {   // a small silver laptop open on the desk, its back to us
        var lw = pic.H * 0.3, lh = pic.H * 0.17, lx = seat.x - lw / 2 + pic.H * 0.04, ly = seat.y - lh + 2;
        var lap = svg('g', { 'class': 'p-laptop' }, body);
        if (!document.getElementById('pLapLid')) gradient(S.defs, 'pLapLid', [[0, '#e9ecef'], [0.5, '#c9ced4'], [1, '#aab1b8']], 'd');
        svg('rect', { x: lx, y: ly, width: lw, height: lh, rx: 1.6, fill: 'url(#pLapLid)', stroke: '#8b939b', 'stroke-width': 0.5 }, lap);
        svg('circle', { cx: lx + lw / 2, cy: ly + lh * 0.45, r: lh * 0.09, fill: '#f8f9fa', opacity: 0.85 }, lap);
        svg('rect', { x: lx - lw * 0.06, y: seat.y, width: lw * 1.12, height: 2.2, rx: 1, fill: '#b9c0c7' }, lap);
      }
      if (pic.meet) { body.meetImg = place(pic.meet, pic.meet.src); body.meetImg.setAttribute('display', 'none'); }
    } else if (seat.back) {   // seen from behind, at a desk that faces the wall
      var b = svg('g', { transform: 'translate(' + seat.x + ' ' + seat.y + ') scale(' + seat.s * 2.6 + ')' }, body);
      svg('path', { d: 'M -11 4 Q -11 -6 0 -7 Q 11 -6 11 4 Z', fill: look.top || '#475569' }, b);
      svg('ellipse', { cx: 0, cy: -13, rx: 6, ry: 7, fill: look.hair || '#1f2937' }, b);
    } else {
      var f = svg('g', { transform: 'translate(' + seat.x + ' ' + seat.y + ') scale(' + seat.s + ')', 'clip-path': 'url(#p-seat)' }, body);
      drawPerson(f, look, { alive: true });
    }
    var tag = svg('g', { 'class': 'p-tag', transform: 'translate(' + seat.x + ' ' + (seat.y + (seat.ty || (seat.back ? 44 : 30))) + ')' }, g);
    var bg = svg('rect', { x: -40, y: -9, width: 80, height: 18, rx: 9, 'class': 'p-tag-bg' }, tag);
    var dot = svg('circle', { cx: -30, cy: 0, r: 3.4, 'class': 'p-dot' }, tag);
    var txt = svg('text', { x: -23, y: 3.6, 'class': 'p-tag-txt' }, tag);
    var u = { g: g, title: title, tag: tag, bg: bg, dot: dot, txt: txt, seat: seat, body: body };
    if (id !== 'ceo') {
      var open = function () { openDrawer(id); };
      g.addEventListener('click', open);
      g.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); } });
    }
    P.units[id] = u;
    return u;
  };
  function pTag(u, label) {
    if (u.label === label) return;
    u.label = label;
    setText(u.txt, label);
    var tw = 0;
    try { tw = u.txt.getComputedTextLength(); } catch (e) {}
    var w = Math.max(52, Math.min(190, (tw || label.length * 5.9) + 26));
    u.bg.setAttribute('x', -w / 2); u.bg.setAttribute('width', w);
    u.dot.setAttribute('cx', -w / 2 + 10); u.txt.setAttribute('x', -w / 2 + 17);
  }
  function pMove(u, spot) {   // Ananya walks to the meeting room and back: one smooth move, no jump
    var dx = spot ? spot.x - u.seat.x : 0, dy = spot ? spot.y - u.seat.y : 0, key = dx + ',' + dy;
    if (u.at === key) return;
    var first = u.at === undefined;
    u.at = key;
    if (u.body.meetImg) {   // Ananya: her own sitting picture at each place, and a real walk between them
      var to2 = 'translate(' + dx + 'px, ' + dy + 'px)', b = u.body;
      var swap = function () {
        u.g.style.setProperty('transform', to2);
        b.seatImg.setAttribute('display', spot ? 'none' : 'inline');
        b.meetImg.setAttribute('display', spot ? 'inline' : 'none');
        u.g.style.setProperty('opacity', '1');
      };
      if (first || !u.g.animate || (reduceMotion && reduceMotion.matches)) { swap(); return; }
      u.g.style.setProperty('opacity', '0');
      pWalk(!!spot, swap);
      return;
    }
    var to = 'translate(' + dx + 'px, ' + dy + 'px)';
    if (u.g.animate && !(reduceMotion && reduceMotion.matches)) {
      u.g.animate([{ opacity: 1 }, { opacity: 0, offset: 0.4 }, { opacity: 0, offset: 0.6 }, { opacity: 1 }], { duration: 1400 });
      setTimeout(function () { u.g.style.setProperty('transform', to); }, 600);
    } else u.g.style.setProperty('transform', to);
  }

  // small signs of life in the real building: diya flames flicker at the mandir, the wall screens glow and
  // change softly, the ceiling lights breathe a little at night, and everyone sitting breathes gently
  function loop(el, frames, ms) {
    if (el.animate && !(reduceMotion && reduceMotion.matches)) el.animate(frames, { duration: ms, iterations: Infinity, easing: 'ease-in-out', delay: -rand(ms % 97) * ms });
  }
  function breathe(g, y) {   // a seated person shifts a little now and then: a slow lean, a small turn, back
    var im = g.querySelector('image'); if (!im || (reduceMotion && reduceMotion.matches)) return;
    // an SVG animation, not a CSS one: a CSS transform animation puts the photo on its own layer, which the
    // browser does not redraw when you zoom in, so the person went blurry while the building stayed sharp
    var x = +im.getAttribute('x'), top = +im.getAttribute('y'), w = +im.getAttribute('width'), h = +im.getAttribute('height');
    var c = ' ' + (x + w / 2) + ' ' + (top + h * 0.85), z = '0' + c, a = (rand(y) < 0.5 ? 1.2 : -1.2) + c;   // only a slow, calm lean: no jitter
    svg('animateTransform', { attributeName: 'transform', type: 'rotate', values: [z, z, a, a, z, z].join(';'), keyTimes: '0;0.35;0.5;0.65;0.8;1',
      calcMode: 'spline', keySplines: '0 0 1 1;0.42 0 0.58 1;0 0 1 1;0.42 0 0.58 1;0 0 1 1', repeatCount: 'indefinite',
      dur: Math.round(14000 + rand(y) * 6000) + 'ms', begin: '-' + Math.round(rand(y + 3) * 9000) + 'ms' }, im);
  }
  function photoLife(root, defs) {
    var life = svg('g', { 'class': 'p-life', 'aria-hidden': 'true', 'pointer-events': 'none' }, root);
    radial(defs, 'pFlame', [[0, '#fff4c2', 0.95], [0.35, '#ffb347', 0.55], [1, '#ff8a00', 0]]);
    radial(defs, 'pLamp', [[0, '#ffe2a8', 0.5], [1, '#ffe2a8', 0]]);
    [[553, 563], [827, 563], [692, 605]].forEach(function (p, i) {   // the mandir diyas: the two lamp stands and the small diya
      var f = svg('ellipse', { cx: p[0], cy: p[1], rx: i === 2 ? 8 : 11, ry: i === 2 ? 11 : 15, fill: 'url(#pFlame)' }, life);
      loop(f, [{ opacity: 0.55 }, { opacity: 1, offset: 0.3 }, { opacity: 0.7, offset: 0.55 }, { opacity: 0.95, offset: 0.8 }, { opacity: 0.55 }], 900 + i * 230);
    });
    [].forEach(function (r, i) {   // the wall screens
      var s = svg('rect', { x: r[0], y: r[1], width: r[2], height: r[3], fill: i < 3 ? '#5aa9ff' : '#8fb7ff', 'class': 'p-screen' }, life);
      loop(s, [{ opacity: 0.05 }, { opacity: 0.16 }, { opacity: 0.08, offset: 0.7 }, { opacity: 0.05 }], 5200 + i * 900);
    });
    P.lamps = svg('g', { 'class': 'p-lamps' }, life);   // ceiling light pools, seen only after dark
    [[580, 215], [940, 212], [1350, 215], [520, 470], [1230, 470], [1480, 470], [530, 705], [960, 705], [1300, 705]].forEach(function (p, i) {
      var l = svg('ellipse', { cx: p[0], cy: p[1] + 30, rx: 120, ry: 40, fill: 'url(#pLamp)' }, P.lamps);
      loop(l, [{ opacity: 0.7 }, { opacity: 1 }, { opacity: 0.7 }], 6000 + i * 700);
    });
  }

  // the Operations TVs: the top line is the scanner's real status; below it a moving candle chart that is only a
  // DEMO picture, marked as such, with no prices or symbols on it (real market data comes only in Stage 2)
  function photoTV(s) {
    if (!P.people || !document.documentElement.classList.contains('photo')) return;
    if (!P.tv) {
      var g = svg('g', { 'class': 'p-tv', 'pointer-events': 'none' }); P.people.parentNode.insertBefore(g, P.people);
      P.tv = [];
      [1034, 1152, 1270].forEach(function (x, n) {
        svg('rect', { x: x, y: 258, width: 115, height: 66, rx: 2, fill: '#050d18', opacity: 0.95 }, g);
        var t = svg('text', { x: x + 4, y: 266, fill: '#8fb7ff', 'font-size': 6, 'font-weight': 600, 'letter-spacing': 0.4 }, g);
        var v = svg('text', { x: x + 111, y: 266, 'text-anchor': 'end', fill: '#e8f0ff', 'font-size': 6.5, 'font-weight': 700 }, g);
        var u = svg('text', { x: x + 4, y: 321, fill: '#7d8ba3', 'font-size': 4.6 }, g);
        svg('text', { x: x + 111, y: 321, 'text-anchor': 'end', fill: '#fbbf24', 'font-size': 4.6, 'font-weight': 700 }, g).textContent = 'DEMO CHART';
        var cid = 'pTvClip' + n, cp = svg('clipPath', { id: cid }, S.defs);
        svg('rect', { x: x + 3, y: 270, width: 109, height: 44 }, cp);
        var ch = svg('g', { 'clip-path': 'url(#' + cid + ')' }, g);
        for (var k = 0; k < 4; k++) svg('rect', { x: x + 3, y: 274 + k * 11, width: 109, height: 0.35, fill: '#1c2a3d' }, ch);
        P.tv.push([t, v, u]);
        tvChart(ch, x + 3, 271, 109, 42, n);
      });
    }
    var put = function (i, a, b, c, col) { setText(P.tv[i][0], a); setText(P.tv[i][1], b); setText(P.tv[i][2], c); P.tv[i][1].setAttribute('fill', col || '#e8f0ff'); };
    if (!s) { for (var i = 0; i < 3; i++) put(i, ['NSE MARKET', 'LIVE FEED', 'SCANNER'][i], 'No data', 'Scanner status not received', '#7d8ba3'); return; }
    var live = s.live || {}, cs = live.connection_state, srv = s.server || {};
    var when = s.checked_at_ist ? 'Updated ' + hhmm(s.checked_at_ist) : '';
    put(0, 'NSE MARKET', s.market_open ? 'OPEN' : 'CLOSED', when, s.market_open ? '#4ade80' : '#fbbf24');
    put(1, 'LIVE FEED', cs ? prettyState(cs) : 'Unknown', live.subscribed_symbols ? live.subscribed_symbols + ' symbols' : when, cs === 'CONNECTED' ? '#4ade80' : '#f87171');
    put(2, 'SCANNER', srv.ok ? 'Online' : 'Offline', s.overall === 'ok' ? 'All normal' : s.overall === 'warning' ? 'Needs attention' : s.overall === 'problem' ? 'Problem found' : when, srv.ok ? '#4ade80' : '#f87171');
  }
  function tvChart(ch, x, y, w, h, n) {   // a random-walk candle chart that grows one candle at a time and scrolls
    var cw = 6, N = Math.floor(w / cw) + 1, seed = 7 + n * 13, rnd = function () { seed = (seed * 9301 + 49297) % 233280; return seed / 233280; };
    var level = 0.5, list = [], i;
    var make = function () {
      var o = level, c = Math.min(0.95, Math.max(0.05, o + (rnd() - 0.49) * 0.09));
      level = c; return { o: o, c: c, hi: Math.max(o, c) + rnd() * 0.05, lo: Math.min(o, c) - rnd() * 0.05 };
    };
    var lo = 0, hi = 1, Y = function (v) { return y + h - (v - lo) / (hi - lo) * h; };
    var fit = function () {   // the chart scales to the candles on screen, like a real trading screen
      lo = 9; hi = -9; for (var q = 0; q < list.length; q++) { lo = Math.min(lo, list[q].d.lo); hi = Math.max(hi, list[q].d.hi); }
      var pad = (hi - lo) * 0.08 + 0.01; lo -= pad; hi += pad;
      for (q = 0; q < list.length; q++) draw(list[q].el, list[q].d);
    };
    var draw = function (el, d) {
      var up = d.c >= d.o, col = up ? '#22c55e' : '#ef4444';
      el.wick.setAttribute('y1', Y(d.hi)); el.wick.setAttribute('y2', Y(d.lo)); el.wick.setAttribute('stroke', col);
      el.body.setAttribute('y', Y(Math.max(d.o, d.c))); el.body.setAttribute('height', Math.max(0.6, Math.abs(d.c - d.o) * h)); el.body.setAttribute('fill', col);
    };
    var row = svg('g', {}, ch);
    for (i = 0; i < N; i++) {
      var d = make(), el = { wick: svg('line', { x1: x + i * cw + 2.5, x2: x + i * cw + 2.5, 'stroke-width': 0.6 }, row), body: svg('rect', { x: x + i * cw + 1, width: 3, rx: 0.3 }, row) };
      list.push({ el: el, d: d });
    }
    fit();
    var tick = 0;
    setInterval(function () {   // the last candle wiggles; every few seconds a new one starts and the chart moves left
      var last = list[list.length - 1];
      last.d.c = Math.min(0.92, Math.max(0.08, last.d.c + (rnd() - 0.5) * 0.05));
      last.d.hi = Math.max(last.d.hi, last.d.c); last.d.lo = Math.min(last.d.lo, last.d.c); level = last.d.c;
      if (++tick % (5 + n) === 0) {
        var first = list.shift(), nd = make();
        list.push({ el: first.el, d: nd });
        for (var k = 0; k < list.length; k++) {
          list[k].el.wick.setAttribute('x1', x + k * cw + 2.5); list[k].el.wick.setAttribute('x2', x + k * cw + 2.5);
          list[k].el.body.setAttribute('x', x + k * cw + 1);
        }
      }
      fit();
    }, 600);
  }

  // Engineering monitors: a dark code editor with a file tree, coloured code lines scrolling and a blue status bar
  function photoCode() {
    var cols = ['#569cd6', '#9cdcfe', '#ce9178', '#6a9955', '#dcdcaa', '#c586c0', '#4ec9b0'];
    [[963, 545, 65, 36], [1033, 545, 63, 36]].forEach(function (m, n) {
      var g = svg('g', { 'class': 'p-code', 'pointer-events': 'none' }); P.people.parentNode.insertBefore(g, P.people);
      var id = 'pCodeClip' + n, cp = svg('clipPath', { id: id }, S.defs);
      svg('rect', { x: m[0], y: m[1], width: m[2], height: m[3] }, cp);
      svg('rect', { x: m[0], y: m[1], width: m[2], height: m[3], fill: '#1e1e1e' }, g);
      svg('rect', { x: m[0], y: m[1], width: m[2] * 0.2, height: m[3], fill: '#252526' }, g);
      var lines = svg('g', { 'clip-path': 'url(#' + id + ')' }, g), body = svg('g', {}, lines), i, y;
      for (i = 0; i < 28; i++) {
        y = m[1] + 3 + i * 2.6;
        var ind = (i * 7 + n * 3) % 4, len = 0.25 + ((i * 37 + n * 11) % 10) / 22;
        svg('rect', { x: m[0] + m[2] * 0.24 + ind * 2.5, y: y, width: m[2] * 0.7 * len, height: 1.1, rx: 0.5, fill: cols[(i * 3 + n) % cols.length], opacity: 0.9 }, body);
        if (i % 3 === 0) svg('rect', { x: m[0] + 2, y: y, width: m[2] * 0.13, height: 1, fill: '#858585', opacity: 0.6 }, body);
      }
      svg('rect', { x: m[0], y: m[1] + m[3] - 2.4, width: m[2], height: 2.4, fill: '#007acc' }, g);
      var cur = svg('rect', { x: m[0] + m[2] * 0.5, y: m[1] + 14, width: 0.8, height: 2, fill: '#fff' }, lines);
      loop(cur, [{ opacity: 1 }, { opacity: 1, offset: 0.5 }, { opacity: 0, offset: 0.51 }, { opacity: 0 }], 1000);
      body.animate([{ transform: 'translateY(0px)' }, { transform: 'translateY(-36px)' }], { duration: 24000 + n * 5000, iterations: Infinity });
    });
  }

  // support staff, drawn from real frames: the pujari doing aarti in the mandir, a cleaner mopping the lobby,
  // the pantry boy walking his tea round on the ground floor
  function photoStaff() {
    var put = function (frame, H) {
      var g = svg('g', {}, P.people);
      svg('ellipse', { cx: 0, cy: -2, rx: H * 0.2, ry: H * 0.035, fill: '#000', opacity: 0.28 }, g);
      var im = svg('image', { x: -H * 0.28, y: -H, width: H * 0.56, height: H, preserveAspectRatio: 'xMidYMax meet' }, g);
      link(im, '/static/hq/' + frame + '.webp'); return { g: g, im: im };
    };
    var cycle = function (o, frames, ms) {   // swap the picture frames while the person moves
      var n = 0; return setInterval(function () { n = (n + 1) % frames.length; link(o.im, '/static/hq/' + frames[n] + '.webp'); }, ms);
    };
    // pujari: stands before the deity, raising and lowering the aarti thali, its flame glowing
    var pj = put('aarti1', 124);
    pj.g.setAttribute('transform', 'translate(748 636) scale(-1 1)');   // faces the deity
    // slow aarti: the thali circles before the deity (one round in 5 s), the frame follows high and low
    var fl = svg('ellipse', { cx: 0, cy: 0, rx: 9, ry: 13, fill: 'url(#pFlame)' }, pj.g), up = true;
    var ring = [], k;
    for (k = 0; k <= 16; k++) { var t = k / 16 * Math.PI * 2; ring.push({ transform: 'translate(' + (32 + Math.cos(t) * 5) + 'px, ' + (-92 - Math.sin(t) * 15) + 'px)' }); }
    loop(fl, ring, 5000);
    fl.animate([{ opacity: 0.6 }, { opacity: 1, offset: 0.4 }, { opacity: 0.6 }], { duration: 650, iterations: Infinity });
    setInterval(function () { up = !up; link(pj.im, '/static/hq/' + (up ? 'aarti1' : 'aarti2') + '.webp'); }, 2500);
    pj.im.style.setProperty('transform-box', 'fill-box'); pj.im.style.setProperty('transform-origin', '50% 100%');
    loop(pj.im, [{ transform: 'rotate(0deg)' }, { transform: 'rotate(1deg)' }, { transform: 'rotate(0deg)' }, { transform: 'rotate(-0.6deg)' }, { transform: 'rotate(0deg)' }], 5000);
    // cafeteria: colleagues on a tea break at the tables, chatting and shifting now and then
    [['cafe2', 205, 846, 104, 1.44], ['cafe1', 338, 846, 100, 0.95]].forEach(function (c) {
      var g = svg('g', { transform: 'translate(' + c[1] + ' ' + c[2] + ')' }, P.people);
      svg('ellipse', { cx: 0, cy: -2, rx: c[3] * c[4] * 0.42, ry: c[3] * 0.04, fill: '#000', opacity: 0.22 }, g);
      var im = svg('image', { x: -c[3] * c[4] / 2, y: -c[3], width: c[3] * c[4], height: c[3], preserveAspectRatio: 'xMidYMax meet' }, g);
      link(im, '/static/hq/' + c[0] + '.webp'); breathe(g, c[1] + 400);
    });
    // cleaner: mops with real push and pull strokes, inching across the lobby and back
    var cl = put('mop1', 118);
    cycle(cl, ['mop1', 'mop2'], 650);
    cl.g.animate([{ transform: 'translate(600px, 846px)' }, { transform: 'translate(790px, 846px)', offset: 0.49 },
      { transform: 'translate(790px, 846px) scaleX(-1)', offset: 0.5 }, { transform: 'translate(600px, 846px) scaleX(-1)', offset: 0.99 },
      { transform: 'translate(600px, 846px)' }], { duration: 60000, iterations: Infinity });
    // chai: walks with a four-step cycle, cafeteria to pantry, rests, and walks back
    var cw = put('chai1', 120), steps = null;
    cw.g.style.setProperty('transform', 'translate(560px, 846px)');
    var walk = function (from, to, then) {
      var back = to < from, f = back ? ' scaleX(-1)' : '';
      steps = cycle(cw, ['chai1', 'chai2', 'chai3', 'chai4'], 340);
      cw.g.animate([{ transform: 'translate(' + from + 'px, 846px)' + f }, { transform: 'translate(' + to + 'px, 846px)' + f }],
        { duration: Math.abs(to - from) * 40, fill: 'forwards' }).onfinish = function () {
        clearInterval(steps); link(cw.im, '/static/hq/chai1.webp'); setTimeout(then, 9000);
      };
    };
    var round = function () { walk(560, 1150, function () { walk(1150, 560, round); }); };
    setTimeout(round, 4000);
  }

  // Ananya's walk: four real steps cycled while she crosses her floor, then the meeting-room floor
  var P_WALK = [   // feet line, from x to x, on each floor of the picture
    { y: 642, from: 300, to: 505 },
    { y: 406, from: 600, to: 770 }
  ];
  function pWalk(toMeet, done) {
    var legs = toMeet ? P_WALK : [{ y: 406, from: 770, to: 600 }, { y: 642, from: 505, to: 300 }];
    var H = 108, w = svg('image', { width: H * 0.6, height: H, preserveAspectRatio: 'xMidYMax meet', 'class': 'p-walker' }, P.people);
    var n = 0, steps = setInterval(function () { n = (n + 1) % 4; link(w, '/static/hq/walk' + (n + 1) + '.webp'); }, 170);
    link(w, '/static/hq/walk1.webp');
    var leg = function (i) {
      if (i >= legs.length) { clearInterval(steps); w.parentNode && w.parentNode.removeChild(w); done(); return; }
      var L = legs[i], back = L.to < L.from;
      w.setAttribute('x', -H * 0.3); w.setAttribute('y', -H);
      var at = function (x) { return 'translate(' + x + 'px, ' + L.y + 'px)' + (back ? ' scaleX(-1)' : ''); };
      var anim = w.animate([{ transform: at(L.from), opacity: 0 }, { transform: at(L.from + (L.to - L.from) * 0.12), opacity: 1, offset: 0.12 },
        { transform: at(L.from + (L.to - L.from) * 0.88), opacity: 1, offset: 0.88 }, { transform: at(L.to), opacity: 0 }],
        { duration: Math.abs(L.to - L.from) * 13, fill: 'forwards' });
      anim.onfinish = function () { leg(i + 1); };
    };
    leg(0);
  }

  // HD: the light pictures open the page fast; on sharp screens (iPad, retina) or when zoomed in, the 2x pictures
  // are fetched in the background and swapped in once loaded, at the same size and place
  // the building, the garden, the trees and the cars are all drawn (SVG), so they are sharp at any size and zoom:
  // there are no sharper copies to swap in any more
  function photoHD() {}

  // the campus around the building: the garden picture covers the whole screen, the building stands on its
  // pavement line, trees frame it at the sides and cars pass on the garden's road
  var G_W = 1672, G_H = 941, G_GROUND = 0.905, G_ROAD = 0.955;
  function photoLayout(el) {
    if (P.lastW && (P.lastW !== window.innerWidth || P.lastH !== window.innerHeight)) {
      [].forEach.call(document.querySelectorAll('.p-car-img, .p-ped'), function (e) { e.parentNode && e.parentNode.removeChild(e); });
    }
    P.lastW = window.innerWidth; P.lastH = window.innerHeight;
    var W = window.innerWidth, H = window.innerHeight, pad = W < 700 ? 6 : 16, pr = PW / PH;
    var s = Math.max(W / G_W, H / G_H), gw = G_W * s, gh = G_H * s, gx = (W - gw) / 2, gy = H - gh;
    var ground = gy + G_GROUND * gh;
    var bh = Math.min(0.86 * gh, (W - pad * 2) / pr, ground - pad), bw = bh * pr;
    el.style.setProperty('width', Math.round(bw) + 'px');
    P.bwPx = bw;
    el.style.setProperty('height', Math.round(bh) + 'px');
    el.style.setProperty('left', Math.round((W - bw) / 2) + 'px');
    el.style.setProperty('top', Math.round(ground - bh) + 'px');
    el.style.removeProperty('max-height');
    var lay = document.querySelectorAll('.campus-day, .campus-night, .campus-sky');
    for (var i = 0; i < lay.length; i++) {
      lay[i].style.setProperty('background-size', Math.round(gw) + 'px ' + Math.round(gh) + 'px');
      lay[i].style.setProperty('background-position', Math.round(gx) + 'px ' + Math.round(gy) + 'px');
    }
    ['campus-clouds', 'campus-planes'].forEach(function (id) {   // these layers are the garden's own box, so the clouds
      var c = $(id); if (!c) return;                              // and the planes sit where the drawing puts them
      c.style.setProperty('left', Math.round(gx) + 'px'); c.style.setProperty('top', Math.round(gy) + 'px');
      c.style.setProperty('width', Math.round(gw) + 'px'); c.style.setProperty('height', Math.round(gh) + 'px');
    });
    var th = bh * 0.92, tl = $('tree-l'), tr = $('tree-r');
    if (tl && tr && tl.parentNode !== document.body) {   // trees stand in front of the footpath walkers
      document.body.appendChild(tl); document.body.appendChild(tr);
      tl.classList.add('front'); tr.classList.add('front');
    }
    if (tl && tr) {
      tl.style.setProperty('height', Math.round(th) + 'px'); tr.style.setProperty('height', Math.round(th) + 'px');
      tl.style.setProperty('top', Math.round(ground - th) + 'px'); tr.style.setProperty('top', Math.round(ground - th) + 'px');
      tl.style.setProperty('right', Math.round(W - (W - bw) / 2 - bw * 0.05) + 'px');
      tr.style.setProperty('left', Math.round(W - (W - bw) / 2 - bw * 0.05) + 'px');
    }
    P.lane = { y: gy + G_ROAD * gh, h: gh * 0.05, w: W };
    P.garden = { x: gx, y: gy, s: s };
    P.walkway = { y: gy + 0.885 * gh, h: bh * 0.13, w: W };   // the footpath between the steps and the road
    photoHD();
  }
  var P_CARS = 7, P_CAR_SIZE = [1, 1, 1, 1, 1.28, 1.35, 1.08];   // car6 is the city bus, car7 the Thar
  function photoCars() {   // a real car now and then on the garden road, in either direction, lights on at night
    var road = $('campus-road');
    if (road && road.parentNode !== document.body) { document.body.appendChild(road); road.classList.add('front'); }   // the road is nearest to us: cars pass in front of trees and people
    if (!road || !P.lane || worldPaused() || (reduceMotion && reduceMotion.matches)) return;
    var now = Date.now();
    if (now < (P.nextCar || 0)) return;
    P.nextCar = now + (3500 + rand(now % 997) * 7000) * ((navigator.hardwareConcurrency || 8) <= 4 ? 2 : 1);
    var right = rand(now % 101) > 0.5, k = 1 + Math.floor(rand(now % 53) * P_CARS), night = (P.dark || 0) > 0.5;
    var car = document.createElement('img');
    car.className = 'p-car-img';
    car.alt = '';
    car.src = '/static/hq/vec/car' + Math.min(P_CARS, k) + '-' + (night ? 'night' : 'day') + '.svg' + VQ;
    P.carDir = !P.carDir; right = P.carDir;   // alternate: one lane each way
    var base = P.lane.h * (right ? 1.5 : 1.3), h = base * P_CAR_SIZE[Math.min(P_CARS, k) - 1], y = P.lane.y - h + (right ? base * 0.5 : -base * 0.18);
    car.style.setProperty('z-index', right ? '2' : '1');   // the near lane passes in front of the far one
    car.style.setProperty('height', Math.round(h) + 'px');
    car.style.setProperty('top', Math.round(y) + 'px');
    road.appendChild(car);
    var from = right ? -h * 3 : P.lane.w + h * 3, to = right ? P.lane.w + h * 3 : -h * 3, flip = right ? '' : ' scaleX(-1)';
    var a = car.animate([{ transform: 'translateX(' + from + 'px)' + flip }, { transform: 'translateX(' + to + 'px)' + flip }],
      { duration: 9000 + rand(now % 37) * 5000 });
    a.onfinish = function () { car.parentNode && car.parentNode.removeChild(car); };
  }
  function photoWalkers() {   // passers-by on the footpath, now and then, either way, with real steps
    var road = $('campus-walk'), L = P.walkway;
    if (!road && document.body) { road = document.createElement('div'); road.id = 'campus-walk'; road.className = 'campus-walk'; document.body.appendChild(road); }
    if (!road || !L || P.walkerNext > Date.now() || (reduceMotion && reduceMotion.matches)) return;
    P.walkerNext = Date.now() + 7000 + Math.random() * 12000;
    if (road.querySelectorAll('.p-ped').length >= 3) return;
    var P_PEDS = [['pedm', 4], ['pedw', 4], ['pedg', 2], ['peds', 2], ['pedu', 2], ['pedk', 2], ['dog', 4, 0.36], ['cat', 2, 0.22], ['dog', 4, 0.36]];
    var busy = [].map.call(road.querySelectorAll('.p-ped'), function (e) { return e.getAttribute('data-who'); });
    var free = P_PEDS.filter(function (q) { return busy.indexOf(q[0]) < 0; });   // never the same person twice at once
    var pk = free[Math.floor(Math.random() * free.length)], who = pk[0], nf = pk[1], left = Math.random() < 0.5, h = Math.round(L.h * (pk[2] || 1));
    var im = document.createElement('img');
    im.className = 'p-ped'; im.setAttribute('data-who', who); im.alt = ''; im.src = '/static/hq/' + who + '1.webp';
    im.style.setProperty('height', h + 'px'); im.style.setProperty('top', Math.round(L.y - h) + 'px');
    road.appendChild(im);
    var n = 0, steps = setInterval(function () { im.style.setProperty('top', Math.round(P.walkway.y - h) + 'px'); n = (n + 1) % nf; im.src = '/static/hq/' + who + (n + 1) + '.webp'; }, nf === 2 ? 520 : 330);
    var a = left ? L.w + 60 : -80, b = left ? -80 : L.w + 60, f = left ? ' scaleX(-1)' : '';
    im.animate([{ transform: 'translateX(' + a + 'px)' + f }, { transform: 'translateX(' + b + 'px)' + f }],
      { duration: Math.abs(b - a) / Math.max(22, L.h * (pk[2] ? 0.42 : 0.3)) * 1000 }).onfinish = function () {
      clearInterval(steps); im.parentNode && im.parentNode.removeChild(im);
    };
  }
  // the two curving garden paths at the sides: now and then someone strolls along one, small in the distance
  var G_PATHS = [[[400, 622], [300, 648], [240, 676], [205, 712], [170, 770]], [[1210, 630], [1260, 652], [1330, 672], [1450, 688], [1560, 700]]];
  function photoPaths() {
    var road = $('campus-paths'), G = P.garden, L = P.walkway, cm = document.querySelector('.campus');
    if (!road && cm) { road = document.createElement('div'); road.id = 'campus-paths'; road.className = 'campus-paths'; cm.appendChild(road); }
    if (!road || !G || !L || P.pathNext > Date.now() || (reduceMotion && reduceMotion.matches)) return;
    P.pathNext = Date.now() + 4000 + Math.random() * 7000;
    if (road.querySelectorAll('.p-stroll').length >= 2) return;
    var kinds = [['pedm', 4], ['pedw', 4], ['pedg', 2], ['peds', 2], ['pedu', 2], ['pedk', 2], ['dog', 4, 0.36]];
    var pk = kinds[Math.floor(Math.random() * kinds.length)], pts = G_PATHS[Math.random() < 0.5 ? 0 : 1].slice();
    if (Math.random() < 0.5) pts.reverse();
    var sc = function (py) { return 0.42 + (py - 620) / 150 * 0.5; };   // nearer the bottom of the picture = bigger
    var im = document.createElement('img'), base = L.h * (pk[2] || 1);
    im.className = 'p-ped p-stroll'; im.alt = ''; im.src = '/static/hq/' + pk[0] + '1.webp';
    im.style.setProperty('height', Math.round(base) + 'px'); im.style.setProperty('top', '0px');
    im.style.setProperty('transform-origin', '50% 100%');
    road.appendChild(im);
    var n = 0, steps = setInterval(function () { n = (n + 1) % pk[1]; im.src = '/static/hq/' + pk[0] + (n + 1) + '.webp'; }, pk[1] === 2 ? 560 : 360);
    var frames = [], len = 0, i, k = base;
    for (i = 1; i < pts.length; i++) len += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
    var flip = pts[pts.length - 1][0] < pts[0][0] ? ' scaleX(-1)' : '';
    for (i = 0; i < pts.length; i++) {
      var x = G.x + pts[i][0] * G.s, y = G.y + pts[i][1] * G.s, z = sc(pts[i][1]);
      frames.push({ transform: 'translate(' + (x - k * 0.3) + 'px, ' + (y - k) + 'px) scale(' + z + ')' + flip, opacity: i === 0 || i === pts.length - 1 ? 0 : 1 });
    }
    frames[1].opacity = 1;
    im.animate(frames, { duration: len * G.s / Math.max(14, L.h * 0.16) * 1000 }).onfinish = function () {
      clearInterval(steps); im.parentNode && im.parentNode.removeChild(im);
    };
  }
  function photoBirds() {   // a small flock crosses the sky now and then, by day only
    var sky = $('campus-walk'), L = P.walkway;
    if (!sky || !L || P.birdNext > Date.now() || P.dark > 0.5 || (reduceMotion && reduceMotion.matches)) return;
    P.birdNext = Date.now() + 22000 + Math.random() * 20000;
    var n = 3 + Math.floor(Math.random() * 3), y0 = 30 + Math.random() * L.y * 0.18, left = Math.random() < 0.5, i;
    for (i = 0; i < n; i++) (function (i) {
      var b = document.createElementNS(SVGNS, 'svg'), size = 10 + Math.random() * 6;
      b.setAttribute('viewBox', '0 0 20 10'); b.setAttribute('class', 'p-bird');
      b.style.setProperty('width', size + 'px'); b.style.setProperty('top', Math.round(y0 + i * 9 + Math.random() * 10) + 'px');
      var w = document.createElementNS(SVGNS, 'path');
      w.setAttribute('d', 'M0 4 Q5 0 10 6 Q15 0 20 4'); w.setAttribute('fill', 'none'); w.setAttribute('stroke', '#2b2b2b'); w.setAttribute('stroke-width', '1.6');
      b.appendChild(w); sky.appendChild(b);
      w.animate([{ transform: 'scaleY(1)' }, { transform: 'scaleY(-0.6)' }, { transform: 'scaleY(1)' }], { duration: 380 + Math.random() * 120, iterations: Infinity });
      var a = left ? L.w + 40 + i * 25 : -40 - i * 25, c = left ? -60 : L.w + 60;
      b.animate([{ transform: 'translate(' + a + 'px, 0px)' }, { transform: 'translate(' + (a + c) / 2 + 'px, -18px)' }, { transform: 'translate(' + c + 'px, 6px)' }],
        { duration: 16000 + Math.random() * 3000 }).onfinish = function () { b.parentNode && b.parentNode.removeChild(b); };
    })(i);
  }
  // the drawn plants: their pots are part of the building drawing, the leaves sway a little in the breeze;
  // the roof vines swing from the sign's top edge and the front hedges ripple; the outside greens dim after dark
  var P_PLANTS = [   // file, base x, base y (top of the pot), width, height, mirrored
    ['plant-a', 116, 367, 84, 118, 0], ['plant-b', 520, 378, 54, 72, 1], ['plant-c', 626, 364, 56, 84, 0], ['plant-a', 918, 369, 60, 94, 1],
    ['plant-b', 1006, 377, 72, 90, 0], ['plant-c', 1436, 374, 94, 106, 1], ['plant-a', 120, 600, 80, 100, 1], ['plant-s', 945, 574, 20, 34, 0],
    ['plant-b', 1197, 601, 58, 68, 0], ['plant-c', 118, 810, 66, 82, 0], ['plant-a', 535, 816, 58, 100, 1], ['plant-b', 1005, 793, 62, 88, 1]
  ];
  var P_VINES = [['vine-a', 371.5, 16, 263, 122, 29], ['vine-b', 1216, 16, 262, 122, 29]];   // file, centre x, top y, width, height, sign edge
  var P_HEDGES = [['hedge-l0', 77, 90.2], ['hedge-l1', 161.2, 90.2], ['hedge-l2', 245.4, 90.2], ['hedge-l3', 329.6, 90.2], ['hedge-l4', 413.8, 90.2],
    ['hedge-r0', 1078, 92.8], ['hedge-r1', 1164.8, 92.8], ['hedge-r2', 1251.6, 92.8], ['hedge-r3', 1338.4, 92.8], ['hedge-r4', 1425.2, 92.8]];   // file, x, width
  function photoPlants() {
    var layer = svg('g', { 'class': 'p-plants', 'aria-hidden': 'true', 'pointer-events': 'none' });
    P.people.parentNode.insertBefore(layer, P.people);
    P.greenNight = [];
    var calm = reduceMotion && reduceMotion.matches;
    function pic(parent, file, x, y, w, h, night) {
      var im = svg('image', { x: x, y: y, width: w, height: h, preserveAspectRatio: 'none' }, parent);
      if (night) im.setAttribute('class', 'p-night');
      link(im, '/static/hq/vec/' + file + '.svg' + VQ);
      if (night) { im.style.setProperty('opacity', String(P.dark || 0)); P.greenNight.push(im); }
      return im;
    }
    function sway(el, origin, amp, dur, k) {
      el.style.setProperty('transform-box', 'fill-box');
      el.style.setProperty('transform-origin', origin);
      if (calm || !el.animate) return;
      el.animate([{ transform: 'skewX(0deg)' }, { transform: 'skewX(' + amp.toFixed(2) + 'deg)', offset: 0.3 },
        { transform: 'skewX(' + (-amp * 0.45).toFixed(2) + 'deg)', offset: 0.65 }, { transform: 'skewX(0deg)' }],
        { duration: dur, iterations: Infinity, easing: 'ease-in-out', delay: -rand(k) * dur });
    }
    P_PLANTS.forEach(function (p, i) {
      var g = svg('g', p[5] ? { transform: 'translate(' + 2 * p[1] + ' 0) scale(-1 1)' } : {}, layer);
      sway(pic(g, p[0], p[1] - p[3] / 2, p[2] - p[4], p[3], p[4]), '50% 100%', 1.4 + rand(i + 40) * 1.1, 5200 + rand(i + 20) * 3600, i + 7);
    });
    P_VINES.forEach(function (v, i) {
      var g = svg('g', {}, layer);
      pic(g, v[0], v[1] - v[3] / 2, v[2], v[3], v[4]); pic(g, v[0] + '-n', v[1] - v[3] / 2, v[2], v[3], v[4], true);
      sway(g, '50% ' + (v[5] / v[4] * 100).toFixed(1) + '%', 2.4, 7600 + i * 1300, i + 60);
    });
    P_HEDGES.forEach(function (h, i) {
      var g = svg('g', {}, layer);
      pic(g, h[0], h[1], 861, h[2], 46); pic(g, h[0] + '-n', h[1], 861, h[2], 46, true);
      sway(g, '50% 100%', 1.3, 6200 + rand(i + 80) * 2400, i + 90);
    });
  }
  // the clouds drift slowly across the sky, behind the city and the trees: [drawing, x, y, size, weather] in garden
  // units (x, y = the cloud's middle). Weather 0 = always there, 1 = also when partly cloudy, 2 = also when overcast.
  var P_CLOUDS = [[1, 1110, 92, 1.25, 0], [2, 430, 236, 1, 0], [3, 760, 146, 0.8, 0], [4, 985, 292, 0.9, 0], [5, 612, 338, 0.62, 0],
    [6, 205, 112, 0.78, 0], [7, 1460, 168, 0.85, 0], [8, 868, 392, 0.5, 0], [1, 1322, 326, 0.56, 0], [2, 118, 300, 0.6, 0],
    [3, 1580, 58, 0.7, 0], [4, 560, 70, 0.55, 0], [5, 300, 46, 0.6, 0], [7, 1400, 60, 0.62, 0],
    [5, 300, 180, 1.1, 1], [6, 1240, 230, 1.15, 1], [7, 690, 262, 0.95, 1], [8, 1520, 290, 0.8, 1],
    [1, 60, 210, 1.2, 2], [3, 920, 205, 1.3, 2], [6, 1390, 110, 1.2, 2], [2, 480, 140, 1.25, 2], [4, 1640, 250, 1.1, 2], [8, 820, 330, 0.9, 2]];
  var CLOUD_X = -110, CLOUD_Y = -72, CLOUD_W = 220, CLOUD_H = 116;   // one drawing at size 1 (tools/draw_garden.py CLOUD_VB)
  function photoClouds() {
    var box = $('campus-clouds');
    if (P.clouds || !box) return;
    P.clouds = true;
    var still = reduceMotion && reduceMotion.matches;
    P_CLOUDS.forEach(function (c) {
      var s = c[3], w = CLOUD_W * s, left = c[1] + CLOUD_X * s, im = document.createElement('img');
      im.className = 'campus-cloud' + (c[4] ? ' more' + c[4] : ''); im.alt = '';
      im.style.setProperty('left', (-w / G_W * 100).toFixed(3) + '%');   // it starts just off the left edge...
      im.style.setProperty('top', ((c[2] + CLOUD_Y * s) / G_H * 100).toFixed(3) + '%');
      im.style.setProperty('width', (w / G_W * 100).toFixed(3) + '%');
      im.style.setProperty('height', (CLOUD_H * s / G_H * 100).toFixed(3) + '%');
      im.src = '/static/hq/vec/cloud' + c[0] + '.svg' + VQ;
      box.appendChild(im);
      var span = (G_W + w) / w * 100, phase = (left + w) / (G_W + w);   // ...and ends just past the right one (% of its own width)
      if (still || !im.animate) { im.style.setProperty('transform', 'translateX(' + (span * phase).toFixed(2) + '%)'); return; }
      var dur = (G_W + w) / (1 + 2.2 * s) * 1000;   // a few garden units a second: slow, the near (bigger) clouds a little faster
      var a = im.animate([{ transform: 'translateX(0%)' }, { transform: 'translateX(' + span.toFixed(2) + '%)' }], { duration: dur, iterations: Infinity });
      a.currentTime = phase * dur;   // each one starts where the drawing put it
    });
  }
  // now and then an aeroplane crosses the sky high above the city, a different colour each time (tools/draw_planes.py)
  var PLANE_Y = -30, PLANE_W = 356, PLANE_H = 52, PLANE_LEN = 100, P_PLANES = 6;
  function photoPlanes() {
    var box = $('campus-planes');
    if (P.planes || !box || (reduceMotion && reduceMotion.matches)) return;
    P.planes = true;
    var last = 0, first = true;
    var fly = function () {
      setTimeout(fly, 35000 + Math.random() * 45000);
      if (document.hidden || box.childNodes.length > 1 || /fog|storm/.test(P.wxKind || '')) { first = false; return; }
      var k = 1 + Math.floor(Math.random() * P_PLANES); if (k === last) k = k % P_PLANES + 1; last = k;
      var s = (56 + Math.random() * 28) / PLANE_LEN, w = PLANE_W * s, h = PLANE_H * s, y = 24 + Math.random() * 44;
      var right = Math.random() < 0.5, night = (P.dark || 0) > 0.5, im = document.createElement('img');
      im.className = 'campus-plane'; im.alt = '';
      im.src = '/static/hq/vec/plane' + k + '-' + (night ? 'night' : 'day') + '.svg' + VQ;
      im.style.setProperty('width', (w / G_W * 100).toFixed(3) + '%');
      im.style.setProperty('height', (h / G_H * 100).toFixed(3) + '%');
      im.style.setProperty('top', ((y + PLANE_Y * s) / G_H * 100).toFixed(3) + '%');
      im.style.setProperty('left', (right ? -w / G_W * 100 : 100).toFixed(3) + '%');   // just off one edge
      box.appendChild(im);
      if (!im.animate) { box.removeChild(im); return; }
      var span = (G_W + w) / w * 100 * (right ? 1 : -1), climb = (Math.random() - 0.5) * 30 / h * 100, flip = right ? '' : ' scaleX(-1)';
      var dur = (G_W + w) / (24 + Math.random() * 10) * 1000;   // about a minute across
      var a = im.animate([{ transform: 'translate(0%, 0%)' + flip }, { transform: 'translate(' + span.toFixed(2) + '%, ' + climb.toFixed(2) + '%)' + flip }], { duration: dur });
      if (first) a.currentTime = dur * (0.2 + Math.random() * 0.4);   // the first one is already on its way when the page opens
      first = false;
      a.onfinish = function () { if (im.parentNode) im.parentNode.removeChild(im); };
    };
    setTimeout(fly, 1500);
  }
  function cloudLook() {   // the clouds dim with the evening and turn grey under an overcast sky
    var c = $('campus-clouds'); if (!c) return;
    var d = P.dark || 0, k = P.wxKind || 'clear', grey = /cloudy|fog|rain|drizzle|storm|snow/.test(k);
    var b = (1 - d * 0.78) * (k === 'storm' ? 0.72 : grey ? 0.88 : 1), sat = (1 - d * 0.5) * (grey ? 0.55 : 1);
    c.style.setProperty('filter', b > 0.995 && sat > 0.995 ? 'none' : 'brightness(' + b.toFixed(3) + ') saturate(' + sat.toFixed(3) + ')');
    c.style.setProperty('opacity', (1 - d * 0.62).toFixed(3));
  }
  function photoTrees() {   // the two front trees sway very gently
    if (P.swaying || (reduceMotion && reduceMotion.matches)) return;
    P.swaying = true;
    ['tree-l', 'tree-r'].forEach(function (id, i) {
      var t = $(id);
      if (t && t.animate) t.animate([{ transform: 'skewX(0deg)' }, { transform: 'skewX(' + (i ? -1.8 : 1.8) + 'deg)', offset: 0.35 }, { transform: 'skewX(' + (i ? -0.6 : 0.6) + 'deg)', offset: 0.55 },
        { transform: 'skewX(' + (i ? -2.4 : 2.4) + 'deg)', offset: 0.75 }, { transform: 'skewX(0deg)' }],   // the crown bends in the breeze, the trunk base stays put
        { duration: 9000 + i * 1700, iterations: Infinity, easing: 'ease-in-out' });
    });
  }

  function renderPhoto(d) {
    var live = !!(d.meeting && d.meeting.active), joining = 0;
    for (var i = 0; i < d.agents.length; i++) {
      var a = d.agents[i], u = P.unit(a.id, a);
      if (!u) continue;
      if (!a.active) {   // a reserved desk: an empty chair, no person, one quiet tag for the whole row
        joining++;
        u.body.setAttribute('display', 'none');
        u.tag.setAttribute('display', 'none');
        setText(u.title, personOf(a) + ' (' + a.name + '): joining soon');
        continue;
      }
      var away = live && a.id === 'pa', state = away ? 'away' : a.status;
      setClass(u.g, 'p-unit ' + state + (S.selected === a.id ? ' selected' : ''));
      pTag(u, personOf(a) + ' \u00b7 ' + (u.seat.compact ? (STATUS_LABEL[a.status] || 'Ready') : away ? 'In a meeting' : (a.short || STATUS_LABEL[a.status] || 'Ready')));
      setText(u.title, personOf(a) + ' (' + a.name + '): ' + (away ? 'In a meeting with the CEO' : (a.bubble || STATUS_LABEL[a.status])));
      if (a.id === 'pa') pMove(u, away ? P_MEET : null);
    }
    var ceo = P.units.ceo;
    if (ceo) {
      setClass(ceo.g, 'p-unit ' + (live ? 'away' : 'on_duty'));
      var nm = ownerName(), named = nm !== 'CEO';   // the CEO's own name (OWNER_NAME) goes on the tag
      pTag(ceo, named ? nm + ' \u00b7 ' + (live ? 'In a meeting' : 'CEO') : (live ? 'You \u00b7 In a meeting' : 'You (CEO)'));
      setText(ceo.title, named ? nm + ' (CEO)' : 'You (CEO)');
      pMove(ceo, live ? { x: 700, y: 352 } : null);
    }
    if (!P.joinTag) {
      P.joinTag = svg('g', { 'class': 'p-tag p-join', transform: 'translate(1357 621)' }, P.people);
      P.joinTag.bg = svg('rect', { x: -80, y: -9, width: 160, height: 18, rx: 9, 'class': 'p-tag-bg' }, P.joinTag);
      P.joinTag.txt = svg('text', { x: 0, y: 3.6, 'text-anchor': 'middle', 'class': 'p-tag-txt' }, P.joinTag);
    }
    setText(P.joinTag.txt, joining ? joining + ' desks reserved \u00b7 joining soon' : '');
    P.joinTag.setAttribute('display', joining ? 'inline' : 'none');
  }
  function photoLight(dark) {   // the night picture fades in slowly at dusk, but opens at the right light
    if (!P.night) return;
    if (!P.lit) {   // the first time: no fade at all, the page opens already at today's real light
      P.lit = true;
      [P.night, $('campus-night'), $('campus-sky-night'), $('campus-clouds'), document.querySelector('.campus-day'), document.body].concat(P.greenNight || []).forEach(function (e) {
        if (!e) return; e.style.setProperty('transition', 'none');
        setTimeout(function () { e.style.removeProperty('transition'); }, 150);
      });
    }
    P.night.style.setProperty('opacity', String(dark));
    (P.greenNight || []).forEach(function (im) { im.style.setProperty('opacity', String(dark)); });
    var cn = $('campus-night'); if (cn) cn.style.setProperty('opacity', String(dark));
    var sn = $('campus-sky-night'); if (sn) sn.style.setProperty('opacity', String(dark));
    var cd = document.querySelector('.campus-day');   // the day garden steps aside late in the evening, so its light haze
    if (cd) cd.style.setProperty('opacity', Math.min(1, Math.max(0, (1 - dark) / 0.3)).toFixed(3));   // never shows in the night sky
    P.dark = dark;
    cloudLook();
    if (P.lamps) P.lamps.style.setProperty('opacity', String(Math.max(0, dark - 0.2) * 0.9));
    ['tree-l', 'tree-r'].forEach(function (id) { var t = $(id); if (t) t.style.setProperty('filter', 'brightness(' + (1 - dark * 0.62).toFixed(2) + ') saturate(' + (1 - dark * 0.3).toFixed(2) + ')'); });
    document.documentElement.style.setProperty('--photo-bg', blend('#e6e1d7', '#06080d', dark));
  }

  // ---- the hidden roof-sign menu: Full team list, Past meetings, Logout
  function openRoofMenu(x, y) {
    var m = $('roof-menu');
    m.hidden = false;
    var w = m.offsetWidth, h = m.offsetHeight;
    m.style.setProperty('left', Math.max(8, Math.min(window.innerWidth - w - 8, x - w / 2)) + 'px');
    m.style.setProperty('top', Math.max(8, Math.min(window.innerHeight - h - 8, y + 10)) + 'px');
    var first = m.querySelector('button');
    if (first) first.focus();
  }
  function closeRoofMenu() { var m = $('roof-menu'); if (m) m.hidden = true; }
  function openSheet(title) {
    setText($('sheet-title'), title);
    $('sheet').hidden = false;
    $('sheet-close').focus();
    return $('sheet-body');
  }
  function closeSheet() {
    var sh = $('sheet');
    if (!sh || sh.hidden) return;
    var grid = $('team-grid'), home = document.querySelector('.team-side');
    if (grid && home && grid.parentNode !== home) home.appendChild(grid);   // the team list goes back home, still live
    $('sheet-body').textContent = '';
    sh.hidden = true;
  }
  function roofAction(act) {
    closeRoofMenu();
    if (act === 'logout') { logout(); return; }
    if (act === 'team') {
      var body = openSheet('Team');
      body.textContent = '';
      body.appendChild($('team-grid'));
      return;
    }
    if (act === 'meetings') {
      var b = openSheet('Past meetings');
      b.textContent = 'Loading\u2026';
      api('/api/meetings').then(function (list) {
        b.textContent = '';
        if (!list || !list.length) { b.appendChild(el('p', 'empty', 'No meetings yet.')); return; }
        for (var i = 0; i < list.length; i++) {
          var row = el('div', 'mt');
          row.appendChild(el('b', '', String(list[i].started_at || '').replace('T', ' ').slice(0, 16) + ' IST'));
          row.appendChild(el('p', '', list[i].summary || 'No summary saved.'));
          b.appendChild(row);
        }
      }, function (err) { b.textContent = 'Could not load meetings: ' + err.message; });
    }
  }
  document.addEventListener('click', function (e) {
    var m = $('roof-menu');
    if (m && !m.hidden && !m.contains(e.target)) closeRoofMenu();
    var btn = e.target.closest && e.target.closest('#roof-menu button');
    if (btn) roofAction(btn.getAttribute('data-act'));
    if (e.target === $('sheet') || (e.target.closest && e.target.closest('#sheet-close'))) closeSheet();
  });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') { closeRoofMenu(); closeSheet(); } });

  // traffic on the road in front: simple modern cars both ways, more by day, with lights at night
  var P_CAR = ['#e5e7eb', '#9ca3af', '#1f2937', '#7f1d1d', '#1e3a8a', '#f8fafc'];
  function photoTraffic() {
    if (!P.built || worldPaused() || (reduceMotion && reduceMotion.matches)) return;
    var now = Date.now();
    if (now < (P.nextCar || 0)) return;
    P.nextCar = now + (2500 + rand(now % 997) * 6000) * ((navigator.hardwareConcurrency || 8) <= 4 ? 2 : 1);
    var right = rand(now % 101) > 0.5, y = right ? 978 : 962, sc = right ? 1 : 0.92, col = P_CAR[Math.floor(rand(now % 53) * P_CAR.length)];
    var car = svg('g', { 'class': 'p-car' }, P.road);
    var body = svg('g', { transform: 'translate(0 ' + y + ') scale(' + (right ? -sc : sc) + ' ' + sc + ')' }, car);
    svg('ellipse', { cx: 0, cy: 2, rx: 46, ry: 4, fill: '#000', opacity: 0.25 }, body);
    svg('path', { d: 'M -44 -2 Q -44 -12 -34 -13 L -18 -14 Q -8 -24 8 -24 L 20 -23 Q 30 -16 38 -13 Q 46 -11 46 -3 L 46 1 L -44 1 Z', fill: col }, body);
    svg('path', { d: 'M -12 -14 Q -5 -21 6 -21 L 16 -20.5 Q 23 -16 27 -13.5 Z', fill: '#1e293b', opacity: 0.85 }, body);
    svg('circle', { cx: -26, cy: 1, r: 6.5, fill: '#111827' }, body);
    svg('circle', { cx: 28, cy: 1, r: 6.5, fill: '#111827' }, body);
    svg('rect', { x: 42, y: -9, width: 4, height: 3, rx: 1, 'class': 'p-head' }, body);
    svg('rect', { x: -45, y: -9, width: 3, height: 3, rx: 1, 'class': 'p-tail' }, body);
    var from = right ? -80 : PW + 80, to = right ? PW + 80 : -80, ms = 9000 + rand(now % 37) * 5000;
    worldMove(car, [{ transform: 'translateX(' + from + 'px)' }, { transform: 'translateX(' + to + 'px)' }], ms);
  }

  // ------------------------------------------------------------------ the living world around the building
  // Only scenery: nothing here says anything about the agents or the scanner. The sky follows the time in India
  // (a class on the svg, app.css); clouds drift with CSS; planes, birds, traffic and walkers come and go from tick().
  function drawSkyLife(g, defs) {
    gradient(defs, 'beamGrad', [[0, '#fef3c7', 0.85], [1, '#fef3c7', 0]], 'h');
    radial(defs, 'sunDisc', [[0, '#fffbeb', 1], [0.45, '#fde68a', 0.9], [1, '#fde68a', 0]]);
    var sun = svg('g', { 'class': 'sun' }, g);
    svg('circle', { cx: SCENE_W - 40, cy: 44, r: 30, fill: 'url(#sunDisc)', opacity: 0.55 }, sun);
    svg('circle', { cx: SCENE_W - 40, cy: 44, r: 11, fill: '#fff7d6' }, sun);
    var moon = svg('g', { 'class': 'moon' }, g);
    svg('circle', { cx: SCENE_W - 40, cy: 44, r: 20, fill: '#e0e7ff', opacity: 0.18 }, moon);
    svg('circle', { cx: SCENE_W - 40, cy: 44, r: 9, fill: '#f1f5f9' }, moon);
    svg('circle', { cx: SCENE_W - 36, cy: 41, r: 8, fill: '#0e1a33', opacity: 0.85 }, moon);   // a crescent
    var stars = svg('g', { 'class': 'stars' }, g), i;
    for (i = 0; i < 26; i++) {
      var st = svg('circle', { cx: (rand(i + 40) * SCENE_W).toFixed(1), cy: (6 + rand(i + 90) * 84).toFixed(1), r: (0.6 + rand(i + 9) * 0.9).toFixed(2), fill: '#ffffff' }, stars);
      if (i % 3 === 0) { st.setAttribute('class', 'twinkle'); st.style.setProperty('animation-delay', '-' + (rand(i) * 4).toFixed(1) + 's'); }
    }
    // a few soft clouds that drift slowly to the right, behind the building
    var homes = [[150, 30, 1], [430, 62, 0.62], [700, 20, 0.8], [1010, 52, 0.58], [1230, 76, 0.9], [-60, 70, 0.7]];
    for (i = 0; i < homes.length; i++) {
      var hx = homes[i][0], dur = 240 + rand(i + 3) * 160;
      var outer = svg('g', { transform: 'translate(' + hx + ' ' + homes[i][1] + ') scale(' + homes[i][2] + ')' }, g);
      var c = svg('g', { 'class': 'sky-cloud drift' }, outer);
      var span = (SCENE_W + 440) / homes[i][2];
      c.style.setProperty('--from', (-(hx + 220) / homes[i][2]).toFixed(0) + 'px');
      c.style.setProperty('--to', ((SCENE_W + 220 - hx) / homes[i][2]).toFixed(0) + 'px');
      c.style.setProperty('animation-duration', dur.toFixed(0) + 's');
      c.style.setProperty('animation-timing-function', 'steps(' + Math.round(dur * 5) + ')');   // a few small moves a second: it drifts the same, for far less drawing
      c.style.setProperty('animation-delay', '-' + (((hx + 220) / homes[i][2]) / span * dur).toFixed(1) + 's');
      svg('ellipse', { cx: 0, cy: 0, rx: 46, ry: 11 }, c);
      svg('circle', { cx: -18, cy: -8, r: 14 }, c);
      svg('circle', { cx: 4, cy: -14, r: 19 }, c);
      svg('circle', { cx: 24, cy: -6, r: 12 }, c);
      svg('ellipse', { cx: 2, cy: 4, rx: 40, ry: 5, fill: '#dbe4ee', 'fill-opacity': 0.6 }, c);   // a grey underside
    }
    // more, lower clouds that only show when today's real weather is cloudy or rainy (app.css .wx-*)
    var more = [[60, 40, 1.15], [330, 18, 1.3], [590, 48, 1.1], [860, 26, 1.35], [1130, 44, 1.2], [1300, 14, 1]];
    for (i = 0; i < more.length; i++) {
      var ex = svg('g', { 'class': 'sky-cloud extra', transform: 'translate(' + more[i][0] + ' ' + more[i][1] + ') scale(' + more[i][2] + ')' }, g);
      svg('ellipse', { cx: 0, cy: 0, rx: 70, ry: 14 }, ex);
      svg('circle', { cx: -30, cy: -8, r: 18 }, ex);
      svg('circle', { cx: 2, cy: -16, r: 24 }, ex);
      svg('circle', { cx: 34, cy: -6, r: 16 }, ex);
    }
  }
  // rain, fog and lightning for today's real weather; all hidden unless a wx-* class on the svg asks (app.css)
  function weatherLayer(g, y, h) {
    if (!$('rainPat')) {
      var pat = svg('pattern', { id: 'rainPat', width: 46, height: 60, patternUnits: 'userSpaceOnUse' }, S.defs);
      var drops = [[6, 4], [30, 18], [16, 34], [40, 46], [24, 2]];
      for (var i = 0; i < drops.length; i++) svg('path', { d: 'M ' + drops[i][0] + ' ' + drops[i][1] + ' l -3 11', 'class': 'rain-drop' }, pat);
    }
    var rain = svg('g', { 'class': 'rain', 'aria-hidden': 'true' }, g);
    svg('rect', { x: -20, y: y - 60, width: SCENE_W + 40, height: h + 60, fill: 'url(#rainPat)', 'class': 'rain-fall' }, rain);
    return rain;
  }

  // Today's sunrise and sunset in the office city (minutes after midnight, IST), from the server's weather
  // report. Without one (offline, first seconds) a usual Indian day is assumed.
  function sunTimes() {
    var w = S.data && S.data.weather, rise = 6 * 60 + 45, set = 18 * 60;
    if (w && w.sunrise && w.sunset) {
      var a = istParts(new Date(w.sunrise * 1000)), b = istParts(new Date(w.sunset * 1000));
      rise = a.h * 60 + a.m; set = b.h * 60 + b.m;
    }
    return { rise: rise, set: set };
  }
  function timeOfDay(h, m) {
    var t = h * 60 + m, sun = sunTimes();
    return t < sun.rise - 40 ? 'night' : t < sun.rise + 30 ? 'dawn' : t < sun.set - 30 ? 'day' : t < sun.set + 40 ? 'dusk' : 'night';
  }
  function setDaylight(t) {
    var tod = W.force || timeOfDay(t.h, t.m);
    if (tod === W.tod || !S.root) return;
    if (W.tod) S.root.classList.remove('tod-' + W.tod);
    S.root.classList.add('tod-' + tod);
    W.tod = tod;
  }

  // How dark the whole page is: 0 by day, 1 at night. It grows slowly after sunset (from 15 minutes before to
  // 45 minutes after) and fades again round sunrise, so the change is never a jump. ?tod= and ?dark= preview it.
  function darkness(t) {
    var q = /[?&]dark=(0(?:\.\d+)?|1(?:\.0+)?)\b/.exec(location.search);
    if (q) return parseFloat(q[1]);
    var f = W.force || ((/[?&]tod=(night|dawn|day|dusk)\b/.exec(location.search) || [])[1]);
    if (f) return { night: 1, dusk: 0.45, dawn: 0.4, day: 0 }[f];
    var now = t.h * 60 + t.m + t.s / 60, sun = sunTimes();
    function ramp(a, b) { var x = Math.min(1, Math.max(0, (now - a) / (b - a))); return x * x * (3 - 2 * x); }
    return now < 12 * 60 ? 1 - ramp(sun.rise - 45, sun.rise + 15) : ramp(sun.set - 15, sun.set + 45);
  }
  // [day, night] for each colour of the page (app.css :root). Text and status-text colours do not slide straight
  // from dark to light (they would pass the background half way): they get darker while the page dims, then turn
  // light once it is more dark than light, so the words stay easy to read the whole time.
  var UI_SHADES = {
    '--bg': ['#f4f6fa', '#0b1220'], '--surface': ['#ffffff', '#111a2e'], '--surface-2': ['#f8fafc', '#0f1729'],
    '--surface-3': ['#f1f5f9', '#18233b'], '--line': ['#e6eaf0', '#212d46'], '--line-2': ['#d7dde7', '#2c3a57'],
    '--accent-soft': ['#eef2ff', '#1c1f48'], '--accent-line': ['#c7d2fe', '#3b3f8f'],
    '--ok-soft': ['#ecfdf3', '#0d2a1d'], '--ok-line': ['#bbf7d0', '#1d5a3a'],
    '--work-soft': ['#eff6ff', '#0e1f3f'], '--work-line': ['#bfdbfe', '#25427e'],
    '--warn-soft': ['#fffbeb', '#2a200b'], '--warn-line': ['#fde68a', '#6b4a12'],
    '--alert-soft': ['#fef2f2', '#2d1316'], '--alert-line': ['#fecaca', '#7a2a2a'],
    '--off-soft': ['#f1f5f9', '#18233b'], '--off-line': ['#e2e8f0', '#2c3a57'],
    '--glass': ['rgba(255, 255, 255, 0.84)', 'rgba(13, 20, 36, 0.84)'], '--glass-2': ['rgba(255, 255, 255, 0.92)', 'rgba(17, 26, 46, 0.92)'],
    '--hover': ['#e9eef5', '#1d2942'], '--track': ['#cbd5e1', '#334260'], '--office-bg': ['#e8ecf3', '#0e1628'],
    '--tile-a': ['#eef2ff', '#1a1d40'], '--tile-b': ['#f5f3ff', '#1d1a3c'], '--tile-c': ['#faf5ff', '#221a3a'],
    '--tile-me-a': ['#f1f5f9', '#151f34'], '--tile-me-b': ['#eef2f7', '#18223a'], '--tile-me-c': ['#e2e8f0', '#1e2a44']
  };
  // [day, darkest while dimming, lightest once dark, night]
  var UI_INK = {
    '--text': ['#0f172a', '#020617', '#ffffff', '#e8ecf4'], '--text-2': ['#334155', '#0b1324', '#f8fafc', '#c5cddc'],
    '--muted': ['#64748b', '#141d2f', '#eef2f7', '#94a0b6'], '--faint': ['#94a3b8', '#1f2a3d', '#dde3ec', '#6c7891'],
    '--accent-text': ['#4338ca', '#2a2380', '#e0e7ff', '#a5b4fc'], '--ok-text': ['#15803d', '#0b4a23', '#dcfce7', '#6ee7a0'],
    '--work-text': ['#1d4ed8', '#132f85', '#dbeafe', '#93c5fd'], '--warn-text': ['#b45309', '#6a3006', '#fef3c7', '#fcd34d'],
    '--alert-text': ['#b91c1c', '#6e1010', '#fee2e2', '#fca5a5'], '--off-text': ['#64748b', '#141d2f', '#eef2f7', '#94a0b6']
  };
  function rgbaOf(c) {
    if (c.charAt(0) === '#') return hexToRgb(c).concat([1]);
    var n = c.replace(/[^\d.,]/g, '').split(',');
    return [+n[0], +n[1], +n[2], n.length > 3 ? +n[3] : 1];
  }
  function blend(a, b, t) {
    var x = rgbaOf(a), y = rgbaOf(b), o = [];
    for (var i = 0; i < 4; i++) o.push(x[i] + (y[i] - x[i]) * t);
    if (o[3] > 0.999) return 'rgb(' + Math.round(o[0]) + ', ' + Math.round(o[1]) + ', ' + Math.round(o[2]) + ')';
    return 'rgba(' + Math.round(o[0]) + ', ' + Math.round(o[1]) + ', ' + Math.round(o[2]) + ', ' + o[3].toFixed(3) + ')';
  }
  var UI = { dark: -1 };
  function setUiDark(t) {
    var d = Math.round(darkness(t) * 100) / 100;   // one step in a hundred: the page is restyled only when it shows
    if (d === UI.dark) return;
    UI.dark = d;
    var st = document.documentElement.style, k;
    if (d === 0) {   // plain day: the stylesheet's own colours
      for (k in UI_SHADES) st.removeProperty(k);
      for (k in UI_INK) st.removeProperty(k);
      st.removeProperty('color-scheme');
    } else {
      for (k in UI_SHADES) st.setProperty(k, blend(UI_SHADES[k][0], UI_SHADES[k][1], d));
      for (k in UI_INK) {
        var v = UI_INK[k];
        st.setProperty(k, d < 0.5 ? blend(v[0], v[1], d / 0.5) : blend(v[2], v[3], (d - 0.5) / 0.5));
      }
      st.setProperty('color-scheme', d >= 0.5 ? 'dark' : 'light');
    }
    document.documentElement.classList.toggle('ui-dark', d >= 0.5);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', blend('#f4f6fa', '#0b1220', d));
  }

  // Today's real weather: a class on the svg for the sky, and a small line beside the clock.
  var WX_ICONS = {
    sun: ['M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41', 'M16 12a4 4 0 1 1-8 0a4 4 0 1 1 8 0'],
    moon: ['M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z'],
    partly: ['M12 2v2M4.93 4.93l1.41 1.41M20 12h2M19.07 4.93l-1.41 1.41M15.947 12.65a4 4 0 0 0-5.925-4.128', 'M13 22H7a5 5 0 1 1 4.9-6H13a3 3 0 0 1 0 6Z'],
    cloud: ['M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z'],
    rain: ['M4 14.899A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 2.5 8.242', 'M16 14v6M8 14v6M12 16v6'],
    fog: ['M4 14.899A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 2.5 8.242', 'M16 17H7M17 21H9'],
    storm: ['M6 16.326A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 .5 8.973', 'M13 12l-3 5h4l-3 5']
  };
  // the real weather on the photo campus: rain streaks, a fog veil, a greyer day when cloudy, lightning in a storm
  function photoWeather(kind) {
    if (!document.documentElement.classList.contains('photo') || !document.body || P.wxKind === kind) return;
    P.wxKind = kind;
    var old = $('campus-wx'); if (old) old.parentNode.removeChild(old);
    var lay = document.createElement('div'); lay.id = 'campus-wx'; lay.className = 'campus-wx'; document.body.appendChild(lay);
    var grey = kind === 'cloudy' || kind === 'fog' || kind === 'rain' || kind === 'drizzle' || kind === 'storm' || kind === 'snow';
    var look = grey ? 'saturate(0.75) brightness(0.86)' : kind === 'partly' ? 'brightness(0.95)' : 'none';
    [document.querySelector('.campus-day'), document.querySelector('.campus-sky')].forEach(function (e) { if (e) e.style.setProperty('filter', look); });
    var cl = $('campus-clouds');
    if (cl) { cl.classList.toggle('more1', kind !== 'clear'); cl.classList.toggle('more2', grey); }   // more clouds on a cloudy day
    cloudLook();
    if (reduceMotion && reduceMotion.matches) return;
    var wet = kind === 'rain' || kind === 'drizzle' || kind === 'storm';
    if (kind === 'fog' || wet) { var f = document.createElement('div'); f.className = 'wx-veil' + (kind === 'fog' ? ' fog' : ''); lay.appendChild(f); }
    if (wet) {
      var n = kind === 'drizzle' ? 50 : kind === 'storm' ? 140 : 95, W2 = window.innerWidth, H2 = window.innerHeight;
      for (var i = 0; i < n; i++) {
        var d = document.createElement('i'), len = 14 + Math.random() * 22;
        d.className = 'wx-drop'; d.style.setProperty('height', len + 'px'); d.style.setProperty('left', Math.round(Math.random() * W2) + 'px');
        lay.appendChild(d);
        d.animate([{ transform: 'translate(0px, ' + -len + 'px) rotate(12deg)' }, { transform: 'translate(' + -H2 * 0.2 + 'px, ' + (H2 + len) + 'px) rotate(12deg)' }],
          { duration: (kind === 'drizzle' ? 1400 : 750) + Math.random() * 400, iterations: Infinity, delay: -Math.random() * 1500 });
      }
    }
    if (kind === 'storm') {
      var fl = document.createElement('div'); fl.className = 'wx-flash'; lay.appendChild(fl);
      var bolt = function () {
        if (P.wxKind !== 'storm') return;
        fl.animate([{ opacity: 0 }, { opacity: 0.7, offset: 0.05 }, { opacity: 0.1, offset: 0.12 }, { opacity: 0.5, offset: 0.18 }, { opacity: 0 }], { duration: 900 });
        setTimeout(bolt, 7000 + Math.random() * 14000);
      };
      setTimeout(bolt, 3000);
    }
  }
  function applyWeather(w) {
    var q = /[?&]wx=(clear|partly|cloudy|fog|drizzle|rain|snow|storm)\b/.exec(location.search);   // ?wx=rain previews a look
    var kind = q ? q[1] : (w && w.kind) || 'clear';
    photoWeather(kind);
    if (S.root && kind !== W.wx) {
      if (W.wx) S.root.classList.remove('wx-' + W.wx);
      S.root.classList.add('wx-' + kind);
      W.wx = kind;
    }
    var chip = $('wx-chip');
    if (!chip) return;
    if (!w) { chip.hidden = true; return; }
    var night = W.tod === 'night', icon = kind === 'clear' ? (night ? 'moon' : 'sun') : kind === 'partly' ? (night ? 'cloud' : 'partly')
      : kind === 'fog' ? 'fog' : kind === 'storm' ? 'storm' : (kind === 'rain' || kind === 'drizzle') ? 'rain' : 'cloud';
    var label = q ? kind.charAt(0).toUpperCase() + kind.slice(1) : w.label;
    var key = icon + '|' + w.temp + '|' + label + '|' + w.city;
    if (chip.hidden) chip.hidden = false;
    chip.className = 'wx-chip ' + kind + (night ? ' night' : '');
    if (chip.getAttribute('data-k') === key) return;
    chip.setAttribute('data-k', key);
    var ic = $('wx-icon');
    while (ic.firstChild) ic.removeChild(ic.firstChild);
    for (var i = 0; i < WX_ICONS[icon].length; i++) svg('path', { d: WX_ICONS[icon][i] }, ic);
    setText($('wx-temp'), w.temp + '\u00b0C');
    setText($('wx-text'), w.city + ' \u00b7 ' + label);
    chip.setAttribute('title', 'Weather in ' + w.city + ' now: ' + label + ', ' + w.temp + '\u00b0C. Sunrise ' + istParts(new Date(w.sunrise * 1000)).text.slice(0, 5) + ', sunset ' + istParts(new Date(w.sunset * 1000)).text.slice(0, 5) + ' IST');
  }

  // Moving things use the Web Animations API (no inline styles, so the CSP is happy). They pause with the
  // rest of the office while a meeting is open or the tab is hidden, and nothing moves for reduced motion.
  var W = { anims: [], next: {}, live: false, tod: null, force: null, wx: null, n: 0, darshan: {} };
  function worldPaused() { return document.hidden || !!M.open || !!W.offscreen; }
  function syncWorld() {
    var p = worldPaused();
    for (var i = 0; i < W.anims.length; i++) { if (p) W.anims[i].pause(); else W.anims[i].play(); }
  }
  function worldMove(node, frames, ms, start, done) {
    if (!node.animate) { if (node.parentNode) node.parentNode.removeChild(node); return null; }
    var a = node.animate(frames, { duration: ms, easing: 'linear', fill: 'forwards' });
    if (start) a.currentTime = start * ms;
    W.anims.push(a);
    if (worldPaused()) a.pause();
    a.onfinish = function () {
      var i = W.anims.indexOf(a);
      if (i >= 0) W.anims.splice(i, 1);
      if (node.parentNode) node.parentNode.removeChild(node);
      if (done) done();
    };
    return a;
  }
  function at(x, y) { return { transform: 'translate(' + x.toFixed(1) + 'px, ' + y.toFixed(1) + 'px)' }; }
  function soon(min, max) { return Date.now() + (min + Math.random() * (max - min)) * 1000; }
  function pick(list) { return list[Math.floor(Math.random() * list.length)]; }

  function startWorld() {
    if (W.live) return;
    W.live = true;
    W.next = { far: soon(0.5, 2), near: soon(1.5, 3), walk: soon(1, 4), plane: soon(25, 70), birds: soon(8, 25), park: soon(60, 150) };
    W.next.clean = soon(120, 360); W.next.visit = soon(20, 60); W.next.tea = soon(5, 60);
    if (/[?&]world=show\b/.test(location.search)) {   // a 15-minute show: housekeeping, chai and visitors again and again
      W.showUntil = Date.now() + 15 * 60000;
      W.next.clean = soon(2, 4); W.next.visit = soon(6, 10); W.demoTea = soon(12, 15);
    }
    if (/[?&]world=demo\b/.test(location.search)) {   // a quick preview of everything
      W.next.plane = soon(1, 2); W.next.birds = soon(1, 2); W.next.park = soon(2, 3);
      W.next.clean = soon(1, 2); W.next.visit = soon(3, 4); W.demoTea = soon(5, 6); W.demoStart = Date.now();
    }
    if ((reduceMotion && reduceMotion.matches) || /[?&]world=off\b/.test(location.search)) { W.live = false; return; }   // ?world=off: a still street
    // the street is already busy when the page opens
    spawnVehicle('far', 0.25); spawnVehicle('far', 0.7); spawnVehicle('near', 0.45);
    spawnWalker(0.3); spawnWalker(0.75);
  }
  function worldTick(t) {
    if (!W.live || worldPaused() || (reduceMotion && reduceMotion.matches)) return;
    var now = Date.now(), h = t.h, busy = h >= 8 && h < 22, day = W.tod === 'day' || W.tod === 'dawn';
    var q = W.lite ? 1.8 : 1;   // a quieter street on small devices
    if (now > W.next.far) { spawnVehicle('far', 0); W.next.far = busy ? soon(3.5 * q, 8 * q) : soon(9 * q, 22 * q); }
    if (now > W.next.near) { spawnVehicle('near', 0); W.next.near = busy ? soon(4 * q, 9 * q) : soon(10 * q, 24 * q); }
    if (now > W.next.walk) { spawnWalker(0); W.next.walk = busy ? soon(7 * q, 16 * q) : soon(20 * q, 45 * q); }
    if (now > W.next.plane) { spawnPlane(); W.next.plane = soon(100, 220); }
    if (now > W.next.birds) { if (day || W.tod === 'dusk') spawnBirds(); W.next.birds = soon(45, 110); }
    if (now > W.next.park) { if (h >= 7 && h < 21) parkingCar(Math.random() < 0.6); W.next.park = soon(150, 320); }
    if (!staffReady()) return;
    var calm = h * 60 + t.m >= 535 && h * 60 + t.m < 585 && !W.demoStart;   // no mopping during the morning darshan
    var show = W.showUntil && now < W.showUntil;
    if (now > W.next.clean) {   // every hour or two (every few minutes during the show)
      if (show) { housekeeping(); W.next.clean = soon(150, 210); }
      else if (h >= 8 && h < 20 && !calm) { housekeeping(); W.next.clean = soon(3600, 7200); } else W.next.clean = soon(600, 900);
    }
    if (show && !W.tea && !W.demoTea) W.demoTea = soon(150, 200);   // the next chai round of the show
    var mins = h * 60 + t.m, slot = mins >= 660 && mins < 690 ? 'am' : mins >= 960 && mins < 990 ? 'pm' : '', today = new Date().toDateString();
    if ((slot && W.teaSlot !== slot + today && now > W.next.tea) || (W.demoTea && now > W.demoTea)) { W.teaSlot = slot + today; W.demoTea = 0; teaRound(); }
    darshanTick(t, now);
    if (now > W.next.visit) {
      if (show) visitor(Math.random() < 0.5); else if (h >= 8 && h < 21) visitor(Math.random() < (h < 13 ? 0.7 : h >= 17 ? 0.3 : 0.5));
      W.next.visit = show ? soon(30, 55) : soon(150, 360);
    }
  }

  // ---- vehicles, side views facing right; y = 0 is the road under the wheels
  var CAR_COLOURS = ['#e5e7eb', '#f8fafc', '#9ca3af', '#b91c1c', '#1e3a8a', '#374151', '#0f766e', '#d97706', '#f1f5f9', '#57534e'];
  function wheel(g, x, r) {
    var w = svg('g', { transform: 'translate(' + x + ' ' + (-r) + ')' }, g);
    svg('circle', { r: r, fill: '#1f2329' }, w);
    svg('circle', { r: r * 0.5, fill: '#a1a8b3' }, w);
    var hub = svg('g', { 'class': 'wheel' }, w);
    svg('path', { d: 'M ' + (-r * 0.45) + ' 0 H ' + (r * 0.45) + ' M 0 ' + (-r * 0.45) + ' V ' + (r * 0.45), stroke: '#4b5563', 'stroke-width': 0.9 }, hub);
  }
  function lights(g, fx, fy, rx, ry) {   // head and tail lights; the beams show only after dark (app.css)
    svg('path', { d: 'M ' + fx + ' ' + (fy - 1) + ' L ' + (fx + 40) + ' ' + (fy - 5) + ' L ' + (fx + 40) + ' ' + (fy + 8) + ' Z', fill: 'url(#beamGrad)', 'class': 'beam' }, g);
    svg('rect', { x: fx - 3, y: fy - 1.5, width: 3.4, height: 3, rx: 1, 'class': 'hl' }, g);
    svg('rect', { x: rx - 0.4, y: ry - 1.5, width: 2.6, height: 3.4, rx: 0.8, 'class': 'tl' }, g);
  }
  function drawCar(g, col, sedan) {
    var L = sedan ? 31 : 25;
    svg('ellipse', { cx: 0, cy: 0, rx: L + 3, ry: 2.4, fill: '#0f172a', 'fill-opacity': 0.25 }, g);
    var body = sedan
      ? 'M -31 -5 L -31 -13 Q -30 -16.5 -25 -17 L -16 -17.6 L -8 -27 L 9 -27 L 18 -17.6 L 27 -16.6 Q 31 -15.6 31 -11 L 31 -5 Z'
      : 'M -25 -5 L -25 -15 Q -24 -18 -20 -18 L -12 -18.4 L -6 -27.5 L 9 -27.5 L 17 -18.4 L 21.5 -17.4 Q 25 -16.4 25 -12 L 25 -5 Z';
    svg('path', { d: body, fill: col, stroke: darker(col, 0.25), 'stroke-width': 0.6 }, g);
    var win = sedan
      ? 'M -14 -18.4 L -7 -25.6 L 0 -25.6 L 0 -18.4 Z M 2 -18.4 L 2 -25.6 L 8.4 -25.6 L 15.6 -18.4 Z'
      : 'M -10.6 -18.9 L -5.2 -26.2 L 0.6 -26.2 L 0.6 -18.9 Z M 2.6 -18.9 L 2.6 -26.2 L 8.2 -26.2 L 14.6 -18.9 Z';
    svg('path', { d: win, fill: '#1e293b' }, g);
    svg('path', { d: win, fill: '#bcd3ea', 'fill-opacity': 0.35 }, g);
    svg('path', { d: 'M ' + (-L + 1) + ' -12 H ' + (L - 1), stroke: '#ffffff', 'stroke-opacity': 0.35, 'stroke-width': 0.8 }, g);   // a shine line
    svg('rect', { x: -3, y: -13.5, width: 4, height: 1, rx: 0.5, fill: darker(col, 0.4) }, g);   // door handle
    wheel(g, -L + 9, 5); wheel(g, L - 9, 5);
    lights(g, L, -12.5, -L, -13);
  }
  function drawBus(g) {
    var col = pick(['#e0662b', '#1f8a4c', '#c2410c', '#2563eb']);
    svg('ellipse', { cx: 0, cy: 0, rx: 64, ry: 3, fill: '#0f172a', 'fill-opacity': 0.25 }, g);
    svg('rect', { x: -60, y: -46, width: 120, height: 40, rx: 5, fill: col, stroke: darker(col, 0.25), 'stroke-width': 0.6 }, g);
    svg('rect', { x: -60, y: -46, width: 120, height: 5, rx: 2.5, fill: '#ffffff', 'fill-opacity': 0.4 }, g);
    for (var i = 0; i < 6; i++) svg('rect', { x: -55 + i * 17, y: -38, width: 14, height: 13, rx: 1.5, fill: '#1e293b' }, g);
    svg('rect', { x: 47, y: -38, width: 11, height: 26, rx: 1.5, fill: '#1e293b' }, g);   // the door at the front
    svg('rect', { x: 46, y: -44.5, width: 12, height: 4, rx: 1, fill: '#111827' }, g);   // route sign
    svg('rect', { x: 47.5, y: -43.6, width: 8, height: 2, fill: '#fbbf24' }, g);
    svg('path', { d: 'M -60 -21 H 46', stroke: '#ffffff', 'stroke-opacity': 0.55, 'stroke-width': 1.4 }, g);
    wheel(g, -40, 6.5); wheel(g, 38, 6.5);
    lights(g, 60, -11, -60, -12);
  }
  function drawAuto(g) {   // an auto-rickshaw: green body, yellow canopy
    svg('ellipse', { cx: 0, cy: 0, rx: 20, ry: 2.2, fill: '#0f172a', 'fill-opacity': 0.25 }, g);
    svg('path', { d: 'M -16 -5 L -16 -23 L 9 -23 Q 15 -22 17 -14 L 18.5 -8 Q 19 -5 15 -5 Z', fill: '#15803d' }, g);
    svg('path', { d: 'M -17.5 -22 L -17.5 -29 Q -16.5 -32.5 -12 -32.5 L 7 -32.5 Q 13.5 -31.5 15 -23 Z', fill: '#facc15', stroke: '#ca8a04', 'stroke-width': 0.6 }, g);
    svg('path', { d: 'M -14 -22 H 8 L 12 -14 H -14 Z', fill: '#1e293b', 'fill-opacity': 0.85 }, g);
    svg('circle', { cx: 6, cy: -18, r: 2.6, fill: '#3b2a20' }, g);   // the driver
    wheel(g, -10, 4.2); wheel(g, 13, 4.2);
    lights(g, 18.6, -10, -16, -11);
  }
  function drawRider(g) {   // a scooter or motorbike with a helmeted rider
    var col = pick(['#dc2626', '#2563eb', '#f8fafc', '#111827', '#0f766e']), shirt = pick(['#1d4ed8', '#f97316', '#e5e7eb', '#16a34a', '#7c3aed']);
    svg('ellipse', { cx: 0, cy: 0, rx: 15, ry: 2, fill: '#0f172a', 'fill-opacity': 0.25 }, g);
    wheel(g, -10, 4.4); wheel(g, 10.5, 4.4);
    svg('path', { d: 'M -14 -6 Q -13 -13 -5 -13.5 L 3 -13.5 L 6.5 -7 L 8.5 -7 L 11 -19 L 13.4 -19 L 11.2 -6 Z', fill: col, stroke: darker(col, 0.3), 'stroke-width': 0.6 }, g);
    svg('path', { d: 'M -4 -14 L 3 -8.5 L 6 -8.5', fill: 'none', stroke: '#334155', 'stroke-width': 3, 'stroke-linecap': 'round' }, g);   // the rider's leg
    svg('path', { d: 'M -5 -14 L -1.5 -29', stroke: shirt, 'stroke-width': 6, 'stroke-linecap': 'round' }, g);
    svg('path', { d: 'M -1 -26 L 9.5 -21', stroke: shirt, 'stroke-width': 2.6, 'stroke-linecap': 'round' }, g);
    svg('circle', { cx: 0.6, cy: -32, r: 3.4, fill: pick(['#e0ac85', '#c68b5e', '#f1c7a6']) }, g);   // the face under the helmet
    svg('path', { d: 'M -5.4 -32.6 A 5.2 5.2 0 0 1 4.8 -34.4 L 1 -33.6 Z', fill: pick(['#111827', '#f8fafc', '#dc2626', '#1d4ed8']) }, g);
    svg('rect', { x: 1.6, y: -34.6, width: 3.6, height: 1.6, rx: 0.8, fill: '#1e293b', 'fill-opacity': 0.8 }, g);
    lights(g, 13.4, -17, -14, -9);
  }
  function spawnVehicle(lane, start) {
    var R = S.world && S.world.road;
    if (!R) return;
    var r = Math.random(), kind = r < 0.4 ? 'car' : r < 0.6 ? 'rider' : r < 0.74 ? 'auto' : r < 0.84 ? 'bus' : 'sedan';
    var len = { car: 30, sedan: 36, auto: 22, rider: 18, bus: 66 }[kind], k = 1.6;
    var speed = { car: 120, sedan: 125, auto: 88, rider: 110, bus: 80 }[kind];   // scene units per second
    var far = lane === 'far', base = far ? R.farBase : R.nearBase;
    var outer = svg('g', { 'class': 'vehicle' }, far ? R.far : R.near);
    var body = svg('g', { transform: 'translate(0 ' + base + ') scale(' + (far ? k : -k) + ' ' + k + ')' }, outer);
    if (kind === 'bus') drawBus(body); else if (kind === 'auto') drawAuto(body); else if (kind === 'rider') drawRider(body); else drawCar(body, pick(CAR_COLOURS), kind === 'sedan');
    var x0 = far ? -len * k - 50 : SCENE_W + len * k + 50, x1 = far ? SCENE_W + len * k + 50 : -len * k - 50;
    worldMove(outer, [at(x0, 0), at(x1, 0)], Math.abs(x1 - x0) / (speed * (0.95 + Math.random() * 0.1)) * 1000, start);
  }

  // A car turns into the office parking at the right (the boom lifts), or one drives out of it.
  function parkingCar(entering) {
    var R = S.world && S.world.road, boom = S.world && S.world.boom;
    if (!R || !boom) return;
    var k = 1.6, kerbY = GROUND + 22, gateX = SIDE + VB_W + 30;
    var outer = svg('g', { 'class': 'vehicle' }, entering ? R.far : R.near);
    var body = svg('g', { transform: 'translate(0 ' + (entering ? R.farBase : R.nearBase) + ') scale(' + (entering ? k : -k) + ' ' + k + ')' }, outer);
    drawCar(body, pick(CAR_COLOURS), Math.random() < 0.4);
    var up = kerbY - (entering ? R.farBase : R.nearBase), ms = entering ? 17000 : 15000, frames;
    if (entering) {
      frames = [at(-110, 0), { transform: 'translate(' + (gateX - 110) + 'px, 0px)', offset: 0.7, easing: 'ease-in-out' },
        { transform: 'translate(' + (gateX - 64) + 'px, ' + up + 'px)', offset: 0.8 }, { transform: 'translate(' + (gateX - 60) + 'px, ' + up + 'px)', offset: 0.86, easing: 'ease-in' },
        at(SCENE_W + 90, up)];
      setTimeout(function () { boom.classList.add('open'); }, ms * 0.74);
      setTimeout(function () { boom.classList.remove('open'); }, ms * 1.02 + 1500);
    } else {
      boom.classList.add('open');
      frames = [at(SCENE_W + 90, up), { transform: 'translate(' + (gateX + 10) + 'px, ' + up + 'px)', offset: 0.18, easing: 'ease-in-out' },
        { transform: 'translate(' + (gateX - 50) + 'px, 0px)', offset: 0.3 }, at(-120, 0)];
      setTimeout(function () { boom.classList.remove('open'); }, ms * 0.32);
    }
    worldMove(outer, frames, ms, 0);
  }

  // ---- people on the footpath: neighbours and passers-by, not agents (no names, no statuses)
  var WALKER_LOOKS = [
    { skin: '#c68b5e', hair: '#1c1714', style: 'short', outfit: 'shirt', top: '#e2e8f0', pants: '#334155' },
    { fem: true, skin: '#eab995', hair: '#1d1512', style: 'long', outfit: 'kurti', top: '#be185d', trim: '#fbbf24', dupatta: '#fde68a', pants: '#f5f0e6', lips: '#b8325a', iris: '#3f2a1d', shadow: '#d9a08a' },
    { skin: '#a86f48', hair: '#151112', style: 'buzz', outfit: 'tee', top: '#16a34a', pants: '#1f2937', beard: true },
    { fem: true, skin: '#f1c7a6', hair: '#2a1813', style: 'ponytail', outfit: 'tee', top: '#0ea5e9', pants: '#1e3a8a', lips: '#c94a63', iris: '#4a2e1f', shadow: '#e2a1b4' },
    { skin: '#d9a47a', hair: '#3b2a20', style: 'side', outfit: 'shirt', top: '#60a5fa', pants: '#44403c' },
    { fem: true, skin: '#e9b48f', hair: '#151112', style: 'bun', outfit: 'kurti', top: '#f59e0b', trim: '#b45309', dupatta: '#fef3c7', pants: '#f5f0e6', lips: '#b8304f', iris: '#3f2a1d', shadow: '#c99a7a' },
    { skin: '#b97a50', hair: '#6b7280', style: 'short', outfit: 'shirt', top: '#f8fafc', pants: '#78716c' },
    { fem: true, skin: '#f3cbb0', hair: '#231a17', style: 'sleek', outfit: 'tee', top: '#a855f7', pants: '#334155', lips: '#d14d6b', iris: '#5a3a28', shadow: '#e6ad8f' }
  ];
  function walkerShape(i) {   // each passer-by is drawn once, then reused
    if (!W.shapes) W.shapes = [];
    if (!W.shapes[i]) {
      var id = 'walker-' + i, g = svg('g', { id: id }, S.defs);
      drawPerson(g, WALKER_LOOKS[i], { arms: false });
      W.shapes[i] = '#' + id;
    }
    return W.shapes[i];
  }
  function spawnWalker(start) {
    var layer = S.world && S.world.walk;
    if (!layer) return;
    var i = Math.floor(Math.random() * WALKER_LOOKS.length), s = 0.56, right;
    if (i === W.lastLook) i = (i + 1) % WALKER_LOOKS.length;   // not the same person twice in a row
    W.lastLook = i;
    right = Math.random() < 0.5;
    var y = GROUND + 2 + Math.random() * 8;
    var outer = svg('g', { 'class': 'walker' }, layer);
    var me = svg('g', { transform: 'translate(0 ' + y.toFixed(1) + ') scale(' + s + ')' }, outer);
    svg('ellipse', { cx: 0, cy: 44, rx: 15, ry: 3, fill: '#0f172a', 'fill-opacity': 0.18 }, me);
    var gait = svg('g', { 'class': 'gait' }, me);
    gait.style.setProperty('animation-delay', '-' + (Math.random()).toFixed(2) + 's');
    drawLegs(gait, WALKER_LOOKS[i]);
    link(svg('use', {}, gait), walkerShape(i));
    var x0 = right ? -30 : SCENE_W + 30, x1 = right ? SCENE_W + 30 : -30, speed = 26 + Math.random() * 10;
    worldMove(outer, [at(x0, 0), at(x1, 0)], Math.abs(x1 - x0) / speed * 1000, start);
  }

  // ---- the sky: a plane now and then, and small flocks of birds by day
  function spawnPlane() {
    var sky = S.world && S.world.sky;
    if (!sky) return;
    var right = Math.random() < 0.5, y = 18 + Math.random() * 40;
    var outer = svg('g', { 'class': 'plane' }, sky);
    var p = svg('g', { transform: 'translate(0 ' + y.toFixed(1) + ') scale(' + (right ? 1 : -1) + ' 1)' }, outer);
    svg('path', { d: 'M -18 0 Q -16 -2.4 -8 -2.4 L 12 -2.2 Q 18 -1.6 19 0 Q 18 1.4 12 1.6 L -8 1.6 Q -16 1.6 -18 0 Z', fill: '#f8fafc', stroke: '#94a3b8', 'stroke-width': 0.5 }, p);
    svg('path', { d: 'M 0 -1 L -7 -8 L -4 -8 L 6 -1 Z M 0 1 L -6 7 L -3 7 L 6 1 Z', fill: '#cbd5e1' }, p);   // wings
    svg('path', { d: 'M -14 -1.6 L -18 -7 L -15.5 -7 L -10 -1.6 Z', fill: '#e2483d' }, p);   // tail fin
    svg('circle', { cx: -15, cy: -6.6, r: 0.9, 'class': 'nav-light' }, p);
    svg('path', { d: 'M -19 0 H -120', stroke: '#ffffff', 'stroke-opacity': 0.55, 'stroke-width': 1.2, 'stroke-linecap': 'round', 'class': 'contrail' }, p);
    var x0 = right ? -40 : SCENE_W + 40, x1 = right ? SCENE_W + 160 : -160;
    worldMove(outer, [at(x0, 0), at(x1, -8)], 46000, 0);
  }
  function spawnBirds() {
    var sky = S.world && S.world.sky;
    if (!sky) return;
    var right = Math.random() < 0.6, y = 40 + Math.random() * 40, n = 3 + Math.floor(Math.random() * 4);
    var outer = svg('g', { 'class': 'flock' }, sky);
    var f = svg('g', { transform: 'translate(0 ' + y.toFixed(1) + ') scale(' + (right ? 1.5 : -1.5) + ' 1.5)' }, outer);
    for (var i = 0; i < n; i++) {
      var b = svg('g', { transform: 'translate(' + (-i * 11 - Math.random() * 6).toFixed(1) + ' ' + ((i % 2 ? 1 : -1) * (3 + i * 2) + Math.random() * 3).toFixed(1) + ')' }, f);
      var wing = svg('path', { d: 'M -4 0 Q -2 -2.6 0 0 Q 2 -2.6 4 0', fill: 'none', stroke: '#334155', 'stroke-width': 1, 'stroke-linecap': 'round', 'class': 'flap' }, b);
      wing.style.setProperty('animation-delay', '-' + (Math.random() * 0.5).toFixed(2) + 's');
    }
    var x0 = right ? -60 : SCENE_W + 60, x1 = right ? SCENE_W + 80 : -80;
    worldMove(outer, [at(x0, 0), { transform: 'translate(' + ((x0 + x1) / 2) + 'px, -10px)' }, at(x1, 4)], 30000 + Math.random() * 8000, 0);
  }

  // ------------------------------------------------------------------ the building's own staff and visitors
  // Housekeeping, the office boy with chai, a guard and visitors. They are scenery: no names, no statuses,
  // and they never change what an agent shows. They walk in building coordinates; y is where the feet are.
  var STAFF_LOOKS = {
    cleaner: { fem: true, skin: '#d9a47a', hair: '#1a1414', style: 'bun', outfit: 'kurti', top: '#4f7c82', trim: '#e2e8f0', pants: '#3f646a', lips: '#a8455a', iris: '#3f2a1d', shadow: '#c99a7a' },
    boy: { skin: '#c68b5e', hair: '#1c1714', style: 'short', outfit: 'shirt', top: '#efe6d2', pants: '#6b5a45' },
    guard: { skin: '#b97a50', hair: '#151112', style: 'short', outfit: 'shirt', top: '#1f3a5f', pants: '#1e293b' }
  };
  var FLOOR_Y = [282, 682, 1022];   // the floor line (fy) of the top, middle and ground floor
  function staffShape(key) {
    if (!W.staffShapes) W.staffShapes = {};
    if (!W.staffShapes[key]) {
      var g = svg('g', { id: 'staff-' + key }, S.defs);
      drawPerson(g, STAFF_LOOKS[key], {});
      W.staffShapes[key] = '#staff-' + key;
    }
    return W.staffShapes[key];
  }
  function staffer(href, look, extra) {
    var node = svg('g', { 'class': 'staffer' }, S.staff);
    node.style.setProperty('opacity', '0');
    svg('ellipse', { cx: 0, cy: 0, rx: 17, ry: 3.4, fill: '#0f172a', 'fill-opacity': 0.16 }, node);
    var gait = svg('g', null, node);
    var p = svg('g', { transform: 'translate(0 -44.6)' }, gait);
    drawLegs(p, look);
    link(svg('use', {}, p), href);
    var me = { node: node, gait: gait, body: p, pos: [0, 0], vis: 0, speed: 46 };
    if (extra) extra(me);
    return me;
  }
  function worldStep(node, frames, ms, done) {
    var a = node.animate(frames, { duration: Math.max(1, ms), easing: 'linear', fill: 'forwards' });
    W.anims.push(a);
    if (worldPaused()) a.pause();
    a.onfinish = function () { var k = W.anims.indexOf(a); if (k >= 0) W.anims.splice(k, 1); if (done) done(); };
    a.oncancel = function () { var k = W.anims.indexOf(a); if (k >= 0) W.anims.splice(k, 1); };
    return a;
  }
  // Steps: {to:[x,y]} walk, {mop:[x,y]} walk slowly with the mop, {jump:[x,y]} move unseen, {fade:0|1},
  // {wait:ms} or {waitFn:function} stand still, {fn:function} do something (open the lift, serve a cup, ...).
  function route(p, steps, done) {
    var i = 0;
    p.moving = true;
    function next() {
      if (p.dead) return;
      if (i >= steps.length) { p.moving = false; if (done) done(p); return; }
      var st = steps[i++], from = p.pos;
      if (st.fn) { st.fn(p); next(); return; }
      if (st.fade != null) {
        p.anim = worldStep(p.node, [{ opacity: p.vis }, { opacity: st.fade }], st.ms || 380, next);
        p.vis = st.fade;
        return;
      }
      if (st.wait || st.waitFn) {
        p.gait.classList.remove('gait');
        p.node.classList.remove('mopping');
        p.anim = worldStep(p.node, [{ opacity: p.vis }, { opacity: p.vis }], st.waitFn ? st.waitFn() : st.wait, next);
        return;
      }
      var to = st.to || st.mop || st.jump;
      var ms = st.jump ? 1 : Math.sqrt(Math.pow(to[0] - from[0], 2) + Math.pow(to[1] - from[1], 2)) / (st.mop ? 16 : (st.speed || p.speed)) * 1000;
      p.gait.classList.toggle('gait', !st.jump);
      p.node.classList.toggle('mopping', !!st.mop);
      p.pos = to;
      p.anim = worldStep(p.node, [at(from[0], from[1]), at(to[0], to[1])], ms, next);
    }
    next();
  }
  function staffReady() { return !!(S.staff && document.body.animate && !(reduceMotion && reduceMotion.matches)); }
  // walking from one room to the next on a floor: out through one wall, in through the other
  function crossTo(steps, xOut, xIn, y) { steps.push({ to: [xOut, y] }, { fade: 0, ms: 300 }, { jump: [xIn, y] }, { fade: 1, ms: 300 }); }

  // ---- housekeeping: every hour or two she mops the ground floor, room by room, with a wet-floor sign out
  function wetSign(x, y) {
    var s = svg('g', { transform: 'translate(' + x + ' ' + y + ')', 'class': 'wet-sign' }, S.staff);
    svg('path', { d: 'M -8 0 L -2.6 -24 L 2.6 -24 L 8 0 Z', fill: '#facc15', stroke: '#a16207', 'stroke-width': 0.8 }, s);
    svg('path', { d: 'M 0 -18 L -4 -10 L 4 -10 Z', fill: '#111827' }, s);
    svg('rect', { x: -0.5, y: -16.4, width: 1, height: 3.6, fill: '#facc15' }, s);
    setTimeout(function () { if (s.parentNode) s.parentNode.removeChild(s); }, 45000);
  }
  function housekeeping() {
    if (W.cleaning || !staffReady()) return;
    W.cleaning = true;
    var y = FLOOR_Y[2], park = S.pantry && S.pantry.trolley;
    var p = staffer(staffShape('cleaner'), STAFF_LOOKS.cleaner, function (me) {
      var cart = svg('g', { transform: 'translate(36 0)' }, me.node);
      trolley(cart, 0, 0);
      var mop = svg('g', { 'class': 'mop' }, me.body);   // held in her right hand while she mops
      svg('path', { d: 'M 17 -14 L 30 44', stroke: '#a16207', 'stroke-width': 2.2, 'stroke-linecap': 'round' }, mop);
      svg('path', { d: 'M 22 44 Q 30 40 38 44 L 38 47 L 22 47 Z', fill: '#e2e8f0', stroke: '#94a3b8', 'stroke-width': 0.6 }, mop);
      svg('circle', { cx: 17, cy: -14, r: 3, fill: STAFF_LOOKS.cleaner.skin }, mop);
    });
    var steps = [
      { jump: [770, y + 44] },
      { fn: function () { if (park) park.classList.add('stowed'); } },
      { fade: 1 },
      { to: [820, y + 70] }, { fn: function () { wetSign(1110, y + 70); } }, { mop: [1120, y + 74] }
    ];
    crossTo(steps, 740, 700, y + 84);
    steps.push({ fn: function () { wetSign(372, y + 84); } }, { mop: [360, y + 86] });
    crossTo(steps, 346, 306, y + 64);
    steps.push({ fn: function () { wetSign(290, y + 64); } }, { mop: [120, y + 66] }, { wait: 1500 });
    crossTo(steps, 308, 352, y + 100);
    crossTo(steps, 700, 742, y + 70);
    steps.push({ to: [770, y + 44] }, { fade: 0 }, { fn: function () { if (park) park.classList.remove('stowed'); } });
    route(p, steps, function () { if (p.node.parentNode) p.node.parentNode.removeChild(p.node); W.cleaning = false; });
  }

  // ---- chai at about 11:00 and 16:00: the office boy fills a tray at the pantry urn and takes a glass to
  // everyone who is at a desk (the CEO too), floor by floor, then brings the tray back
  function teaGlass(u, id) {
    var props = (LOOKS[id] && LOOKS[id].props) || [], has = {}, i;
    for (i = 0; i < props.length; i++) has[props[i]] = true;
    var Wd = id === 'ceo' ? 150 : (DESK_W[id] || 104), left = has.plant || has.lamp || (has.papers && !has.plant && !has.lamp), right = has.mug || (has.papers && (has.plant || has.lamp));
    var x = !left ? -Wd / 2 + 16 : !right ? Wd / 2 - 16 : Wd / 2 - 34;
    if (u.tea && u.tea.parentNode) u.tea.parentNode.removeChild(u.tea);
    var g = svg('g', { transform: 'translate(' + x + ' 0)', 'class': 'tea' }, u.g);
    svg('path', { d: 'M -1.4 -11 q -1.4 -2 0 -4 q 1.4 -2 0 -4 M 1.6 -11.4 q -1.2 -1.8 0 -3.6', 'class': 'steam', fill: 'none', stroke: '#cbd5e1', 'stroke-width': 0.9, 'stroke-linecap': 'round' }, g);
    svg('path', { d: 'M -3 -8.4 L 3 -8.4 L 2.3 0 L -2.3 0 Z', fill: '#e2e8f0', 'fill-opacity': 0.55, stroke: '#cbd5e1', 'stroke-width': 0.6 }, g);
    svg('path', { d: 'M -2.7 -6.6 L 2.7 -6.6 L 2.3 -0.6 L -2.3 -0.6 Z', fill: '#b9773d' }, g);   // the chai
    u.tea = g;
    setTimeout(function () { if (g.parentNode) g.parentNode.removeChild(g); }, 20 * 60000);   // the glass is collected later
  }
  function teaRound() {
    if (W.tea || !staffReady() || !S.data) return;
    W.tea = true;
    var yG = FLOOR_Y[2] + 30, y1 = FLOOR_Y[1] + 12, y0 = FLOOR_Y[0] + 12, urnX = S.pantry ? S.pantry.urn.x : 895;
    var p = staffer(staffShape('boy'), STAFF_LOOKS.boy, function (me) {
      var tray = svg('g', { 'class': 'tray' }, me.body);
      svg('path', { d: 'M -19.6 -44 C -23 -36 -22 -28 -15 -24.6 M 19.6 -44 C 23 -36 22 -28 15 -24.6', fill: 'none', stroke: '#e3d9c3', 'stroke-width': 6.4, 'stroke-linecap': 'round' }, tray);
      svg('circle', { cx: -14.6, cy: -24.6, r: 3, fill: STAFF_LOOKS.boy.skin }, tray);
      svg('circle', { cx: 14.6, cy: -24.6, r: 3, fill: STAFF_LOOKS.boy.skin }, tray);
      me.glasses = [];
      for (var k = 0; k < 5; k++) {
        var gx = -11 + k * 5.5;
        me.glasses.push(svg('path', { d: 'M ' + (gx - 2) + ' -33.4 L ' + (gx + 2) + ' -33.4 L ' + (gx + 1.6) + ' -27 L ' + (gx - 1.6) + ' -27 Z', fill: '#b9773d', stroke: '#e2e8f0', 'stroke-width': 0.5 }, tray));
      }
      svg('rect', { x: -18, y: -27.4, width: 36, height: 2.6, rx: 1.2, fill: '#c0c7d0', stroke: '#94a3b8', 'stroke-width': 0.5 }, tray);
    });
    var ids = [], i;
    for (var id in S.units) if (S.units.hasOwnProperty(id) && S.units[id].person && SEATS[id]) ids.push(id);
    var left = 0;
    function serve(uid) {
      return { fn: function () {
        var unit = uid === 'ceo' ? S.ceo : S.units[uid];   // nobody gets a glass while away (in a meeting)
        if (unit && unit.person && String(unit.g.getAttribute('class')).indexOf('away') < 0) teaGlass(unit, uid);
        left--;
        for (var k = 0; k < p.glasses.length; k++) p.glasses[k].style.setProperty('opacity', k < Math.min(5, left) ? '1' : '0');
      } };
    }
    var steps = [{ jump: [1172, yG] }, { fade: 1 }, { to: [urnX, yG] }, { wait: 4000 }, { fn: function () { p.node.classList.add('tray-on'); } }, { to: [1172, yG] }, { fade: 0, ms: 300 }];
    // the middle floor, from the right: Business, Engineering, Front office
    var row1 = ids.filter(function (k) { return SEATS[k][1] === 1; }).sort(function (a, b) { return SEATS[b][0] - SEATS[a][0]; });
    var row0 = ids.filter(function (k) { return SEATS[k][1] === 0; }).sort(function (a, b) { return SEATS[a][0] - SEATS[b][0]; });
    left = row1.length + row0.length + 1;
    steps.push({ jump: [1172, y1] }, { fade: 1, ms: 300 });
    var walls1 = [728, 334];
    for (i = 0; i < row1.length; i++) {
      var sx = SEATS[row1[i]][0] + 46;
      while (walls1.length && sx < walls1[0]) { crossTo(steps, walls1[0] + 8, walls1[0] - 22, y1); walls1.shift(); }
      steps.push({ to: [sx, y1] }, { wait: 2600 }, serve(row1[i]));
    }
    while (walls1.length) { crossTo(steps, walls1[0] + 8, walls1[0] - 22, y1); walls1.shift(); }
    steps.push({ to: [28, y1] }, { fade: 0, ms: 300 });
    // the top floor, from the left: the CEO's cabin, through the meeting room, Operations
    steps.push({ jump: [28, y0] }, { fade: 1, ms: 300 }, { to: [220, y0] }, { wait: 2600 }, serve('ceo'));
    crossTo(steps, 312, 346, FLOOR_Y[0] + 100);
    steps.push({ to: [690, FLOOR_Y[0] + 100] });   // along the front of the meeting table, not through it
    var walls0 = [728];
    for (i = 0; i < row0.length; i++) {
      var tx = SEATS[row0[i]][0] + 46;
      while (walls0.length && tx > walls0[0]) { crossTo(steps, walls0[0] - 22, walls0[0] + 8, y0); walls0.shift(); }
      steps.push({ to: [tx, y0] }, { wait: 2600 }, serve(row0[i]));
    }
    while (walls0.length) { crossTo(steps, walls0[0] - 22, walls0[0] + 8, y0); walls0.shift(); }
    steps.push({ to: [1172, y0] }, { fade: 0, ms: 300 });
    // back to the pantry with the empty tray
    steps.push({ jump: [1172, yG] }, { fade: 1, ms: 300 }, { to: [urnX, yG] }, { wait: 2000 }, { fn: function () { p.node.classList.remove('tray-on'); } }, { to: [1172, yG] }, { fade: 0, ms: 300 });
    route(p, steps, function () { if (p.node.parentNode) p.node.parentNode.removeChild(p.node); W.tea = false; });
  }

  // ---- visitors: up the steps and in through the glass door, past the guard to the lift; or the other way
  function liftTo(floors, done) {   // the lift display counts through the floors, a second and a half each
    var k = 0;
    (function stepFloor() {
      if (S.lift && S.lift.num) setText(S.lift.num, floors[k]);
      if (++k < floors.length) setTimeout(stepFloor, 1500); else if (done) done();
    })();
  }
  function outdoor(look, i, steps, done) {   // the street part of a visit, in scene coordinates at street scale
    var layer = S.world.walk, outer = svg('g', { 'class': 'walker' }, layer);
    outer.style.setProperty('opacity', '0');
    var me = svg('g', { transform: 'scale(0.56)' }, outer);
    svg('ellipse', { cx: 0, cy: 44, rx: 15, ry: 3, fill: '#0f172a', 'fill-opacity': 0.18 }, me);
    var gait = svg('g', null, me);
    drawLegs(gait, look);
    link(svg('use', {}, gait), walkerShape(i));
    var p = { node: outer, gait: gait, pos: [0, 0], vis: 0, speed: 30 };
    route(p, steps, function () { if (outer.parentNode) outer.parentNode.removeChild(outer); if (done) done(); });
  }
  function visitor(arriving) {
    if (W.liftBusy || !staffReady() || !S.world) return;
    W.liftBusy = true;
    var i = Math.floor(Math.random() * WALKER_LOOKS.length), look = WALKER_LOOKS[i], up = Math.random() < 0.5 ? '1' : '2';
    var fyL = FLOOR_Y[2], foot = 25, street = GROUND + 12 - foot, topStep = TOP + 1100 - foot, side = Math.random() < 0.5 ? -40 : SCENE_W + 40;
    var inside = function (steps, done) {
      var p = staffer(walkerShape(i), look);
      route(p, steps, function () { if (p.node.parentNode) p.node.parentNode.removeChild(p.node); if (done) done(); });
    };
    var door = function (open) { return { fn: function () { if (S.door) S.door.classList.toggle('open', open); } }; };
    var lift = function (open) { return { fn: function () { if (S.lift) S.lift.g.classList.toggle('open', open); } }; };
    if (arriving) {
      outdoor(look, i, [{ jump: [side, street] }, { fade: 1 }, { to: [6, street] }, { to: [14, GROUND - foot] }, { to: [62, topStep] }, door(true), { fade: 0, ms: 500 }], function () {
        inside([{ jump: [30, fyL + 52] }, { fade: 1, ms: 400 }, door(false), { to: [150, fyL + 40] }, { to: [246, fyL + 16] }, lift(true), { wait: 1800 },
          { to: [246, fyL + 8], speed: 20 }, { fade: 0, ms: 500 }, lift(false), { wait: 1800 }], function () {
          liftTo(up === '1' ? ['G', '1'] : ['G', '1', '2'], function () { setTimeout(function () { liftTo(up === '1' ? ['1', 'G'] : ['2', '1', 'G'], function () { W.liftBusy = false; }); }, 6000); });
        });
      });
    } else {
      liftTo(up === '1' ? ['1', 'G'] : ['2', '1', 'G'], function () {
        inside([{ jump: [246, fyL + 8] }, lift(true), { wait: 1400 }, { fade: 1, ms: 500 }, { to: [246, fyL + 16], speed: 20 }, lift(false), { to: [150, fyL + 40] }, { to: [30, fyL + 52] }, door(true), { fade: 0, ms: 500 }], function () {
          W.liftBusy = false;
          outdoor(look, i, [{ jump: [62, topStep] }, { fade: 1, ms: 500 }, door(false), { to: [14, GROUND - foot] }, { to: [6, street] }, { to: [side, street] }]);
        });
      });
    }
  }

  function guardCap(g) {   // a peaked cap with a badge, and a whistle cord on the shirt
    svg('path', { d: 'M -14.6 -84.4 C -15 -97 15 -97 14.6 -84.4 Z', fill: '#1f3a5f' }, g);
    svg('rect', { x: -15, y: -87.4, width: 30, height: 4, rx: 1, fill: '#111827' }, g);
    svg('path', { d: 'M -15.4 -83.6 Q 0 -79.4 15.4 -83.6 L 15 -82 Q 0 -77 -15 -82 Z', fill: '#0f172a' }, g);
    svg('circle', { cx: 0, cy: -91, r: 2.2, fill: '#eab308' }, g);
    svg('path', { d: 'M -10 -50 Q -4 -40 6 -42', fill: 'none', stroke: '#e5e7eb', 'stroke-width': 0.9 }, g);
    svg('rect', { x: 7, y: -44, width: 6, height: 2.4, rx: 1, fill: '#eab308' }, g);   // name badge
  }

  // ------------------------------------------------------------------ the mandir: morning darshan and aarti
  // About 8:55 the pujari comes in; at 9:00 he does the aarti with the thali while the bells ring; then he gives
  // prasad. Until 9:40 people come down one by one for darshan: housekeeping, the office boy, other employees,
  // and an agent only if she is truly free (on duty, no task, no alert). The moment a real task or alert comes
  // in, she is back at her desk (renderOffice ends her visit). During the day someone drops in now and then.
  STAFF_LOOKS.pujari = { skin: '#b07a52', hair: '#2b2622', style: 'buzz', outfit: 'kurti', top: '#fbf6ea', trim: '#d97706', dupatta: '#f59e0b', pants: '#fff8e8' };
  function frontShape(key, look, extra) {
    if (!W.fronts) W.fronts = {};
    if (!W.fronts[key]) {
      var g = svg('g', { id: 'front-' + key }, S.defs);
      drawPerson(g, look, {});
      if (extra) extra(g);
      W.fronts[key] = '#front-' + key;
    }
    return W.fronts[key];
  }
  // the same person seen from behind, as she stands facing the deity: the back of the head, hair, shoulders
  function backShape(key, look) {
    if (!W.backs) W.backs = {};
    if (W.backs[key]) return W.backs[key];
    var g = svg('g', { id: 'back-' + key }, S.defs), fem = !!look.fem, hair = look.hair, style = look.style || 'short', skin = look.skin, i;
    svg('path', { d: fem ? TORSO_F : TORSO, fill: look.top }, g);
    svg('path', { d: 'M -14 -50 Q 0 -46 14 -50', fill: 'none', stroke: darker(look.top, 0.12), 'stroke-width': 1 }, g);   // the shoulder seam
    if (look.dupatta) svg('path', { d: 'M 25 -38 C 19.6 -45.6 13 -50.4 7.4 -51.5 L 3 -51.5 C 8 -40 10 -24 9 -6 L 18 -6 Z', fill: look.dupatta }, g);
    svg('rect', { x: -5, y: -61.5, width: 10, height: 13, rx: 3, fill: darker(skin, 0.12) }, g);   // the neck
    svg('ellipse', { cx: -13.8, cy: -72, rx: 2.8, ry: 3.6, fill: darker(skin, 0.12) }, g);
    svg('ellipse', { cx: 13.8, cy: -72, rx: 2.8, ry: 3.6, fill: darker(skin, 0.12) }, g);
    if (HAIR_BACK[style]) svg('path', { d: HAIR_BACK[style], fill: hair }, g);
    if (style === 'curls') curlCloud(g, CURLS_BACK, hair);
    svg('ellipse', { cx: 0, cy: -75, rx: 14.4, ry: 16.2, fill: hair }, g);   // the back of the head
    svg('path', { d: 'M -9 -86 Q 0 -91 9 -86', fill: 'none', stroke: lighter(hair, 0.3), 'stroke-width': 1.3, 'stroke-opacity': 0.45, 'stroke-linecap': 'round' }, g);
    if (style === 'bun') { svg('circle', { cx: 0, cy: -77, r: 7.4, fill: darker(hair, 0.08) }, g); svg('path', { d: 'M -4.6 -79 Q 0 -82 4.6 -79', fill: 'none', stroke: lighter(hair, 0.3), 'stroke-width': 0.9, 'stroke-opacity': 0.5 }, g); }
    if (style === 'ponytail') svg('ellipse', { cx: 0, cy: -54, rx: 4.6, ry: 12, fill: hair }, g);
    if (style === 'braid') for (i = 0; i < 6; i++) svg('ellipse', { cx: 0, cy: -60 + i * 6, rx: 3.6 - i * 0.25, ry: 3.6, fill: i % 2 ? darker(hair, 0.15) : hair }, g);
    if (style === 'buzz' && !fem) svg('circle', { cx: 0, cy: -88, r: 1.6, fill: darker(hair, 0.2) }, g);   // a shikha
    W.backs[key] = '#back-' + key;
    return W.backs[key];
  }
  // a devotee or the pujari: front and back views, legs that walk, and folded hands (seen from behind)
  function devoteeNode(key, look, frontExtra) {
    var p = staffer(frontShape(key, look, frontExtra), look);
    p.body.lastChild.setAttribute('class', 'v-front');
    link(svg('use', { 'class': 'v-back' }, p.body), backShape(key, look));
    var arms = svg('g', { 'class': 'pray-arms' }, p.body);
    svg('path', { d: 'M -19 -47 C -27 -41 -27 -32 -17 -30 M 19 -47 C 27 -41 27 -32 17 -30', fill: 'none', stroke: darker(look.top, 0.14), 'stroke-width': 7, 'stroke-linecap': 'round' }, arms);
    return p;
  }
  function face(p, back, praying) { return { fn: function () { p.node.classList.toggle('back', back); p.node.classList.toggle('pray', !!praying); } }; }

  function mandirXY() { var r = S.mandir || { cx: 524, fy: 1022 }; return { cx: r.cx, fy: r.fy, kx: r.cx + 132 }; }
  function freeAgents() {
    var out = [], list = (S.data && S.data.agents) || [], live = !!(S.data && S.data.meeting && S.data.meeting.active);
    for (var i = 0; i < list.length; i++) {
      var a = list[i], u = S.units[a.id];
      if (a.active && a.status === 'on_duty' && u && u.person && !(live && a.id === 'pa') && !W.darshan[a.id]) out.push(a.id);
    }
    return out;
  }
  function agentFree(id) { return freeAgents().indexOf(id) >= 0; }

  // ---- the pujari
  function pujariArrive(aartiNow) {
    if (W.pujari || !staffReady()) return;
    var m = mandirXY(), y = m.fy + 22;
    var p = devoteeNode('pujari', STAFF_LOOKS.pujari, function (g) {
      svg('path', { d: 'M -2 -86.6 L -1.4 -79.4 M 2 -86.6 L 1.4 -79.4', stroke: '#f5f5f4', 'stroke-width': 1.1, 'stroke-linecap': 'round' }, g);   // tilak
      svg('path', { d: 'M 0 -86 V -80', stroke: '#dc2626', 'stroke-width': 1.2, 'stroke-linecap': 'round' }, g);
    });
    // the aarti thali, raised in his right hand, circling in front of the deity (seen over his shoulder)
    var aarti = svg('g', { 'class': 'aarti-arm' }, p.body);
    svg('path', { d: 'M 19 -47 C 30 -52 34 -62 30 -70', fill: 'none', stroke: darker(STAFF_LOOKS.pujari.top, 0.14), 'stroke-width': 7, 'stroke-linecap': 'round' }, aarti);
    var hold = svg('g', { transform: 'translate(34 -76)' }, aarti), circ = svg('g', { 'class': 'aarti-circle' }, hold);
    glow(circ, 'circle', { cx: 0, cy: -8, r: 11, fill: '#fde68a', opacity: 0.55 });
    svg('ellipse', { cx: 0, cy: 0, rx: 12, ry: 3.2, fill: GOLD, stroke: GOLD_DK, 'stroke-width': 0.6 }, circ);
    svg('ellipse', { cx: 0, cy: -0.8, rx: 8.6, ry: 2, fill: GOLD_LT }, circ);
    svg('circle', { cx: -6, cy: -1.6, r: 1.6, fill: '#dc2626' }, circ);
    svg('circle', { cx: 6, cy: -1.6, r: 1.6, fill: '#f97316' }, circ);
    svg('ellipse', { cx: 0, cy: -2.4, rx: 3.6, ry: 1.6, fill: GOLD_DK }, circ);
    svg('path', { d: 'M 0 -3 C -3 -7 -1.6 -11 0 -14 C 1.6 -11 3 -7 0 -3 Z', fill: '#fbbf24', 'class': 'flame' }, circ);
    svg('path', { d: 'M 0 -4 C -1.4 -6.4 -0.8 -8.6 0 -10 C 0.8 -8.6 1.4 -6.4 0 -4 Z', fill: '#fff7d6' }, circ);
    // and his hand held out with a laddoo when he gives prasad
    var give = svg('g', { 'class': 'give-arm' }, p.body);
    svg('path', { d: 'M -20 -46 C -28 -40 -31 -34 -33 -28', fill: 'none', stroke: darker(STAFF_LOOKS.pujari.top, 0.1), 'stroke-width': 7, 'stroke-linecap': 'round' }, give);
    svg('circle', { cx: -33.4, cy: -26.6, r: 3.2, fill: STAFF_LOOKS.pujari.skin }, give);
    svg('circle', { cx: -33.6, cy: -30.4, r: 2.6, fill: '#f59e0b' }, give);
    W.pujari = p;
    p.spot = [m.kx - 4, m.fy + 18];
    var steps = [{ jump: [702, m.fy + 30] }, { fade: 1 }];
    if (aartiNow) steps.push({ to: [m.cx - 46, y] }); else steps.push({ to: p.spot });
    route(p, steps, function () { p.arrived = true; if (aartiNow) startAarti(aartiNow); });
  }
  function startAarti(ms) {
    var p = W.pujari, m = mandirXY();
    if (!p || p.aarti || p.moving) return;
    p.aarti = true;
    p.aartiEnd = Date.now() + ms + 3000;
    route(p, [{ to: [m.cx - 46, m.fy + 22] }, face(p, true), { fn: function () {   // a little to one side, so the deity stays in view
      p.node.classList.add('aarti');
      if (S.thali) S.thali.classList.add('stowed');
      if (S.mandir && S.mandir.room) S.mandir.room.g.classList.add('ringing');
    } }, { wait: ms }, { fn: function () {
      p.node.classList.remove('aarti');
      if (S.thali) S.thali.classList.remove('stowed');
      if (S.mandir && S.mandir.room) S.mandir.room.g.classList.remove('ringing');
      p.aartiDone = true;
    } }, face(p, false), { to: p.spot }]);
  }
  function pujariLeave() {
    var p = W.pujari;
    if (!p || p.leaving) return;
    p.leaving = true;
    var go = function () {
      if (p.busy || p.moving) { setTimeout(go, 2000); return; }
      route(p, [{ to: [702, mandirXY().fy + 30] }, { fade: 0 }], function () { if (p.node.parentNode) p.node.parentNode.removeChild(p.node); W.pujari = null; });
    };
    go();
  }

  // ---- one devotee: in, darshan with folded hands, prasad, back to work
  function darshan(kind, id) {
    if (!staffReady()) return false;
    var m = mandirXY(), fy = m.fy, look, key, p;
    if (kind === 'agent') {
      if (!agentFree(id) || Object.keys(W.darshan).length) return false;   // one agent at a time, and only when free
      look = LOOKS[id]; key = 'agent-' + id;
    } else if (kind === 'cleaner' || kind === 'boy') {
      if ((kind === 'cleaner' && W.cleaning) || (kind === 'boy' && W.tea)) return false;
      look = STAFF_LOOKS[kind]; key = kind;
    } else {
      var w = Math.floor(Math.random() * WALKER_LOOKS.length);
      look = WALKER_LOOKS[w]; key = 'walker-' + w;
    }
    p = devoteeNode(key, look);
    W.devotees = (W.devotees || 0) + 1;
    if (kind === 'agent') { W.darshan[id] = p; p.agent = id; markDarshan(id, true); }
    var spots = [[m.cx - 88, fy + 40], [m.cx + 84, fy + 42], [m.cx - 132, fy + 48], [m.cx + 40, fy + 54]];   // beside the shrine, not in front of the deity
    var spot = spots[W.spot = ((W.spot || 0) + 1) % spots.length];
    spot = [spot[0] + Math.round(Math.random() * 10 - 5), spot[1]];
    var pray = function () {   // a few quiet seconds; if the aarti is on, they stay until it ends
      var pj = W.pujari, rest = pj && pj.aarti && !pj.aartiDone ? pj.aartiEnd - Date.now() : 0;
      return Math.max(7000 + Math.random() * 6000, rest);
    };
    var viaLift = kind === 'agent' || kind === 'walker';
    var lift = function (open) { return { fn: function () { if (S.lift) S.lift.g.classList.toggle('open', open); } }; };
    var steps = viaLift
      ? [{ jump: [246, fy + 8] }, lift(true), { wait: 1200 }, { fade: 1, ms: 500 }, { to: [250, fy + 20], speed: 22 }, lift(false), { to: [306, fy + 30] }, { fade: 0, ms: 300 }, { jump: [350, fy + 30] }, { fade: 1, ms: 300 }]
      : [{ jump: [702, fy + 32] }, { fade: 1, ms: 300 }];
    steps.push({ to: spot }, face(p, true, false), { wait: 900 }, face(p, true, true), { waitFn: pray }, face(p, true, false), { wait: 700 }, face(p, false));
    // prasad: from the pujari if he is here, otherwise from the plate on the chowki
    steps.push({ fn: function () {
      var pj = W.pujari;
      p.fromPujari = !!(pj && !pj.leaving && pj.aartiDone !== false && !pj.node.classList.contains('aarti'));
    } });
    var giver = W.pujari ? W.pujari.spot : [m.kx, fy + 18];
    steps.push({ to: [giver[0] - 32, fy + 32] }, { fn: function () {
      var pj = W.pujari;
      if (p.fromPujari && pj) { pj.busy = true; pj.node.classList.add('giving'); }
    } }, { wait: 2400 }, { fn: function () {
      var pj = W.pujari;
      if (pj) { pj.busy = false; pj.node.classList.remove('giving'); }
    } });
    if (viaLift) {
      steps.push({ to: [350, fy + 30] }, { fade: 0, ms: 300 }, { jump: [306, fy + 30] }, { fade: 1, ms: 300 }, { to: [250, fy + 20] }, lift(true), { wait: 1200 },
        { to: [246, fy + 8], speed: 22 }, { fade: 0, ms: 500 }, lift(false));
    } else {
      steps.push({ to: [702, fy + 32] }, { fade: 0, ms: 300 });
    }
    route(p, steps, function () {
      W.devotees--;
      if (p.node.parentNode) p.node.parentNode.removeChild(p.node);
      if (p.agent && W.darshan[p.agent] === p) { delete W.darshan[p.agent]; markDarshan(p.agent, false); }
    });
    return true;
  }
  function markDarshan(id, on) {
    var u = S.units[id];
    if (u) u.g.classList.toggle('darshan', on);
  }
  // a real task or alert: she is back at her desk at once (called from renderOffice)
  function endDarshan(id) {
    var p = W.darshan[id];
    if (!p) return;
    delete W.darshan[id];
    W.devotees--;
    p.dead = true;
    if (p.anim) p.anim.cancel();
    if (p.node.parentNode) p.node.parentNode.removeChild(p.node);
    if (S.lift) S.lift.g.classList.remove('open');
    var pj = W.pujari;
    if (pj && pj.busy) { pj.busy = false; pj.node.classList.remove('giving'); }
  }

  // ---- the morning plan and the visits during the day
  function darshanTick(t, now) {
    var mins = t.h * 60 + t.m + t.s / 60;
    if (W.demoStart) mins = 538.5 + (now - W.demoStart) / 1000 / 5;   // ?world=demo runs the morning twelve times faster
    var today = new Date().toDateString();
    if (mins >= 535 && mins < 585) {
      if (!W.pujari) pujariArrive(mins >= 540 && mins < 545 ? (545 - mins) * 60000 / (W.demoStart ? 12 : 1) : 0);
      else if (W.pujari.arrived && !W.pujari.aarti && mins >= 540 && mins < 545) startAarti((545 - mins) * 60000 / (W.demoStart ? 12 : 1));
      if (W.plan !== today) {   // everyone who will come this morning, spread out over the remaining time
        W.plan = today;
        var kinds = ['cleaner', 'boy', 'walker', 'walker', 'walker'], ag = freeAgents(), i;
        for (i = 0; i < ag.length; i++) if (Math.random() < 0.75) kinds.push('agent:' + ag[i]);
        kinds.sort(function () { return Math.random() - 0.5; });
        var from = Math.max(mins, 541), span = Math.max(4, 580 - from), scale = W.demoStart ? 5000 : 60000;
        W.queue = [];
        for (i = 0; i < kinds.length; i++) W.queue.push({ kind: kinds[i], at: now + ((from - mins) + span * (i + Math.random() * 0.6) / kinds.length) * scale });
      }
      if (W.queue && W.queue.length && now > W.queue[0].at) {
        var q = W.queue[0], parts = q.kind.split(':');
        var ok = darshan(parts[0], parts[1]);
        if (ok || parts[0] !== 'agent' || !agentFree(parts[1]) || q.tries > 3) W.queue.shift();
        else { q.at = now + 20000; q.tries = (q.tries || 0) + 1; }   // she is free but another agent is still there
      }
    } else if (W.pujari) {
      pujariLeave();
    }
    if (W.demoStart && mins > 590) W.demoStart = 0;
    // a quiet visit now and then during the day
    if (!W.next.mandir) W.next.mandir = soon(1800, 4200);
    if (now > W.next.mandir) {
      W.next.mandir = soon(2400, 5400);
      if (t.h >= 10 && t.h < 19 && !W.pujari && !W.devotees) {
        var free = freeAgents();
        if (free.length && Math.random() < 0.5) darshan('agent', pick(free)); else darshan(pick(['cleaner', 'boy', 'walker']));
      }
    }
  }

  // the ground floor
  function drawLobby(room) {
    var g = room.g, r = room.r, fy = room.fy, front = room.front, i;
    // the lift, in a stone-clad wall panel: steel doors, the floor display above and the call buttons beside
    var lx = r.x + 196, lw = 60, ly = fy - 112;
    svg('rect', { x: lx - 26, y: r.y + CEIL_H + 2, width: lw + 52, height: fy - r.y - CEIL_H - 8, fill: '#e7e1d8' }, g);
    overlay(g, lx - 26, r.y + CEIL_H + 2, lw + 52, fy - r.y - CEIL_H - 8, 'tex-marble', 0.45);
    svg('rect', { x: lx - 5, y: ly - 5, width: lw + 10, height: fy - ly + 5, rx: 2, fill: '#b8c0cb' }, g);
    var shaft = svg('g', { 'class': 'lift' }, g);
    svg('rect', { x: lx, y: ly, width: lw, height: fy - ly, fill: '#fff4d8' }, shaft);   // the lit car inside
    svg('rect', { x: lx + 4, y: ly + 52, width: lw - 8, height: 2.4, rx: 1.2, fill: '#c0a06a' }, shaft);   // its handrail
    S.lift = { g: shaft };
    S.lift.l = svg('rect', { x: lx, y: ly, width: lw / 2, height: fy - ly, 'class': 'lift-door l' }, shaft);
    S.lift.r = svg('rect', { x: lx + lw / 2, y: ly, width: lw / 2, height: fy - ly, 'class': 'lift-door r' }, shaft);
    svg('rect', { x: lx + lw / 2 - 0.4, y: ly, width: 0.8, height: fy - ly, fill: '#7b8592', 'pointer-events': 'none' }, g);
    svg('rect', { x: lx + 12, y: ly - 22, width: 36, height: 13, rx: 2, fill: '#111827' }, g);
    S.lift.num = text(g, lx + 30, ly - 12, 'lift-num', 'G');
    svg('rect', { x: lx + lw + 12, y: fy - 66, width: 9, height: 18, rx: 2, fill: '#d1d5db', stroke: '#9ca3af', 'stroke-width': 0.6 }, g);
    svg('circle', { cx: lx + lw + 16.5, cy: fy - 61, r: 2, 'class': 'lift-btn' }, g);
    svg('circle', { cx: lx + lw + 16.5, cy: fy - 53, r: 2, fill: '#9ca3af' }, g);
    // the building directory
    var dx = r.x + 52, dy = r.y + 60;
    svg('rect', { x: dx + 2, y: dy + 3, width: 114, height: 78, rx: 3, fill: '#0f172a', 'fill-opacity': 0.1 }, g);
    svg('rect', { x: dx, y: dy, width: 114, height: 78, rx: 3, fill: '#1f2937' }, g);
    text(g, dx + 10, dy + 16, 'dir-title', 'DIRECTORY');
    var lines = [['2', 'CEO · Meeting · Operations'], ['1', 'Front office · Engineering'], ['', 'Business'], ['G', 'Lobby · Mandir · Pantry']];
    for (i = 0; i < lines.length; i++) {
      if (lines[i][0]) text(g, dx + 10, dy + 32 + i * 12, 'dir-floor', lines[i][0]);
      text(g, dx + 22, dy + 32 + i * 12, 'dir-line', lines[i][1]);
    }
    // the guard stands behind his podium by the door; a sofa for visitors and a tall plant
    var gx = r.x + 29, guard = svg('g', { transform: 'translate(' + gx + ' ' + (fy + 16 - 44.6) + ')' }, front);
    drawPerson(guard, STAFF_LOOKS.guard, { alive: true, legs: true });
    guardCap(guard);
    var pod = svg('g', null, front);
    floorShadow(pod, gx, fy + 40, 16);
    svg('path', { d: 'M ' + (gx - 16) + ' ' + (fy - 22) + ' L ' + (gx + 16) + ' ' + (fy - 22) + ' L ' + (gx + 13) + ' ' + (fy + 40) + ' L ' + (gx - 13) + ' ' + (fy + 40) + ' Z', fill: '#7c5a3c' }, pod);   // a waist-high lectern
    svg('path', { d: 'M ' + (gx - 9) + ' ' + (fy - 14) + ' H ' + (gx + 9) + ' M ' + (gx - 8) + ' ' + (fy + 30) + ' H ' + (gx + 8), stroke: '#6b4a30', 'stroke-width': 1.2 }, pod);
    svg('rect', { x: gx - 19, y: fy - 27, width: 38, height: 6, rx: 1.5, fill: '#5b4029' }, pod);
    svg('rect', { x: gx - 10, y: fy - 30, width: 16, height: 3, fill: '#f8fafc' }, pod);   // the visitors' register
    mirrorPiece(room, pod, fy + 40);
    var sofa = svg('g', null, front), sx = r.x + 82;
    floorShadow(sofa, sx + 44, fy + 34, 50);
    svg('rect', { x: sx, y: fy - 18, width: 88, height: 30, rx: 8, fill: '#5d6b7e' }, sofa);
    svg('rect', { x: sx - 6, y: fy - 4, width: 100, height: 30, rx: 7, fill: '#6b7a8f' }, sofa);
    svg('rect', { x: sx + 4, y: fy + 2, width: 39, height: 14, rx: 5, fill: '#7d8ca1' }, sofa);
    svg('rect', { x: sx + 46, y: fy + 2, width: 39, height: 14, rx: 5, fill: '#7d8ca1' }, sofa);
    svg('rect', { x: sx + 14, y: fy - 12, width: 16, height: 14, rx: 4, fill: '#d97706' }, sofa);   // a cushion
    svg('rect', { x: sx, y: fy + 26, width: 4, height: 8, fill: '#3f3f46' }, sofa);
    svg('rect', { x: sx + 84, y: fy + 26, width: 4, height: 8, fill: '#3f3f46' }, sofa);
    overlay(sofa, sx - 6, fy - 18, 100, 44, 'tex-fabric', 0.12, 7);
    mirrorPiece(room, sofa, fy + 34);
    mirrorPiece(room, plantFloor(front, r.x + r.w - 18, fy + 30, 1.15), fy + 30);
    svg('path', { d: 'M ' + r.x + ' ' + (fy + 66) + ' L ' + (r.x + 40) + ' ' + (fy + 66) + ' L ' + (r.x + 44) + ' ' + (fy + 92) + ' L ' + r.x + ' ' + (fy + 92) + ' Z', fill: '#57534e', 'fill-opacity': 0.85 }, front);   // the door mat
  }

  function drawPantry(room) {
    var g = room.g, r = room.r, fy = room.fy, front = room.front, i, x0 = r.x + 66, x1 = r.x + 280, top = fy - 50;
    // upper cabinets, a tiled splash-back and a granite counter on lower cabinets
    svg('rect', { x: x0, y: r.y + 46, width: x1 - x0, height: 52, rx: 2, fill: '#fbfcfd', stroke: '#dbe1e8' }, g);
    for (i = 0; i < 4; i++) {
      var cx = x0 + (x1 - x0) * (i + 0.5) / 4;
      svg('path', { d: 'M ' + (cx + (x1 - x0) / 8) + ' ' + (r.y + 48) + ' V ' + (r.y + 96), stroke: '#dbe1e8' }, g);
      svg('rect', { x: cx + (i % 2 ? -22 : 18), y: r.y + 84, width: 4, height: 10, rx: 2, fill: '#94a3b8' }, g);
    }
    svg('rect', { x: x0, y: r.y + 98, width: x1 - x0, height: top - r.y - 98, fill: '#dcefe9' }, g);
    var tiles = '';
    for (var ty = r.y + 108; ty < top; ty += 10) tiles += 'M ' + x0 + ' ' + ty + ' H ' + x1 + ' ';
    for (i = x0 + 20; i < x1; i += 20) tiles += 'M ' + i + ' ' + (r.y + 98) + ' V ' + top + ' ';
    svg('path', { d: tiles, stroke: '#ffffff', 'stroke-width': 1 }, g);
    var base = fy + 10;
    floorShadow(g, (x0 + x1) / 2, base, (x1 - x0) / 2 + 4);
    svg('rect', { x: x0, y: top + 6, width: x1 - x0, height: base - top - 6, fill: '#e7ebef' }, g);
    for (i = 0; i < 5; i++) {
      var dx = x0 + 4 + i * (x1 - x0 - 8) / 5;
      svg('rect', { x: dx, y: top + 10, width: (x1 - x0 - 8) / 5 - 4, height: base - top - 18, rx: 1.5, fill: '#f4f6f8', stroke: '#d6dce3' }, g);
      svg('rect', { x: dx + 6, y: top + 14, width: (x1 - x0 - 8) / 5 - 16, height: 2.4, rx: 1.2, fill: '#94a3b8' }, g);
    }
    svg('rect', { x: x0 + 2, y: base - 4, width: x1 - x0 - 4, height: 4, fill: '#9aa3ae' }, g);
    svg('rect', { x: x0 - 3, y: top, width: x1 - x0 + 6, height: 7, rx: 1.5, fill: '#3a3f47' }, g);
    overlay(g, x0 - 3, top, x1 - x0 + 6, 7, 'tex-marble', 0.35, 1.5);
    svg('rect', { x: x0 - 2, y: top + 0.6, width: x1 - x0 + 4, height: 1, fill: '#ffffff', 'fill-opacity': 0.3 }, g);
    // on the counter: a coffee machine, a kettle, a steel tea urn and a row of cups
    var c = top;
    svg('rect', { x: x0 + 10, y: c - 34, width: 30, height: 34, rx: 3, fill: '#27272a' }, g);
    svg('rect', { x: x0 + 14, y: c - 30, width: 22, height: 8, rx: 1.5, fill: '#3f3f46' }, g);
    svg('circle', { cx: x0 + 19, cy: c - 26, r: 1.3, fill: '#22c55e' }, g);
    svg('rect', { x: x0 + 18, y: c - 12, width: 14, height: 10, rx: 1, fill: '#ffffff' }, g);
    svg('path', { d: 'M ' + (x0 + 54) + ' ' + c + ' V ' + (c - 16) + ' Q ' + (x0 + 61) + ' ' + (c - 22) + ' ' + (x0 + 68) + ' ' + (c - 16) + ' V ' + c + ' Z', fill: '#e5e7eb', stroke: '#9ca3af', 'stroke-width': 0.8 }, g);
    svg('path', { d: 'M ' + (x0 + 68) + ' ' + (c - 14) + ' q 6 2 4 10', fill: 'none', stroke: '#9ca3af', 'stroke-width': 1.6 }, g);
    var ux = x0 + 86;
    svg('rect', { x: ux, y: c - 40, width: 30, height: 40, rx: 4, fill: '#cfd6de' }, g);
    svg('rect', { x: ux + 2, y: c - 40, width: 6, height: 40, fill: '#ffffff', 'fill-opacity': 0.5 }, g);
    svg('ellipse', { cx: ux + 15, cy: c - 40, rx: 15, ry: 3, fill: '#b9c2cc' }, g);
    svg('path', { d: 'M ' + (ux + 30) + ' ' + (c - 12) + ' h 6 v 4', fill: 'none', stroke: '#6b7280', 'stroke-width': 1.6 }, g);
    text(g, ux + 15, c - 20, 'urn-txt', 'CHAI');
    S.pantry = { urn: { x: ux + 15, y: c - 42 } };
    var steam = svg('path', { d: 'M ' + (ux + 12) + ' ' + (c - 44) + ' q -2 -4 0 -8 q 2 -4 0 -8 M ' + (ux + 18) + ' ' + (c - 45) + ' q -2 -3 0 -6', 'class': 'steam', fill: 'none', stroke: '#e2e8f0', 'stroke-width': 1.2, 'stroke-linecap': 'round' }, g);
    steam.setAttribute('pointer-events', 'none');
    svg('rect', { x: x0 + 130, y: c - 24, width: 40, height: 24, rx: 2, fill: '#e5e7eb', stroke: '#9ca3af', 'stroke-width': 0.6 }, g);   // a microwave
    svg('rect', { x: x0 + 134, y: c - 20, width: 26, height: 16, rx: 1, fill: '#1f2937' }, g);
    for (i = 0; i < 5; i++) {
      var mx = x0 + 182 + i * 7;
      svg('path', { d: 'M ' + mx + ' ' + c + ' v -7 h 5 v 7 Z', fill: i % 2 ? '#ffffff' : '#fef3c7', stroke: '#cbd5e1', 'stroke-width': 0.6 }, g);
    }
    // a fridge, and a window over a small cafe table
    var fx = x1 + 12, fh = 150;
    floorShadow(g, fx + 25, base, 28);
    svg('rect', { x: fx, y: base - fh, width: 50, height: fh, rx: 4, fill: '#d9dee5' }, g);
    svg('rect', { x: fx, y: base - fh, width: 50, height: fh, rx: 4, fill: 'url(#metal)', opacity: 0.35 }, g);
    svg('path', { d: 'M ' + fx + ' ' + (base - fh + 52) + ' H ' + (fx + 50), stroke: '#aeb6c1' }, g);
    svg('rect', { x: fx + 41, y: base - fh + 14, width: 3, height: 28, rx: 1.5, fill: '#8b95a3' }, g);
    svg('rect', { x: fx + 41, y: base - fh + 62, width: 3, height: 40, rx: 1.5, fill: '#8b95a3' }, g);
    windowPane(g, r.x + r.w - 94, r.y + 54, 78, 84);
    var tb = svg('g', null, front), tx = r.x + r.w - 56;
    floorShadow(tb, tx, fy + 52, 26);
    svg('rect', { x: tx - 2, y: fy + 18, width: 4, height: 34, fill: '#6b7280' }, tb);
    svg('ellipse', { cx: tx, cy: fy + 52, rx: 12, ry: 2.4, fill: '#4b5563' }, tb);
    svg('ellipse', { cx: tx, cy: fy + 18, rx: 24, ry: 5, fill: '#f8fafc', stroke: '#d1d5db' }, tb);
    for (i = -1; i <= 1; i += 2) {   // two stools
      svg('rect', { x: tx + i * 36 - 9, y: fy + 26, width: 18, height: 5, rx: 2.5, fill: '#0d9488' }, tb);
      svg('path', { d: 'M ' + (tx + i * 36 - 6) + ' ' + (fy + 31) + ' L ' + (tx + i * 36 - 8) + ' ' + (fy + 54) + ' M ' + (tx + i * 36 + 6) + ' ' + (fy + 31) + ' L ' + (tx + i * 36 + 8) + ' ' + (fy + 54), stroke: '#475569', 'stroke-width': 1.6 }, tb);
    }
    mirrorPiece(room, tb, fy + 54);
    // the housekeeping trolley, parked between rounds
    S.pantry.trolley = trolley(front, r.x + 30, fy + 44);
  }
  function trolley(parent, x, base) {
    var t = svg('g', { transform: 'translate(' + x + ' ' + base + ')' }, parent);
    floorShadow(t, 0, 0, 20);
    svg('rect', { x: -16, y: -34, width: 32, height: 28, rx: 2, fill: '#475569' }, t);
    svg('rect', { x: -14, y: -50, width: 14, height: 16, rx: 2, fill: '#facc15' }, t);   // a yellow bucket
    svg('path', { d: 'M 8 -34 L 12 -80', stroke: '#a16207', 'stroke-width': 2 }, t);   // the mop handle
    svg('rect', { x: 2, y: -48, width: 5, height: 14, rx: 1.5, fill: '#38bdf8' }, t);   // a spray bottle
    svg('rect', { x: -15, y: -24, width: 30, height: 16, rx: 2, fill: '#1f2937' }, t);   // the bin bag
    svg('circle', { cx: -11, cy: -2, r: 2.6, fill: '#111827' }, t);
    svg('circle', { cx: 11, cy: -2, r: 2.6, fill: '#111827' }, t);
    return t;
  }

  // ---- the Shreenathji mandir: a white marble shrine with carved pillars, an arch and a small dome, the deity
  // in his shringar in front of a Pichwai backdrop, brass diyas and bells, flowers, the aarti thali and prasad.
  var GOLD = '#d9a63c', GOLD_LT = '#f3d27a', GOLD_DK = '#9a6e1a', MARBLE = '#f7f3ec', CARVE = '#d8cdbb';
  function drawMandir(room) {
    var g = room.g, r = room.r, fy = room.fy, front = room.front, cx = r.x + r.w / 2, i;
    var plat = fy - 16, pil = 56, archTop = 888, beam = 868;
    // a marble dado along the wall, as temples have
    svg('rect', { x: r.x, y: fy - 60, width: r.w, height: 54, fill: '#efe7da' }, g);
    overlay(g, r.x, fy - 60, r.w, 54, 'tex-marble', 0.6);
    svg('rect', { x: r.x, y: fy - 62, width: r.w, height: 3, fill: '#e3d6c2' }, g);
    // Pichwai paintings on either side, each under a small lamp
    painting(g, r.x + 20, r.y + 52, 58, 84, { frame: '#7a4a12', fw: 3.4 }, artPichwaiLotus);
    painting(g, r.x + r.w - 78, r.y + 52, 58, 84, { frame: '#7a4a12', fw: 3.4 }, artPichwaiCow);
    pictureLight(g, r.x + 49, r.y + 52, 58, 84);
    pictureLight(g, r.x + r.w - 49, r.y + 52, 58, 84);
    // warm light from inside the shrine
    glow(g, 'rect', { x: cx - 64, y: archTop - 8, width: 128, height: plat - archTop + 12, rx: 40, fill: '#fbbf24', opacity: 0.32 }, true, true);
    // the sanctum: a Pichwai backdrop inside the arch
    var arch = 'M ' + (cx - pil) + ' ' + plat + ' V 928 C ' + (cx - pil) + ' 905 ' + (cx - 26) + ' ' + (archTop + 4) + ' ' + cx + ' ' + archTop +
      ' C ' + (cx + 26) + ' ' + (archTop + 4) + ' ' + (cx + pil) + ' 905 ' + (cx + pil) + ' 928 V ' + plat + ' Z';
    svg('path', { d: arch, fill: '#7f1d1d' }, g);
    var san = svg('g', { 'clip-path': 'url(#clip-sanctum)' }, g);
    svg('path', { d: arch }, svg('clipPath', { id: 'clip-sanctum' }, g));
    svg('rect', { x: cx - pil, y: archTop, width: pil * 2, height: plat - archTop, fill: '#8b1c24' }, san);
    var dots = '';
    for (var py = archTop + 8; py < plat - 20; py += 9) for (var px = cx - pil + 6 + (py % 2 ? 4 : 0); px < cx + pil; px += 9) dots += 'M ' + px + ' ' + py + ' h 0.01 ';
    svg('path', { d: dots, stroke: GOLD_LT, 'stroke-opacity': 0.45, 'stroke-width': 1.6, 'stroke-linecap': 'round' }, san);   // a field of small gold flowers
    for (i = 0; i < 7; i++) lotus(san, cx - pil + 8 + i * 16, plat - 7, 0.8);   // a row of lotuses at the foot
    svg('path', { d: arch, fill: 'none', stroke: GOLD, 'stroke-width': 2.4 }, g);
    // the deity on his cushioned seat
    shreenathji(g, cx, plat - 7, 0.9);
    // two small diyas on the shrine floor before him
    for (i = -1; i <= 1; i += 2) diya(g, cx + i * 36, plat, 0.9);
    // the carved pillars, the beam with the name and the dome with its kalash
    for (i = -1; i <= 1; i += 2) pillar(g, cx + i * (pil + 7), beam + 12, plat);
    svg('rect', { x: cx - pil - 20, y: beam, width: (pil + 20) * 2, height: 12, rx: 1.5, fill: MARBLE }, g);
    overlay(g, cx - pil - 20, beam, (pil + 20) * 2, 12, 'tex-marble', 0.5);
    svg('path', { d: 'M ' + (cx - pil - 18) + ' ' + (beam + 11.4) + ' H ' + (cx + pil + 18), stroke: CARVE, 'stroke-width': 1 }, g);
    text(g, cx, beam + 8.8, 'shrine-name', 'SHREENATHJI');
    svg('path', { d: 'M ' + (cx - pil - 8) + ' ' + beam + ' C ' + (cx - pil + 2) + ' ' + (beam - 22) + ' ' + (cx - 22) + ' ' + (beam - 30) + ' ' + cx + ' ' + (beam - 32) +
      ' C ' + (cx + 22) + ' ' + (beam - 30) + ' ' + (cx + pil - 2) + ' ' + (beam - 22) + ' ' + (cx + pil + 8) + ' ' + beam + ' Z', fill: MARBLE }, g);
    overlay(g, cx - pil - 8, beam - 32, (pil + 8) * 2, 32, 'tex-marble', 0.45);
    for (i = 1; i <= 3; i++) svg('path', { d: 'M ' + (cx - pil - 8 + i * 9) + ' ' + beam + ' C ' + (cx - pil + 2 + i * 7) + ' ' + (beam - 22 + i * 5) + ' ' + (cx - 22 + i * 4) + ' ' + (beam - 30 + i * 6) + ' ' + cx + ' ' + (beam - 32 + i * 7), fill: 'none', stroke: CARVE, 'stroke-width': 0.8 }, g);
    for (i = 1; i <= 3; i++) svg('path', { d: 'M ' + (cx + pil + 8 - i * 9) + ' ' + beam + ' C ' + (cx + pil - 2 - i * 7) + ' ' + (beam - 22 + i * 5) + ' ' + (cx + 22 - i * 4) + ' ' + (beam - 30 + i * 6) + ' ' + cx + ' ' + (beam - 32 + i * 7), fill: 'none', stroke: CARVE, 'stroke-width': 0.8 }, g);
    svg('path', { d: 'M ' + (cx - 4) + ' ' + (beam - 31) + ' Q ' + cx + ' ' + (beam - 40) + ' ' + (cx + 4) + ' ' + (beam - 31) + ' Z', fill: GOLD }, g);   // the kalash
    svg('circle', { cx: cx, cy: beam - 37, r: 2.2, fill: GOLD_LT, stroke: GOLD_DK, 'stroke-width': 0.5 }, g);
    for (i = -1; i <= 1; i += 2) {   // small domes over the pillars
      var dx = cx + i * (pil + 7);
      svg('path', { d: 'M ' + (dx - 10) + ' ' + beam + ' Q ' + dx + ' ' + (beam - 20) + ' ' + (dx + 10) + ' ' + beam + ' Z', fill: MARBLE, stroke: CARVE, 'stroke-width': 0.7 }, g);
      svg('circle', { cx: dx, cy: beam - 11, r: 1.6, fill: GOLD }, g);
    }
    // a marigold toran across the arch, with mango leaves
    toran(g, cx - pil + 2, cx + pil - 2, archTop + 10);
    // the platform: two marble steps standing on the floor, with flowers at each end
    var step = svg('g', null, g);
    svg('rect', { x: cx - 94, y: fy - 4, width: 188, height: 14, rx: 1.5, fill: '#efe8dc' }, step);
    overlay(step, cx - 94, fy - 4, 188, 14, 'tex-marble', 0.55);
    svg('rect', { x: cx - 84, y: plat, width: 168, height: 12, rx: 1.5, fill: MARBLE }, step);
    overlay(step, cx - 84, plat, 168, 12, 'tex-marble', 0.55);
    svg('rect', { x: cx - 84, y: plat, width: 168, height: 1.4, fill: '#ffffff', 'fill-opacity': 0.8 }, step);
    svg('rect', { x: cx - 94, y: fy - 4, width: 188, height: 1.4, fill: '#ffffff', 'fill-opacity': 0.7 }, step);
    svg('path', { d: 'M ' + (cx - 82) + ' ' + (plat + 6) + ' H ' + (cx + 82), stroke: GOLD, 'stroke-width': 0.8, 'stroke-dasharray': '3 3' }, step);
    for (i = -1; i <= 1; i += 2) flowerBowl(g, cx + i * 80, fy - 4);
    // brass bells hanging from the ceiling, swaying a little
    S.bells = [bell(g, cx - 104, r.y + CEIL_H, 46, 1), bell(g, cx + 104, r.y + CEIL_H, 36, 0.8)];
    // on the floor: a rangoli, two prayer mats, the incense stand, and the aarti thali and prasad on a low chowki
    rangoli(front, cx, fy + 60);
    for (i = -1; i <= 1; i += 2) {
      svg('path', { d: 'M ' + (cx + i * 118 - 20) + ' ' + (fy + 66) + ' L ' + (cx + i * 118 + 20) + ' ' + (fy + 66) + ' L ' + (cx + i * 118 + 24) + ' ' + (fy + 80) + ' L ' + (cx + i * 118 - 24) + ' ' + (fy + 80) + ' Z', fill: '#b91c1c', 'fill-opacity': 0.85 }, front);
      svg('path', { d: 'M ' + (cx + i * 118 - 17) + ' ' + (fy + 68.5) + ' L ' + (cx + i * 118 + 17) + ' ' + (fy + 68.5) + ' L ' + (cx + i * 118 + 20) + ' ' + (fy + 77.5) + ' L ' + (cx + i * 118 - 20) + ' ' + (fy + 77.5) + ' Z', fill: 'none', stroke: GOLD_LT, 'stroke-width': 0.8 }, front);
    }
    incense(front, cx - 128, fy + 36);
    var chowki = svg('g', null, front), kx = cx + 132, ky = fy + 30;
    floorShadow(chowki, kx, ky + 14, 30);
    svg('rect', { x: kx - 30, y: ky, width: 60, height: 5, rx: 1.5, fill: '#8b5a2b' }, chowki);
    overlay(chowki, kx - 30, ky, 60, 5, 'tex-grain-h', 0.5, 1.5);
    svg('path', { d: 'M ' + (kx - 26) + ' ' + (ky + 5) + ' v 9 M ' + (kx + 26) + ' ' + (ky + 5) + ' v 9', stroke: '#6b4220', 'stroke-width': 3 }, chowki);
    S.thali = thali(chowki, kx - 12, ky);
    prasad(chowki, kx + 16, ky);
    mirrorPiece(room, chowki, ky + 14);
    S.mandir = { room: room, cx: cx, fy: fy };
  }
  function pillar(g, x, top, bottom) {   // a carved marble pillar: a square base, a fluted shaft with a band, a capital
    svg('rect', { x: x - 9, y: bottom - 10, width: 18, height: 10, rx: 1, fill: MARBLE, stroke: CARVE, 'stroke-width': 0.7 }, g);
    svg('rect', { x: x - 6.5, y: top + 8, width: 13, height: bottom - top - 18, fill: MARBLE }, g);
    overlay(g, x - 6.5, top + 8, 13, bottom - top - 18, 'tex-marble', 0.5);
    svg('path', { d: 'M ' + (x - 3) + ' ' + (top + 10) + ' V ' + (bottom - 12) + ' M ' + (x + 3) + ' ' + (top + 10) + ' V ' + (bottom - 12), stroke: CARVE, 'stroke-width': 0.8 }, g);
    svg('rect', { x: x - 7.5, y: (top + bottom) / 2 - 3, width: 15, height: 6, rx: 1, fill: MARBLE, stroke: CARVE, 'stroke-width': 0.7 }, g);
    svg('circle', { cx: x, cy: (top + bottom) / 2, r: 1.4, fill: GOLD }, g);
    svg('path', { d: 'M ' + (x - 6.5) + ' ' + (top + 8) + ' L ' + (x - 10) + ' ' + top + ' H ' + (x + 10) + ' L ' + (x + 6.5) + ' ' + (top + 8) + ' Z', fill: MARBLE, stroke: CARVE, 'stroke-width': 0.7 }, g);
    svg('rect', { x: x - 6.5, y: top + 8, width: 2.2, height: bottom - top - 18, fill: '#ffffff', 'fill-opacity': 0.5 }, g);   // lit from the left
  }
  function lotus(g, x, y, s) {
    var l = svg('g', { transform: 'translate(' + x + ' ' + y + ') scale(' + s + ')' }, g);
    svg('ellipse', { cx: 0, cy: 2, rx: 7, ry: 2, fill: '#2f6b3a' }, l);
    var petals = [[-5, -1, -40], [5, -1, 40], [-2.4, -3, -16], [2.4, -3, 16], [0, -4, 0]];
    for (var i = 0; i < petals.length; i++) svg('ellipse', { cx: petals[i][0], cy: petals[i][1], rx: 2.2, ry: 4.6, fill: i < 2 ? '#f9a8d4' : '#fbcfe8', transform: 'rotate(' + petals[i][2] + ' ' + petals[i][0] + ' ' + petals[i][1] + ')' }, l);
  }
  // Shreenathji, drawn with reverence in the way Pichwai paintings show him: the dark form with large lotus eyes,
  // the left hand raised above his head and the right hand closed at his waist, a crown with a peacock feather,
  // pearls and gold, a long garland and a saffron jama. Origin: the top of his seat.
  function shreenathji(g, x, y, s) {
    var d = svg('g', { 'class': 'deity', transform: 'translate(' + x + ' ' + y + ') scale(' + s + ')' }, g), dark = '#25213d', i;
    svg('path', { d: 'M -27 0 V -60 A 27 32 0 0 1 27 -60 V 0 Z', fill: GOLD }, d);   // the gold aureole behind him
    svg('path', { d: 'M -23.5 0 V -60 A 23.5 28.5 0 0 1 23.5 -60 V 0 Z', fill: '#f6e7c1' }, d);
    svg('path', { d: 'M -23.5 -60 A 23.5 28.5 0 0 1 23.5 -60', fill: 'none', stroke: '#e8604c', 'stroke-width': 0.8, 'stroke-dasharray': '1.5 2' }, d);
    svg('rect', { x: -26, y: 0, width: 52, height: 7, rx: 2, fill: '#b91c1c', stroke: GOLD, 'stroke-width': 1 }, d);   // the cushioned seat
    // the saffron jama with a gold hem, and the dark feet below it
    svg('path', { d: 'M -5 -1 h 3.6 v 1 h -3.6 Z M 1.4 -1 h 3.6 v 1 h -3.6 Z', fill: dark }, d);
    svg('path', { d: 'M -11 -40 L 11 -40 L 19 -3 Q 0 1 -19 -3 Z', fill: '#ef7d1a' }, d);
    svg('path', { d: 'M -18.4 -5.6 Q 0 -1.6 18.4 -5.6', fill: 'none', stroke: GOLD_LT, 'stroke-width': 2 }, d);
    svg('path', { d: 'M -6 -38 L -10 -6 M 0 -38 V -4 M 6 -38 L 10 -6', stroke: '#c2410c', 'stroke-width': 0.7 }, d);
    svg('path', { d: 'M -11 -40 H 11', stroke: GOLD, 'stroke-width': 2.4 }, d);   // the waistband
    // the body, the arms and the hands
    svg('path', { d: 'M -12 -60 Q -13.4 -50 -10.4 -40 L 10.4 -40 Q 13.4 -50 12 -60 Q 0 -63.4 -12 -60 Z', fill: dark }, d);
    svg('path', { d: 'M -11.5 -57 C -16.5 -53 -17.5 -46 -14 -41', fill: 'none', stroke: dark, 'stroke-width': 5.4, 'stroke-linecap': 'round' }, d);
    svg('circle', { cx: -13.6, cy: -39.6, r: 3.5, fill: dark }, d);   // the right fist at the waist
    svg('path', { d: 'M -16.6 -43 h 5', stroke: GOLD, 'stroke-width': 1.4 }, d);
    svg('path', { d: 'M 11.5 -57 C 16.5 -63 18.4 -71 16.8 -82', fill: 'none', stroke: dark, 'stroke-width': 5.2, 'stroke-linecap': 'round' }, d);
    svg('ellipse', { cx: 16.6, cy: -86, rx: 3.2, ry: 3.8, fill: dark }, d);   // the raised left hand
    svg('path', { d: 'M 14.2 -80.4 h 5.2 M 13.6 -62.6 l 5 -1.6', stroke: GOLD, 'stroke-width': 1.4 }, d);   // a bangle and an armlet
    // the head: large lotus eyes, a tilak, a nose pearl and the diamond at the chin
    svg('rect', { x: -3.4, y: -62, width: 6.8, height: 4, fill: dark }, d);
    svg('ellipse', { cx: 0, cy: -68.4, rx: 8.8, ry: 9.4, fill: dark }, d);
    for (i = -1; i <= 1; i += 2) {
      var e = svg('g', i > 0 ? { transform: 'scale(-1 1)' } : null, d);
      svg('path', { d: 'M -8.2 -69.6 Q -4.6 -73.2 -1 -69.8 Q -4.8 -67.4 -8.2 -69.6 Z', fill: '#ffffff', stroke: '#e8604c', 'stroke-width': 0.35 }, e);
      svg('circle', { cx: -4.5, cy: -70, r: 1.45, fill: '#0b0b14' }, e);
      svg('circle', { cx: -4.1, cy: -70.4, r: 0.4, fill: '#ffffff' }, e);
    }
    svg('path', { d: 'M -1.7 -80 Q 0 -74.2 1.7 -80', fill: 'none', stroke: '#f5f0e6', 'stroke-width': 0.8 }, d);
    svg('path', { d: 'M 0 -79.6 V -75.6', stroke: '#e11d48', 'stroke-width': 1 }, d);
    svg('path', { d: 'M -1.8 -62.8 Q 0 -61.6 1.8 -62.8', fill: 'none', stroke: '#e11d48', 'stroke-width': 0.8, 'stroke-linecap': 'round' }, d);
    svg('circle', { cx: 0.6, cy: -64.6, r: 0.85, fill: '#ffffff' }, d);   // the pearl at the nose
    svg('circle', { cx: 0, cy: -60.4, r: 0.9, fill: '#ffffff', 'class': 'heera' }, d);   // the diamond at the chin
    for (i = -1; i <= 1; i += 2) svg('circle', { cx: i * 9.2, cy: -66, r: 1.8, fill: GOLD_LT, stroke: GOLD_DK, 'stroke-width': 0.4 }, d);   // earrings
    // the crown with a peacock feather
    svg('path', { d: 'M -8.8 -74 Q -9.4 -81 -6.2 -82.6 L -3.2 -87 L 0 -83.6 L 3.2 -87 L 6.2 -82.6 Q 9.4 -81 8.8 -74 Q 0 -77 -8.8 -74 Z', fill: GOLD, stroke: GOLD_DK, 'stroke-width': 0.5 }, d);
    svg('circle', { cx: 0, cy: -78.4, r: 1.2, fill: '#dc2626' }, d);
    var f = svg('g', { transform: 'rotate(18 3 -86)' }, d);
    svg('path', { d: 'M 3 -84 V -100', stroke: '#3f7d3a', 'stroke-width': 0.8 }, f);
    svg('ellipse', { cx: 3, cy: -101, rx: 3.6, ry: 5.4, fill: '#2f8f5b' }, f);
    svg('ellipse', { cx: 3, cy: -100.4, rx: 2.2, ry: 3.2, fill: GOLD_LT }, f);
    svg('ellipse', { cx: 3, cy: -100, rx: 1.5, ry: 2.2, fill: '#1d4ed8' }, f);
    svg('circle', { cx: 3, cy: -99.8, r: 0.8, fill: '#0f172a' }, f);
    // pearls and a gold necklace with a ruby, and the long garland
    svg('path', { d: 'M -9 -58.4 Q 0 -50 9 -58.4', fill: 'none', stroke: '#ffffff', 'stroke-width': 1.5, 'stroke-dasharray': '0.1 1.7', 'stroke-linecap': 'round' }, d);
    svg('path', { d: 'M -10 -57.4 Q 0 -45 10 -57.4', fill: 'none', stroke: GOLD, 'stroke-width': 1.2 }, d);
    svg('circle', { cx: 0, cy: -47.6, r: 1.5, fill: '#dc2626', stroke: GOLD, 'stroke-width': 0.6 }, d);
    svg('path', { d: 'M -10.6 -58 Q -12.4 -26 0 -16 Q 12.4 -26 10.6 -58', fill: 'none', stroke: '#f59e0b', 'stroke-width': 2.8, 'stroke-dasharray': '0.1 2.3', 'stroke-linecap': 'round' }, d);
    svg('path', { d: 'M -9.2 -58 Q -10.4 -30 0 -21 Q 10.4 -30 9.2 -58', fill: 'none', stroke: '#fff7ed', 'stroke-width': 1.4, 'stroke-dasharray': '0.1 2', 'stroke-linecap': 'round' }, d);
    return d;
  }
  function diya(g, x, y, s) {   // a clay lamp with its flame, which flickers and lights what is around it
    var l = svg('g', { transform: 'translate(' + x + ' ' + y + ') scale(' + s + ')' }, g);
    glow(l, 'circle', { cx: 0, cy: -8, r: 6, fill: '#fbbf24', opacity: 0.55, 'class': 'diya-glow' }, false, true);
    svg('path', { d: 'M -6 -3 Q 0 1.4 6 -3 L 4 0 Q 0 1.6 -4 0 Z', fill: '#b45309' }, l);
    svg('path', { d: 'M -6 -3 Q 0 -0.6 6 -3', fill: 'none', stroke: '#d97706', 'stroke-width': 1 }, l);
    flame(l, 0, -3.2, 1);
    return l;
  }
  function flame(g, x, y, s) {
    var o = svg('g', { transform: 'translate(' + x + ' ' + y + ') scale(' + s + ')', 'pointer-events': 'none' }, g);
    var f = svg('g', { 'class': 'flame' }, o);
    f.style.setProperty('animation-delay', '-' + rand(x * 3.7 + y).toFixed(2) + 's');
    svg('path', { d: 'M 0 0 C -2.6 -2 -2 -5.4 0 -8.6 C 2 -5.4 2.6 -2 0 0 Z', fill: '#f97316' }, f);
    svg('path', { d: 'M 0 0 C -1.3 -1.4 -1 -3.6 0 -5.6 C 1 -3.6 1.3 -1.4 0 0 Z', fill: '#fde68a' }, f);
    return o;
  }
  function bell(g, x, top, len, s) {   // a brass temple bell on a chain
    var b = svg('g', { transform: 'translate(' + x + ' ' + top + ')' }, g);
    var sw = svg('g', { 'class': 'bell-sway' }, b);
    sw.style.setProperty('animation-delay', '-' + (s * 3.1).toFixed(1) + 's');
    svg('path', { d: 'M 0 0 V ' + len, stroke: '#a16207', 'stroke-width': 1.2, 'stroke-dasharray': '2 1.2' }, sw);
    var bb = svg('g', { transform: 'translate(0 ' + len + ') scale(' + s + ')' }, sw);
    svg('path', { d: 'M -3 0 H 3 L 4 4 C 8 6 9 13 10.4 18 H -10.4 C -9 13 -8 6 -4 4 Z', fill: GOLD }, bb);
    svg('path', { d: 'M -10.4 18 H 10.4 L 11 20 H -11 Z', fill: GOLD_DK }, bb);
    svg('path', { d: 'M -5 6 C -6.4 10 -7 14 -7.6 17', stroke: GOLD_LT, 'stroke-width': 1.6, fill: 'none', 'stroke-linecap': 'round' }, bb);
    svg('circle', { cx: 0, cy: 21.6, r: 2, fill: GOLD_DK }, bb);
    return b;
  }
  function toran(g, x1, x2, y) {   // marigold strings swagging across, with mango leaves hanging between them
    var n = 3, w = (x2 - x1) / n, d = '', leaves = svg('g', { fill: '#3f8f3a' }, g), i;
    for (i = 0; i < n; i++) d += 'M ' + (x1 + i * w) + ' ' + y + ' Q ' + (x1 + (i + 0.5) * w) + ' ' + (y + 12) + ' ' + (x1 + (i + 1) * w) + ' ' + y + ' ';
    for (i = 0; i <= n * 2; i++) {
      var lx = x1 + i * w / 2, ly = y + (i % 2 ? 6 : 0);
      svg('path', { d: 'M ' + lx + ' ' + ly + ' q -2.4 5 0 9.6 q 2.4 -4.6 0 -9.6 Z', fill: i % 2 ? '#4ea24a' : '#3f8f3a' }, leaves);
    }
    svg('path', { d: d, fill: 'none', stroke: '#f59e0b', 'stroke-width': 3.4, 'stroke-dasharray': '0.1 3', 'stroke-linecap': 'round' }, g);
    svg('path', { d: d, fill: 'none', stroke: '#ea580c', 'stroke-width': 2, 'stroke-dasharray': '0.1 6', 'stroke-dashoffset': 1.5, 'stroke-linecap': 'round' }, g);
  }
  function flowerBowl(g, x, y) {   // a brass bowl heaped with marigolds and roses
    var b = svg('g', { transform: 'translate(' + x + ' ' + y + ')' }, g);
    svg('path', { d: 'M -8 -6 Q 0 3 8 -6 Z', fill: GOLD, stroke: GOLD_DK, 'stroke-width': 0.5 }, b);
    var fl = [[-5, -7.4, '#f59e0b'], [-1.6, -9, '#ea580c'], [2, -8, '#f59e0b'], [5, -7, '#e11d48'], [0, -11, '#fbbf24'], [-3.4, -10.6, '#e11d48']];
    for (var i = 0; i < fl.length; i++) svg('circle', { cx: fl[i][0], cy: fl[i][1], r: 2.3, fill: fl[i][2] }, b);
  }
  function rangoli(g, x, y) {   // drawn on the floor, so it is seen flattened in perspective
    var r = svg('g', { transform: 'translate(' + x + ' ' + y + ') scale(1 0.26)' }, g), i;
    svg('circle', { r: 50, fill: '#fde68a', 'fill-opacity': 0.85 }, r);
    for (i = 0; i < 12; i++) svg('ellipse', { cx: 0, cy: -36, rx: 9, ry: 14, fill: i % 2 ? '#e11d48' : '#f97316', transform: 'rotate(' + i * 30 + ')' }, r);
    svg('circle', { r: 26, fill: '#16a34a' }, r);
    for (i = 0; i < 8; i++) svg('ellipse', { cx: 0, cy: -15, rx: 5.6, ry: 9, fill: '#ffffff', transform: 'rotate(' + i * 45 + ')' }, r);
    svg('circle', { r: 7, fill: '#7c3aed' }, r);
    svg('circle', { r: 50, fill: 'none', stroke: '#ffffff', 'stroke-width': 3, 'stroke-dasharray': '1 6', 'stroke-linecap': 'round' }, r);
  }
  function incense(g, x, y) {   // a brass stand with three sticks; the smoke curls up and fades
    var s = svg('g', { transform: 'translate(' + x + ' ' + y + ')' }, g), i;
    floorShadow(s, 0, 0, 9);
    svg('path', { d: 'M -7 0 Q 0 -6 7 0 Z', fill: GOLD, stroke: GOLD_DK, 'stroke-width': 0.5 }, s);
    for (i = -1; i <= 1; i++) {
      svg('path', { d: 'M 0 -3 L ' + i * 6 + ' -30', stroke: '#7c2d12', 'stroke-width': 0.9 }, s);
      svg('circle', { cx: i * 6, cy: -30, r: 0.9, fill: '#f97316', 'class': 'ember' }, s);
      var sm = svg('path', { d: 'M ' + i * 6 + ' -31 c -3 -5 3 -9 0 -14 c -3 -5 3 -9 0 -14', fill: 'none', stroke: '#cbd5e1', 'stroke-width': 1.3, 'stroke-linecap': 'round', 'class': 'smoke', 'pointer-events': 'none' }, s);
      sm.style.setProperty('animation-delay', '-' + (i + 1) * 1.6 + 's');
    }
    return s;
  }
  function thali(g, x, y) {   // the aarti thali: a brass plate with a lit diya, kumkum, rice and flowers
    var t = svg('g', { transform: 'translate(' + x + ' ' + y + ')' }, g);
    svg('ellipse', { cx: 0, cy: -1, rx: 13, ry: 3.4, fill: GOLD, stroke: GOLD_DK, 'stroke-width': 0.6 }, t);
    svg('ellipse', { cx: 0, cy: -1.6, rx: 10, ry: 2.2, fill: GOLD_LT }, t);
    svg('circle', { cx: -6, cy: -2.6, r: 1.8, fill: '#dc2626' }, t);
    svg('circle', { cx: 6, cy: -2.6, r: 1.8, fill: '#fef3c7' }, t);
    svg('circle', { cx: 3.4, cy: -3.4, r: 1.6, fill: '#f59e0b' }, t);
    diya(t, -0.6, -2.4, 0.7);
    return t;
  }
  function prasad(g, x, y) {   // a brass plate of laddoos
    var p = svg('g', { transform: 'translate(' + x + ' ' + y + ')' }, g);
    svg('ellipse', { cx: 0, cy: -1, rx: 11, ry: 3, fill: GOLD, stroke: GOLD_DK, 'stroke-width': 0.6 }, p);
    var ld = [[-5, -3.6], [0, -3.8], [5, -3.6], [-2.5, -7.2], [2.5, -7.2], [0, -10.4]];
    for (var i = 0; i < ld.length; i++) {
      svg('circle', { cx: ld[i][0], cy: ld[i][1], r: 2.8, fill: '#f59e0b' }, p);
      svg('circle', { cx: ld[i][0] - 0.8, cy: ld[i][1] - 0.9, r: 0.8, fill: '#fde68a' }, p);
    }
    return p;
  }
  function artPichwaiLotus(a, x, y, w, h) {   // a Pichwai panel: a lotus pond under a dark sky with gold borders
    svg('rect', { x: x, y: y, width: w, height: h, fill: '#14532d' }, a);
    svg('rect', { x: x + 2, y: y + 2, width: w - 4, height: h - 4, fill: 'none', stroke: GOLD_LT, 'stroke-width': 1.2 }, a);
    svg('rect', { x: x + 4, y: y + h * 0.45, width: w - 8, height: h * 0.55 - 4, fill: '#1e5b8a' }, a);
    for (var i = 0; i < 9; i++) {
      var lx = x + 9 + (i % 3) * ((w - 18) / 2), ly = y + h * 0.56 + Math.floor(i / 3) * (h * 0.13);
      svg('ellipse', { cx: lx + 3, cy: ly + 3, rx: 5, ry: 2, fill: '#3f8f3a' }, a);
      lotus(a, lx, ly, 0.75);
    }
    svg('circle', { cx: x + w * 0.7, cy: y + h * 0.18, r: 5, fill: '#fef3c7' }, a);
    svg('path', { d: 'M ' + (x + 6) + ' ' + (y + h * 0.34) + ' q 6 -6 12 0 q 6 -6 12 0', fill: 'none', stroke: '#f3d27a', 'stroke-width': 0.7 }, a);
  }
  function artPichwaiCow(a, x, y, w, h) {   // a Pichwai panel: a white cow under a kadamb tree, on red
    svg('rect', { x: x, y: y, width: w, height: h, fill: '#9f1d1d' }, a);
    svg('rect', { x: x + 2, y: y + 2, width: w - 4, height: h - 4, fill: 'none', stroke: GOLD_LT, 'stroke-width': 1.2 }, a);
    svg('circle', { cx: x + w * 0.5, cy: y + h * 0.3, r: w * 0.3, fill: '#166534' }, a);
    var dots = '';
    for (var i = 0; i < 14; i++) dots += 'M ' + (x + w * 0.3 + rand(i * 3.3) * w * 0.4) + ' ' + (y + h * 0.16 + rand(i * 7.1) * h * 0.26) + ' h 0.01 ';
    svg('path', { d: dots, stroke: '#fbbf24', 'stroke-width': 2.2, 'stroke-linecap': 'round' }, a);   // kadamb flowers
    svg('rect', { x: x + w * 0.48, y: y + h * 0.44, width: 2.4, height: h * 0.22, fill: '#5b3a1e' }, a);
    var cx = x + w * 0.5, cy = y + h * 0.74;
    svg('ellipse', { cx: cx, cy: cy, rx: 13, ry: 6.4, fill: '#fafaf9' }, a);
    svg('path', { d: 'M ' + (cx - 3) + ' ' + (cy - 6) + ' q 3 -4 6 0', fill: '#fafaf9' }, a);   // the hump
    svg('ellipse', { cx: cx + 15, cy: cy - 3.6, rx: 4.6, ry: 3.4, fill: '#fafaf9' }, a);
    svg('path', { d: 'M ' + (cx + 16) + ' ' + (cy - 6.6) + ' l 2 -3 M ' + (cx + 13) + ' ' + (cy - 6.6) + ' l -1 -3', stroke: '#fafaf9', 'stroke-width': 1 }, a);
    svg('path', { d: 'M ' + (cx - 9) + ' ' + (cy + 5) + ' v 9 M ' + (cx - 4) + ' ' + (cy + 6) + ' v 8 M ' + (cx + 5) + ' ' + (cy + 6) + ' v 8 M ' + (cx + 10) + ' ' + (cy + 5) + ' v 9', stroke: '#fafaf9', 'stroke-width': 1.8 }, a);
    svg('circle', { cx: cx + 1, cy: cy - 1, r: 1.8, fill: '#ef4444' }, a);   // a painted tilak mark on its side
    svg('path', { d: 'M ' + (cx - 13) + ' ' + cy + ' q -4 4 -2 9', fill: 'none', stroke: '#fafaf9', 'stroke-width': 1 }, a);
  }

  // ---- desks with people
  function makeUnit(layer, a, cx, oy, opts) {
    opts = opts || {};
    var look = LOOKS[a.id] || LOOKS.pa, W = opts.deskW || 104, clickable = opts.clickable !== false;
    var base = clickable ? 'unit clickable' : 'unit';
    var g = svg('g', { id: 'unit-' + a.id, transform: 'translate(' + cx + ' ' + oy + ')', 'class': base + ' ' + (a.active ? a.status : 'off') }, layer);
    if (clickable) { g.setAttribute('tabindex', '0'); g.setAttribute('role', 'button'); }
    var title = svg('title', null, g);
    svg('rect', { x: -W / 2 - 8, y: -128, width: W + 16, height: 212, 'class': 'hit' }, g);
    svg('ellipse', { cx: 0, cy: 45.5, rx: W / 2 + 8, ry: 5, 'class': 'shadow' }, g);
    svg('ellipse', { cx: 0, cy: -44, rx: 50, ry: 56, 'class': 'alarm' }, g);
    if (opts.exec) {
      svg('rect', { x: -36, y: -114, width: 72, height: 110, rx: 18, 'class': 'chair-exec' }, g);
      svg('rect', { x: -29, y: -108, width: 10, height: 90, rx: 5, fill: '#ffffff', 'fill-opacity': 0.1 }, g);   // leather shines where the light hits it
      svg('rect', { x: 23, y: -110, width: 11, height: 100, rx: 5.5, fill: '#0f172a', 'fill-opacity': 0.12 }, g);
      svg('rect', { x: -27, y: -106, width: 54, height: 3, rx: 1.5, 'class': 'chair-seam' }, g);
    } else {
      svg('rect', { x: -31, y: -95, width: 62, height: 90, rx: 15, 'class': 'chair-back' }, g);
      overlay(g, -31, -95, 62, 90, 'tex-fabric', 0.12, 15);   // woven upholstery
      svg('rect', { x: -24, y: -88, width: 48, height: 72, rx: 11, 'class': 'chair-pad' }, g);
      if (!opts.reception) chairBase(g, 0, 0);
    }
    var openDesk = !opts.exec && !opts.reception;   // only an open desk shows the legs of whoever sits at it
    var person = a.active ? drawPerson(g, look, { arms: true, alive: true, legs: openDesk }) : null;
    var lap = svg('g', { 'class': 'laptop' }, g);
    svg('ellipse', { cx: 0, cy: -15, rx: 30, ry: 20, 'class': 'glow' }, lap);
    svg('rect', { x: -21, y: -29, width: 42, height: 28, rx: 3, 'class': 'lid' }, lap);
    svg('circle', { cx: 0, cy: -15, r: 3, 'class': 'logo' }, lap);
    svg('rect', { x: -23.5, y: -2, width: 47, height: 2.8, rx: 1.4, 'class': 'lap-base' }, lap);
    svg('rect', { x: -22, y: -3.4, width: 44, height: 3.4, rx: 1.4, 'class': 'laptop-closed' }, g);
    drawDesk(g, W, opts);
    deskProps(g, look.props || [], W, a.active);
    var tag = svg('g', { 'class': 'tag', transform: 'translate(0 63)' }, g);
    var tagBg = svg('rect', { y: -10.5, height: 21, rx: 10.5, 'class': 'tag-bg' }, tag);
    var pdot = svg('circle', { cy: 0, r: 3.3, 'class': 'pdot' }, tag);
    var tagTxt = text(tag, 0, 3.9, 'tag-txt', opts.label || a.person || a.name);
    fitTag(tagBg, pdot, tagTxt);
    var bub = svg('g', { 'class': 'bub', transform: 'translate(0 -110)' }, g);
    var bubBg = svg('path', { 'class': 'bub-bg' }, bub);
    var dots = svg('g', { 'class': 'bub-dots' }, bub);
    for (var i = 0; i < 3; i++) svg('circle', { cx: i * 5.5, cy: 0, r: 1.8 }, dots);
    var bubTxt = text(bub, 0, 3.7, 'bub-txt', '');
    if (clickable) {
      var open = function () { openDrawer(a.id); };
      g.addEventListener('click', open);
      g.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); } });
    }
    if (!opts.exec) mirrorUnit(a.id, cx, oy);   // the CEO's desk stands on the cabin rug, which mirrors nothing
    return { g: g, base: base, title: title, person: person, tag: { bg: tagBg, dot: pdot, txt: tagTxt },
      bub: { bg: bubBg, dots: dots, txt: bubTxt, text: null, typing: null }, max: opts.max || 24 };
  }

  // A work desk stands on two legs with a modesty panel between them. The CEO has a wooden executive desk
  // with a nameplate, and the PA sits at the reception counter, which carries the company logo.
  function drawDesk(g, W, opts) {
    var h = W / 2;
    if (opts.exec) {   // walnut: grain on every board, a recessed plinth and a polished top
      svg('rect', { x: -h + 3, y: 6, width: W - 6, height: 38, rx: 2, fill: '#7f5333' }, g);
      overlay(g, -h + 3, 6, W - 6, 38, 'tex-grain-v', 0.5, 2);
      svg('rect', { x: -h + 11, y: 12, width: W - 22, height: 26, rx: 2, fill: '#8f6140', stroke: '#6f4529', 'stroke-width': 1 }, g);
      overlay(g, -h + 11, 12, W - 22, 26, 'tex-grain-h', 0.45, 2);
      svg('rect', { x: -h + 11.5, y: 12.5, width: W - 23, height: 1, fill: '#ffffff', 'fill-opacity': 0.14 }, g);
      svg('rect', { x: -h + 6, y: 41, width: W - 12, height: 3, fill: '#4a2f1d' }, g);
      svg('rect', { x: -h, y: 0, width: W, height: 7, rx: 2, 'class': 'desk-top exec' }, g);
      overlay(g, -h, 0, W, 7, 'tex-grain-h', 0.45, 2);
      svg('rect', { x: -h + 2, y: 0.7, width: W - 4, height: 1.2, rx: 0.6, fill: '#ffffff', 'fill-opacity': 0.22 }, g);
      svg('path', { d: 'M 30 0 L 32 -8 H 50 L 52 0 Z', fill: '#1f2937' }, g);
      text(g, 41, -2.2, 'plate-txt', 'CEO');
      return;
    }
    if (opts.reception) {   // a white counter with a marble top and a glowing strip of light near the floor
      svg('rect', { x: -h + 2, y: 6, width: W - 4, height: 38, rx: 3, 'class': 'desk-front' }, g);
      svg('rect', { x: -9, y: 14, width: 18, height: 18, rx: 5, fill: 'url(#brand)' }, g);
      svg('rect', { x: -7.5, y: 15.4, width: 15, height: 5.4, rx: 2.7, fill: '#ffffff', 'fill-opacity': 0.18 }, g);
      text(g, 0, 25.6, 'counter-mark', 'AO');
      glow(g, 'rect', { x: -h + 6, y: 37.6, width: W - 12, height: 5, rx: 2.5, 'class': 'counter-led' }, false, true);
      svg('rect', { x: -h + 8, y: 39, width: W - 16, height: 2.2, rx: 1.1, 'class': 'counter-led' }, g);
      svg('rect', { x: -h, y: 0, width: W, height: 7, rx: 2, 'class': 'desk-top stone' }, g);
      overlay(g, -h, 0, W, 7, 'tex-marble', 0.7, 2);
      svg('rect', { x: -h + 2, y: 0.7, width: W - 4, height: 1.1, rx: 0.55, fill: '#ffffff', 'fill-opacity': 0.55 }, g);
      return;
    }
    // an open desk: steel legs on levelling feet, a modesty panel, an oak top with a lit edge and a shaded one
    svg('rect', { x: -h + 2, y: 5, width: 4.5, height: 39, rx: 1.2, 'class': 'desk-leg' }, g);
    svg('rect', { x: h - 6.5, y: 5, width: 4.5, height: 39, rx: 1.2, 'class': 'desk-leg' }, g);
    svg('rect', { x: -h + 1.4, y: 42.4, width: 5.7, height: 1.8, rx: 0.6, fill: '#475569' }, g);
    svg('rect', { x: h - 7.1, y: 42.4, width: 5.7, height: 1.8, rx: 0.6, fill: '#475569' }, g);
    floorShadow(g, -h + 4.2, 44.4, 5.5);
    floorShadow(g, h - 4.2, 44.4, 5.5);
    svg('rect', { x: -h + 6.5, y: 6, width: W - 13, height: 21, 'class': 'desk-panel' }, g);
    svg('rect', { x: -h + 6.5, y: 6.5, width: W - 13, height: 2.4, fill: '#0f172a', 'fill-opacity': 0.07 }, g);   // the top shades the panel
    svg('rect', { x: -h, y: 0, width: W, height: 6.5, rx: 2, 'class': 'desk-top' }, g);
    overlay(g, -h, 0, W, 6.5, 'tex-grain-h', 0.5, 2);
    svg('rect', { x: -h + 2, y: 0.6, width: W - 4, height: 1.1, rx: 0.55, fill: '#ffffff', 'fill-opacity': 0.3 }, g);
    svg('rect', { x: -h + 1, y: 5.3, width: W - 2, height: 1.2, fill: '#0f172a', 'fill-opacity': 0.1 }, g);
  }

  function fitTag(bg, dot, txt) {
    var w = Math.round(textWidth(txt, 6.3) + 31);
    bg.setAttribute('x', String(-w / 2));
    bg.setAttribute('width', String(w));
    dot.setAttribute('cx', String(-w / 2 + 11.5));
    txt.setAttribute('x', String(-w / 2 + 20));
  }
  function bubblePath(w) {
    var h = w / 2, r = 11;
    return 'M ' + (-h + r) + ' -11 H ' + (h - r) + ' A 11 11 0 0 1 ' + (h - r) + ' 11 H 4.5 L 0 16.5 L -4.5 11 H ' + (-h + r) +
      ' A 11 11 0 0 1 ' + (-h + r) + ' -11 Z';
  }
  function setBubble(u, value, typing) {
    var b = u.bub, t = clip(value, u.max);
    if (b.text === t && b.typing === typing) return;
    b.text = t;
    b.typing = typing;
    b.txt.textContent = t;
    var dotsW = typing ? 17 : 0;
    var w = Math.max(46, Math.round(textWidth(b.txt, 5.7) + 22 + dotsW));
    b.bg.setAttribute('d', bubblePath(w));
    var x0 = -w / 2 + 11;
    b.dots.setAttribute('transform', 'translate(' + (x0 + 2) + ' 0)');
    b.txt.setAttribute('x', String(x0 + dotsW));
  }

  function deskProps(g, list, W, active) {
    var right = W / 2 - 15, left = -W / 2 + 15, used = {};
    for (var i = 0; i < list.length; i++) used[list[i]] = true;
    if (used.mug) mug(g, right, active);
    if (used.plant) deskPlant(g, left);
    if (used.lamp) deskLamp(g, left - 2);
    if (used.papers) papers(g, used.plant || used.lamp ? (used.mug ? right - 18 : right) : left);
  }
  function mug(g, x, active) {
    var m = svg('g', { transform: 'translate(' + x + ' 0)' }, g);
    if (active) {
      svg('path', { d: 'M -1.5 -12.5 q -1.6 -2.4 0 -4.8 q 1.6 -2.4 0 -4.8 M 1.8 -13 q -1.6 -2.2 0 -4.4', 'class': 'steam', fill: 'none', stroke: '#cbd5e1', 'stroke-width': 1, 'stroke-linecap': 'round' }, m);
    }
    svg('path', { d: 'M 4 -7.6 Q 7.4 -7.6 7.4 -5 Q 7.4 -2.6 4 -2.6', fill: 'none', stroke: '#cbd5e1', 'stroke-width': 1.3 }, m);
    svg('path', { d: 'M -4 -10 H 4 V -1.8 Q 4 0 2.2 0 H -2.2 Q -4 0 -4 -1.8 Z', fill: '#ffffff', stroke: '#cbd5e1', 'stroke-width': 1 }, m);
  }
  function deskPlant(g, x) {
    var p = svg('g', { transform: 'translate(' + x + ' 0)' }, g);
    svg('ellipse', { cx: -3, cy: -12, rx: 2.6, ry: 5.4, fill: '#22c55e', transform: 'rotate(-24 -3 -12)' }, p);
    svg('ellipse', { cx: 3, cy: -12, rx: 2.6, ry: 5.4, fill: '#16a34a', transform: 'rotate(24 3 -12)' }, p);
    svg('ellipse', { cx: 0, cy: -14, rx: 2.4, ry: 6, fill: '#4ade80' }, p);
    svg('path', { d: 'M -5 -8 H 5 L 4 0 H -4 Z', fill: '#f8fafc', stroke: '#cbd5e1', 'stroke-width': 1 }, p);
  }
  function papers(g, x) {
    var p = svg('g', { transform: 'translate(' + x + ' 0)' }, g);
    svg('rect', { x: -8, y: -3.2, width: 16, height: 3.2, rx: 0.8, fill: '#ffffff', stroke: '#e2e8f0' }, p);
    svg('rect', { x: -7, y: -5.8, width: 15, height: 2.6, rx: 0.8, fill: '#f8fafc', stroke: '#e2e8f0', transform: 'rotate(-4 0 -4.5)' }, p);
  }
  function deskLamp(g, x) {
    var l = svg('g', { transform: 'translate(' + x + ' 0)' }, g);
    svg('ellipse', { cx: 7, cy: -15, rx: 9, ry: 7, fill: '#fde68a', 'fill-opacity': 0.35 }, l);
    svg('path', { d: 'M 0 -1.5 L -3 -16 L 5 -23', fill: 'none', stroke: '#475569', 'stroke-width': 1.6, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }, l);
    svg('path', { d: 'M 2 -27 L 12 -20.5 L 8.4 -16.8 Z', fill: '#334155' }, l);
    svg('ellipse', { cx: 0, cy: -1.2, rx: 6, ry: 1.6, fill: '#334155' }, l);
  }

  function ensureUnits(agents) {
    for (var i = 0; i < agents.length; i++) {
      var a = agents[i], seat = SEATS[a.id];
      if (S.units[a.id] || !seat) continue;
      S.units[a.id] = makeUnit(S.unitLayer, a, seat[0], ROW_DESK[seat[1]], { max: BUBBLE_MAX[a.id], deskW: DESK_W[a.id], reception: a.id === 'pa' });
    }
    var owner = ownerName();
    if (S.ceo && S.ceoOwner !== owner) {
      S.ceoOwner = owner;
      S.ceo.tag.txt.textContent = 'You (' + owner + ')';
      fitTag(S.ceo.tag.bg, S.ceo.tag.dot, S.ceo.tag.txt);
    }
  }

  function renderOffice(d) {
    var live = !!(d.meeting && d.meeting.active), offBiz = 0;
    for (var i = 0; i < d.agents.length; i++) {
      var a = d.agents[i];
      if (a.zone === 'biz' && !a.active) offBiz++;
      var u = S.units[a.id];
      if (!u) continue;
      var away = live && a.id === 'pa';
      var state = away ? 'away' : a.status;
      if (W.darshan[a.id] && (a.status !== 'on_duty' || away)) endDarshan(a.id);   // a real task: back to her desk at once
      setClass(u.g, u.base + ' ' + state + (W.darshan[a.id] ? ' darshan' : '') + (S.selected === a.id ? ' selected' : ''));
      setBubble(u, away ? 'In a meeting' : a.active ? (a.short || a.bubble || STATUS_LABEL[a.status] || 'Ready') : 'Joining soon', state === 'working');
      setText(u.title, personOf(a) + ' (' + a.name + '): ' + (away ? 'In a meeting with the CEO' : a.active ? (a.bubble || STATUS_LABEL[a.status]) : a.duty));
    }
    if (S.ceo) {
      setClass(S.ceo.g, S.ceo.base + (live ? ' away' : ' on_duty'));
      setBubble(S.ceo, live ? 'In a meeting' : 'Online', false);
      setText(S.ceo.title, live ? 'You are in a meeting with ' + paName() : 'You (' + ownerName() + '): online');
    }
    if (S.bizSub) setText(S.bizSub, offBiz ? offBiz + ' agents joining soon' : '');
    renderMeetRoom(d.meeting, live);
    renderOps(d.scanner);
  }

  function renderMeetRoom(m, live) {
    var room = S.meetRoom;
    if (!room) return;
    if (room.live !== live) {
      room.live = live;
      setClass(room.g, 'meet-room' + (live ? ' live' : ''));
      room.g.setAttribute('aria-label', live ? 'Meeting in progress: open it to go back in' : 'Open the Meeting Room');
    }
    setText(room.tvTitle, live ? '● LIVE' : 'MEETING ROOM');
    setText(room.tvMain, live ? 'Meeting with ' + paName() : 'Start a meeting');
    setText(room.tvSub, live ? (m && m.started_at ? 'running since ' + hhmm(m.started_at) : 'in progress') : 'click here');
  }

  function textLen(node, guess) {   // a label's drawn width; a guess while the office is out of sight
    var n = 0;
    try { n = node.getComputedTextLength(); } catch (e) { n = 0; }
    return Math.round(n > 0 ? n : guess);
  }
  function ago(sec) {
    sec = Math.max(0, Math.round(sec));
    return sec < 60 ? sec + 's ago' : sec < 3600 ? Math.round(sec / 60) + ' min ago' : sec < 86400 ? Math.round(sec / 3600) + ' h ago' : Math.round(sec / 86400) + ' days ago';
  }

  // The board says only what the Watchman's last check found: the same words and limits as pa/scanner.py.
  function renderOps(s) {
    photoTV(s);
    var o = S.ops, i;
    if (!o) return;
    function tile(n, cls, chip, val, sub) {
      var t = o.tiles[n];
      setClass(t.box, 'disp-tile' + (cls ? ' ' + cls : ''));
      setClass(t.chip, 'disp-chip ' + (chip ? cls : 'none'));
      setText(t.chipTxt, chip);
      setText(t.val, val);
      setText(t.sub, sub);
      var cw = chip ? textLen(t.chipTxt, chip.length * 5.3) + 9 : 0;
      if (chip && cw !== t.cw) {
        t.cw = cw;
        t.chipBg.setAttribute('x', t.right - cw);
        t.chipBg.setAttribute('width', cw);
        t.chipTxt.setAttribute('x', t.right - cw / 2);
      }
    }
    function badge(cls, label) {
      setClass(o.pill, 'disp-pill ' + cls);
      setText(o.pillTxt, label);
      var pw = textLen(o.pillTxt, label.length * 4.6) + 25;
      if (pw === o.pw) return;
      o.pw = pw;
      o.pillBg.setAttribute('x', o.right - pw);
      o.pillBg.setAttribute('width', pw);
      o.pillDot.setAttribute('cx', o.right - pw + 9.5);
      o.time.setAttribute('x', o.right - pw - 8);
    }
    if (!s) {
      badge('idle', 'Checking…');
      setText(o.time, '');
      for (i = 0; i < 3; i++) tile(i, '', '', '…', '');
      setClass(o.g, '');
      return;
    }
    badge({ ok: 'ok', warning: 'warning', problem: 'alert' }[s.overall] || 'idle',
      { ok: 'All systems normal', warning: 'Needs attention', problem: 'Problem found' }[s.overall] || 'Checking…');
    setText(o.time, s.checked_at_ist ? 'Updated ' + hhmm(s.checked_at_ist) : '');

    var srv = s.server || {}, rs = srv.response_seconds;
    var up = srv.ok && !(srv.data && typeof srv.data === 'object' && srv.data.status !== 'ok');
    if (!up) tile(0, 'alert', 'DOWN', 'Offline', 'Not responding');
    else tile(0, rs > SLOW_SECONDS ? 'warning' : 'ok', rs > SLOW_SECONDS ? 'SLOW' : 'OK', 'Online',
      typeof rs === 'number' ? 'Response ' + rs.toFixed(2) + ' s' : 'Responding');

    var live = s.live || {}, cs = live.connection_state, syms = live.subscribed_symbols || 0, age = live.last_tick_age_seconds;
    if (!cs) tile(1, 'idle', 'N/A', 'Unknown', 'Status not available');
    else if (!s.market_open) tile(1, cs === 'CONNECTED' ? 'ok' : 'idle', cs === 'CONNECTED' ? 'OK' : 'OFF', prettyState(cs), 'Market closed');
    else if (cs !== 'CONNECTED') tile(1, 'alert', 'DOWN', prettyState(cs), 'Market is open');
    else if (syms && (age == null || age > TICK_STALE_SECONDS)) tile(1, 'alert', 'STALE', 'Connected', age == null ? 'No ticks yet' : 'Last tick ' + ago(age));
    else tile(1, 'ok', 'LIVE', 'Connected', syms ? syms + ' symbols' : 'No symbols yet');

    var eod = s.eod || {};
    if (eod.error) tile(2, 'idle', 'N/A', 'Unknown', 'Not available');
    else if (eod.fresh) tile(2, 'ok', 'OK', fmtDate(eod.data_as_of), 'Up to date');
    else tile(2, 'warning', 'OLD', eod.data_as_of ? fmtDate(eod.data_as_of) : 'No data', eod.expected ? 'Expected ' + fmtDate(eod.expected) : '');

    setClass(o.g, s.overall === 'problem' ? 'ops-alert' : '');
  }

  // ------------------------------------------------------------------ team cards
  function renderTeam(agents) {
    var grid = $('team-grid');
    if (!S.teamBuilt) { grid.textContent = ''; S.teamBuilt = true; }
    var on = 0;
    for (var i = 0; i < agents.length; i++) {
      var a = agents[i];
      if (a.active) on++;
      var c = S.cards[a.id];
      if (!c) {
        c = makeCard(a);
        c.root.style.animationDelay = Math.min(i * 25, 150) + 'ms';
        S.cards[a.id] = c;
        grid.appendChild(c.root);
      }
      var cls = 'agent-card' + (a.active ? '' : ' off');
      if (c.root.className !== cls) c.root.className = cls;
      setText(c.chip, STATUS_LABEL[a.status] || a.status);
      if (c.chip.className !== 'chip ' + a.status) c.chip.className = 'chip ' + a.status;
      if (c.pf.pres.className !== 'pres ' + a.status) c.pf.pres.className = 'pres ' + a.status;
      setText(c.bubble, a.active ? (a.bubble || 'Ready') : a.duty);
      setText(c.when, whenText(a));
    }
    setText($('team-sub'), on + ' on duty · ' + (agents.length - on) + ' joining soon · click anyone to chat');
  }

  function makeCard(a) {
    var root = el('button', 'agent-card');
    root.type = 'button';
    var pf = portrait(a.id, a.active ? '' : 'off', a.status);
    var meta = el('div', 'meta');
    var row = el('div', 'row');
    var chip = el('span', 'chip');
    row.appendChild(el('strong', null, personOf(a)));
    row.appendChild(chip);
    meta.appendChild(row);
    meta.appendChild(el('div', 'title', a.name + ' · ' + a.title));
    var bubble = el('div', 'bubble');
    var when = el('div', 'when');
    meta.appendChild(bubble);
    meta.appendChild(when);
    root.appendChild(pf);
    root.appendChild(meta);
    root.addEventListener('click', function () { openDrawer(a.id); });
    return { root: root, pf: pf, chip: chip, bubble: bubble, when: when };
  }

  function whenText(a) {
    if (!a.active) return 'Joins once her work is ready';
    var bits = [];
    if (a.last_at) bits.push('Last check ' + a.last_at.slice(0, 5));
    var n = nextIn(a);
    if (n) bits.push('next in ' + n);
    return bits.length ? bits.join(' · ') : 'Ready';
  }

  // ------------------------------------------------------------------ side lists
  function feedItem(item, byId, animate) {
    var a = byId[item.agent];
    var li = el('li', (item.level || 'info') + (animate ? ' new' : ''));
    if (a && LOOKS[a.id]) li.appendChild(portrait(a.id, 'pf-xs'));
    else li.appendChild(el('div', 'initials', (a && a.initials) || '?'));
    var body = el('div');
    body.appendChild(el('div', 'text', item.text));
    body.appendChild(el('div', 'sub', (a ? personOf(a) : item.agent) + ' · ' + hhmm(item.at)));
    li.appendChild(body);
    return li;
  }

  function taskItem(t) {
    var li = el('li');
    li.appendChild(el('span', 'p ' + t.priority));
    var body = el('div', 'grow', t.text);
    body.appendChild(el('span', 'who', t.agent + ' · ' + (t.priority === 'high' ? 'high priority' : t.priority === 'medium' ? 'medium priority' : 'low priority')));
    li.appendChild(body);
    return li;
  }

  function renderMeetingButton(m) {
    var active = !!(m && m.active);
    setText($('btn-meeting-label'), active ? 'Back to meeting' : 'Start meeting');
    $('btn-meeting').classList.toggle('live', active);
  }

  // ------------------------------------------------------------------ agent drawer + chat
  function greeting(a) {
    if (a.id === 'pa') return 'Hi! I’m ' + personOf(a) + ', your PA. Ask me anything about the scanner, the team or your tasks.';
    return 'Hi! I’m ' + personOf(a) + ', the ' + a.name + '. Ask me anything about my work.';
  }

  function openDrawer(id) {
    var a = agentById(id);
    if (!a) return;
    S.selected = id;
    S.drawerFeedSig = null;
    showLayer($('scrim'));
    showLayer($('drawer'));
    $('drawer').setAttribute('aria-hidden', 'false');
    var av = $('d-avatar');
    livePortrait(av, a.id, false);
    S.dPres = el('span', 'pres ' + a.status);
    av.appendChild(S.dPres);
    av.classList.toggle('off', !a.active);
    setText($('d-name'), personOf(a));
    setText($('d-title'), a.name + ' · ' + a.title);
    setText($('d-duty'), a.duty);
    $('d-input').placeholder = 'Ask ' + personOf(a) + '…';
    setText($('d-chat-title'), 'Chat with ' + personOf(a));
    renderDrawer();
    renderChat(id, true);
    if (S.data) renderOffice(S.data);
    syncLock();
    if (a.active && window.matchMedia && window.matchMedia('(min-width: 760px)').matches) setTimeout(function () { $('d-input').focus(); }, 150);
  }

  function closeDrawer() {
    if (!S.selected) return;
    S.selected = null;
    hideLayer($('drawer'));
    hideLayer($('scrim'));
    $('drawer').setAttribute('aria-hidden', 'true');
    if (S.data) renderOffice(S.data);
    syncLock();
  }

  function renderDrawer() {
    var a = agentById(S.selected);
    if (!a) return;
    var chip = $('d-status');
    setText(chip, STATUS_LABEL[a.status] || a.status);
    chip.className = 'chip ' + a.status;
    if (S.dPres) S.dPres.className = 'pres ' + a.status;
    setText($('d-last'), a.last_at ? a.last_at.slice(0, 5) : '-');
    setText($('d-checks'), a.checks ? String(a.checks) : '-');
    setText($('d-next'), nextIn(a) || '-');
    setText($('d-bubble'), a.active ? (a.bubble || 'Ready') : personOf(a) + ' isn’t on duty yet. Once her work is built, you’ll see her working in the office too.');
    var items = ((S.data && S.data.activity) || []).filter(function (i) { return i.agent === a.id; }).slice(0, 15);
    var sig = a.id + ':' + items.map(function (i) { return i.id; }).join(',');
    if (sig !== S.drawerFeedSig) {
      S.drawerFeedSig = sig;
      var ul = $('d-feed');
      ul.textContent = '';
      if (!items.length) ul.appendChild(el('li', 'empty', 'No activity yet'));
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

  function addMsg(id, who, value) {
    var list = S.chats[id] || (S.chats[id] = []);
    list.push({ who: who, text: value });
    if (S.selected !== id) return;
    var log = $('d-log');
    if (list.length === 1) log.textContent = '';
    var wait = log.querySelector('.wait');
    if (wait) log.removeChild(wait);
    log.appendChild(el('div', 'msg ' + who, value));
    log.scrollTop = log.scrollHeight;
  }

  function sendChat(e) {
    e.preventDefault();
    var id = S.selected;
    var input = $('d-input');
    var value = input.value.trim();
    if (!id || !value || S.chatBusy) return;
    input.value = '';
    addMsg(id, 'me', value);
    S.chatBusy = true;
    var log = $('d-log');
    var wait = el('div', 'msg agent wait', 'Thinking…');
    log.appendChild(wait);
    log.scrollTop = log.scrollHeight;
    api('/api/agents/' + id + '/chat', { json: { text: value } }).then(function (r) { addMsg(id, 'agent', r.reply); },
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

  function cleanForSpeech(value) {
    return String(value || '')
      .replace(/https?:\/\/\S+/g, '')
      .replace(/[*#`_>|~]/g, '')
      .replace(/[\u2600-\u27BF]/g, '')
      .replace(/[\uD83C-\uDBFF][\uDC00-\uDFFF]/g, '')
      .replace(/·/g, ',')
      .replace(/\s+/g, ' ')
      .trim();
  }
  function sentences(value) {
    var parts = value.match(/[^.!?।]+[.!?।]*/g) || [];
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
    // the replies are English: an Indian English voice first, then any natural English voice
    return find(function (v) { return /en[-_]IN/i.test(v.lang) && natural.test(v.name); }) ||
      find(function (v) { return /en[-_]IN/i.test(v.lang); }) ||
      find(function (v) { return /^en/i.test(v.lang) && natural.test(v.name); }) ||
      find(function (v) { return /^en/i.test(v.lang); }) || null;
  }
  if (window.speechSynthesis && window.speechSynthesis.getVoices) window.speechSynthesis.getVoices();

  // ------------------------------------------------------------------ meeting room
  var M = {
    open: false, active: false, busy: false, listening: false, speaking: false, startedAt: 0, portraits: false,
    mode: 'text', rec: null, recog: null, audio: null, unlockUrl: null, finishSpeak: null, emptyTries: 0, lines: 0
  };

  function voiceMode() {
    var canRecord = !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && (window.AudioContext || window.webkitAudioContext));
    if (S.data && S.data.voice === 'sarvam' && canRecord) return 'sarvam';
    if (window.SpeechRecognition || window.webkitSpeechRecognition) return 'browser';
    return 'text';
  }
  function setMode() {
    setText($('meet-mode'), M.mode === 'sarvam' ? 'Voice: Sarvam AI' : M.mode === 'browser' ? 'Voice: browser' : 'Text only');
    updateHint();
  }
  function setPa(value, mode) {
    setText($('pa-state'), value);
    var tile = $('tile-pa');
    tile.classList.toggle('speaking', mode === 'speaking');
    tile.classList.toggle('thinking', mode === 'thinking');
    updateHint();
  }
  function setMe(value, mode) {
    setText($('me-state'), value);
    $('tile-me').classList.toggle('listening', mode === 'listening');
    updateHint();
  }
  function setLevel(rms) {
    $('mic-level').style.transform = 'scaleX(' + Math.min(1, rms * 6).toFixed(3) + ')';
  }
  function updateMic() { $('btn-mic').classList.toggle('on', M.listening); updateHint(); }
  function updateHint() {
    var h;
    if (!M.active) h = M.busy ? 'Starting the meeting… ' + paName() + ' is preparing your brief' : 'The meeting hasn’t started yet';
    else if (M.speaking) h = paName() + ' is speaking · press the mic to interrupt';
    else if (M.listening) h = 'Go ahead, ' + paName() + ' is listening… she replies when you pause';
    else if (M.busy) h = paName() + ' is thinking…';
    else if (M.mode === 'text') h = 'Voice doesn’t work in this browser · type in the side panel';
    else h = 'Press the mic and speak · or type in the side panel';
    setText($('meet-hint'), h);
  }

  function caption(kind, value) {
    var box = $('captions');
    var div;
    if (kind === 'me' || kind === 'pa' || kind === 'interim') {
      var who = kind === 'pa' ? 'pa' : 'ceo';
      div = el('div', 'cap ' + kind);
      div.appendChild(portrait(who, 'pf-cap'));
      var body = el('div');
      var head = el('div', 'who', who === 'pa' ? paName() : 'You');
      head.appendChild(el('time', null, nowHHMM()));
      body.appendChild(head);
      div.say = el('div', 'say', value);
      body.appendChild(div.say);
      div.appendChild(body);
      if (kind !== 'interim') { M.lines++; setText($('cap-count'), String(M.lines)); }
    } else {
      div = el('div', 'cap ' + kind, value);
    }
    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
    while (box.children.length > 80) box.removeChild(box.firstChild);
    return div;
  }
  function clearCaptions() { $('captions').textContent = ''; M.lines = 0; setText($('cap-count'), '0'); }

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
      caption('err', 'No microphone permission. Allow the mic in your browser, or type instead.');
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
    if (!M.portraits) { livePortrait($('pa-portrait'), 'pa', true); livePortrait($('me-portrait'), 'ceo', false); M.portraits = true; }
    showLayer($('meeting'));
    syncLock();
    setText($('me-label'), 'You (' + ownerName() + ')');
    setText($('pa-label'), paName() + ' · Personal Assistant');
    setMode();
    updateMic();
    var st = S.data && S.data.meeting;
    if (st && st.active) {
      M.active = true;
      if (!M.startedAt) M.startedAt = Date.now() - elapsedMs(st.started_at, S.data.now_ist);
      clearCaptions();
      var lines = st.transcript || [];
      for (var i = 0; i < lines.length; i++) caption(lines[i].speaker === 'ceo' ? 'me' : 'pa', lines[i].text);
      caption('sys', 'The meeting is still on. Speak or type.');
      setPa('Ready');
      setMe('Mic off');
      return;
    }
    clearCaptions();
    M.startedAt = 0;
    setText($('meet-timer'), '00:00');
    caption('sys', 'Starting the meeting… ' + paName() + ' is preparing your brief.');
    M.busy = true;
    setPa('Thinking…', 'thinking');
    setMe('Mic off');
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
      setPa('Ready');
      caption('err', 'The meeting couldn’t start: ' + err.message);
    });
  }

  function elapsedMs(startedAt, nowIst) {
    var a = Date.parse(String(startedAt || '').replace(' ', 'T'));
    var b = Date.parse(String(nowIst || '').replace(' ', 'T'));
    return isNaN(a) || isNaN(b) ? 0 : Math.max(0, b - a);
  }

  function afterTurn() {
    if (M.speaking) return;
    if (!M.open || !M.active || M.busy) { if (!M.listening) setMe('Mic off'); return; }
    if ($('auto-listen').checked && M.mode !== 'text') startListening();
    else setMe('Mic off');
  }

  function startListening() {
    if (!M.open || !M.active || M.busy || M.listening) return;
    stopSpeaking();
    if (M.mode === 'sarvam') {
      if (!(M.rec && M.rec.ready)) { ensureMic().then(function (ok) { if (ok) startListening(); }); return; }
      M.listening = true;
      updateMic();
      setMe('Listening… go ahead', 'listening');
      M.rec.start(function (wav, reason) {
        M.listening = false;
        updateMic();
        if (!M.open) return;
        if (reason === 'cancel') { setMe('Mic off'); return; }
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
    if (fromServer) caption('sys', 'Couldn’t hear that clearly. Please say it again.');
    if (M.emptyTries >= 3) { M.emptyTries = 0; setMe('Mic off · press the mic to speak'); return; }
    afterTurn();
  }

  function sendVoice(wav) {
    M.busy = true;
    setMe('Mic off');
    setPa('Understanding…', 'thinking');
    var form = new FormData();
    form.append('audio', wav, 'speech.wav');
    api('/api/meeting/voice', { form: form }).then(function (r) {
      M.busy = false;
      if (!r.heard) { setPa('Ready'); nothingHeard(true); return; }
      M.emptyTries = 0;
      caption('me', r.heard);
      caption('pa', r.reply);
      return speak(r.reply, r.audio).then(afterTurn);
    }, function (err) {
      M.busy = false;
      setPa('Ready');
      caption('err', err.message);
      setMe('Mic off');
    });
  }

  function sendText(value, fromVoice) {
    if (!M.active) { toast('The meeting hasn’t started yet.'); return; }
    if (M.busy) { toast(paName() + ' is still answering, one second…'); return; }
    stopSpeaking();
    stopListening(true);
    M.busy = true;
    caption('me', value);
    setPa('Thinking…', 'thinking');
    setMe('Mic off');
    api('/api/meeting/say', { json: { text: value, voice: M.mode !== 'text' } }).then(function (r) {
      M.busy = false;
      caption('pa', r.reply);
      return speak(r.reply, r.audio).then(function () { if (fromVoice) afterTurn(); });
    }, function (err) {
      M.busy = false;
      setPa('Ready');
      caption('err', err.message);
    });
  }

  function listenBrowser() {
    var SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    var rec;
    try { rec = new SR(); } catch (e) { M.mode = 'text'; setMode(); return; }
    M.recog = rec;
    rec.lang = 'en-IN';   // the office is all English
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
      else interimEl.say.textContent = live;
    };
    rec.onerror = function (e) {
      if (e.error === 'not-allowed' || e.error === 'service-not-allowed') {
        denied = true;
        caption('err', 'No microphone permission. Allow the mic in your browser, or type instead.');
      }
    };
    rec.onend = function () {
      M.listening = false;
      M.recog = null;
      updateMic();
      if (interimEl && interimEl.parentNode) interimEl.parentNode.removeChild(interimEl);
      if (!M.open || !M.active) return;
      var heard = finalText.trim();
      if (heard) { M.emptyTries = 0; sendText(heard, true); } else if (denied) { setMe('Mic off'); } else { nothingHeard(false); }
    };
    try {
      rec.start();
      M.listening = true;
      updateMic();
      setMe('Listening… go ahead', 'listening');
    } catch (e) {
      M.recog = null;
      M.listening = false;
      updateMic();
    }
  }

  function speak(value, audioB64) {
    stopSpeaking();
    return new Promise(function (resolve) {
      var finished = false;
      var finish = function () {
        if (finished) return;
        finished = true;
        if (M.finishSpeak === finish) { M.finishSpeak = null; M.speaking = false; setPa('Ready'); }
        resolve();
      };
      if (!M.open) { finish(); return; }
      M.finishSpeak = finish;
      M.speaking = true;
      setPa('Speaking…', 'speaking');
      var fallback = function () { if (!finished) speakBrowser(value, finish); };
      if (audioB64 && M.audio) {
        M.audio.onended = finish;
        M.audio.onerror = fallback;
        M.audio.src = 'data:audio/mpeg;base64,' + audioB64;
        var p = M.audio.play();
        if (p && p.catch) p.catch(fallback);
      } else {
        speakBrowser(value, finish);
      }
    });
  }

  function speakBrowser(value, finish) {
    var synth = window.speechSynthesis;
    if (!synth || !window.SpeechSynthesisUtterance) { finish(); return; }
    var parts = sentences(cleanForSpeech(value));
    if (!parts.length) { finish(); return; }
    var voice = pickVoice();
    var left = parts.length;
    for (var i = 0; i < parts.length; i++) {
      var u = new SpeechSynthesisUtterance(parts[i]);
      if (voice) { u.voice = voice; u.lang = voice.lang; } else { u.lang = 'en-IN'; }
      u.onend = u.onerror = function () { left--; if (left <= 0) finish(); };
      synth.speak(u);
    }
    setTimeout(finish, Math.min(90000, 3000 + value.length * 110));  // some browsers never send "end"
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
    if (!M.active) { toast(M.busy ? 'Starting the meeting, one second…' : 'The meeting hasn’t started yet.'); return; }
    if (M.speaking) { stopSpeaking(); startListening(); return; }
    if (M.listening) { stopListening(false); return; }
    if (M.busy) { toast(paName() + ' is still answering, one second…'); return; }
    if (M.mode === 'text') { toast('Voice doesn’t work in this browser. Type instead, or open Chrome or Safari.'); $('meet-input').focus(); return; }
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
    hideLayer($('meeting'));
    syncLock();
  }

  function endMeeting() {
    if (!M.active) { closeMeeting(); return; }
    if (M.busy) { toast(paName() + ' is still answering, one second…'); return; }
    stopSpeaking();
    stopListening(true);
    M.busy = true;
    setPa('Writing the summary…', 'thinking');
    caption('sys', 'Ending the meeting… writing the summary and tasks.');
    api('/api/meeting/end', { json: {} }).then(function (r) {
      M.busy = false;
      M.active = false;
      M.startedAt = 0;
      closeMeeting();
      openSummary(r);
      refresh();
    }, function (err) {
      M.busy = false;
      setPa('Ready');
      caption('err', err.message);
    });
  }

  function openSummary(r) {
    S.summaryOpen = true;
    setText($('summary-text'), r.summary || 'No summary this time.');
    var tasks = r.tasks || [];
    var ul = $('summary-tasks');
    ul.textContent = '';
    for (var i = 0; i < tasks.length; i++) ul.appendChild(taskItem(tasks[i]));
    $('summary-tasks-title').classList.toggle('hidden', !tasks.length);
    $('btn-save').classList.toggle('hidden', !tasks.length);
    setText($('btn-discard'), tasks.length ? 'No, discard' : 'OK');
    showLayer($('summary'));
    syncLock();
    S.bannerSig = null;
  }

  function confirmSummary(save) {
    $('btn-save').disabled = true;
    $('btn-discard').disabled = true;
    api('/api/meeting/confirm', { json: { save: save } }).then(function (r) {
      toast(r.saved ? r.saved + (r.saved === 1 ? ' task saved' : ' tasks saved') : 'OK, no tasks saved');
    }, function (err) { toast(err.message, true); }).then(function () {
      $('btn-save').disabled = false;
      $('btn-discard').disabled = false;
      hideLayer($('summary'));
      S.summaryOpen = false;
      syncLock();
      S.bannerSig = null;
      refresh();
    });
  }

  // ------------------------------------------------------------------ wiring
  function bindUI() {
    $('login-form').addEventListener('submit', login);
    $('btn-logout').addEventListener('click', logout);
    $('btn-meeting').addEventListener('click', openMeeting);
    $('ai-status').addEventListener('click', function () {
      toast('The Claude API key isn’t set yet. The agents keep running their checks; chat and meetings start once the key is added.');
    });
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
      var value = input.value.trim();
      if (!value) return;
      input.value = '';
      sendText(value, false);
    });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && S.selected) closeDrawer(); });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
})();
