/**
 * HR sheet -> autopilot webhook (Google Apps Script).
 *
 * For teams whose HR records live in a Google Sheet: an installable onEdit trigger sends each
 * completed row (id, type, upn, dept, start, end, contractor, effective) to POST /v1/hr/events,
 * signed with HMAC-SHA256 like any other HR system. The secret and URL live in Script Properties.
 *
 * Columns: A id | B type (joiner/leaver/mover) | C upn | D dept | E start | F end | G contractor | H effective | I sent
 */

const COLS = ['id', 'type', 'upn', 'dept', 'start', 'end', 'contractor', 'effective'];

function onHrEdit(e) {
  const sheet = e.range.getSheet();
  if (sheet.getName() !== 'HR events' || e.range.getRow() === 1) return;
  sendRow_(sheet, e.range.getRow());
}

/** Time-driven trigger: resend rows that failed, so a webhook outage loses nothing. */
function resendPending() {
  const sheet = SpreadsheetApp.getActive().getSheetByName('HR events');
  const last = sheet.getLastRow();
  for (let row = 2; row <= last; row++) {
    if (!sheet.getRange(row, 9).getValue()) sendRow_(sheet, row);
  }
}

function sendRow_(sheet, row) {
  const values = sheet.getRange(row, 1, 1, COLS.length).getValues()[0];
  if (!values[0] || !values[1] || !values[2]) return; // row not complete yet
  const evt = {};
  COLS.forEach(function (name, i) {
    const v = values[i];
    if (v === '' || v === null) return;
    evt[name] = v instanceof Date ? v.getTime() / 1000 : v;
  });
  evt.contractor = evt.contractor === true || evt.contractor === 'TRUE';
  const props = PropertiesService.getScriptProperties();
  const body = JSON.stringify(evt);
  const mac = Utilities.computeHmacSha256Signature(body, props.getProperty('HR_WEBHOOK_SECRET'));
  const hex = mac.map(function (b) { return ('0' + (b & 0xff).toString(16)).slice(-2); }).join('');
  const resp = UrlFetchApp.fetch(props.getProperty('AUTOPILOT_URL') + '/v1/hr/events', {
    method: 'post',
    contentType: 'application/json',
    payload: body,
    headers: { 'x-hr-signature': 'sha256=' + hex },
    muteHttpExceptions: true,
  });
  const ok = resp.getResponseCode() === 200;
  sheet.getRange(row, 9).setValue(ok ? new Date() : '');
  if (!ok) console.warn('row ' + row + ': ' + resp.getResponseCode() + ' ' + resp.getContentText().slice(0, 200));
}
