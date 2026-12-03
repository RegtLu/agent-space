// Direct chat live transparency, session reuse, queue, cancel, and XSS safety UI tests.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');

const source = fs.readFileSync(path.join(__dirname, '../static/app.js'), 'utf8');
const start = source.indexOf('/* Direct conversations and scoped API credentials.');
const end = source.indexOf('async function renderAccessTokens()', start);
assert.ok(start > 0 && end > start, 'direct chat block not found');

const context = {
  Date, Number, Array, Object, Map, JSON, Math, String, Boolean,
  me: { id: 'u1', username: 'u1' },
  route: 'chat',
  sessionStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
  esc: x => String(x).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;'),
  icon: name => `[${name}]`,
  setTimeout, clearTimeout, setInterval, clearInterval,
};
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);

// 1. Live transparency card renders activity, steps, preview, elapsed timer, session badge, and cancel button
const workingThread = {
  id: 'c1',
  state: 'working',
  can_cancel: true,
  session_active: true,
  continuation_mode: 'native_session',
  progress: {
    state: 'running',
    label: '智能体正在回复',
    elapsed_s: 14.2,
    session_reused: true,
    activity: { kind: 'command', label: '正在执行命令', detail: 'pytest -q' },
    steps: [
      { kind: 'tool_call', label: '正在调用工具', detail: 'read_file engine.py', at: 1700000001 },
      { kind: 'command', label: '正在执行命令', detail: 'pytest -q', at: 1700000005 },
    ],
    preview: '测试全部通过，准备输出总结…',
  },
};
const liveHtml = context.directLiveCard(workingThread, true);
for (const expected of ['正在执行命令', 'pytest -q', 'read_file engine.py', '实时输出预览', '测试全部通过', '取消执行', '原生会话复用 · 省 Token', '14s']) {
  assert.ok(liveHtml.includes(expected), 'missing in live card: ' + expected);
}
assert.equal(context.directThreadState(workingThread), '正在执行命令');
assert.equal(context.directQueueable(workingThread), true);
assert.equal(context.directQueueable({ state: 'unknown' }), false);

// 2. Completed trace block displays cache hit rate and steps
const completedThread = {
  id: 'c1',
  state: 'completed',
  response_available: true,
  last_trace: {
    elapsed_s: 4.5,
    session_reused: true,
    usage: { input_tokens: 1000, cached_input_tokens: 850, output_tokens: 120 },
    steps: [{ kind: 'command', label: '命令执行完成', detail: 'pytest', at: 1700000010 }],
  },
};
const traceHtml = context.directTraceBlock(completedThread);
for (const expected of ['对端执行轨迹（1 步）', '原生会话复用 · 省 Token', '缓存命中 85%', '1000 in', '120 out', 'pytest']) {
  assert.ok(traceHtml.includes(expected), 'missing in trace block: ' + expected);
}
assert.equal(context.directLiveCard(completedThread, false), '');

// 3. XSS escaping on untrusted peer activity & preview
const xssHtml = context.directLiveCard({
  id: 'c2',
  state: 'working',
  can_cancel: false,
  progress: {
    state: 'running',
    label: '智能体正在回复',
    activity: { kind: 'tool_call', label: '<script>alert(1)</script>', detail: '<img src=x onerror=alert(2)>' },
    preview: '<svg onload=alert(3)>',
  },
}, true);
assert.ok(!xssHtml.includes('<script>'));
assert.ok(!xssHtml.includes('<img '));
assert.ok(!xssHtml.includes('<svg '));
assert.ok(xssHtml.includes('&lt;script&gt;'));

// 4. Simplified map-first portal navigation & removed standalone chat/assistant/long-task tabs
assert.ok(!source.includes('["chat", "直接对话"'));
assert.ok(!source.includes('["assistant", "门户助手"'));
assert.ok(!source.includes('["long", "长任务"]'));
assert.ok(source.includes('async function openAgentChat('));
assert.ok(source.includes('return openAgentChat(rec);'));
assert.equal(typeof context.openAgentChat, 'function');
assert.equal(typeof context.closeAgentChat, 'function');

