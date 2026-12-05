// Dustpan's own keep list as a file: a backup, or the way to carry the list to
// another Firefox. It holds the sites and how long each is kept, nothing else:
//
//   { "kind": "dustpan-keep-list", "version": 1, "exported": "2026-12-05T08:00:00.000Z",
//     "keep": { "example.com": "always", "bank.example": "session" } }
//
// Importing such a file only adds. A site that is on the list already keeps its
// level, and nothing is ever removed. Nothing here touches storage or cookies.

import { KEEP_ALWAYS, KEEP_SESSION } from "./config.js";

export const KEEP_FILE_KIND = "dustpan-keep-list";
export const KEEP_FILE_VERSION = 1;
export const KEEP_FILE_MAX_SITES = 20000;

// A file saved by some editors starts with a byte order mark, which JSON.parse refuses.
const stripBom = (s) => (s.charCodeAt(0) === 0xfeff ? s.slice(1) : s);

const isLevel = (v) => v === KEEP_ALWAYS || v === KEEP_SESSION;

/** The keep list -> the file to save: { name, text, count }. */
export function makeKeepFile(keep, now = new Date()) {
  const sites = Object.keys(keep || {}).filter((s) => isLevel(keep[s])).sort();
  const data = {
    kind: KEEP_FILE_KIND,
    version: KEEP_FILE_VERSION,
    exported: now.toISOString(),
    keep: Object.fromEntries(sites.map((s) => [s, keep[s]])),
  };
  return { name: `dustpan-keep-list-${now.toISOString().slice(0, 10)}.json`, text: JSON.stringify(data, null, 2) + "\n", count: sites.length };
}

/**
 * The text of a file -> null when it is not a keep list saved by Dustpan (the
 * caller then tries Cookie AutoDelete's format), otherwise
 * { ok: true, entries: [[name, level], ...] } or { ok: false, reason }.
 * reason: "newer" (saved by a later version), "shape" (no list of sites in
 * it), "empty" (a list with no sites).
 */
export function readKeepFile(text) {
  let data;
  try {
    data = JSON.parse(stripBom(String(text)));
  } catch {
    return null;
  }
  if (!data || typeof data !== "object" || Array.isArray(data) || data.kind !== KEEP_FILE_KIND) return null;
  if (typeof data.version === "number" && data.version > KEEP_FILE_VERSION) return { ok: false, reason: "newer" };
  const keep = data.keep;
  if (!keep || typeof keep !== "object" || Array.isArray(keep)) return { ok: false, reason: "shape" };
  const entries = Object.entries(keep).slice(0, KEEP_FILE_MAX_SITES);
  if (!entries.length) return { ok: false, reason: "empty" };
  return { ok: true, entries };
}

/**
 * What importing such a file would do. Nothing is changed here.
 *   entries    from readKeepFile
 *   siteOf     what someone may have typed (a host name or an address) -> site, "" when it is neither
 *   normalize  host name -> its plain form, to see whether an entry named less than a whole site
 *   keep       the current keep list
 * Returns the same shape as planImport in cad.js, with own: true:
 *   add:     [{ site, level }]          new on the keep list
 *   already: [{ site, level, wanted }]  on it already: left as they are
 *   skipped: [{ text, why }]            why: "level" (neither always nor session), "invalid" (not a site)
 *   wider:   number of entries that named less than a whole site
 */
export function planKeepFile(entries, { siteOf, normalize, keep }) {
  const want = new Map();
  const skipped = [];
  const seen = new Set();
  let wider = 0;
  for (const [name, level] of entries || []) {
    const text = String(name);
    const site = isLevel(level) ? siteOf(text) : "";
    if (!site) {
      const why = isLevel(level) ? "invalid" : "level";
      if (!seen.has(`${why}\n${text}`)) skipped.push({ text: text.slice(0, 200), why });
      seen.add(`${why}\n${text}`);
      continue;
    }
    if (site !== normalize(text)) wider++;
    // The same site twice: "always" is the longer promise, and wins.
    if (want.get(site) !== KEEP_ALWAYS) want.set(site, level);
  }
  const add = [];
  const already = [];
  for (const [site, level] of [...want].sort((a, b) => a[0].localeCompare(b[0]))) {
    if (keep && keep[site]) already.push({ site, level: keep[site], wanted: level });
    else add.push({ site, level });
  }
  return { own: true, add, already, patterns: [], skipped, partial: [], wider, containers: false };
}
