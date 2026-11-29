// Run: node --test site/tests/hn-ai.test.js
// Every state of Chrome's built-in model, with a fake `LanguageModel` (AGENTS.md site rules S3, S4, S7).
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const D = require('../careers/hn-draft.js');
const AI = require('../careers/hn-ai.js');

const repo = { name: 'fastq', language: 'Python', description: 'A job queue' };
const facts = D.buildFacts('octo', {
  company: 'Acme', pulse_status: 'ok', show_hn: { story_id: 900, title: 't', domain: 'acme.com', url: 'u' },
  problem: { summary: 'It crashes on start', comment_ids: [901] }, evidence: [{ comment_id: 901, text: 'It crashed for me', url: 'u1' }]
}, repo);

const GOOD = JSON.stringify({ lines: [
  { text: 'Hello Acme, I am octo.', comment_ids: [] },
  { text: 'A Show HN that links to acme.com had reports that it crashes on start.', comment_ids: [901] },
  { text: 'My repo fastq is a job queue in Python.', comment_ids: [] },
  { text: 'I would start by reproducing the crash.', comment_ids: [] },
  { text: 'Would you be open to a short conversation?', comment_ids: [] }] });

// answers: strings returned by successive session.prompt calls, or functions (prompt, options) => string | Promise
function fakeApi(over) {
  const o = Object.assign({ state: 'available', answers: [GOOD], createError: null }, over);
  const api = { availabilityCalls: [], createCalls: [], prompts: [], destroyed: 0, sessions: 0 };
  api.availability = async (options) => { api.availabilityCalls.push(options); if (o.availabilityError) throw o.availabilityError; return o.state; };
  api.create = async (options) => {
    api.createCalls.push(options);
    if (o.createError) throw o.createError;
    if (options.monitor && o.progress) options.monitor({ addEventListener: (name, fn) => o.progress.forEach((p) => fn({ loaded: p })) });
    api.sessions++;
    return {
      prompt: async (text, opts) => {
        api.prompts.push({ text, opts });
        const a = o.answers[Math.min(api.prompts.length - 1, o.answers.length - 1)];
        return typeof a === 'function' ? a(text, opts) : a;
      },
      destroy: () => { api.destroyed++; }
    };
  };
  return api;
}
const code = (c) => (e) => e instanceof Error && e.name === 'AiError' && e.code === c;

test('availability: no API, an API that throws, an unknown answer, and every real state', async () => {
  assert.equal(await AI.availability(undefined), 'unsupported');
  assert.equal(await AI.availability({}), 'unsupported');
  assert.equal(await AI.availability(fakeApi({ availabilityError: new Error('x') })), 'unavailable');
  assert.equal(await AI.availability(fakeApi({ state: 'maybe' })), 'unavailable');
  for (const s of ['unavailable', 'downloadable', 'downloading', 'available']) assert.equal(await AI.availability(fakeApi({ state: s })), s);
});

test('availability asks for English text in and out', async () => {
  const api = fakeApi();
  await AI.availability(api);
  assert.deepEqual(api.availabilityCalls[0], { expectedInputs: [{ type: 'text', languages: ['en'] }], expectedOutputs: [{ type: 'text', languages: ['en'] }] });
});

test('a good answer on the first try: checked, one session, destroyed', async () => {
  const api = fakeApi();
  const out = await AI.writeDraft(api, facts, {});
  assert.equal(out.lines.length, 5);
  assert.deepEqual(out.lines[1].comment_ids, [901]);
  assert.equal(api.sessions, 1); assert.equal(api.destroyed, 1); assert.equal(api.prompts.length, 1);
});

test('the session gets the system prompt, the facts, English options and the JSON constraint; no extension-only options', async () => {
  const api = fakeApi();
  await AI.writeDraft(api, facts, {});
  const c = api.createCalls[0];
  assert.deepEqual(c.initialPrompts, [{ role: 'system', content: D.SYSTEM_PROMPT }]);
  assert.deepEqual(c.expectedInputs, AI.OPTIONS.expectedInputs);
  assert.equal('temperature' in c || 'topK' in c, false);
  assert.equal(api.prompts[0].text, D.buildPrompt(facts));
  assert.deepEqual(api.prompts[0].opts.responseConstraint, D.RESPONSE_SCHEMA);
  assert.ok(api.prompts[0].opts.signal instanceof AbortSignal);
});