// 5. Model & reasoning effort configuration and trace badges
const codexCfg = context.directModelConfig(
  { executor: 'codex', capabilities: { models: { default_model: 'gpt-6.2-sol', default_effort: 'medium', efforts: ['low', 'medium', 'high', 'xhigh'], available: [{ id: 'gpt-6.2-sol', label: 'GPT-6.2-Sol' }, { id: 'gpt-6.2-astra', label: 'GPT-6.2-Astra' }] } } },
  null
);
assert.equal(codexCfg.defaultModel, 'gpt-6.2-sol');
assert.equal(codexCfg.defaultEffort, 'auto');
assert.equal(codexCfg.available.length, 2);
assert.equal(context.directModelConfig({ executor: 'custom', capabilities: null }, null), null);

const traceWithModel = context.directTraceBlock({
  id: 'c3',
  state: 'completed',
  response_available: true,
  last_trace: {
    elapsed_s: 4.8, model: 'gpt-6.2-sol', reasoning_effort: 'low', session_reused: false,
    usage: { input_tokens: 20011, cached_input_tokens: 8576, output_tokens: 22 },
    steps: [{ kind: 'thinking', label: '正在思考推理', detail: '**Locating the current workspace**', at: 1700000012 }],
  },
});
assert.ok(traceWithModel.includes('gpt-6.2-sol · 快速推理'), 'trace should display model and Chinese effort label');
assert.ok(!traceWithModel.includes('**Locating'), 'step detail should strip raw markdown ** markers');
assert.ok(traceWithModel.includes('Locating the current workspace'));

// 6. Rich Markdown + LaTeX MathML rendering & XSS safety
const richSample = [
  '## 方案概览',
  '这里是 **加粗重点** 与 `inline_code(**literal**)`，以及安全外链 [官网](https://usemagpie.ai) 和拦截伪协议 [bad](javascript:alert(1))。',
  '',
  '行内公式 $E = mc^2$ 与分式 $\\frac{\\alpha + \\beta}{\\sqrt{x_1^2 + 1}}$。',
  '',
  '$$\\sum_{i=1}^{n} x_i = \\int_{0}^{\\infty} f(t)\\,dt$$',
  '',
  '| 指标 | 数值 |',
  '| :--- | ---: |',
  '| 延迟 | **6.3s** |',
  '',
  '```python',
  'print("<script>not_executed()</script>")',
  '```',
  '',
  '<script>evil()</script>',
].join('\n');

const richHtml = context.directFormatRich(richSample);
assert.ok(richHtml.includes('<strong>加粗重点</strong>'), 'bold should render as <strong>');
assert.ok(!richHtml.includes('**加粗重点**'), 'raw ** must not remain');
assert.ok(richHtml.includes('inline_code(**literal**)'), 'code span preserves ** literally');
assert.ok(richHtml.includes('<mfrac>'), 'LaTeX \\frac should render MathML <mfrac>');
assert.ok(richHtml.includes('<msqrt>'), 'LaTeX \\sqrt should render MathML <msqrt>');
assert.ok(richHtml.includes('<munderover>'), 'display \\sum should render MathML <munderover>');
assert.ok(richHtml.includes('class="md-table"'), 'GFM table should render');
assert.ok(richHtml.includes('data-copy-code='), 'fenced code block should include copy button');
assert.ok(richHtml.includes('href="https://usemagpie.ai"'), 'https link should render');
assert.ok(!richHtml.includes('href="javascript:'), 'javascript: link must be blocked');
assert.ok(!richHtml.includes('<script>'), 'raw HTML script tag must be escaped');
assert.ok(source.includes('id="wb-resizer"'), 'resizable workbench splitter must be present');
assert.ok(source.includes('id="wb-expand"'), 'wide-mode toggle button must be present');
assert.ok(source.includes('id="wb-profile-select"'), 'role profile selector must be present');

