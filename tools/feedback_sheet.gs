/**
 * Feedback receiver for Pipsphere (ADR-078): puts the bug reports and ideas people send from the app into this sheet.
 *
 * Setup: a Google Sheet > Extensions > Apps Script, paste this file, Deploy > New deployment > Web app,
 * "Execute as: Me", "Who has access: Anyone". The /exec address goes into pip_feedback_url (host/service/config.py).
 * After a change: Deploy > Manage deployments > Edit > New version (the address stays the same).
 *
 * It can only add rows. Nothing in the sheet can be read through the address.
 *
 * @OnlyCurrentDoc  (it may touch this spreadsheet and no other file)
 */
const MAX_BODY = 1024 * 1024;
const PER_DAY = 200;
const MAX_REPORTS = 5000;
const CELL = 45000;  // a cell holds 50,000 characters
const REPORTS = ["Received", "Kind", "What they wrote", "Reply to", "App", "System", "Status", "ID"];
const DETAILS = ["ID", "File", "Part", "Text"];

function doGet() {
  return answer(true, "ready");
}

function doPost(e) {
  let report;
  try {
    const body = e.postData.contents;
    if (body.length > MAX_BODY) return answer(false, "too large");
    report = check(JSON.parse(body));
  } catch (err) {
    return answer(false, "not a report");
  }
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(15000)) return answer(false, "busy");
  try {
    const reports = page("Reports", REPORTS);
    const last = reports.getLastRow();
    // the same report sent twice (a lost answer) is kept once
    if (last > 1 && reports.getRange(2, REPORTS.length, last - 1, 1).createTextFinder(report.id).findNext()) {
      return answer(true, "received");
    }
    if (last > MAX_REPORTS || !underDailyLimit()) return answer(false, "busy");
    const details = page("Details", DETAILS);
    const rows = [];
    Object.keys(report.files).forEach(function (name) {
      const value = report.files[name];
      for (let i = 0; i === 0 || i * CELL < value.length; i++) {
        rows.push([text(report.id), text(name), i + 1, text(value.slice(i * CELL, (i + 1) * CELL))]);
      }
    });
    details.getRange(details.getLastRow() + 1, 1, rows.length, DETAILS.length).setValues(rows);
    const v = versions(report.files["summary.json"]);
    reports.getRange(last + 1, 1, 1, REPORTS.length).setValues([[new Date(), text(report.kind),
      text((report.files["note.txt"] || "").slice(0, CELL)), text(report.contact), text(v.app), text(v.os), "New", text(report.id)]]);
    return answer(true, "received");
  } finally {
    lock.releaseLock();
  }
}

/** Only known fields with bounded sizes; throws when it is not a report. */
function check(r) {
  if (r.kind !== "bug" && r.kind !== "idea") throw new Error("kind");
  if (typeof r.id !== "string" || !/^[0-9a-f]{16}$/.test(r.id)) throw new Error("id");
  if (typeof r.contact !== "string" || r.contact.length > 200) throw new Error("contact");
  const names = Object.keys(r.files);
  if (names.length < 1 || names.length > 12) throw new Error("files");
  names.forEach(function (n) {
    if (!/^[A-Za-z0-9_-]{1,40}\.(txt|json|log)$/.test(n) || typeof r.files[n] !== "string") throw new Error("files");
  });
  return { id: r.id, kind: r.kind, contact: r.contact, files: r.files };
}

/** Strangers write this: the apostrophe makes Sheets keep it as text, so "=IMPORTXML(...)" never runs. */
function text(v) {
  return "'" + v;
}

function versions(summary) {
  try {
    const v = JSON.parse(summary).versions;
    return { app: String(v.app || "").slice(0, 40), os: String(v.os || "").slice(0, 100) };
  } catch (err) {
    return { app: "", os: "" };
  }
}

function underDailyLimit() {
  const props = PropertiesService.getScriptProperties();
  const today = new Date().toISOString().slice(0, 10);
  const seen = (props.getProperty("day") || "").split(" ");
  const count = seen[0] === today ? Number(seen[1]) : 0;
  if (count >= PER_DAY) return false;
  props.setProperty("day", today + " " + (count + 1));
  return true;
}

function page(name, headers) {
  const book = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = book.getSheetByName(name);
  if (!sheet) {
    sheet = book.insertSheet(name);
    sheet.getRange(1, 1, 1, headers.length).setValues([headers]).setFontWeight("bold");
    sheet.setFrozenRows(1);
  }
  return sheet;
}

/** Run once in the editor: makes the two pages and asks for the permission. */
function setup() {
  page("Reports", REPORTS).setColumnWidth(3, 480);
  page("Details", DETAILS).setColumnWidth(4, 640);
}

function answer(ok, message) {
  return ContentService.createTextOutput(JSON.stringify({ ok: ok, message: message }))
    .setMimeType(ContentService.MimeType.JSON);
}