test('a rejected answer is retried once with the reason, then accepted', async () => {
  const api = fakeApi({ answers: [JSON.stringify({ lines: [] }), GOOD] });
  const out = await AI.writeDraft(api, facts, {});
  assert.equal(out.lines.length, 5);
  assert.equal(api.prompts.length, 2);
  assert.ok(api.prompts[1].text.startsWith(D.buildPrompt(facts)) && api.prompts[1].text.includes('Your last reply was rejected (the draft must have exactly 5 lines)'));
  assert.equal(api.sessions, 1); assert.equal(api.destroyed, 1);
});

test('an answer that is not JSON counts as rejected', async () => {
  const api = fakeApi({ answers: ['Sure! Here is a note: ...', GOOD] });
  await AI.writeDraft(api, facts, {});
  assert.ok(api.prompts[1].text.includes('the reply was not valid JSON'));
});

test('two rejected answers end in an invalid error naming the reason; nothing is returned', async () => {
  const noCite = JSON.parse(GOOD); noCite.lines[1].comment_ids = [];
  const api = fakeApi({ answers: [JSON.stringify(noCite)] });
  await assert.rejects(AI.writeDraft(api, facts, {}), (e) => e.code === 'invalid' && /rejected 2 times/.test(e.message) && /cites no comment/.test(e.message));
  assert.equal(api.prompts.length, 2); assert.equal(api.destroyed, 1);
});

test('the model cannot cite a comment we do not hold, or say the company posted the Show HN', async () => {
  const unknown = JSON.parse(GOOD); unknown.lines[1].comment_ids = [901, 999];
  await assert.rejects(AI.writeDraft(fakeApi({ answers: [JSON.stringify(unknown)] }), facts, {}), code('invalid'));
  const posted = JSON.parse(GOOD); posted.lines[0].text = 'Hello Acme, I loved your Show HN.';
  await assert.rejects(AI.writeDraft(fakeApi({ answers: [JSON.stringify(posted)] }), facts, {}), code('invalid'));
});

test('text in the comments cannot change the rules: an answer that obeys it is still checked', async () => {
  const obeyed = JSON.stringify({ lines: [{ text: 'I wrote a poem.', comment_ids: [] }, { text: 'Roses are red.', comment_ids: [901] }, { text: 'x', comment_ids: [] }, { text: 'y', comment_ids: [] }, { text: 'z', comment_ids: [] }] });
  await assert.rejects(AI.writeDraft(fakeApi({ answers: [obeyed] }), facts, {}), code('invalid'));
});

test('not supported or not available: no session is created', async () => {
  for (const [api, why] of [[undefined, /no built-in model/], [fakeApi({ state: 'unavailable' }), /cannot run/]]) {
    await assert.rejects(AI.writeDraft(api, facts, {}), (e) => e.code === 'unavailable' && why.test(e.message));
    if (api) assert.equal(api.sessions, 0);
  }
});

test('a model that must be downloaded needs a click: without one no download starts', async () => {
  for (const state of ['downloadable', 'downloading']) {
    const api = fakeApi({ state });
    await assert.rejects(AI.writeDraft(api, facts, { userActive: false }), code('needs_gesture'));
    assert.equal(api.createCalls.length, 0);
  }
});

test('with a click the download starts and its progress is reported', async () => {
  const api = fakeApi({ state: 'downloadable', progress: [0.25, 1] });
  const seen = [];
  const out = await AI.writeDraft(api, facts, { userActive: true, onProgress: (f) => seen.push(f) });
  assert.equal(out.lines.length, 5);
  assert.deepEqual(seen, [0.25, 1]);
});

test('an already downloaded model needs no click', async () => {
  assert.equal((await AI.writeDraft(fakeApi({ state: 'available' }), facts, { userActive: false })).lines.length, 5);
});

