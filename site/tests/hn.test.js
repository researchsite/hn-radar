// Run: node --test site/tests/hn.test.js
// The month helpers in site/hn-jobs/hn.js (issue 112). hn.js is a plain browser script: it is run here in a stub window,
// and every helper tested is a pure function. Results are copied through JSON because they come from another realm.
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '..', 'hn-jobs', 'hn.js'), 'utf8');
const sandbox = { window: {}, document: {}, URL };
vm.runInNewContext(source, sandbox);
const H = sandbox.window.HN;
const plain = (value) => JSON.parse(JSON.stringify(value));

const NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const BAD_MONTHS = ['2026-13', '2026-00', '2026-1', '26-12', 'December', '', ' 2026-12', '2026-12 ', '2026-12\n', '2026-12-01', '<b>2026-12</b>', '2026-12\u0000', '٢٠٢٦-12', 202612, null, undefined, true, {}, []];

test('monthLabel names every month and the year, and the year boundary works', () => {
  NAMES.forEach((name, i) => assert.equal(H.monthLabel('2026-' + String(i + 1).padStart(2, '0')), name + ' 2026'));
  assert.equal(H.monthLabel('2027-01'), 'January 2027');
  assert.equal(H.monthLabel('1999-12'), 'December 1999');
});

test('monthLabel gives null for anything that is not exactly YYYY-MM', () => {
  BAD_MONTHS.forEach((value) => assert.equal(H.monthLabel(value), null, JSON.stringify(value)));
});

test('monthOf reads a raw or a prepared job and ignores a bad month', () => {
  assert.equal(H.monthOf({ month: '2026-12' }), '2026-12');
  BAD_MONTHS.forEach((value) => assert.equal(H.monthOf({ month: value }), null, JSON.stringify(value)));
  assert.equal(H.monthOf({}), null);
  assert.equal(H.monthOf(null), null);
  assert.equal(H.monthOf(undefined), null);
  assert.equal(H.monthOf('2026-12'), null);
});

test('monthsIn lists the distinct valid months, newest first, and nothing else', () => {
  assert.deepEqual(plain(H.monthsIn([])), []);
  assert.deepEqual(plain(H.monthsIn(null)), []);
  assert.deepEqual(plain(H.monthsIn([{}, { month: null }, { month: 'December' }])), []);
  assert.deepEqual(plain(H.monthsIn([{ month: '2026-11' }])), ['2026-11']);
  assert.deepEqual(plain(H.monthsIn([{ month: '2026-11' }, { month: '2026-12' }])), ['2026-12', '2026-11']);
  assert.deepEqual(plain(H.monthsIn([{ month: '2026-10' }, { month: '2026-12' }, { month: '2026-11' }])), ['2026-12', '2026-11', '2026-10']);
  assert.deepEqual(plain(H.monthsIn([{ month: '2026-12' }, { month: '2026-12' }, { month: '2026-11' }, {}, { month: '2026-13' }])), ['2026-12', '2026-11']);
  assert.deepEqual(plain(H.monthsIn([{ month: '2027-01' }, { month: '2026-12' }])), ['2027-01', '2026-12']);  // across the year boundary
});

test('monthsText says the months in words', () => {
  assert.equal(H.monthsText([]), '');
  assert.equal(H.monthsText(null), '');
  assert.equal(H.monthsText(['2026-12']), 'December 2026');
  assert.equal(H.monthsText(['2026-12', '2026-11']), 'December 2026 and November 2026');
  assert.equal(H.monthsText(['2026-12', '2026-11', '2026-10']), 'December 2026, November 2026 and October 2026');
  assert.equal(H.monthsText(['2026-12', 'bogus']), 'December 2026');  // an invalid month is not named
});

test('the month filter: "all" and an invalid value match every job, a month matches only its own', () => {
  const dec = { month: '2026-12' }, nov = { month: '2026-11' }, none = {};
  [dec, nov, none].forEach((j) => assert.equal(H.matchesMonth(j, 'all'), true));
  [dec, nov, none].forEach((j) => assert.equal(H.matchesMonth(j, 'bogus'), true));
  assert.equal(H.matchesMonth(dec, '2026-12'), true);
  assert.equal(H.matchesMonth(nov, '2026-12'), false);
  assert.equal(H.matchesMonth(none, '2026-12'), false);  // a job without a month is found only under "All months"
  assert.equal(H.matchesMonth({ month: '2026-13' }, '2026-12'), false);
  assert.equal(H.matchesMonth(dec, undefined), true);
  assert.equal(H.matchesMonth(dec, ''), true);
});

