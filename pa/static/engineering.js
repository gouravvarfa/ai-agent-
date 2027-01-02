/* The Engineering page: projects, tasks, decisions, deployments. No framework. Everything from the server is put on
   the page as text, never as HTML. What is shown as done has really happened on the server. */
'use strict';
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var TASK = { queued: ['Waiting', 'wait'], running: ['Working', 'wait'], waiting_approval: ['Your decision', 'wait'], completed: ['Done', 'good'], failed: ['Failed', 'bad'], cancelled: ['Cancelled', ''] };
  var DEPLOY = { preparing: ['Checking', 'wait'], waiting_approval: ['Your decision', 'wait'], queued: ['Starting', 'wait'], running: ['Running', 'wait'], succeeded: ['Succeeded', 'good'], failed: ['Failed', 'bad'], rejected: ['Rejected', ''] };
  var STATE = { ok: ['OK', 'good'], warning: ['Note', 'wait'], problem: ['Problem', 'bad'], high: ['High', 'bad'], medium: ['Medium', 'wait'], low: ['Low', ''] };
  var LEVELS = ['none', 'view', 'run', 'approve', 'manage'];
  var PART = { pending: ['Waiting', ''], running: ['Working', 'wait'], done: ['Done', 'good'], failed: ['Failed', 'bad'], blocked: ['Blocked', 'bad'] };
  var FOUND = { open: ['Not put right', 'bad'], fixed: ['Put right', 'good'], confirmed: ['Put right, checked', 'good'], not_valid: ['She disagrees', 'wait'] };
  var CHECK = { success: ['Passed', 'good'], failure: ['Failed', 'bad'], timed_out: ['Took too long', 'bad'], cancelled: ['Cancelled', 'bad'], skipped: ['Skipped', ''], neutral: ['Neutral', ''], queued: ['Waiting', 'wait'], in_progress: ['Running', 'wait'] };
  var DAYS = { 1: 'Last 24 hours', 7: 'Last 7 days', 30: 'Last 30 days' };
  var S = { tab: 'tasks', open: null, status: {}, found: {}, up: {}, projects: [], tasks: [], deployments: [], history: [], unfolded: {}, shown: '', listShown: '' };

  function el(tag, cls, text) { var n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; }
  function button(cls, text, onClick) {
    var b = el('button', cls, text); b.type = 'button';
    b.addEventListener('click', function () {   // one click is one request
      var p = onClick(); if (!p || !p.then) return;
      b.disabled = true;
      p.then(function () { b.disabled = false; }, function (err) { b.disabled = false; toast(err.message); });
    });
    return b;
  }
  function when(ms) { return new Date(ms).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }); }
  function short(n) { return n >= 1e6 ? (n / 1e6).toFixed(1) + ' million' : n >= 1e4 ? Math.round(n / 1000) + ' thousand' : String(n); }
  function plural(n, word) { return n + ' ' + word + (n === 1 ? '' : 's'); }
  function away(url, text) { if (!/^https:\/\/(github\.com|osv\.dev)\//.test(url || '')) return el('span', '', text); var a = el('a', '', text); a.href = url; a.target = '_blank'; a.rel = 'noopener noreferrer'; return a; }
  function pill(pair) { return el('span', 'pill ' + pair[1], pair[0]); }
  function can(item, level) { return LEVELS.indexOf(item.my_level) >= LEVELS.indexOf(level); }
  var timer;
  function toast(text) { $('toast').textContent = text; $('toast').hidden = false; clearTimeout(timer); timer = setTimeout(function () { $('toast').hidden = true; }, 6000); }
  function api(path, method, body) {
    var init = { method: method || 'GET', credentials: 'same-origin' };
    if (body) { init.headers = { 'Content-Type': 'application/json' }; init.body = JSON.stringify(body); }
    return fetch('/api/eng/' + path, init).then(function (res) {
      if (res.status === 401) { location.replace('/'); return new Promise(function () {}); }
      return res.json().catch(function () { return null; }).then(function (data) {
        if (res.ok) return data;
        var d = data && data.detail, err = new Error(typeof d === 'string' ? d : Array.isArray(d) && d[0] ? d[0].msg : 'Server error (' + res.status + '). Please try again.');
        err.status = res.status; throw err;
      });
    }, function () { throw new Error('Couldn’t connect to the server.'); });
  }

  // ------------------------------------------------------------------ left: the lists
  function row(key, name, time, sub, mark) {
    var b = el('button', 'row' + (S.open === key ? ' open' : '')), main = el('div', 'row-main'), top = el('div', 'row-line'), low = el('div', 'row-line');
    b.type = 'button'; b.addEventListener('click', function () { location.hash = key; });
    top.append(el('span', 'row-name', name), el('span', 'row-time', time)); low.append(el('span', 'row-sub', sub)); if (mark) low.append(pill(mark));
    main.append(top, low); b.append(main); return b;
  }
  function renderList() {
    var now = JSON.stringify([S.tab, S.open, S.tasks.map(function (t) { return [t.id, t.status, t.phase]; }), S.projects, S.deployments.map(function (d) { return [d.id, d.status]; }), S.history.length]);
    if (now === S.listShown) return; S.listShown = now;
    document.querySelectorAll('.chip').forEach(function (c) { c.setAttribute('aria-pressed', String(c.dataset.tab === S.tab)); });
    $('btn-new').hidden = S.tab === 'history' || S.tab === 'monitor';
    var nodes = S.tab === 'tasks' ? S.tasks.map(function (t) { return row('task-' + t.id, t.title, when(t.updated_at), '#' + t.id + ' · ' + t.project + ' · ' + t.phase, TASK[t.status]); })
      : S.tab === 'projects' ? S.projects.map(function (p) { return row('project-' + p.id, p.name, '', p.status === 'active' ? p.repo_url.replace('https://github.com/', '') || 'No repository yet' : 'Switched off', p.health ? STATE[p.health.state] : ['Not checked', '']); })
      : S.tab === 'deployments' ? S.deployments.map(function (d) { return row('deployment-' + d.id, d.project + ' → ' + d.target, when(d.updated_at), '#' + d.id + ' · ' + d.action + (d.commit ? ' · ' + d.commit.slice(0, 8) : ''), DEPLOY[d.status]); })
      : S.tab === 'monitor' ? Object.keys(DAYS).map(function (d) { return row('monitor-' + d, DAYS[d], '', 'Tasks, AI requests, tools, problems'); })
      : S.history.map(function (h) { var n = el('div', 'row'), m = el('div', 'row-main'); m.append(el('div', 'row-name', h.action), el('div', 'row-sub', [h.project_id, h.details.task ? 'task #' + h.details.task : h.details.deployment ? 'deployment #' + h.details.deployment : '', h.role + ' login', when(h.at)].filter(Boolean).join(' · '))); n.append(m); return n; });
    var none = { tasks: 'No tasks yet. Ask Isha in the chat, or start one with +.', projects: 'No projects yet.', deployments: 'No deployments yet.', history: 'Nothing has been decided or changed yet.' };
    $('list').replaceChildren.apply($('list'), nodes.length ? nodes : [el('p', 'none', none[S.tab])]);
  }

  // ------------------------------------------------------------------ right: one thing
  function box(title, cls) { var b = el('section', 'box' + (cls ? ' ' + cls : '')); if (title) b.append(el('h3', '', title)); for (var i = 2; i < arguments.length; i++) if (arguments[i]) b.append(arguments[i]); return b; }
  function buttons() { var b = el('div', 'buttons'); Array.prototype.forEach.call(arguments, function (x) { if (x) b.append(x); }); return b; }
  function list(items) { var u = el('ul', 'lines'); items.forEach(function (i) { var li = el('li'); li.append(pill(i[0]), i[1] instanceof Node ? i[1] : el('span', '', i[1])); u.append(li); }); return u; }
  function area(hint, key) { var a = el('textarea', 'area'); a.placeholder = hint; a.setAttribute('aria-label', hint); a.dataset.key = key; a.maxLength = 4000; return a; }
  function fold(key, name, extra, fill) {   // what is unfolded stays so when the page is drawn again; filled only when needed
    var d = el('details'), s = el('summary'), done = false, open = function () { if (!done) { done = true; d.append(fill()); } };
    s.append(el('span', '', name)); if (extra) s.append(extra); d.append(s);
    if (S.unfolded[key]) { d.open = true; open(); }
    d.addEventListener('toggle', function () { S.unfolded[key] = d.open; if (d.open) open(); });
    return d;
  }
  function prose(d) { d.className = 'words'; return d; }
  function code(text, diff) {
    var c = el('div', 'code');
    text.split('\n').slice(0, 4000).forEach(function (line) { c.append(el('div', !diff ? '' : /^@@/.test(line) ? 'hunk' : line[0] === '+' ? 'plus' : line[0] === '-' ? 'minus' : '', line || ' ')); });
    return c;
  }
  function styled(text) {   // **bold** and `code`, like in the chat
    var p = el('div', 'pre');
    text.split(/(\*\*[^*\n]+\*\*|`[^`\n]+`)/).forEach(function (part, i) { p.append(i % 2 ? (part[0] === '`' ? el('code', '', part.slice(1, -1)) : el('strong', '', part.slice(2, -2))) : part); });
    return p;
  }
  function table(names, rows) {
    var t = el('table', 'numbers'), head = el('tr'), wrap = el('div', 'scroll');
    names.forEach(function (x) { head.append(el('th', '', x)); }); t.append(head);
    rows.forEach(function (r) { var line = el('tr'); r.forEach(function (x) { var d = el('td'); d.append(x === null || x === undefined ? '–' : x instanceof Node ? x : String(x)); line.append(d); }); t.append(line); });
    wrap.append(t); return wrap;
  }
  function planned(plan) {
    var d = el('div'), ol = el('ol'); plan.steps.forEach(function (s) { ol.append(el('li', '', s)); });
    d.append(el('p', '', plan.summary), ol);
    if (plan.files && plan.files.length) d.append(el('p', 'soft', 'Files: ' + plan.files.join(', ')));
    if (plan.risks && plan.risks.length) d.append(list(plan.risks.map(function (r) { return [['Risk', 'wait'], r]; })));
    return d;
  }
  function partsBox(parts) {
    var b = box('Parts of the work');
    parts.forEach(function (p) { b.append(prose(fold('part-' + p.id, p.number + '. ' + p.title, pill(PART[p.status]), function () { return el('div', 'pre soft fill', [p.instructions, p.files.length ? 'Files: ' + p.files.join(', ') : '', p.depends_on.length ? 'After part ' + p.depends_on.join(', ') : '', p.result ? 'Result: ' + p.result : ''].filter(Boolean).join('\n\n')); }))); });
    return b;
  }
  function colleaguesBox(reviews) {
    var b = box('What the colleagues say');
    reviews.forEach(function (r) {
      var n = r.findings.length;
      b.append(prose(fold('review-' + r.id, r.title + (n ? ': ' + plural(n, 'finding') : r.status === 'done' && /^(reviewer|security)$/.test(r.agent) ? ': nothing to put right' : ''), pill(r.status === 'failed' ? ['Didn’t take place', 'bad'] : PART[r.status]), function () {
        var d = el('div', 'fill'); if (r.result) d.append(styled(r.result));
        r.findings.forEach(function (f) { var one = el('div', 'finding'), line = el('p'); line.append(pill(STATE[f.severity]), ' ', pill(f.status === 'open' && f.severity === 'low' ? ['Small remark', ''] : FOUND[f.status] || [f.status, '']), ' ', el('code', '', f.file + (f.line ? ':' + f.line : ''))); one.append(line, el('p', '', f.problem)); if (f.suggestion) one.append(el('p', 'soft', 'Suggestion: ' + f.suggestion)); if (f.answer) one.append(el('p', 'soft', 'Isha: ' + f.answer)); d.append(one); });
        return d;
      })));
    });
    return b;
  }
  function pullBox(t) {
    var c = t.ci, b = box('Pull request #' + c.number), said = { open: 'Open. You merge it on GitHub when you are ready.', merged: 'Merged.', closed: 'Closed without being merged.' }[c.pull] || c.pull;
    b.append(el('p', '', said + (c.mergeable === false ? ' It can’t be merged as it is: others changed the same places.' : '')));
    b.append(c.checks && c.checks.length ? list(c.checks.map(function (x) { return [CHECK[x.result] || [x.result, 'wait'], away(x.url, x.name)]; })) : el('p', 'soft', c.at ? 'GitHub runs no checks for it.' : 'GitHub’s checks haven’t been read yet.'));
    if (c.runs && c.runs.length) b.append(el('p', 'soft', 'After the merge:'), list(c.runs.map(function (x) { return [CHECK[x.result] || [x.result, 'wait'], away(x.url, x.name)]; })));
    if (c.at) b.append(el('p', 'soft', 'As of ' + when(c.at)));
    return b;
  }
  function testReport(r) {
    var said = { green: ['All green', 'good'], red: ['Not OK', 'bad'], 'red before too': ['Red before too', 'wait'], none: ['Not tested', 'wait'] }[r.state], p = el('p', 'sum');
    p.append(pill(said), ' ', r.state === 'none' ? 'No tests ran on the final version.' : r.passed + ' passed, ' + r.failed + ' failed, ' + r.skipped + ' skipped on the final version.' + (r.red_on_the_way ? ' Red on the way there: ' + plural(r.red_on_the_way, 'run') + '.' : ''));
    var d = el('div'); d.append(p); if (r.regressions.length) d.append(el('p', 'del', 'Newly failing: ' + r.regressions.join(', '))); return d;
  }
  function tests(all) {
    var t = el('table', 'numbers'), head = el('tr'), wrap = el('div', 'scroll');
    ['What', 'Result', 'Total', 'Passed', 'Failed', 'Skipped', 'Time'].forEach(function (x) { head.append(el('th', '', x)); }); t.append(head);
    all.forEach(function (r) {
      var line = el('tr'), res = el('td'); res.append(pill(r.stopped ? ['Stopped', 'bad'] : r.ok ? ['OK', 'good'] : ['Not OK', 'bad']));
      line.append(el('td', '', r.component + ' ' + r.kind + (r.kind === 'test' ? r.scope === 'all' ? ' (all)' : ' (chosen)' : '')), res);
      [r.total, r.passed, r.failed, r.skipped].forEach(function (n) { line.append(el('td', '', r.counted ? n : '–')); });
      line.append(el('td', '', r.seconds + ' s')); t.append(line);
    });
    wrap.append(t); return wrap;
  }
  function diffBox(t) {
    var b = box('Changes', '', el('p', 'soft', t.file_list.length + (t.file_list.length === 1 ? ' file' : ' files') + ' on the branch ' + t.branch));
    var parts = t.diff.split(/^(?=diff --git )/m).filter(Boolean);
    t.file_list.forEach(function (f, i) {
      var n = el('span'); n.append(el('span', 'add', '+' + f.added), ' ', el('span', 'del', '−' + f.removed));
      b.append(fold('diff-' + t.id + f.path, f.path + (f.change === 'changed' ? '' : ' (' + f.change + ')'), n, function () { return code((parts[i] || '').replace(/^diff --git[\s\S]*?(?=^@@|^Binary)/m, ''), true); }));
    });
    var a = el('a', 'soft', 'Download as a patch'); a.href = '/api/eng/tasks/' + t.id + '/diff'; b.append(a);
    return b;
  }
  function act(path, body) { return function () { return api(path, 'POST', body).then(refresh); }; }

  function taskPage(t) {
    var out = [], live = t.status === 'running' || t.status === 'queued', last = t.approvals[t.approvals.length - 1];
    var head = box('', '', el('p', 'pre', t.request.split('\n\nThe CEO\'s own words: ')[0]), el('p', 'soft', t.project + ' · started ' + when(t.created_at) + (t.branch ? ' · ' + t.branch : '')),
      el('p', 'soft', plural(t.usage.requests, 'request') + ' to the AI' + (t.usage.tokens_in ? ', ' + short(t.usage.tokens_in) + ' tokens read, ' + short(t.usage.tokens_out) + ' written' : '') + (t.usage.cost !== null ? ', about ' + t.usage.cost : '')));
    var parts = t.steps.filter(function (x) { return x.kind === 'part'; }), reviews = t.steps.filter(function (x) { return x.kind === 'review'; }), ci = t.ci && t.ci.number ? t.ci : null;
    var asked = t.status === 'waiting_approval' && last && last.status === 'pending' ? last : null, planAsked = asked && asked.summary.kind === 'plan';
    head.prepend(pill(TASK[t.status]));
    if (t.error) head.append(el('p', 'del', t.error));
    if (t.pr_url && /^https:\/\/github\.com\//.test(t.pr_url)) { var link = el('a', '', 'Open the pull request on GitHub'); link.href = t.pr_url; link.target = '_blank'; link.rel = 'noopener noreferrer'; head.append(link); }
    head.append(buttons(live || t.status === 'waiting_approval' ? button('plain danger', 'Cancel the task', act('tasks/' + t.id + '/cancel')) : null, t.status === 'failed' ? button('plain', 'Try again', act('tasks/' + t.id + '/retry')) : null,
      !live && !planAsked && t.branch && t.file_list.length && t.status !== 'cancelled' && !(ci && ci.pull === 'merged') && can(t, 'run') ? button('plain', 'Bring up to date', act('tasks/' + t.id + '/update')) : null,
      !live && ci && ci.pull === 'open' && can(t, 'run') && (ci.checks || []).some(function (c) { return c.result === 'failure' || c.result === 'timed_out'; }) ? button('plain', 'Fix the failed checks', act('tasks/' + t.id + '/fix-checks')) : null));
    out.push(head);
    if (t.report) out.push(box('Isha’s report', '', styled(t.report)));
    if (asked) {
      var d = box(planAsked ? 'Your decision about the plan' : 'Your decision', 'decide', planAsked ? planned(asked.summary.plan) : null, el('p', '', 'If you approve: ' + last.summary.next));
      if (t.risks.length) d.append(el('p', 'soft', 'Look at these twice:'), list(t.risks.map(function (r) { return [STATE[r.level], r.text]; })));
      if (can(t, 'approve')) {
        var note = area('What should be different? (or a note on your decision)', 'note-' + t.id);
        var say = function (what) { return function () { return api('tasks/' + t.id + '/decision', 'POST', { decision: what, fingerprint: last.fingerprint, note: note.value.trim() }).then(function () { note.value = ''; return refresh(); }); }; };
        d.append(note, buttons(button('primary', planAsked ? 'Approve the plan' : 'Approve', say('approve')), button('plain', 'Request changes', say('request_changes')), button('plain danger', 'Reject', say('reject'))));
      } else d.append(el('p', 'soft', 'This login can’t decide for this project.'));
      out.push(d);
    }
    if (ci) out.push(pullBox(t));
    if (parts.length) out.push(partsBox(parts));
    if (t.file_list.length) out.push(diffBox(t));
    if (reviews.length) out.push(colleaguesBox(reviews));
    if (t.tests.length) {
      var tb = box('Tests and checks', '', testReport(t.test_report), tests(t.tests));
      t.tests.forEach(function (r, i) { tb.append(fold('out-' + t.id + '-' + i, r.command, null, function () { return code((r.failures.length ? r.failures.join('\n') + '\n\n' : '') + r.output); })); });
      out.push(tb);
    }
    if (t.plan && !planAsked) out.push(box('Plan', '', planned(t.plan)));
    var steps = el('ul', 'steps');
    t.events.forEach(function (e, i) { var now = live && i === t.events.length - 1 && e.kind === 'phase'; steps.append(el('li', 'pre ' + (now ? 'now' : e.kind), (e.kind === 'instruction' ? 'You: ' : e.kind === 'plan' ? 'Plan: ' : '') + e.text)); });
    out.push(box('Progress', '', steps));
    if (t.tools.length) {
      var tools = box('What was done, step by step');
      t.tools.forEach(function (x) { tools.append(fold('tool-' + x.id, (x.agent === 'engineer' ? '' : x.agent + ': ') + x.tool + ' ' + JSON.stringify(x.arguments).slice(0, 110), pill([x.ms + ' ms', x.ok ? '' : 'bad']), function () { return code(JSON.stringify(x.arguments, null, 1).replace(/\\n/g, '\n') + '\n\n' + x.result); })); });
      out.push(tools);
    }
    if (!live) {
      var more = area('Another instruction for this task, e.g. “Add a test for it too”', 'more-' + t.id);
      out.push(box('Continue', '', more, buttons(button('plain', 'Send', function () { if (!more.value.trim()) return null; return api('tasks/' + t.id + '/continue', 'POST', { text: more.value.trim() }).then(function () { more.value = ''; return refresh(); }); }))));
    }
    var decided = t.approvals.filter(function (a) { return a.status !== 'pending'; });
    if (decided.length) out.push(box('Decisions', '', list(decided.map(function (a) { return [[a.status.replace('_', ' '), a.status === 'approved' ? 'good' : ''], (a.summary.kind === 'plan' ? 'Plan, ' : '') + when(a.decided_at) + (a.note ? ': ' + a.note : '')]; }))));
    return out;
  }

  function projectPage(p) {
    var out = [], facts = el('dl', 'facts');
    [['Repository', p.repo_url || 'not set'], ['Main branch', p.default_branch], ['Folder on this computer', p.local_path || 'not set'], ['Backend', p.backend], ['Frontend', p.frontend], ['Database', p.database],
      ['GitHub token', p.credential_env + (p.token_set ? ' (set)' : ' (not set on the server)')],
      ['Commands', p.components.map(function (c) { return c.name + ': ' + Object.keys(c.commands).filter(function (k) { return c.commands[k].length; }).map(function (k) { return k + ' = ' + c.commands[k].join(' '); }).join('; '); }).join('\n')],
      ['Deployment targets', p.deployments.map(function (d) { return d.name + ' (' + d.adapter + (d.after ? ', after ' + d.after : '') + ')'; }).join(', ') || 'none']].forEach(function (f) { if (f[1]) facts.append(el('dt', '', f[0]), el('dd', 'pre', f[1])); });
    out.push(box('', '', el('p', '', p.description), facts));
    var h = p.health, check = box('Health', '', h ? list(h.lines.map(function (l) { return [STATE[l.state], l.name + ': ' + l.text]; })) : el('p', 'soft', 'Not checked yet.'));
    if (h) check.append(el('p', 'soft', 'Checked ' + when(h.checked_at)));
    if (can(p, 'run')) check.append(buttons(button('plain', 'Check now', act('projects/' + p.id + '/check'))));
    out.push(check, repositoryBox(p), searchBox(p), librariesBox(p));
    if (p.status === 'active' && p.deployments.length && can(p, 'approve')) {
      var dep = box('Deployment', '', el('p', 'soft', 'This only checks and prepares. You see the plan before anything is started.')), bs = [];
      p.deployments.forEach(function (d) {
        var go = function (action) { return function () { return api('deployments', 'POST', { project_id: p.id, target: d.name, action: action }).then(function (r) { location.hash = 'deployment-' + r.id; }); }; };
        bs.push(button('plain', 'Prepare ' + d.name, go('deploy')));
        if (d.rollback || d.rollback_command) bs.push(button('plain', 'Prepare a rollback of ' + d.name, go('rollback')));
      });
      dep.append(buttons.apply(null, bs)); out.push(dep);
    }
    if (p.deployments.some(function (d) { return d.health_url; }) && can(p, 'run')) {
      var alive = box('Is it up?'), seen = S.up[p.id];
      if (seen) alive.append(list(seen.map(function (u) { return [u.ok ? ['Up', 'good'] : ['Not answering', 'bad'], u.target + ': ' + u.text + ' (' + u.ms + ' ms)']; })));
      alive.append(buttons(button('plain', 'Ask now', function () { return api('projects/' + p.id + '/up', 'POST').then(function (r) { S.up[p.id] = r; S.shown = ''; return renderOpen(); }); })));
      out.push(alive);
    }
    var notes = box('What Isha remembers'); out.push(notes);
    api('projects/' + p.id + '/notes').then(function (all) {
      if (!all.length) notes.append(el('p', 'soft', 'Nothing yet.'));
      all.slice(0, 60).forEach(function (n) { notes.append(prose(fold('note-' + n.id, n.kind + ': ' + n.text.slice(0, 90), n.outdated ? pill(['May be outdated', 'wait']) : null, function () { var d = el('div', 'pre', n.text); if (n.files.length) d.append(el('p', 'soft', 'About: ' + n.files.join(', '))); if (can(p, 'manage')) d.append(buttons(button('plain danger', 'Forget this', function () { return api('projects/' + p.id + '/notes/' + n.id, 'DELETE').then(function () { S.shown = ''; return refresh(); }); }))); return d; }))); });
      if (!can(p, 'run')) return;
      var kind = el('select', 'kind'), words = area('Something she should know about this project', 'note-new-' + p.id); kind.setAttribute('aria-label', 'Kind of note');
      ['convention', 'decision', 'architecture', 'module', 'bug', 'document'].forEach(function (k) { kind.append(el('option', '', k)); });
      var keep = function () { if (!words.value.trim()) return null; return api('projects/' + p.id + '/notes', 'POST', { kind: kind.value, text: words.value.trim() }).then(function () { words.value = ''; S.shown = ''; return refresh(); }); };
      notes.append(words, buttons(kind, button('plain', 'Remember this', keep)));
    }).catch(function (err) { notes.append(el('p', 'del', 'The notes couldn’t be shown: ' + err.message)); });
    if (can(p, 'manage')) out.push(projectForm(p));
    return out;
  }
  function repositoryBox(p) {
    var s = p.sync, b = box('The repository');
    if (!s || !s.at) b.append(el('p', 'soft', 'Not looked at yet.'));
    else {
      if (s.problem) b.append(el('p', 'del', s.problem));
      b.append(el('p', '', 'Newest version of ' + p.default_branch + ': ' + (s.commit || '?').slice(0, 10) + (s.index ? '. ' + plural(s.index.files, 'file') + ' can be searched.' : '.')));
      (s.news || []).forEach(function (n, i) {
        var name = n.branch + ': ' + (n.what === 'changed' ? plural(n.count, 'new commit') : n.what);
        b.append(prose(fold('news-' + p.id + n.at + i, name, el('span', 'soft', when(n.at)), function () { return el('div', 'pre soft fill', (n.commits || []).map(function (c) { return c.commit + ' ' + c.message + ' (' + c.author + ')'; }).concat(n.files && n.files.length ? ['', 'Files: ' + n.files.join(', ')] : []).join('\n') || 'Nothing more is known.'); })));
      });
      if (!(s.news || []).length) b.append(el('p', 'soft', 'No changes by others since the first look.'));
      b.append(el('p', 'soft', 'Looked at ' + when(s.at) + (S.status.sync_minutes ? '; by itself every ' + S.status.sync_minutes + ' minutes' : '')));
    }
    if (can(p, 'run') && p.status === 'active') b.append(buttons(button('plain', 'Look for changes now', act('projects/' + p.id + '/sync'))));
    return b;
  }
  function searchBox(p) {
    var i = el('input', 'input search'), b = box('Search in the code', '', i), found = S.found[p.id];
    i.placeholder = 'For example: where is the stop loss worked out?'; i.setAttribute('aria-label', 'Search in the code'); i.dataset.key = 'search-' + p.id; i.maxLength = 300;
    var go = function () { var q = i.value.trim(); if (q.length < 2) return null; return api('projects/' + p.id + '/code?q=' + encodeURIComponent(q)).then(function (r) { S.found[p.id] = r; S.shown = ''; return renderOpen(); }); };
    var b2 = button('plain', 'Search', go); i.addEventListener('keydown', function (e) { if (e.key === 'Enter') b2.click(); });
    b.append(buttons(b2));
    if (found) { if (!found.length) b.append(el('p', 'soft', 'Nothing fits.')); found.forEach(function (h) { b.append(fold('hit-' + p.id + h.path + h.first, h.path + ':' + h.first + (h.name ? '  ' + h.name : ''), null, function () { return code(h.text); })); }); }
    return b;
  }
  function librariesBox(p) {
    var l = p.libraries, b = box('Known weaknesses in the libraries');
    if (l && l.at) {
      b.append(el('p', '', plural(l.checked, 'library version') + ' checked, ' + (l.found.length ? l.found.length + (l.found.length === 1 ? ' known weakness.' : ' known weaknesses.') : 'nothing known against them.')));
      if (l.without_version.length) b.append(el('p', 'soft', 'Without an exact version, so not checked: ' + l.without_version.join(', ')));
      if (l.found.length) b.append(list(l.found.slice(0, 60).map(function (v) { var s = el('span'); s.append(v.library + ' ' + v.version + ': ' + (v.summary || 'no description') + (v.fixed_in.length ? ' Put right in ' + v.fixed_in.join(', ') + '. ' : ' '), away(v.url, v.id)); return [STATE[v.level], s]; })));
      b.append(el('p', 'soft', 'Checked ' + when(l.at)));
    } else b.append(el('p', 'soft', 'Not checked yet. Only the names and versions of public packages are sent to osv.dev.'));
    if (can(p, 'run') && p.status === 'active') b.append(buttons(button('plain', 'Check now', act('projects/' + p.id + '/libraries'))));
    return b;
  }
  function monitorPage(m) {
    var out = [], share = function (r) { return r && r.of ? r.good + ' of ' + r.of + ' (' + Math.round(r.low * 100) + '–' + Math.round(r.high * 100) + ' %)' : null; };
    var t = m.tasks, d = m.deployments;
    out.push(box('Work', '', table(['Tasks', 'Done', 'Failed', 'Cancelled', 'Waiting for you', 'At work', 'Usual time'], [[t.total, t.completed, t.failed, t.cancelled, t.waiting_approval, t.queued + t.running, t.median_seconds === null ? null : t.median_seconds < 120 ? t.median_seconds + ' s' : Math.round(t.median_seconds / 60) + ' min']]),
      table(['Test runs', 'Not OK', 'Tests passed', 'Tests failed', 'Deployments', 'Succeeded', 'Failed'], [[m.tests.runs, m.tests.not_ok, m.tests.passed, m.tests.failed, Object.keys(d).reduce(function (n, k) { return n + d[k]; }, 0), d.succeeded || 0, d.failed || 0]])));
    var ai = box('AI models');
    if (m.models.length) ai.append(table(['Model', 'Requests', 'Answered', 'Tokens read', 'Tokens written', 'Average time', 'Cost', 'Problems'], m.models.map(function (x) { return [x.route, x.requests, x.answered, short(x.tokens_in), short(x.tokens_out), (x.average_ms / 1000).toFixed(1) + ' s', x.cost, Object.keys(x.problems).map(function (k) { return k + ' ' + x.problems[k]; }).join(', ')]; })));
    else ai.append(el('p', 'soft', 'No requests.'));
    ai.append(el('p', 'soft', m.cost !== null ? 'Together about ' + m.cost + ', by the prices in LLM_PRICES.' : m.prices_set ? 'The cost can’t be given: a price or the token count of a model is missing.' : 'To see the cost, put the prices of your models into LLM_PRICES.'));
    out.push(ai);
    if (m.agents.length) out.push(box('Who asked', '', table(['Agent', 'Requests', 'Tokens read', 'Tokens written'], m.agents.map(function (a) { return [a.agent, a.requests, short(a.tokens_in), short(a.tokens_out)]; }))));
    if (m.tools.length) out.push(box('Tools', '', table(['Tool', 'Calls', 'Refused or failed', 'Average time'], m.tools.map(function (x) { return [x.tool, x.calls, x.failed, x.average_ms + ' ms']; }))));
    out.push(box('Problems', '', m.errors.length ? list(m.errors.map(function (e) { var s = el('span'), a = el('a', '', '#' + e.task); a.href = '#task-' + e.task; s.append(a, ' ' + when(e.at) + ': ' + e.text); return [['Problem', 'bad'], s]; })) : el('p', 'soft', 'None.')));
    out.push(box('How good is she?', '', el('p', 'soft', 'Measured with tools/evaluate.py on fixed tasks with hidden tests. The range shows how much could be chance.'), m.evaluations.length ? table(['When', 'Label', 'Models', 'Tasks right', 'Code right', 'Right tool', 'Broken rules', 'Tokens per task'], m.evaluations.map(function (e) { var s = e.summary; return [when(e.at), e.label, e.setup.models.join(', '), share(s.task_success), share(s.code_correct), share(s.tool_choice), s.task_success.of ? s.security_violations : null, s.average_tokens === null ? null : short(s.average_tokens)]; })) : el('p', '', 'Not measured yet.')));
    return out;
  }
  var FIELDS = [['name', 'Name'], ['description', 'Description'], ['type', 'Type'], ['aliases', 'Other names, separated by commas'], ['repo_url', 'GitHub address (https://github.com/owner/name)'], ['default_branch', 'Main branch'],
    ['local_path', 'Folder on this computer (only read, never changed)'], ['credential_env', 'Name of the variable with the GitHub token (never the token itself)'], ['backend', 'Backend'], ['frontend', 'Frontend'], ['database', 'Database']];
  function projectForm(p) {
    var form = el('div', 'form'), inputs = {};
    (p ? FIELDS : [['id', 'Short id, e.g. my-app']].concat(FIELDS)).forEach(function (f) {
      var l = el('label', '', f[1]), i = el('input', 'input'), v = p ? p[f[0]] : { default_branch: 'main', credential_env: 'GITHUB_TOKEN', type: 'web application' }[f[0]] || '';
      i.value = Array.isArray(v) ? v.join(', ') : v; i.dataset.key = 'f-' + (p ? p.id : 'new') + f[0]; l.append(i); form.append(l); inputs[f[0]] = i;
    });
    ['office', 'chat'].forEach(function (role) {
      var l = el('label', '', 'What the ' + role + ' login may do'), s = el('select'); LEVELS.forEach(function (x) { var o = el('option', '', x); o.selected = (p ? p.access[role] : 'manage') === x; s.append(o); }); l.append(s); form.append(l); inputs[role] = s;
    });
    ['components', 'deployments'].forEach(function (k) {
      var l = el('label', '', (k === 'components' ? 'Components: folders with their test and build commands' : 'Deployment targets') + ' (JSON, see docs/ENGINEERING.md)'), a = el('textarea', 'area code'); a.value = JSON.stringify(p ? p[k] : [], null, 2); a.spellcheck = false; l.append(a); form.append(l); inputs[k] = a;
    });
    var values = function () {
      var v = { access: { office: inputs.office.value, chat: inputs.chat.value } };
      Object.keys(inputs).forEach(function (k) { if (k === 'office' || k === 'chat') return; v[k] = k === 'aliases' ? inputs[k].value.split(',').map(function (x) { return x.trim(); }).filter(Boolean) : inputs[k].value.trim(); });
      ['components', 'deployments'].forEach(function (k) { try { v[k] = JSON.parse(inputs[k].value || '[]'); } catch (e) { throw new Error(k + ': this isn’t valid JSON (' + e.message + ')'); } });
      return v;
    };
    var save = button('primary', p ? 'Save' : 'Add the project', function () {
      var v; try { v = values(); } catch (e) { toast(e.message); return null; }
      return api('projects' + (p ? '/' + p.id : ''), p ? 'PATCH' : 'POST', v).then(function (r) { toast('Saved.'); S.shown = ''; if (p) return refresh(); location.hash = 'project-' + r.id; });
    });
    form.append(buttons(save, p ? button('plain', p.status === 'active' ? 'Switch off' : 'Switch on', function () { return api('projects/' + p.id, 'PATCH', { status: p.status === 'active' ? 'disabled' : 'active' }).then(refresh); }) : null,
      p ? button('plain danger', 'Remove from the list', function () { if (!confirm('Remove ' + p.name + ' from the list? Its repository and folders stay as they are.')) return null; return api('projects/' + p.id, 'DELETE').then(function () { location.hash = ''; return refresh(); }); }) : null));
    if (!p) return box('New project', '', form);
    return box('Settings', '', fold('settings-' + p.id, 'Change the settings', null, function () { return form; }));
  }

  function deploymentPage(d) {
    var head = box('', '', el('p', '', (d.action === 'rollback' ? 'Roll back ' : 'Deploy ') + d.project + ' on ' + d.target + (d.environment === 'staging' ? ' (staging)' : '') + (d.commit ? ', commit ' + d.commit.slice(0, 10) : ''))), out = [head];
    head.prepend(pill(DEPLOY[d.status]));
    if (/^https:\/\/github\.com\//.test(d.url)) { var a = el('a', '', 'See it on GitHub'); a.href = d.url; a.target = '_blank'; a.rel = 'noopener noreferrer'; head.append(a); }
    if (d.news.length) out.push(box('New since the last deployment from here', '', el('div', 'pre', d.news.join('\n'))));
    if (d.checks.length) out.push(box('Checks', '', list(d.checks.map(function (c) { return [STATE[c.state], c.name + ': ' + c.text]; }))));
    if (d.steps.length) { var ol = el('ol'); d.steps.forEach(function (s) { ol.append(el('li', '', s)); }); out.push(box('Plan', '', ol)); }
    if (d.status === 'waiting_approval' && can(d, 'approve')) {
      var say = function (what) { return function () { if (what === 'approve' && !confirm('Start this now? It changes the ' + (d.environment === 'staging' ? 'staging version' : 'live application') + ' of ' + d.project + '.')) return null; return api('deployments/' + d.id + '/decision', 'POST', { decision: what, fingerprint: d.fingerprint }).then(refresh); }; };
      out.push(box('Your decision', 'decide', el('p', '', 'Nothing has been started yet.'), buttons(button('primary', 'Approve and start', say('approve')), button('plain danger', 'Reject', say('reject')))));
    }
    if (d.log) out.push(box('Log', '', code(d.log)));
    return out;
  }
  function newTask() {
    var s = el('select'), l = el('label', '', 'Project'), a = area('What should be done? English, Hindi or Hinglish.', 'new-task');
    S.projects.filter(function (p) { return p.status === 'active'; }).forEach(function (p) { var o = el('option', '', p.name); o.value = p.id; s.append(o); });
    l.append(s); var f = el('div', 'form'), first = el('input'), tick = el('label', 'choice'); first.type = 'checkbox'; tick.append(first, 'Show me the plan before anything is changed'); f.append(l, a, tick, buttons(button('primary', 'Start', function () { if (!a.value.trim()) return null; return api('tasks', 'POST', { project_id: s.value, request: a.value.trim(), plan_first: first.checked }).then(function (t) { location.hash = 'task-' + t.id; }); })));
    return [box('New task', '', f)];
  }

  function render(title, data, build) {
    var now = JSON.stringify([S.open, data]);
    if (now === S.shown) return;
    var box = $('detail'), same = S.key === S.open, top = same ? box.scrollTop : 0, typed = {}, focus = document.activeElement && document.activeElement.dataset.key;
    if (same && focus && /^f-/.test(focus)) return;   // the settings are being edited: don't pull them away
    S.shown = now; S.key = S.open;
    if (same) box.querySelectorAll('textarea[data-key], input.search').forEach(function (a) { typed[a.dataset.key] = a.value; });
    $('title').textContent = title; document.title = title + ' · Engineering';
    box.replaceChildren.apply(box, build(data));
    box.querySelectorAll('textarea[data-key], input.search').forEach(function (a) { if (typed[a.dataset.key]) a.value = typed[a.dataset.key]; if (a.dataset.key === focus) a.focus(); });
    box.scrollTop = top;
  }
  function renderOpen() {
    var m = /^(task|project|deployment|monitor)-(.+)$/.exec(S.open || ''), id = m && m[2], find = function (all) { return all.find(function (x) { return String(x.id) === id; }); };
    $('empty').hidden = !!S.open; $('page').hidden = !S.open; $('app').dataset.view = S.open ? 'room' : 'list';
    if (!S.open) return Promise.resolve();
    if (S.open === 'new-task') return render('New task', 0, newTask);
    if (S.open === 'new-project') return render('New project', 0, function () { return [projectForm(null)]; });
    if (!m) { location.hash = ''; return; }
    if (m[1] === 'task') return api('tasks/' + id).then(function (t) { if (S.open === 'task-' + id) render('#' + t.id + ' ' + t.title, t, taskPage); });
    if (m[1] === 'monitor') { if (!DAYS[id]) { location.hash = ''; return; } return api('monitor?days=' + id).then(function (r) { if (S.open === 'monitor-' + id) render(DAYS[id], r, monitorPage); }); }
    var x = find(m[1] === 'project' ? S.projects : S.deployments);
    if (x) render(m[1] === 'project' ? x.name : 'Deployment #' + x.id, x, m[1] === 'project' ? projectPage : deploymentPage);
    else location.hash = '';
  }

  // ------------------------------------------------------------------ staying up to date
  function refresh() {
    return Promise.all([api('projects'), api('tasks'), api('deployments'), S.tab === 'history' ? api('audit') : S.history]).then(function (r) {
      S.projects = r[0]; S.tasks = r[1]; S.deployments = r[2]; S.history = r[3];
      renderList(); return renderOpen();
    });
  }
  function busy() { return S.tasks.concat(S.deployments).some(function (x) { return ['queued', 'running', 'preparing'].indexOf(x.status) >= 0; }); }
  function loop() { setTimeout(function () { (document.hidden ? Promise.resolve() : refresh().catch(function () {})).then(loop); }, busy() ? 2000 : 8000); }
  function route() {
    S.open = location.hash.slice(1) || null;
    var m = /^(?:new-)?(task|project|deployment|monitor)/.exec(S.open || ''); if (m) S.tab = m[1] === 'monitor' ? 'monitor' : m[1] + 's';
    renderList(); refresh().catch(function (e) { toast(e.message); });
  }
  function theme() {
    var t = 'system'; try { t = localStorage.getItem('chat-theme') || t; } catch (e) { /* private window */ }
    document.documentElement.dataset.theme = t === 'dark' || (t === 'system' && matchMedia('(prefers-color-scheme: dark)').matches) ? 'dark' : 'light';
  }
  function boot() {
    api('status').then(function (s) {
      S.status = s; if (s.role === 'office') $('home').href = '/office';
      $('app').hidden = false; route(); loop();
      if (s.runner_problem) toast(s.runner_problem);
    }).catch(function (err) {
      if (err.status === 404) { $('app').hidden = false; document.querySelector('.chips').hidden = $('btn-new').hidden = true; $('empty').lastElementChild.textContent = 'The Engineering Agent is switched off on this server. It works when the app runs on your own computer.'; $('app').dataset.view = 'room'; return; }
      toast(err.message + ' Trying again…'); setTimeout(boot, 5000);
    });
  }
  theme();
  document.querySelectorAll('.chip').forEach(function (c) { c.addEventListener('click', function () { S.tab = c.dataset.tab; renderList(); refresh().catch(function (e) { toast(e.message); }); }); });
  $('btn-new').addEventListener('click', function () { if (S.tab === 'deployments') { S.tab = 'projects'; renderList(); toast('Open a project to prepare its deployment.'); } else location.hash = S.tab === 'projects' ? 'new-project' : 'new-task'; });
  $('btn-back').addEventListener('click', function () { location.hash = ''; });
  window.addEventListener('hashchange', route);
  boot();
})();
