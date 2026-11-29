/* hn-ai.js: reword line 2 of the note with Chrome's built-in model (the Prompt API, `LanguageModel`), on this computer.
 *
 * The model runs inside the browser: nothing about the note leaves the page. It is asked for one sentence only, the
 * line that says what users reported. Its answer is a proposal: it is parsed and checked by HNDraft.checkClaim (starts
 * with "A Show HN that links to <domain>", cites held comments, no number, link or address that is not in the facts),
 * and a rejected answer is retried once with the reason, like the Python client does, and then given up (AGENTS.md
 * rules 1, 2 and 9). The page keeps the template note when this file cannot give a sentence; HNDraft.claimDraft puts an
 * accepted sentence into the note and checks the whole note again. The instructions are HNDraft.CLAIM_PROMPT unless the
 * person edited them on the page.
 *
 * The browser API is passed in (`api`), so the Node tests (site/tests/hn-ai.test.js) drive every state with a fake.
 * What the Chrome docs say, as of the build of this file (developer.chrome.com/docs/ai/prompt-api): the API is for
 * web pages from Chrome 148 on desktop (Windows 10/11, macOS 13+, Linux); it needs 22 GB free and a GPU with more than
 * 4 GB of VRAM or 16 GB of RAM and 4 cores; the first download needs a user gesture; English output is supported;
 * `temperature` and `topK` are for extensions only, so none is passed here.
 */