test('a month from a link is used only when it is valid and in the file', () => {
  const months = ['2026-12', '2026-11'];
  assert.equal(H.monthFromQuery('2026-12', months), '2026-12');
  assert.equal(H.monthFromQuery('2026-11', months), '2026-11');
  assert.equal(H.monthFromQuery('2026-10', months), 'all');  // valid, not in the file
  assert.equal(H.monthFromQuery('2026-13', months), 'all');
  assert.equal(H.monthFromQuery('bogus', months), 'all');
  assert.equal(H.monthFromQuery(null, months), 'all');
  assert.equal(H.monthFromQuery('2026-12', []), 'all');
  assert.equal(H.monthFromQuery('2026-12', null), 'all');
});

test('threadOf accepts a positive integer, raw or prepared, and nothing else', () => {
  assert.equal(H.threadOf({ thread_id: 50716606 }), 50716606);
  assert.equal(H.threadOf({ threadId: 50716606 }), 50716606);
  assert.equal(H.threadOf({ thread_id: 7, threadId: 9 }), 7);
  [0, -5, 1.5, '7', '', null, NaN, Infinity, true, {}, []].forEach((value) => {
    assert.equal(H.threadOf({ thread_id: value }), null, 'thread_id ' + JSON.stringify(value));
    assert.equal(H.threadOf({ threadId: value }), null, 'threadId ' + JSON.stringify(value));
  });
  assert.equal(H.threadOf({}), null);
  assert.equal(H.threadOf(null), null);
});

test('a thread link is built from the validated id only', () => {
  assert.equal(H.hnItemUrl(H.threadOf({ thread_id: 50716606 })), 'https://news.ycombinator.com/item?id=50716606');
  assert.equal(H.hnItemUrl(H.threadOf({ thread_id: '50716606' })), null);
  assert.equal(H.hnItemUrl(H.threadOf({ thread_id: -1 })), null);
});

test('the helpers are the only month names the page can draw, so markup in a month is never drawn', () => {
  const hostile = '<img src=x onerror=alert(1)>';
  assert.equal(H.monthLabel(hostile), null);
  assert.equal(H.monthOf({ month: hostile }), null);
  assert.deepEqual(plain(H.monthsIn([{ month: hostile }])), []);
});

// ---- the "Showing:" chips (issue 118) ----

const all = { q: '', remote: 'all', month: 'all', link: false };
const kinds = (chips) => chips.map((c) => c.kind);

test('filterChips: no filter, no chip', () => {
  assert.deepEqual(plain(H.filterChips(all, {})), []);
  assert.deepEqual(plain(H.filterChips(null, null)), []);
  assert.deepEqual(plain(H.filterChips(undefined, undefined)), []);
  assert.deepEqual(plain(H.filterChips({}, {})), []);
});

test('filterChips: each filter alone gives one chip with its label and value', () => {
  assert.deepEqual(plain(H.filterChips({ ...all, q: 'rust' }, {})), [{ kind: 'q', value: 'rust', label: 'Search: rust', full: 'Search: rust' }]);
  assert.deepEqual(plain(H.filterChips({ ...all, remote: 'yes' }, {})), [{ kind: 'remote', value: 'yes', label: 'Remote', full: 'Remote' }]);
  assert.deepEqual(plain(H.filterChips({ ...all, remote: 'hybrid' }, {})), [{ kind: 'remote', value: 'hybrid', label: 'Hybrid', full: 'Hybrid' }]);
  assert.deepEqual(plain(H.filterChips({ ...all, remote: 'no' }, {})), [{ kind: 'remote', value: 'no', label: 'Not remote', full: 'Not remote' }]);
  assert.deepEqual(plain(H.filterChips({ ...all, remote: 'unknown' }, {})), [{ kind: 'remote', value: 'unknown', label: 'Not stated', full: 'Not stated' }]);
  assert.deepEqual(plain(H.filterChips({ ...all, month: '2026-12' }, {})), [{ kind: 'month', value: '2026-12', label: 'December 2026', full: 'December 2026' }]);
  assert.deepEqual(plain(H.filterChips({ ...all, link: true }, {})), [{ kind: 'link', value: '1', label: 'Has a job link', full: 'Has a job link' }]);
  assert.deepEqual(plain(H.filterChips(all, { python: 'Python' })), [{ kind: 'stack', value: 'python', label: 'Python', full: 'Python' }]);
});

