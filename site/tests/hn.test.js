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
