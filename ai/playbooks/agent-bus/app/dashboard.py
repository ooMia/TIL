"""Single-file HTML dashboard served at GET /.

No external CDN, no build step. The HTML shell contains no data: the user enters a
bearer token which is kept only in sessionStorage, and all thread/message content is
rendered with DOM textContent (never innerHTML) to block XSS.
"""
from __future__ import annotations

_TEMPLATE = r"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>agent-bus · bus.example.com</title>
<style nonce="__NONCE__">
:root {
  --bg: #0f1115; --panel: #171a21; --panel-2: #1d212b; --line: #2a3040;
  --text: #e6e9ef; --muted: #8b93a7; --accent: #4f8cff;
  --warn: #ffb020; --warn-bg: #3a2b08; --ok: #34c77b; --danger: #ff5d5d;
  --badge-bg: #242a38;
}
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body { background: var(--bg); color: var(--text); font: 14px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", "Apple SD Gothic Neo", "Noto Sans KR", sans-serif; }
header { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between; padding: 14px 18px; border-bottom: 1px solid var(--line); background: var(--panel); }
h1 { font-size: 16px; margin: 0; letter-spacing: 0.02em; }
h1 small { color: var(--muted); font-weight: 400; margin-left: 8px; }
#token-form { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
input[type="password"], input[type="url"], select, textarea, button { font: inherit; color: var(--text); background: var(--panel-2); border: 1px solid var(--line); border-radius: 6px; padding: 6px 9px; }
button { cursor: pointer; }
button:hover { border-color: var(--accent); }
button.primary { background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 600; }
main { display: grid; grid-template-columns: minmax(280px, 380px) 1fr; gap: 14px; padding: 14px 18px; align-items: start; }
@media (max-width: 820px) { main { grid-template-columns: 1fr; } }
.panel { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 12px; min-width: 0; }
.panel-title { display: flex; align-items: center; gap: 8px; justify-content: space-between; margin: 0 0 10px; }
.panel-title h2 { font-size: 13px; margin: 0; color: var(--muted); font-weight: 600; text-transform: uppercase; letter-spacing: 0.06em; }
.status { font-size: 12px; color: var(--muted); }
.status.online { color: var(--ok); }
.status.offline { color: var(--danger); }
.status.connecting { color: var(--warn); }
#flash { min-height: 1.2em; font-size: 12px; color: var(--danger); padding: 0 18px; }
#threads { display: flex; flex-direction: column; gap: 8px; max-height: 70vh; overflow-y: auto; }
.thread-card { border: 1px solid var(--line); border-radius: 8px; padding: 10px; background: var(--panel-2); cursor: pointer; }
.thread-card:hover { border-color: var(--accent); }
.thread-card.selected { outline: 2px solid var(--accent); outline-offset: -1px; }
.thread-card.waiting-owner { border-color: var(--warn); background: var(--warn-bg); box-shadow: inset 4px 0 0 var(--warn); }
.thread-title { font-weight: 600; margin-bottom: 4px; overflow-wrap: anywhere; }
.thread-meta { font-size: 12px; color: var(--muted); display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.badge { display: inline-block; padding: 1px 7px; border-radius: 999px; font-size: 11px; font-weight: 600; background: var(--badge-bg); color: var(--text); white-space: nowrap; }
.badge.waiting_owner { background: var(--warn); color: #1a1300; }
.badge.open { background: #1d3557; color: #bcd6ff; }
.badge.ready { background: #0f3d2e; color: #9ee7c4; }
.badge.closed { background: #2c2f36; color: #9aa1ae; }
.empty { color: var(--muted); font-size: 13px; padding: 8px 0; }
#detail { min-height: 200px; }
#detail-title { font-size: 16px; font-weight: 600; overflow-wrap: anywhere; }
.meta-grid { display: grid; grid-template-columns: max-content 1fr; gap: 2px 10px; margin: 8px 0 12px; font-size: 12px; color: var(--muted); }
.meta-grid dd { margin: 0; color: var(--text); overflow-wrap: anywhere; }
#messages { display: flex; flex-direction: column; gap: 8px; max-height: 52vh; overflow-y: auto; }
.message { border: 1px solid var(--line); border-radius: 8px; padding: 9px 10px; background: var(--panel-2); }
.message-head { font-size: 12px; color: var(--muted); display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 4px; }
.message-body { white-space: pre-wrap; overflow-wrap: anywhere; }
.kind-handoff { color: #8fb6ff; }
.kind-action_owner { color: var(--warn); font-weight: 600; }
.kind-status { color: #c3c9d6; }
.kind-blocked { color: var(--danger); font-weight: 600; }
.kind-done { color: var(--ok); font-weight: 600; }
.kind-decision { color: #d7a6ff; font-weight: 600; }
.badge.by-owner { background: var(--ok); color: #06210f; }
.badge.relayed { background: var(--badge-bg); color: var(--warn); }
.message-source { font-size: 12px; color: var(--muted); overflow-wrap: anywhere; margin-top: 4px; }
#post-source { width: 100%; }
.row { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
#status-row { margin-bottom: 10px; }
#post-form { display: flex; flex-direction: column; gap: 6px; margin-top: 12px; border-top: 1px solid var(--line); padding-top: 10px; }
textarea#post-body { width: 100%; min-height: 64px; resize: vertical; }
.note { color: var(--muted); font-size: 12px; }
</style>
</head>
<body>
<header>
  <h1>🛰️ agent-bus <small>bus.example.com</small></h1>
  <form id="token-form" autocomplete="off">
    <input id="token-input" type="password" placeholder="Bearer 토큰" aria-label="Bearer 토큰" autocomplete="off" spellcheck="false">
    <button type="submit" class="primary">연결</button>
    <button type="button" id="clear-token">토큰 지우기</button>
    <span id="conn-status" class="status">연결 안 됨</span>
  </form>
</header>
<div id="flash" role="status" aria-live="polite"></div>
<main>
  <section class="panel" aria-labelledby="threads-heading">
    <div class="panel-title">
      <h2 id="threads-heading">스레드</h2>
      <div class="row">
        <select id="filter" aria-label="상태 필터">
          <option value="">전체</option>
          <option value="waiting_owner">확인 대기(owner)</option>
          <option value="open">open</option>
          <option value="ready">ready</option>
          <option value="closed">closed</option>
        </select>
        <button type="button" id="refresh">새로고침</button>
      </div>
    </div>
    <div id="threads"><div class="empty">토큰을 입력하면 스레드 목록이 표시됩니다.</div></div>
  </section>
  <section class="panel" aria-labelledby="detail-heading">
    <div class="panel-title"><h2 id="detail-heading">스레드 상세</h2></div>
    <div id="detail">
      <div id="detail-empty" class="empty">스레드를 선택하세요.</div>
      <div id="detail-body" hidden>
        <div id="detail-title"></div>
        <dl class="meta-grid" id="detail-meta"></dl>
        <div id="status-row" class="row">
          <label for="status-select" class="note">상태 변경</label>
          <select id="status-select">
            <option value="open">open</option>
            <option value="waiting_owner">waiting_owner</option>
            <option value="ready">ready</option>
            <option value="closed">closed</option>
          </select>
          <button type="button" id="status-apply">적용</button>
        </div>
        <div id="messages"></div>
        <form id="post-form" autocomplete="off">
          <div class="row">
            <select id="post-kind" aria-label="메시지 종류">
              <option value="status">status</option>
              <option value="handoff">handoff</option>
              <option value="action_owner">action_owner</option>
              <option value="done">done</option>
              <option value="blocked">blocked</option>
              <option value="decision">decision</option>
            </select>
            <span class="note">메시지 추가</span>
          </div>
          <input id="post-source" type="url" maxlength="512" placeholder="원문 링크 (https, decision은 필수)" aria-label="원문 링크" spellcheck="false">
          <textarea id="post-body" placeholder="메시지 본문" aria-label="메시지 본문"></textarea>
          <div class="row"><button type="submit" class="primary" id="post-submit">보내기</button></div>
        </form>
      </div>
    </div>
  </section>
</main>
<script nonce="__NONCE__">
(function () {
  'use strict';

  var TOKEN_KEY = 'bus_token';
  var STATUS_LABELS = {
    open: 'open',
    waiting_owner: '사장님 확인 대기',
    ready: 'ready',
    closed: 'closed'
  };

  var state = {
    token: '',
    threads: [],
    selectedId: null,
    selectedThread: null,
    messages: [],
    lastEventId: 0,
    controller: null,
    retryTimer: null,
    refreshTimer: null,
    filter: ''
  };

  function byId(id) { return document.getElementById(id); }

  function make(tag, className, text) {
    var node = document.createElement(tag);
    if (className) { node.className = className; }
    if (text !== undefined && text !== null) { node.textContent = String(text); }
    return node;
  }

  function clear(node) {
    while (node.firstChild) { node.removeChild(node.firstChild); }
  }

  function flash(message) {
    byId('flash').textContent = message ? String(message) : '';
  }

  function setConn(text, cls) {
    var el = byId('conn-status');
    el.textContent = text;
    el.className = 'status' + (cls ? ' ' + cls : '');
  }

  function api(path, options) {
    var opts = options || {};
    var headers = { 'Authorization': 'Bearer ' + state.token };
    var init = { method: opts.method || 'GET', headers: headers, cache: 'no-store' };
    if (opts.body !== undefined) {
      headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(opts.body);
    }
    return fetch(path, init).then(function (res) {
      var ct = res.headers.get('content-type') || '';
      var reading = ct.indexOf('application/json') !== -1 ? res.json() : Promise.resolve(null);
      return reading.then(function (data) {
        if (!res.ok) {
          var detail = data && data.error ? data.error.message : ('HTTP ' + res.status);
          var err = new Error(detail + ' (' + res.status + ')');
          err.status = res.status;
          throw err;
        }
        return data;
      });
    });
  }

  function renderThreads() {
    var list = byId('threads');
    clear(list);
    if (!state.threads.length) {
      list.appendChild(make('div', 'empty', '스레드가 없습니다.'));
      return;
    }
    state.threads.forEach(function (thread) {
      var card = make('div', 'thread-card');
      if (thread.status === 'waiting_owner') { card.classList.add('waiting-owner'); }
      if (thread.id === state.selectedId) { card.classList.add('selected'); }
      card.appendChild(make('div', 'thread-title', thread.title));
      var meta = make('div', 'thread-meta');
      meta.appendChild(make('span', 'badge ' + thread.status, STATUS_LABELS[thread.status] || thread.status));
      if (thread.repo) { meta.appendChild(make('span', null, thread.repo)); }
      if (thread.external_ref) { meta.appendChild(make('span', null, thread.external_ref)); }
      meta.appendChild(make('span', null, thread.created_by));
      meta.appendChild(make('span', null, thread.updated_at));
      card.appendChild(meta);
      card.addEventListener('click', function () { selectThread(thread.id); });
      list.appendChild(card);
    });
  }

  function renderDetail() {
    var body = byId('detail-body');
    var empty = byId('detail-empty');
    var thread = state.selectedThread;
    if (!thread) {
      empty.hidden = false;
      body.hidden = true;
      clear(byId('messages'));
      return;
    }
    empty.hidden = true;
    body.hidden = false;
    byId('detail-title').textContent = thread.title;
    var meta = byId('detail-meta');
    clear(meta);
    function addMeta(label, value) {
      meta.appendChild(make('dt', null, label));
      meta.appendChild(make('dd', null, value));
    }
    addMeta('id', thread.id);
    addMeta('status', STATUS_LABELS[thread.status] || thread.status);
    addMeta('repo', thread.repo || '—');
    addMeta('external_ref', thread.external_ref || '—');
    addMeta('created_by', thread.created_by);
    addMeta('created_at', thread.created_at);
    addMeta('updated_at', thread.updated_at);
    byId('status-select').value = thread.status;

    var box = byId('messages');
    clear(box);
    if (!state.messages.length) {
      box.appendChild(make('div', 'empty', '메시지가 없습니다.'));
      return;
    }
    state.messages.forEach(function (message) {
      var item = make('div', 'message');
      var head = make('div', 'message-head');
      head.appendChild(make('span', 'badge kind-' + message.kind, message.kind));
      head.appendChild(make('span', null, message.author));
      if (message.by_owner === true) {
        head.appendChild(make('span', 'badge by-owner', '주인 작성'));
      } else if (message.kind === 'decision') {
        head.appendChild(make('span', 'badge relayed', '에이전트가 옮김'));
      }
      head.appendChild(make('span', null, message.created_at));
      if (message.idempotency_key) { head.appendChild(make('span', null, 'key:' + message.idempotency_key)); }
      item.appendChild(head);
      item.appendChild(make('div', 'message-body', message.body));
      if (message.source_url) { item.appendChild(make('div', 'message-source', '원문: ' + message.source_url)); }
      box.appendChild(item);
    });
    box.scrollTop = box.scrollHeight;
  }

  function refreshThreads() {
    if (!state.token) { return Promise.resolve(); }
    var q = state.filter
      ? ('?status=' + encodeURIComponent(state.filter) + '&limit=100')
      : '?limit=100';
    return api('/v1/threads' + q).then(function (data) {
      state.threads = data.threads || [];
      renderThreads();
      flash('');
    }).catch(function (err) {
      flash('스레드 목록 오류: ' + err.message);
    });
  }

  function selectThread(threadId) {
    state.selectedId = threadId;
    renderThreads();
    return api('/v1/threads/' + encodeURIComponent(threadId)).then(function (data) {
      state.selectedThread = data.thread;
      state.messages = data.messages || [];
      renderDetail();
      flash('');
    }).catch(function (err) {
      flash('스레드 상세 오류: ' + err.message);
    });
  }

  function refreshSelected() {
    if (state.selectedId) { return selectThread(state.selectedId); }
    return Promise.resolve();
  }

  function scheduleRefresh() {
    if (state.refreshTimer) { return; }
    state.refreshTimer = setTimeout(function () {
      state.refreshTimer = null;
      refreshThreads();
      refreshSelected();
    }, 250);
  }

  function handleFrame(frame) {
    var lines = frame.split('\n');
    var eventType = 'message';
    var eventId = null;
    var dataLines = [];
    for (var i = 0; i < lines.length; i++) {
      var line = lines[i];
      if (!line || line.charAt(0) === ':') { continue; }
      var sep = line.indexOf(':');
      var field = sep === -1 ? line : line.slice(0, sep);
      var value = sep === -1 ? '' : line.slice(sep + 1);
      if (value.charAt(0) === ' ') { value = value.slice(1); }
      if (field === 'event') { eventType = value; }
      else if (field === 'id') { eventId = value; }
      else if (field === 'data') { dataLines.push(value); }
    }
    if (eventId !== null && /^\d+$/.test(eventId)) {
      var parsedId = parseInt(eventId, 10);
      if (parsedId > state.lastEventId) { state.lastEventId = parsedId; }
    }
    if (eventType === 'bus_event' && dataLines.length) {
      try {
        var event = JSON.parse(dataLines.join('\n'));
        if (event && typeof event.id === 'number' && event.id > state.lastEventId) {
          state.lastEventId = event.id;
        }
        scheduleRefresh();
      } catch (err) { /* ignore malformed frame */ }
    }
  }

  function stopStream() {
    if (state.retryTimer) { clearTimeout(state.retryTimer); state.retryTimer = null; }
    if (state.controller) {
      try { state.controller.abort(); } catch (err) { /* noop */ }
      state.controller = null;
    }
  }

  function startStream() {
    stopStream();
    if (!state.token) { setConn('연결 안 됨', ''); return; }
    setConn('실시간 연결 중…', 'connecting');
    var controller = new AbortController();
    state.controller = controller;
    var url = '/v1/stream?since_id=' + encodeURIComponent(String(state.lastEventId));
    fetch(url, {
      headers: { 'Authorization': 'Bearer ' + state.token, 'Accept': 'text/event-stream' },
      cache: 'no-store',
      signal: controller.signal
    }).then(function (res) {
      if (res.status === 401 || res.status === 403) {
        var authErr = new Error('auth');
        authErr.authFailed = true;
        throw authErr;
      }
      if (!res.ok || !res.body) {
        throw new Error('stream HTTP ' + res.status);
      }
      setConn('실시간 연결됨', 'online');
      var reader = res.body.getReader();
      var decoder = new TextDecoder('utf-8');
      var buffer = '';
      function pump() {
        return reader.read().then(function (chunk) {
          if (chunk.done) { throw new Error('stream closed'); }
          buffer += decoder.decode(chunk.value, { stream: true });
          var index = buffer.indexOf('\n\n');
          while (index !== -1) {
            handleFrame(buffer.slice(0, index));
            buffer = buffer.slice(index + 2);
            index = buffer.indexOf('\n\n');
          }
          return pump();
        });
      }
      return pump();
    }).catch(function (err) {
      if (controller.signal.aborted) { return; }
      if (state.controller === controller) {
        state.controller = null;
        if (err && err.authFailed) {
          setConn('인증 실패 · 토큰을 확인하세요', 'offline');
          return;
        }
        setConn('연결 끊김 · 5초 후 재연결', 'offline');
        state.retryTimer = setTimeout(function () {
          state.retryTimer = null;
          startStream();
        }, 5000);
      }
    });
  }

  function connect(token) {
    state.token = (token || '').trim();
    if (state.token) {
      sessionStorage.setItem(TOKEN_KEY, state.token);
    } else {
      sessionStorage.removeItem(TOKEN_KEY);
    }
    stopStream();
    flash('');
    if (!state.token) {
      state.threads = [];
      state.selectedId = null;
      state.selectedThread = null;
      state.messages = [];
      state.lastEventId = 0;
      renderThreads();
      renderDetail();
      setConn('연결 안 됨', '');
      return;
    }
    state.lastEventId = 0;
    refreshThreads().then(function () { startStream(); });
  }

  byId('token-form').addEventListener('submit', function (ev) {
    ev.preventDefault();
    connect(byId('token-input').value);
  });

  byId('clear-token').addEventListener('click', function () {
    byId('token-input').value = '';
    connect('');
  });

  byId('filter').addEventListener('change', function () {
    state.filter = byId('filter').value;
    refreshThreads();
  });

  byId('refresh').addEventListener('click', function () {
    refreshThreads();
    refreshSelected();
  });

  byId('status-apply').addEventListener('click', function () {
    if (!state.selectedThread) { return; }
    var next = byId('status-select').value;
    api('/v1/threads/' + encodeURIComponent(state.selectedThread.id), {
      method: 'PATCH',
      body: { status: next }
    }).then(function () {
      return refreshThreads();
    }).then(refreshSelected).catch(function (err) {
      flash('상태 변경 오류: ' + err.message);
    });
  });

  byId('post-form').addEventListener('submit', function (ev) {
    ev.preventDefault();
    if (!state.selectedThread) { return; }
    var text = byId('post-body').value;
    if (!text.trim()) { flash('메시지 본문을 입력하세요.'); return; }
    var payload = { kind: byId('post-kind').value, body: text };
    var source = byId('post-source').value.trim();
    if (source) { payload.source_url = source; }
    if (payload.kind === 'decision' && !source) { flash('decision에는 원문 링크가 필요합니다.'); return; }
    api('/v1/threads/' + encodeURIComponent(state.selectedThread.id) + '/messages', {
      method: 'POST',
      body: payload
    }).then(function () {
      byId('post-body').value = '';
      byId('post-source').value = '';
      flash('');
      scheduleRefresh();
    }).catch(function (err) {
      flash('메시지 전송 오류: ' + err.message);
    });
  });

  var saved = '';
  try { saved = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (err) { saved = ''; }
  if (saved) {
    byId('token-input').value = saved;
    connect(saved);
  }
})();
</script>
</body>
</html>
"""


def render_dashboard(nonce: str) -> str:
    """Return the dashboard HTML with the CSP nonce substituted."""
    if not nonce or '"' in nonce or "<" in nonce:
        raise ValueError("invalid CSP nonce")
    return _TEMPLATE.replace("__NONCE__", nonce)