test('filterChips: every kind at once, in a fixed order, technologies in the order they were picked', () => {
  const chips = H.filterChips({ q: 'berlin', remote: 'yes', month: '2026-11', link: true }, { rust: 'Rust', python: 'Python', go: 'Go' });
  assert.deepEqual(plain(kinds(chips)), ['q', 'remote', 'month', 'link', 'stack', 'stack', 'stack']);
  assert.deepEqual(plain(chips.slice(4).map((c) => c.label)), ['Rust', 'Python', 'Go']);
});

test('filterChips: a value that is not a known filter value gives no chip', () => {
  ['all', 'bogus', '', null, undefined, 7, '__proto__', 'toString', 'constructor', 'hasOwnProperty'].forEach((value) => {
    assert.deepEqual(plain(H.filterChips({ ...all, remote: value }, {})), [], 'remote ' + String(value));
  });
  ['all', '2026-13', 'December', '', null, undefined, 202612, '<b>2026-12</b>'].forEach((value) => {
    assert.deepEqual(plain(H.filterChips({ ...all, month: value }, {})), [], 'month ' + String(value));
  });
  ['1', 1, 'true', null, undefined, 0, false, {}].forEach((value) => {
    assert.deepEqual(plain(H.filterChips({ ...all, link: value }, {})), [], 'link ' + String(value));
  });
});

test('filterChips: the search text is cleaned, a blank search gives no chip, and a long one is cut in the label only', () => {
  assert.deepEqual(plain(H.filterChips({ ...all, q: '   ' }, {})), []);
  assert.deepEqual(plain(H.filterChips({ ...all, q: '  rust \n  go ' }, {})), [{ kind: 'q', value: 'rust go', label: 'Search: rust go', full: 'Search: rust go' }]);
  const forty = 'a'.repeat(40), forty1 = 'a'.repeat(41);
  assert.equal(H.filterChips({ ...all, q: forty }, {})[0].label, 'Search: ' + forty);                      // exactly 40: whole
  const cut = H.filterChips({ ...all, q: forty1 }, {})[0];
  assert.equal(cut.label, 'Search: ' + 'a'.repeat(39) + '\u2026');                                          // 41: cut to 39 and an ellipsis
  assert.equal(cut.value, forty1);                                                                          // the value is never cut
  const emoji = '\u{1F600}'.repeat(41), cutEmoji = H.filterChips({ ...all, q: emoji }, {})[0];              // code points, not UTF-16 halves
  assert.equal(cutEmoji.label, 'Search: ' + '\u{1F600}'.repeat(39) + '\u2026');
});

test('filterChips: technology names are cleaned, an empty name gives no chip, and a list is not a set of technologies', () => {
  assert.deepEqual(plain(H.filterChips(all, { c: ' C++ ', empty: '', blank: '   ', nul: null })), [{ kind: 'stack', value: 'c', label: 'C++', full: 'C++' }]);
  assert.deepEqual(plain(H.filterChips(all, ['Python', 'Rust'])), []);
  assert.deepEqual(plain(H.filterChips(all, 'Python')), []);
  assert.deepEqual(plain(H.filterChips(all, 7)), []);
});

test('filterChips: markup in a label is only ever text for the page to draw with textContent', () => {
  const hostile = '<img src=x onerror=alert(1)>';
  const chips = H.filterChips({ ...all, q: hostile }, { x: hostile });
  assert.equal(chips[0].label, 'Search: ' + hostile);   // the helper returns text; index.html draws it through el() as a text node
  assert.equal(chips[1].label, hostile);
});

test('filterChips: a long search keeps its whole text in `full` (the accessible name and the tooltip) while the label is cut', () => {
  const long = 'x'.repeat(60);
  const chip = H.filterChips({ ...all, q: long }, {})[0];
  assert.equal(chip.label, 'Search: ' + 'x'.repeat(39) + '\u2026');
  assert.equal(chip.full, 'Search: ' + long);
  assert.equal(chip.value, long);
  const short = H.filterChips({ ...all, q: 'rust' }, {})[0];
  assert.equal(short.full, short.label);   // nothing was cut: both are the same text
  H.filterChips({ q: 'a', remote: 'yes', month: '2026-12', link: true }, { go: 'Go' }).forEach((c) => {
    if (c.kind !== 'q') assert.equal(c.full, c.label, c.kind);   // only the search label is ever cut
  });
});