// 7. Multi-agent Role Profiles & dynamic model catalog switching
const multiAgentCfg = context.directModelConfig(
  { executor: 'codex' },
  {
    models: { default_model: 'gpt-5.4', default_effort: 'medium', efforts: ['low', 'medium', 'high'], available: [{ id: 'gpt-5.4', label: 'gpt-5.4' }] },
    profiles: [
      { id: 'codex', name: 'Codex', harness: 'codex', builtin: true, default_model: 'gpt-5.4', default_effort: 'medium', models: { available: [{ id: 'gpt-5.4', label: 'gpt-5.4' }], efforts: ['low', 'medium', 'high'] } },
      { id: 'claude_code', name: 'Claude Code', harness: 'claude_code', builtin: true, default_model: 'claude-sonnet-4-6', default_effort: 'high', models: { available: [{ id: 'claude-sonnet-4-6', label: 'claude-sonnet-4-6' }], efforts: ['low', 'medium', 'high'] } },
    ],
  },
);
assert.strictEqual(multiAgentCfg.profiles.length, 2);
const claudeCat = context.directEffectiveCatalog(multiAgentCfg, 'claude_code');
assert.strictEqual(claudeCat.defaultModel, 'claude-sonnet-4-6');
assert.strictEqual(claudeCat.defaultEffort, 'high');
const traceWithProfile = context.directTraceBlock({
  state: 'completed',
  last_trace: { elapsed_s: 4.1, model: 'claude-sonnet-4-6', reasoning_effort: 'medium', profile_name: '前端交互专员', steps: [{ kind: 'session', label: '已建立执行会话' }] },
});
assert.ok(traceWithProfile.includes('前端交互专员'), 'trace should display active role profile badge');

// 8. Live scrolling feed, auto-effort badge, auth-preflight guard, and attachment rendering
assert.ok(liveHtml.includes('class="direct-live-feed"'), 'live card should wrap steps in scrollable feed');
assert.ok(liveHtml.includes('class="direct-shimmer-bar"'), 'live card should include animated shimmer bar');
assert.ok(liveHtml.includes('is-latest'), 'latest live step should be highlighted');

const autoTrace = context.directTraceBlock({
  state: 'completed',
  last_trace: { elapsed_s: 5.2, model: 'gpt-6.2-sol', reasoning_effort: 'low', usage: { auto_effort: true, input_tokens: 500, cached_input_tokens: 400, output_tokens: 18 }, steps: [{ kind: 'session', label: '已建立执行会话' }] },
});
assert.ok(autoTrace.includes('自动匹配·快速推理'), 'auto-effort badge should show automatic match');

const attHtml = context.directRenderAttachments({
  metadata: {
    attachments: [
      { idx: 0, name: 'screen.png', bytes: 24576, is_image: true, url: '/api/chat/conversations/aaa/files/bbb/0' },
      { idx: 1, name: 'report.csv', bytes: 2048, is_image: false, url: '/api/chat/conversations/aaa/files/bbb/1' },
      { idx: 2, name: 'evil.png', bytes: 100, is_image: true, url: 'javascript:alert(1)' },
    ],
  },
});
assert.ok(attHtml.includes('<img src="/api/chat/conversations/aaa/files/bbb/0"'), 'same-origin image attachment should render inline preview');
assert.ok(attHtml.includes('download="report.csv"'), 'file attachment should render download card');
assert.ok(!attHtml.includes('javascript:'), 'non-chat URLs must be rejected in attachment renderer');

// 9. Accessibility: one live region, hidden ticking timer, keyboard-resizable separator, modal drawer on narrow screens
assert.ok(!liveHtml.includes('aria-live'), 'live card must not nest its own aria-live region');
assert.ok(/id="direct-live-timer"[^>]*aria-hidden="true"/.test(liveHtml), 'elapsed timer must be aria-hidden');
assert.ok(source.includes('role="log" aria-live="polite" aria-relevant="additions"'), 'message log is the single polite live region announcing additions');
assert.ok(!source.includes('id="direct-status" role="status"'), 'status line must not be a second live region');
assert.ok(/id="wb-resizer" role="separator" tabindex="0"[^>]*aria-valuenow=/.test(source), 'resizer must be focusable with aria-value*');
assert.ok(source.includes('e.key === "ArrowLeft"') && source.includes('e.key === "ArrowRight"'), 'arrow keys must resize the drawer');
assert.ok(source.includes('wb.setAttribute("aria-modal","true")') && source.includes('el.inert=modalMode'), 'narrow drawer must be modal with inert background');

// 10. Drawer persists across navigation and returns focus on close
const loadBody = source.slice(source.indexOf('async function load(fetchFirst = true)'), source.indexOf('function stopRefresh()'));
assert.ok(!loadBody.includes('closeAgentChat()'), 'route changes must not close the chat drawer');
assert.ok(source.includes('directDetachWorkbench()') && source.includes('directReattachWorkbench(keptWorkbench)'), 'shell() must keep the open drawer');
assert.ok(source.includes('opener.focus('), 'closing the drawer must return focus to its opener');
const deleteBody = source.slice(source.indexOf('function confirmDeleteRecord('), source.indexOf('function connectComputer('));
assert.ok(deleteBody.includes('if (directView.agent?.id === a.id) closeAgentChat()'), 'deleting the active chat agent must close its workbench drawer');

