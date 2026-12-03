/* Personal Agent OAuth 2.1 consent, profile grant attenuation, and step-up approval UI contract. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const source = fs.readFileSync("static/app.js", "utf8");
const begin = source.indexOf("const PA_SCOPE_LABELS =");
const end = source.indexOf("/* ------------------------------------------------------------------ routing */", begin);
assert(begin > 0 && end > begin, "Personal Agent UI section must exist in static/app.js");

const section = source.slice(begin, end);
// Strict CSP check: no inline style="..." attributes in Personal Agent UI templates
assert(!/style\s*=\s*["']/.test(section), "Personal Agent UI must not emit inline style attributes under strict CSP");
assert(section.includes('api("/api/oauth/requests/" + encodeURIComponent(reqId))'));
assert(section.includes('api("/api/pa-approvals/" + encodeURIComponent(approvalId))'));
assert(section.includes('"/api/access-tokens/"+encodeURIComponent(tok.id),"PATCH"'));
assert(section.includes('id="pa-copy-grok"') && section.includes('id="pa-copy-dots"'), "Prompt-first Grok Bot and Dots copy buttons must exist");
assert(section.includes('class="panel token-panel pa-advanced-fold"'), "Advanced settings and REST API must be in a collapsible details drawer");
assert(source.includes('h.startsWith("oauth=") || h.startsWith("approve=")'));

// Verify XSS escaping in paGrantFieldsetHtml and paTokenSummaryText
const escFn = source.slice(source.indexOf("function esc(s)"), source.indexOf("function toast(text"));
const helpersEnd = source.indexOf("async function renderAccessTokens()");
const sandbox = { Map, Set, Array };
vm.runInNewContext(escFn + "\n" + source.slice(begin, helpersEnd), sandbox);

const maliciousAgents = [
  {
    id: "ag_1",
    name: "<img src=x onerror=alert(1)>",
    can_chat: true,
    is_owner: false,
    owner_name: "<script>evil()</script>",
    long_task: true,
    profiles: [{ id: "pa-readonly", name: "<b>只读</b>" }],
  },
];
const html = sandbox.paGrantFieldsetHtml(maliciousAgents, ["ag_1"], { ag_1: { profiles: ["pa-readonly"], modes: ["quick"] } }, false);
assert(!html.includes("<img src=x"), "Agent name must be HTML-escaped");
assert(!html.includes("<script>"), "Owner name must be HTML-escaped");
assert(!html.includes("<b>只读</b>"), "Profile name must be HTML-escaped");
assert(html.includes("&lt;img src=x onerror=alert(1)&gt;"));

console.log("Personal Agent OAuth consent, profile attenuation, and approval UI contract passed");