(function (root, factory) {
  var api = factory(typeof require === 'function' && typeof module === 'object' ? require('./hn-draft.js') : root.HNDraft);
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.HNAi = api;
})(typeof self !== 'undefined' ? self : this, function (HNDraft) {
  'use strict';

  var ATTEMPTS = 2;             // the same as the Python client
  var AVAILABILITY_TIMEOUT_MS = 15000;  // the browser's own answer to "can this computer run the model"
  var MAX_INSTRUCTIONS = 4000;  // characters of edited instructions; the facts and the answer must fit the model's window too
  var TIMEOUT_MS = 120000;      // for each answer; it starts when the session exists, so a first download is never counted in it
  var CREATE_TIMEOUT_MS = 1800000;  // 30 minutes for starting the session, which includes the first download (progress is shown); Clear cancels sooner
  var OPTIONS = { expectedInputs: [{ type: 'text', languages: ['en'] }], expectedOutputs: [{ type: 'text', languages: ['en'] }] };

  // code: unavailable | needs_gesture | aborted | timeout | failed | invalid | instructions
  function AiError(code, message) {
    var e = new Error(message);
    e.name = 'AiError';
    e.code = code;
    return e;
  }

  // 'unsupported' (this browser has no such API), 'unavailable' (it has, but this computer cannot run it),
  // 'downloadable', 'downloading' or 'available'.
  // A browser that never answers is 'unavailable' after AVAILABILITY_TIMEOUT_MS: the page never waits for it for ever.
  function availability(api, timeoutMs) {
    if (!api || typeof api.availability !== 'function') return Promise.resolve('unsupported');
    var limit = timeoutMs === undefined ? AVAILABILITY_TIMEOUT_MS : timeoutMs, timer = null;
    var ask = Promise.resolve().then(function () { return api.availability(OPTIONS); }).then(function (state) {
      return ['unavailable', 'downloadable', 'downloading', 'available'].indexOf(state) === -1 ? 'unavailable' : state;
    }, function () { return 'unavailable'; });
    if (!(limit > 0)) return ask;
    var wait = new Promise(function (resolve) { timer = setTimeout(function () { resolve('unavailable'); }, limit); });
    return Promise.race([ask, wait]).then(function (v) { clearTimeout(timer); return v; });
  }

  // opts: { instructions, signal, onProgress(fraction 0..1), userActive (boolean, or a function that says now whether a click or key press is in progress), timeoutMs, createTimeoutMs, availabilityTimeoutMs, attempts }
  // Resolves to { text, comment_ids } (checked). Rejects with an AiError; the session is always destroyed.
  function writeClaim(api, facts, opts) {
    opts = opts || {};
    var outer = opts.signal, attempts = opts.attempts || ATTEMPTS, timeoutMs = opts.timeoutMs === undefined ? TIMEOUT_MS : opts.timeoutMs;
    var createTimeoutMs = opts.createTimeoutMs === undefined ? CREATE_TIMEOUT_MS : opts.createTimeoutMs;
    var user = HNDraft.buildPrompt(facts);
    var instructions = typeof opts.instructions === 'string' && opts.instructions.trim() ? opts.instructions.trim() : HNDraft.CLAIM_PROMPT;
    if (instructions.length > MAX_INSTRUCTIONS) return Promise.reject(AiError('instructions', 'The instructions are longer than ' + MAX_INSTRUCTIONS + ' characters.'));

    return availability(api, opts.availabilityTimeoutMs).then(function (state) {
      if (state === 'unsupported' || state === 'unavailable') throw AiError('unavailable', state === 'unsupported' ? 'This browser has no built-in model.' : 'This computer cannot run the built-in model.');
      // read now, when the session is about to be made: a click is "active" for a few seconds only, and create() needs it for a download
      var active = typeof opts.userActive === 'function' ? !!opts.userActive() : !!opts.userActive;
      if ((state === 'downloadable' || state === 'downloading') && !active) throw AiError('needs_gesture', 'The model has to be downloaded first. Click the button again to start it.');
      if (outer && outer.aborted) throw AiError('aborted', 'Stopped.');

      var ctl = new AbortController(), timedOut = '', timer = null, session = null;
      var onAbort = function () { ctl.abort(); };
      if (outer) outer.addEventListener('abort', onAbort, { once: true });
      var finish = function () {
        if (timer) clearTimeout(timer);
        if (outer) outer.removeEventListener('abort', onAbort);
        if (session && typeof session.destroy === 'function') { try { session.destroy(); } catch (e) { /* already gone */ } }
      };
      var classify = function (e, what) {
        if (outer && outer.aborted) return AiError('aborted', 'Stopped.');
        if (timedOut === 'create') return AiError('timeout', 'The built-in model did not finish starting or downloading within ' + Math.round(createTimeoutMs / 60000) + ' minutes.');
        if (timedOut) return AiError('timeout', 'The model did not answer within ' + Math.round(timeoutMs / 1000) + ' seconds.');
        return AiError('failed', what + (e && e.message ? ' (' + String(e.message).slice(0, 160) + ')' : '.'));
      };
      // Race a call with the abort: a browser call that ignores its signal and stays pending must not hold the card for ever.
      var raced = function (promise) {
        return new Promise(function (resolve, reject) {
          if (ctl.signal.aborted) { reject(new Error('aborted')); return; }
          ctl.signal.addEventListener('abort', function () { reject(new Error('aborted')); }, { once: true });
          promise.then(resolve, reject);
        });
      };
      var arm = function (ms, what) {  // one timer at a time: starting the session, then each answer
        if (timer) clearTimeout(timer);
        timer = ms > 0 ? setTimeout(function () { timedOut = what; ctl.abort(); }, ms) : null;
      };
      arm(createTimeoutMs, 'create');

      return Promise.resolve().then(function () {
        return raced(Promise.resolve().then(function () { return api.create(Object.assign({}, OPTIONS, {
          initialPrompts: [{ role: 'system', content: instructions }],
          signal: ctl.signal,
          monitor: function (m) {
            if (typeof opts.onProgress === 'function' && m && typeof m.addEventListener === 'function') {
              m.addEventListener('downloadprogress', function (e) { opts.onProgress(typeof e.loaded === 'number' ? e.loaded : 0); });
            }
          }
        })); }));
      }).catch(function (e) { throw classify(e, 'The built-in model could not be started'); })
        .then(function (s) {
          session = s;
          arm(0, '');
          var reason = '';
          function attempt(n) {
            var prompt = reason ? user + '\n\nYour last reply was rejected (' + reason + '). Reply again, as instructed.' : user;
            arm(timeoutMs, 'answer');
            return raced(Promise.resolve().then(function () { return session.prompt(prompt, { responseConstraint: HNDraft.CLAIM_SCHEMA, signal: ctl.signal }); }))
              .catch(function (e) { throw classify(e, 'The built-in model failed while writing'); })
              .then(function (raw) {
                try { return HNDraft.checkClaim(JSON.parse(raw), facts); } catch (e) {
                  reason = e instanceof SyntaxError ? 'the reply was not valid JSON' : e.message;
                  if (n >= attempts) throw AiError('invalid', 'The model\'s answer was rejected ' + attempts + ' times: ' + reason + '.');
                  return attempt(n + 1);
                }
              });
          }
          return attempt(1);
        })
        .then(function (v) { finish(); return v; }, function (e) { finish(); throw e; });
    });
  }

  return { OPTIONS: OPTIONS, ATTEMPTS: ATTEMPTS, AiError: AiError, availability: availability, writeClaim: writeClaim, MAX_INSTRUCTIONS: MAX_INSTRUCTIONS };
});