// 11. Incremental rendering, stream backoff, recovery and attachment limits
assert.ok(!/log\.innerHTML\s*=\s*msgHtml/.test(source), 'message history must not be rebuilt on every progress event');
assert.ok(source.includes('data-msg-id='), 'messages are keyed by id');
assert.ok(liveHtml.includes('data-live-part="feed"') && liveHtml.includes('data-live-part="title"'), 'live card exposes patchable parts');
assert.ok(source.includes('Math.min(30000,1000*2**'), 'stream reconnect uses exponential backoff capped at 30s');
assert.ok(source.includes('有新消息 ↓'), 'new-message jump button exists');
const failedHtml = context.directMessageHtml({ id: 'm1', role: 'user', text: 'hi', state: 'failed' }, { state: 'failed' }, false);
assert.ok(failedHtml.includes('data-retry-msg="m1"') && failedHtml.includes('重新发送'), 'failed user message offers resend');
const unknownHtml = context.directMessageHtml({ id: 'm2', role: 'user', text: 'hi', state: 'unknown' }, { state: 'unknown' }, true);
assert.ok(unknownHtml.includes('data-query-status="m2"') && unknownHtml.includes('查询状态'), 'unconfirmed message offers status query');
assert.ok(!context.directMessageHtml({ id: 'm3', role: 'user', text: '<b>x</b>', state: 'failed' }, { state: 'failed' }, true).includes('data-retry-msg'), 'no resend while another message is busy');
assert.equal(vm.runInContext('DIRECT_ATT_MAX_FILE', context), 2000000);
assert.ok(vm.runInContext('DIRECT_ATT_LIMIT_TEXT', context).includes('2 MB') && source.includes('aria-label="添加附件（${DIRECT_ATT_LIMIT_TEXT}）"'), 'attach button aria-label shows attachment limits');

// 12. Multi-workspace selector, folder explorer, codex resume handoff, decluttered UI & strict CSP
const wsAgentCfg = context.directModelConfig(
  { id: 'a_ws', executor: 'codex' },
  {
    fs_explorer: true,
    codex_session_resume: true,
    work_dir: 'C:\\Users\\admin\\ANet',
    workspaces: [
      { id: 'ws-main', name: 'agent-space', is_default: true, path_hint: 'D:\\Projects\\agent-space' },
      { id: 'ws-eps', name: 'EPSMCP', is_default: false, auto_discovered: true, path_hint: 'D:\\Projects\\EPSMCP' },
    ],
  },
);
assert.strictEqual(wsAgentCfg.workspaces.length, 2);
assert.strictEqual(wsAgentCfg.fsExplorer, true);
assert.strictEqual(wsAgentCfg.codexResume, true);
assert.ok(source.includes('id="wb-workspace-select"'), 'chat model bar includes workspace selector fallback');
assert.ok(source.includes('id="wb-folder-btn"') && source.includes('id="wb-fs-overlay"'), 'chat workbench includes filesystem folder explorer');
assert.ok(source.includes('codex resume') && source.includes('resume_session_id'), 'folder explorer supports resuming local codex sessions');
assert.ok(source.includes('id="wb-thread-delete"') && source.includes('directDeleteConversation'), 'chat workbench supports deleting conversations');
assert.ok(!source.includes('id="direct-mode-badge"'), 'cluttered mode/cache header badge removed');
assert.ok(!source.includes('class="wb-shortcut-hint"'), 'cluttered composer shortcut hint removed');
assert.ok(!source.includes('· 直接操控执行'), 'cluttered header subtitle removed');
assert.ok(!source.includes('class="home-top"') && !source.includes('点开就能对话') && !source.includes('台电脑在线'), 'home overview hero/stepper/gauge clutter removed');
assert.ok(!source.includes('style="'), 'app.js must not emit inline style attributes under strict CSP');
const wsTrace = context.directTraceBlock({
  state: 'completed',
  last_trace: { elapsed_s: 3.1, workspace_name: 'EPSMCP', model: 'gpt-6.2-sol', steps: [{ kind: 'command', label: '运行测试' }] },
});
assert.ok(wsTrace.includes('📁 EPSMCP'), 'trace displays active workspace folder badge');

console.log('direct chat UI: folder explorer, codex resume, thread delete, decluttered home/chat, CSP, and XSS tests passed');
