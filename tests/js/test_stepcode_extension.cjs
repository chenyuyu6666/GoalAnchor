const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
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

// A copy of the extension with one constant changed, so the failure modes
// that need a broken helper can be exercised against the real source.
function variant(transform) {
  const source = fs.readFileSync(extensionPath, 'utf-8');
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'goalanchor-guard-'));
  const file = path.join(directory, 'goalanchor-guard.mjs');
  fs.writeFileSync(file, transform(source), 'utf-8');
  return file;
}

const withoutPython = (source) =>
  source.replace(/const PYTHON = ".*";/, 'const PYTHON = "C:/nonexistent/python.exe";');

const withEnforcement = (mode) => (source) =>
  source.replace(/const ENFORCEMENT = ".*";/, `const ENFORCEMENT = "${mode}";`);

async function loadHandlerFrom(file) {
  const module = await import(pathToFileURL(path.resolve(file)).href);
  const handlers = [];
  module.default({ on: (event, handler) => handlers.push({ event, handler }) });
  assert.equal(handlers.length, 1, 'the extension registers exactly one handler');
  assert.equal(handlers[0].event, 'tool_call');
  return handlers[0].handler;
}

async function loadHandler() {
  return loadHandlerFrom(extensionPath);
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

test('a grant issued for another spelling of the tool name is consumed', async () => {
  const handler = await loadHandler();
  // The preflight record named the tool "Bash"; the host reports "bash".
  // Both name the same operation, so the grant has to be found.
  assert.equal(handler({ toolName: 'bash', input: { command: 'echo casing' } }, context), undefined);
});

test('a grant issued for a number spelled as a float is consumed', async () => {
  const handler = await loadHandler();
  // The record wrote 30.0 and the host reports 30: in JavaScript they are
  // the same number, but they hash differently.
  assert.equal(
    handler({ toolName: 'bash', input: { command: 'echo float', timeout: 30 } }, context),
    undefined,
  );
});

test('a helper that runs and fails does not block in audit mode', async () => {
  // The helper starts but cannot do its job, so it exits non-zero without a
  // decision.  Audit mode observes: it never blocks a tool call.
  const file = variant((source) =>
    source
      .replace(/const PYTHON = ".*";/, `const PYTHON = ${JSON.stringify(process.execPath)};`)
      .replace(/const ENFORCEMENT = ".*";/, 'const ENFORCEMENT = "audit";'),
  );
  const handler = await loadHandlerFrom(file);
  assert.equal(handler({ toolName: 'bash', input: { command: 'ls' } }, context), undefined);
});

test('a payload larger than a command line still reaches the gate', async () => {
  const handler = await loadHandler();
  // A command line holds 32767 characters on Windows and one legal
  // operation may be 32 KiB, so the payload travels over stdin.
  const result = handler(
    { toolName: 'bash', input: { command: 'echo ' + 'a'.repeat(40000) } },
    context,
  );
  assert.equal(result.block, true);
  // The gate ran and denied the operation: it did not fail to start.
  assert.match(result.reason, /no one-time grant/);
  assert.doesNotMatch(result.reason, /could not run/);
});

test('a helper that cannot start is blocked with its own reason', async () => {
  const handler = await loadHandlerFrom(variant(withoutPython));
  const result = handler({ toolName: 'bash', input: { command: 'ls' } }, context);
  assert.equal(result.block, true);
  // The gate could not decide, which is not the same as a denial.
  assert.match(result.reason, /could not run/);
  assert.doesNotMatch(result.reason, /no one-time grant/);
});

test('a helper that cannot start does not block in audit mode', async () => {
  const source = withoutPython(withEnforcement('audit')(fs.readFileSync(extensionPath, 'utf-8')));
  const handler = await loadHandlerFrom(variant(() => source));
  assert.equal(handler({ toolName: 'bash', input: { command: 'ls' } }, context), undefined);
});

test('the disabled gate never starts the helper', async () => {
  const source = withoutPython(withEnforcement('off')(fs.readFileSync(extensionPath, 'utf-8')));
  const handler = await loadHandlerFrom(variant(() => source));
  assert.equal(handler({ toolName: 'bash', input: { command: 'ls' } }, context), undefined);
});

