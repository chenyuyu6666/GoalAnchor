const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

// The StepCode guard extension is generated from a Python template, so its
// behaviour is only exercised here: the python side has its own copy of the
// classification rules, and the two must agree.
const extensionPath = process.env.GOALANCHOR_TEST_EXTENSION;
if (!extensionPath) {
  throw new Error('GOALANCHOR_TEST_EXTENSION is required');
}

const context = {
  sessionManager: { getSessionId: () => 'session-1' },
  model: { id: 'model-1' },
};

async function loadHandler() {
  const module = await import(pathToFileURL(path.resolve(extensionPath)).href);
  const handlers = [];
  module.default({ on: (event, handler) => handlers.push({ event, handler }) });
  assert.equal(handlers.length, 1, 'the extension registers exactly one handler');
  assert.equal(handlers[0].event, 'tool_call');
  return handlers[0].handler;
}

test('read-only tools are never blocked', async () => {
  const handler = await loadHandler();
  for (const name of ['read', 'ls', 'grep', 'find']) {
    assert.equal(handler({ toolName: name, input: { path: 'a.txt' } }, context), undefined, name);
  }
});

test('the GoalAnchor MCP tools are never gated', async () => {
  const handler = await loadHandler();
  // goalanchor_preflight issues the grant this gate consumes.  Gating it
  // would block the call that authorises the next operation, so no operation
  // could ever be authorised.
  for (const name of ['goalanchor__goalanchor_preflight', 'goalanchor_preflight']) {
    assert.equal(handler({ toolName: name, input: { operation: 'PLAN' } }, context), undefined, name);
  }
});

test('a mutating tool without a grant is blocked', async () => {
  const handler = await loadHandler();
  const result = handler({ toolName: 'bash', input: { command: 'rm -rf /' } }, context);
  assert.equal(result.block, true);
  assert.match(result.reason, /no one-time grant/);
});

test('a mutating tool with an exact grant is allowed, and the grant is single-use', async () => {
  const handler = await loadHandler();
  const call = { toolName: 'bash', input: { command: 'ls' } };
  assert.equal(handler(call, context), undefined);
  assert.equal(handler(call, context).block, true);
});

test('an exact grant does not cover a different operation', async () => {
  const handler = await loadHandler();
  const result = handler({ toolName: 'bash', input: { command: 'echo other' } }, context);
  assert.equal(result.block, true);
});

test('a tool name or payload with quotes and unicode does not break the extension', async () => {
  const handler = await loadHandler();
  const result = handler(
    { toolName: 'bash', input: { command: 'echo "hi" \\ 中文' } },
    context,
  );
  assert.equal(result.block, true);
  assert.match(result.reason, /no one-time grant/);
});
