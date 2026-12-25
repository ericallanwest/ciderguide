// Runs sheet/Code.gs against a small stand-in for the Sheets API.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const CODE = fs.readFileSync(path.join(__dirname, '..', 'sheet', 'Code.gs'), 'utf8');

class Sheet {
  constructor(name, rows) { this.name = name; this.rows = rows.map(r => [...r]); this.hidden = []; this.validated = 0; }
  getName() { return this.name; }
  getLastRow() { return this.rows.length; }
  getMaxRows() { return this.rows.length; }
  getLastColumn() { return Math.max(...this.rows.map(r => r.length)); }
  getRange(row, col, n = 1, m = 1) {
    assert.ok(row >= 1 && col >= 1 && n >= 1 && m >= 1, `bad range ${row},${col},${n},${m}`);
    const sheet = this;
    const read = () => Array.from({ length: n }, (_, i) =>
      Array.from({ length: m }, (_, j) => sheet.rows[row - 1 + i]?.[col - 1 + j] ?? ''));
    return {
      getSheet: () => sheet, getRow: () => row, getColumn: () => col,
      getLastRow: () => row + n - 1, getLastColumn: () => col + m - 1,
      getValues: read, getValue: () => read()[0][0],
      setValues(v) {
        assert.equal(v.length, n); v.forEach(r => assert.equal(r.length, m));
        v.forEach((r, i) => r.forEach((x, j) => { (sheet.rows[row - 1 + i] ??= [])[col - 1 + j] = x; }));
        return this;
      },
      setValue(x) { return this.setValues([[x]]); },
      setNumberFormat() { return this; }, setWrap() { return this; },
      setDataValidation() { sheet.validated = n; return this; },
    };
  }
  appendRow(r) { this.rows.push([...r]); }
  insertRowAfter(r) { this.rows.splice(r, 0, []); }
  deleteRows(at, n) { assert.ok(at > 1); this.rows.splice(at - 1, n); }
  setFrozenRows() {} setColumnWidth() {} hideColumns(c) { this.hidden.push(c); }
}

function load(sheets) {
  const said = [];
  const all = Object.fromEntries(Object.entries(sheets).map(([n, r]) => [n, new Sheet(n, r)]));
  const book = {
    getSheetByName: n => all[n] || null, getNumSheets: () => Object.keys(all).length,
    getSpreadsheetTimeZone: () => 'UTC', insertSheet: n => (all[n] = new Sheet(n, [])),
  };
  const rule = { requireValueInList: () => rule, build: () => ({}) };
  const context = vm.createContext({
    SpreadsheetApp: { getActive: () => book, getUi: () => ({ alert: t => said.push(t) }), newDataValidation: () => rule },
    Utilities: { formatDate: () => '2026-12-25' },
    LockService: { getDocumentLock: () => ({ waitLock() {}, releaseLock() {} }) },
  });
  vm.runInContext(CODE, context);
  return { all, said, run: context };
}

const STAGING = [
  ['ID', 'Name', 'Status', 'Website', 'Google', 'Notes', 'Google_Place_ID', 'Notes_Updated'],
  [2, 'Alpha', 'Active', 'https://a.com', '', 'Old note.', '', ''],
  [3, 'Beta', 'Active', 'https://b.com', '', '', 'OLD', ''],
  [4, 'Gamma', 'Active', 'https://c.com', '', '', '', ''],
];
const HEAD = ['ID', 'Name', 'Check', 'Finding', 'Field', 'Current', 'Proposed', 'Note_To_Add', 'Evidence', 'Decision', 'Fingerprint'];
const LOG = ['ID', 'Check', 'Fingerprint', 'Decision', 'Date'];

