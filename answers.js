"use strict";
/**
 * Answer files — a card that asks a question leaves the clicked answer on disk.
 *
 * A popup is one-way by nature: the renderer can fire a button, but nothing comes
 * back to the agent that created it. Passing `answer_file` on a card changes that.
 * The daemon owns the file for the lifetime of the card:
 *
 *   - at creation, a stale file left by a previous question is deleted, so the
 *     answer can never be read before the question is on screen;
 *   - on the first resolution (button click, dismiss, timeout) exactly one JSON
 *     object is written, atomically (tmp file + rename), so a poller never sees a
 *     half-written payload;
 *   - later resolutions are ignored: one card, one answer.
 *
 * The file lives wherever the caller asked. Absolute paths only, `~` expanded —
 * a relative path would be resolved against the daemon's cwd, which is not the
 * caller's, and that is a silent bug waiting to happen.
 */

const fs = require("fs");
const os = require("os");
const path = require("path");

const MAX_PATH = 1024;

/** `~`/absolute path -> absolute path, or "" when the value is missing/invalid. */
function normalizeAnswerFile(raw) {
  let value = String(raw == null ? "" : raw).trim();
  if (!value) return "";
  if (value === "~") value = os.homedir();
  else if (value.startsWith("~/")) value = path.join(os.homedir(), value.slice(2));
  if (value.length > MAX_PATH) return "";
  if (!path.isAbsolute(value)) return "";
  return value;
}

/**
 * Remove the previous answer at `file`, if any. Throws when the path exists but
 * is a directory: writing a JSON answer there would fail later, after the card
 * is already on screen, and the caller would hang instead of getting an error.
 */
function clearAnswerFile(file) {
  if (!file) return;
  let stat;
  try {
    stat = fs.statSync(file);
  } catch (_) {
    return; // nothing there: the common case
  }
  if (stat.isDirectory()) throw new Error(`answer_file is a directory: ${file}`);
  try {
    fs.unlinkSync(file);
  } catch (err) {
    throw new Error(`cannot clear answer_file ${file}: ${err.message}`);
  }
}

/** Write `payload` as pretty JSON at `file`, atomically. Creates parent dirs. */
function writeAnswerFile(file, payload) {
  if (!file) return false;
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = `${file}.tmp-${process.pid}-${Date.now()}`;
  try {
    fs.writeFileSync(tmp, JSON.stringify(payload, null, 2) + "\n", { encoding: "utf8", mode: 0o600 });
    fs.renameSync(tmp, file);
  } catch (err) {
    try { fs.unlinkSync(tmp); } catch (_) { /* best effort */ }
    throw err;
  }
  return true;
}

module.exports = { normalizeAnswerFile, clearAnswerFile, writeAnswerFile };