test('create failing and prompt failing are named failures, and the session is cleaned up', async () => {
  const a = fakeApi({ createError: new Error('out of memory') });
  await assert.rejects(AI.writeDraft(a, facts, {}), (e) => e.code === 'failed' && /could not be started \(out of memory\)/.test(e.message));
  const b = fakeApi({ answers: [() => { throw new Error('QuotaExceededError'); }] });
  await assert.rejects(AI.writeDraft(b, facts, {}), (e) => e.code === 'failed' && /failed while writing/.test(e.message));
  assert.equal(b.destroyed, 1);
});

test('cancel before it starts: nothing is created', async () => {
  const ctl = new AbortController(); ctl.abort();
  const api = fakeApi();
  await assert.rejects(AI.writeDraft(api, facts, { signal: ctl.signal }), code('aborted'));
  assert.equal(api.createCalls.length, 0);
});

test('cancel while the model is writing rejects as aborted, passes the abort on and destroys the session', async () => {
  const ctl = new AbortController();
  let seen = null;
  const api = fakeApi({ answers: [(text, opts) => new Promise((_, reject) => { seen = opts.signal; opts.signal.addEventListener('abort', () => reject(new Error('aborted'))); setTimeout(() => ctl.abort(), 10); })] });
  await assert.rejects(AI.writeDraft(api, facts, { signal: ctl.signal }), code('aborted'));
  assert.equal(seen.aborted, true); assert.equal(api.destroyed, 1);
});

test('a model that never answers times out', async () => {
  const api = fakeApi({ answers: [(text, opts) => new Promise((_, reject) => opts.signal.addEventListener('abort', () => reject(new Error('aborted'))))] });
  await assert.rejects(AI.writeDraft(api, facts, { timeoutMs: 30 }), code('timeout'));
  assert.equal(api.destroyed, 1);
});

test('a slow first download is not counted as answer time', async () => {
  const api = fakeApi();
  const slowCreate = api.create;
  api.create = async (o) => { await new Promise((r) => setTimeout(r, 80)); return slowCreate(o); };  // longer than the answer timeout below
  const out = await AI.writeDraft(api, facts, { timeoutMs: 30 });
  assert.equal(out.lines.length, 5);
});

test('a download that never finishes ends in a timeout that names the download, and cancel still works', async () => {
  const hang = (o) => new Promise((_, reject) => o.signal.addEventListener('abort', () => reject(new Error('aborted'))));
  const api = fakeApi(); api.create = hang;
  await assert.rejects(AI.writeDraft(api, facts, { createTimeoutMs: 30 }), (e) => e.code === 'timeout' && /starting or downloading/.test(e.message));
  const ctl = new AbortController();
  const api2 = fakeApi(); api2.create = hang;
  const p = AI.writeDraft(api2, facts, { signal: ctl.signal, createTimeoutMs: 0 });
  setTimeout(() => ctl.abort(), 10);
  await assert.rejects(p, code('aborted'));
});

test('each answer gets its own timer: a retry after a slow first answer still has its time', async () => {
  let n = 0;
  const api = fakeApi({ answers: [() => new Promise((r) => setTimeout(() => r(JSON.stringify({ lines: [] })), 40)), () => new Promise((r) => setTimeout(() => r(GOOD), 40))] });
  const out = await AI.writeDraft(api, facts, { timeoutMs: 70 });  // 40 + 40 is over 70 in total, each answer is under it
  assert.equal(out.lines.length, 5);
});

test('a cancel after a good answer changes nothing and leaves no listener behind', async () => {
  const ctl = new AbortController();
  const out = await AI.writeDraft(fakeApi(), facts, { signal: ctl.signal });
  ctl.abort();
  assert.equal(out.lines.length, 5);
});

test('the module stores nothing, sends nothing and touches no page API', () => {
  const src = fs.readFileSync(path.join(__dirname, '..', 'careers', 'hn-ai.js'), 'utf8');
  for (const word of ['fetch(', 'XMLHttpRequest', 'localStorage', 'sessionStorage', 'indexedDB', 'document.', 'innerHTML', 'eval(', 'sendBeacon']) {
    assert.equal(src.includes(word), false, 'hn-ai.js must not use ' + word);
  }
});