test('accepted changes are written, logged and cleared; others stay', () => {
  const { all, said, run } = load({
    Staging: STAGING,
    Review: [HEAD,
      [2, 'Alpha', 'Closed', '', 'Status', 'Active', 'Inactive', 'Closed (20261225).', '', 'accept', 'f1'],
      [3, 'Beta', 'Place ID', '', 'Google_Place_ID', 'OLD', 'NEW', '', 'https://maps.google.com/?cid=42', 'Accept', 'f2'],
      [4, 'Gamma', 'Website', '', 'Website', 'https://c.com', 'https://x.com', '', '', 'reject', 'f3'],
      [4, 'Gamma', 'Name', '', '', '', '', '', '', '', 'f4'],
      [4, 'Gamma', 'Website', '', 'Website', 'https://stale.com', 'https://y.com', '', '', 'accept', 'f5'],
      [99, 'Nobody', 'Closed', '', 'Status', 'Active', 'Inactive', '', '', 'accept', 'f6'],
      [2, 'Alpha', 'x', '', 'ID', 2, 7, '', '', 'accept', 'f7'],
    ],
  });
  run.applyApproved();
  const [, alpha, beta, gamma] = all.Staging.rows;
  assert.deepEqual(alpha, [2, 'Alpha', 'Inactive', 'https://a.com', '', 'Old note. Closed (20261225).', '', '2026-12-25']);
  assert.deepEqual(beta, [3, 'Beta', 'Active', 'https://b.com', 'https://maps.google.com/?cid=42', '', 'NEW', '']);
  assert.deepEqual(gamma, STAGING[3]);
  assert.deepEqual(all.Review.rows.slice(1).map(r => r[10]), ['f4', 'f5', 'f6', 'f7']);
  assert.deepEqual(all.Review_Log.rows.slice(1).map(r => [r[2], r[3]]), [['f1', 'accept'], ['f2', 'accept'], ['f3', 'reject']]);
  assert.match(said[0], /2 applied, 1 rejected/);
  assert.match(said[0], /edited since the check ran/);
  assert.match(said[0], /ID not found/);
  assert.match(said[0], /ID cannot be changed/);
});

test('accepting a dead website clears it', () => {
  const { all, run } = load({
    Staging: STAGING,
    Review: [HEAD, [2, 'Alpha', 'Website down', '', 'Website', 'https://a.com', '', 'Website down (20261225).', '', 'accept', 'f']],
  });
  run.applyApproved();
  assert.equal(all.Staging.rows[1][3], '');
  assert.equal(all.Staging.rows[1][5], 'Old note. Website down (20261225).');
  assert.equal(all.Review.rows.length, 2); // header plus the blank row a Sheet must keep
});

test('prepare drops earlier rejections and adds the dropdown', () => {
  const row = f => [2, 'Alpha', 'Name', '', '', '', '', '', '', '', f];
  const { all, said, run } = load({
    Staging: STAGING,
    Review: [HEAD, row('a'), row('b'), row('c'), row('d')],
    Review_Log: [LOG, [2, 'Name', 'a', 'reject', ''], [2, 'Name', 'b', 'accept', ''], [2, 'Name', 'd', 'reject', '']],
  });
  run.prepareReview();
  assert.deepEqual(all.Review.rows.slice(1).map(r => r[10]), ['b', 'c']);
  assert.equal(all.Review.validated, 2);
  assert.match(said[0], /2 findings to review. 2 already rejected/);
});

test('editing notes stamps the date', () => {
  const { all, run } = load({ Staging: STAGING, Other: STAGING });
  const s = all.Staging;
  run.onEdit({ range: s.getRange(3, 6) }); // empty note
  assert.equal(s.rows[2][7], '');
  run.onEdit({ range: s.getRange(1, 1, 3, 8) }); // paste over a block, header included
  assert.deepEqual(s.rows.map(r => r[7]), ['Notes_Updated', '2026-12-25', '', '']);
  s.rows[3][7] = 'keep';
  run.onEdit({ range: s.getRange(4, 2) }); // another column
  assert.equal(s.rows[3][7], 'keep');
  run.onEdit({ range: all.Other.getRange(2, 6) });
  assert.equal(all.Other.rows[1][7], '');
});
