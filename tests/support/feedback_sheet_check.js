// Runs tools/feedback_sheet.gs against a small stand-in for Google Sheets (called by tests/unit/test_feedback.py).
const fs = require("fs"), vm = require("vm"), assert = require("assert");
const sheets = {}, props = {};
class Sheet {
  constructor() { this.rows = []; }
  getLastRow() { return this.rows.length; }
  setFrozenRows() {}
  getRange(r, c, n, w) {
    const s = this, range = {
      setValues(v) { v.forEach((row, i) => { assert.strictEqual(row.length, w); s.rows[r - 1 + i] = row; }); return range; },
      setFontWeight: () => range,
      createTextFinder: (t) => ({ findNext: () => s.rows.slice(r - 1, r - 1 + n).find((x) => x[c - 1] === "'" + t) || null }),
    };
    return range;
  }
}
const ctx = {
  LockService: { getScriptLock: () => ({ tryLock: () => true, releaseLock() {} }) },
  PropertiesService: { getScriptProperties: () => ({ getProperty: (k) => props[k] || null, setProperty: (k, v) => { props[k] = v; } }) },
  SpreadsheetApp: { getActiveSpreadsheet: () => ({ getSheetByName: (n) => sheets[n] || null, insertSheet: (n) => (sheets[n] = new Sheet()) }) },
  ContentService: { MimeType: { JSON: 1 }, createTextOutput: (t) => ({ setMimeType: () => JSON.parse(t) }) },
};
vm.runInNewContext(fs.readFileSync(process.argv[2], "utf8"), ctx);
const send = (r) => ctx.doPost({ postData: { contents: typeof r === "string" ? r : JSON.stringify(r) } });
const good = { id: "0123456789abcdef", kind: "bug", contact: "+1", files: {
  "note.txt": "=IMPORTXML(\"http://example.com\")", "pip.log": "x".repeat(100000),
  "summary.json": JSON.stringify({ versions: { app: "1.5.0", os: "Windows 11" } }) } };
assert.strictEqual(send(good).ok, true);
assert.strictEqual(send(good).ok, true);  // twice: kept once
assert.strictEqual(sheets.Reports.rows.length, 2);
const row = sheets.Reports.rows[1];
assert.ok(row.slice(1, 6).concat(row[7]).every((v) => v[0] === "'"), "a stranger's words must be text, never a formula");
assert.strictEqual(row[4], "'1.5.0");
assert.ok(sheets.Details.rows.slice(1).every((r) => r[3][0] === "'" && r[3].length <= 50000));
assert.strictEqual(sheets.Details.rows.slice(1).filter((r) => r[1] === "'pip.log").map((r) => r[3].slice(1)).join("").length, 100000);
for (const bad of ["", "[]", "null", { ...good, id: "../x" }, { ...good, kind: "spam" }, { ...good, files: {} }, { ...good, contact: "x".repeat(201) },
  { ...good, files: { "../x.txt": "a" } }, { ...good, files: { "note.txt": 3 } }]) assert.strictEqual(send(bad).message, "not a report");
assert.strictEqual(send("x".repeat(1024 * 1024 + 1)).message, "too large");
let n = 0;
for (let i = 1; i <= 205; i++) n += send({ ...good, id: i.toString(16).padStart(16, "0"), files: { "note.txt": "a" } }).ok ? 1 : 0;
assert.strictEqual(n, 199);  // 200 a day, one was used above
console.log("ok");
