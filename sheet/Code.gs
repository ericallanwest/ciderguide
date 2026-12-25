/**
 * World Cider Map Sheet script.
 *
 * Install once: in the Sheet, Extensions > Apps Script, paste this over
 * whatever is there, save, then reload the Sheet.
 *
 * - Editing a Notes cell in Staging stamps Notes_Updated on that row.
 * - The "Cider Map" menu applies the findings you accepted in the Review tab.
 */

const STAGING = 'Staging';
const REVIEW = 'Review';
const REVIEW_LOG = 'Review_Log';

// Columns a finding may change. Anything else is refused.
const EDITABLE = ['Status', 'Website', 'Google_Place_ID', 'Google', 'Town_City',
  'Region', 'Country', 'Name', 'Alternate_Name', 'Latitude', 'Longitude'];

function onOpen() {
  SpreadsheetApp.getUi().createMenu('Cider Map')
    .addItem('Apply approved changes', 'applyApproved')
    .addItem('Remove findings already rejected', 'removeRejected')
    .addToUi();
}

function onEdit(e) {
  const sheet = e.range.getSheet();
  if (sheet.getName() !== STAGING) return;
  const col = columns_(sheet);
  const first = e.range.getColumn(), last = e.range.getLastColumn();
  if (!col.Notes || !col.Notes_Updated || col.Notes < first || col.Notes > last) return;
  const top = Math.max(e.range.getRow(), 2);
  const count = e.range.getLastRow() - top + 1;
  if (count < 1) return;
  const day = today_();
  const stamps = sheet.getRange(top, col.Notes, count, 1).getValues()
    .map(([note]) => [note === '' ? '' : day]);
  sheet.getRange(top, col.Notes_Updated, count, 1).setNumberFormat('@').setValues(stamps);
}

/** Write accepted findings to Staging, then log and clear every decided row. */
function applyApproved() {
  const lock = LockService.getDocumentLock();
  lock.waitLock(20000);
  try {
    const book = SpreadsheetApp.getActive();
    const staging = book.getSheetByName(STAGING);
    const review = book.getSheetByName(REVIEW);
    if (!review || review.getLastRow() < 2) return say_('The Review tab is empty.');
    const s = columns_(staging), r = columns_(review);
    const ids = staging.getRange(1, s.ID, staging.getLastRow(), 1).getValues().map(v => String(v[0]));
    const rows = review.getRange(2, 1, review.getLastRow() - 1, review.getLastColumn()).getValues();
    const done = [], log = [], problems = [];
    let applied = 0, rejected = 0;

    rows.forEach((row, i) => {
      const get = name => row[r[name] - 1];
      const decision = String(get('Decision')).trim().toLowerCase();
      if (decision !== 'accept' && decision !== 'reject') return;
      if (decision === 'accept') {
        const problem = applyOne_(staging, s, ids, get);
        if (problem) { problems.push(`Row ${i + 2}, ${get('Name')}: ${problem}`); return; }
        applied++;
      } else {
        rejected++;
      }
      // The log holds no Google text, only what was decided.
      log.push([get('ID'), get('Check'), get('Fingerprint'), decision, today_()]);
      done.push(i + 2);
    });

    if (log.length) {
      const sheet = book.getSheetByName(REVIEW_LOG) || newLog_(book);
      sheet.getRange(sheet.getLastRow() + 1, 1, log.length, log[0].length).setValues(log);
    }
    deleteRows_(review, done);
    say_(`${applied} applied, ${rejected} rejected.` +
      (problems.length ? `\n\nLeft in the tab:\n${problems.slice(0, 15).join('\n')}` : ''));
  } finally {
    lock.releaseLock();
  }
}

/** Returns a reason when the row could not be applied. */
function applyOne_(staging, s, ids, get) {
  const at = ids.indexOf(String(get('ID'))) + 1;
  if (at < 2) return 'ID not found in Staging';
  const field = String(get('Field')).trim();
  if (field) {
    if (!EDITABLE.includes(field) || !s[field]) return `${field} cannot be changed from here`;
    const cell = staging.getRange(at, s[field]);
    if (String(cell.getValue()).trim() !== String(get('Current')).trim()) {
      return `${field} was edited since the check ran`;
    }
    cell.setValue(get('Proposed'));
  }
  const note = String(get('Note_To_Add')).trim();
  if (note) {
    const cell = staging.getRange(at, s.Notes);
    const old = String(cell.getValue()).trim();
    cell.setValue(old ? `${old} ${note}` : note);
    // Changes made by a script do not trigger onEdit, so stamp here.
    staging.getRange(at, s.Notes_Updated).setNumberFormat('@').setValue(today_());
  }
  return '';
}

/** Drop newly loaded findings that were rejected in an earlier round. */
function removeRejected() {
  const book = SpreadsheetApp.getActive();
  const review = book.getSheetByName(REVIEW), log = book.getSheetByName(REVIEW_LOG);
  if (!review || review.getLastRow() < 2 || !log || log.getLastRow() < 2) return say_('Nothing to remove.');
  const known = new Set(log.getRange(2, 1, log.getLastRow() - 1, 5).getValues()
    .filter(v => v[3] === 'reject').map(v => String(v[2])));
  const col = columns_(review).Fingerprint;
  const drop = review.getRange(2, col, review.getLastRow() - 1, 1).getValues()
    .map((v, i) => known.has(String(v[0])) ? i + 2 : 0).filter(Boolean);
  deleteRows_(review, drop);
  say_(`${drop.length} removed.`);
}

function columns_(sheet) {
  const out = {};
  sheet.getRange(1, 1, 1, sheet.getLastColumn()).getValues()[0]
    .forEach((name, i) => { if (name) out[name] = i + 1; });
  return out;
}

function newLog_(book) {
  const sheet = book.insertSheet(REVIEW_LOG, book.getNumSheets());
  sheet.appendRow(['ID', 'Check', 'Fingerprint', 'Decision', 'Date']);
  sheet.setFrozenRows(1);
  return sheet;
}

/** Delete rows bottom up, in runs. A Sheet must keep one unfrozen row. */
function deleteRows_(sheet, rows) {
  if (!rows.length) return;
  if (rows.length >= sheet.getMaxRows() - 1) sheet.insertRowAfter(sheet.getMaxRows());
  for (let end = rows.length - 1; end >= 0;) {
    let start = end;
    while (start > 0 && rows[start - 1] === rows[start] - 1) start--;
    sheet.deleteRows(rows[start], end - start + 1);
    end = start - 1;
  }
}

function today_() {
  return Utilities.formatDate(new Date(), SpreadsheetApp.getActive().getSpreadsheetTimeZone(), 'yyyy-MM-dd');
}

function say_(text) {
  SpreadsheetApp.getUi().alert(text);
}