// ---- removing one chip leaves every other filter applied (issue 118) ----

const everything = { q: 'berlin', remote: 'yes', month: '2026-11', link: true, hideReported: true };   // every filter on (issue 129 added the last)
const picked = { rust: 'Rust', python: 'Python', go: 'Go' };
const apply = (chip, f = everything, stacks = picked) => plain(H.withoutFilter(f, stacks, chip));

test('withoutFilter: each kind clears only its own filter', () => {
  assert.deepEqual(apply({ kind: 'q', value: 'berlin' }), { f: { q: '', remote: 'yes', month: '2026-11', link: true, hideReported: true }, stacks: picked });
  assert.deepEqual(apply({ kind: 'remote', value: 'yes' }), { f: { q: 'berlin', remote: 'all', month: '2026-11', link: true, hideReported: true }, stacks: picked });
  assert.deepEqual(apply({ kind: 'month', value: '2026-11' }), { f: { q: 'berlin', remote: 'yes', month: 'all', link: true, hideReported: true }, stacks: picked });
  assert.deepEqual(apply({ kind: 'link', value: '1' }), { f: { q: 'berlin', remote: 'yes', month: '2026-11', link: false, hideReported: true }, stacks: picked });
  assert.deepEqual(apply({ kind: 'reported', value: '1' }), { f: { q: 'berlin', remote: 'yes', month: '2026-11', link: true, hideReported: false }, stacks: picked });
});

test('withoutFilter: removing one technology leaves the others, in the order they were picked', () => {
  const next = apply({ kind: 'stack', value: 'python' });
  assert.deepEqual(next.stacks, { rust: 'Rust', go: 'Go' });
  assert.deepEqual(Object.keys(next.stacks), ['rust', 'go']);
  assert.deepEqual(next.f, everything);   // no other filter moved
});

test('withoutFilter: removing every chip in turn ends with no filter, and no step touches another filter', () => {
  let state = { f: everything, stacks: picked };
  const seen = [];
  for (const chip of plain(H.filterChips(state.f, state.stacks))) {
    state = plain(H.withoutFilter(state.f, state.stacks, chip));
    seen.push(plain(H.filterChips(state.f, state.stacks)).length);
  }
  assert.deepEqual(seen, [7, 6, 5, 4, 3, 2, 1, 0]);   // 8 chips in all: one fewer after each removal
  assert.deepEqual(plain(H.filterChips(state.f, state.stacks)), []);
});

test('withoutFilter: a chip that matches nothing removes nothing', () => {
  const same = { f: everything, stacks: picked };
  assert.deepEqual(apply({ kind: 'stack', value: 'java' }), same);          // a technology that is not picked
  assert.deepEqual(apply({ kind: 'bogus', value: 'x' }), same);              // an unknown kind
  assert.deepEqual(apply({}), same);
  assert.deepEqual(apply(null), same);
  assert.deepEqual(apply(undefined), same);
  assert.deepEqual(apply({ kind: 'stack', value: '__proto__' }), same);      // not an own key
  assert.deepEqual(apply({ kind: 'stack', value: 'toString' }), same);
});

test('withoutFilter: the arguments are not changed, and odd arguments give an empty state', () => {
  const f = { ...everything }, stacks = { ...picked };
  H.withoutFilter(f, stacks, { kind: 'stack', value: 'rust' });
  H.withoutFilter(f, stacks, { kind: 'q', value: 'berlin' });
  assert.deepEqual(plain(f), everything);
  assert.deepEqual(plain(stacks), picked);
  assert.deepEqual(plain(H.withoutFilter(null, null, { kind: 'q' })), { f: { q: '', remote: 'all', month: 'all', link: false, hideReported: false }, stacks: {} });
  assert.deepEqual(plain(H.withoutFilter(undefined, ['Python'], { kind: 'link' })), { f: { q: '', remote: 'all', month: 'all', link: false, hideReported: false }, stacks: {} });
});

test('withoutFilter: a link that is not exactly true is no filter, as filterChips sees it', () => {
  assert.equal(plain(H.withoutFilter({ ...everything, link: 1 }, {}, { kind: 'q' })).f.link, false);
  assert.equal(plain(H.withoutFilter({ ...everything, link: 'true' }, {}, { kind: 'q' })).f.link, false);
});
