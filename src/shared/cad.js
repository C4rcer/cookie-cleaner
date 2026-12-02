// Moving from Cookie AutoDelete: reading the keep list it exports.
//
// Cookie AutoDelete 3.x saves its lists with "Export Expressions..." on the
// "List of Expressions" page of its settings, as CAD_Expressions_<date>.json:
// one list per cookie store, each a list of entries.
//
//   { "default": [ { "expression": "*.example.com", "listType": "WHITE",
//                    "storeId": "default", "cookieNames": [], "cleanSiteData": [],
//                    "id": "..." }, ... ],
//     "firefox-container-1": [ ... ],
//     "firefox-private": [ ... ] }
//
// What the parts mean, as Cookie AutoDelete 3.8.2 uses them:
//   listType       WHITE: never cleaned. GREY: cleaned when the browser restarts.
//                  Missing means WHITE.
//   expression     "example.com" is that host only; "*.example.com" is the domain
//                  and everything below it; a * anywhere else is a wildcard; text
//                  between slashes is a regular expression; also IP addresses,
//                  IP ranges ("10.0.0.0/8"), local file paths, and the special
//                  "_Default:WHITE" / "_Default:GREY", which only hold the
//                  options for new entries. One entry may hold several,
//                  separated by commas.
//   cleanAllCookies  false: only the cookies named in cookieNames are kept, and
//                  none when that list is empty. Missing or true: all of them.
//   the list keys  "default" (normal windows, or every window when its container
//                  support was off), "firefox-container-N", and "firefox-private"
//                  or "private" for private windows.
// Its settings are a separate file (CAD_CoreSettings_<date>.json, {"settings":
// [...]}) with no sites in it.
//
// Dustpan keeps whole sites, in every container, and never runs in private
// windows. So a host is kept as its site; a pattern is kept as the sites it
// matches among the hosts this Firefox has cookies or tabs for right now (the
// pattern itself is not remembered); the private-window list is left out; an
// entry that kept some of a site's cookies keeps all of them; an entry that kept
// none of them is left out. Nothing here touches storage or cookies.

import { KEEP_ALWAYS, KEEP_SESSION } from "./config.js";

export const CAD_MAX_BYTES = 5 * 1024 * 1024;
export const CAD_MAX_ITEMS = 20000;

const PRIVATE_STORES = new Set(["firefox-private", "private"]);

// A file saved by some editors starts with a byte order mark, which JSON.parse refuses.
const stripBom = (s) => (s.charCodeAt(0) === 0xfeff ? s.slice(1) : s);

/**
 * One entry's expression text -> its separate expressions, the way Cookie
 * AutoDelete splits them: at commas, except inside a regular expression.
 */
export function splitExpression(text) {
  const parts = String(text).split(",");
  const out = [];
  for (let i = 0; i < parts.length; i++) {
    let e = parts[i].trim();
    if (e.startsWith("/")) {
      while (!e.endsWith("/") && i + 1 < parts.length) {
        i++;
        e += "," + parts[i].trim();
      }
    }
    if (e) out.push(e);
  }
  return out;
}

/**
 * The text of an exported file -> { ok: true, items } or { ok: false, reason }.
 * reason: "json" (not JSON), "settings" (Cookie AutoDelete's settings file),
 * "empty" (a list with no entries), "shape" (something else).
 * Each item: { text, list: "WHITE" | "GREY", private, cookies: "all" | "some" | "none" }.
 */
export function readCadExport(text) {
  let data;
  try {
    data = JSON.parse(stripBom(String(text)));
  } catch {
    return { ok: false, reason: "json" };
  }
  if (!data || typeof data !== "object") return { ok: false, reason: "shape" };
  if (!Array.isArray(data) && Array.isArray(data.settings)) return { ok: false, reason: "settings" };
  const lists = Array.isArray(data) ? { default: data } : data;
  const values = Object.values(lists);
  const items = [];
  let entries = 0;
  for (const [key, list] of Object.entries(lists)) {
    if (!Array.isArray(list)) continue;
    for (const e of list) {
      if (!e || typeof e !== "object" || typeof e.expression !== "string") continue;
      entries++;
      const store = typeof e.storeId === "string" && e.storeId ? e.storeId : key;
      const names = Array.isArray(e.cookieNames) ? e.cookieNames.filter((n) => typeof n === "string" && n) : [];
      const cookies = e.cleanAllCookies === false ? (names.length ? "some" : "none") : "all";
      for (const part of splitExpression(e.expression)) {
        items.push({
          text: part,
          list: e.listType === "GREY" ? "GREY" : "WHITE",
          private: PRIVATE_STORES.has(key) || PRIVATE_STORES.has(store),
          container: !PRIVATE_STORES.has(store) && store !== "default" && store !== "firefox-default",
          cookies,
        });
        if (items.length >= CAD_MAX_ITEMS) return { ok: true, items, cut: true };
      }
    }
  }
  if (!entries) {
    // Lists with nothing in them: an empty export. Anything else is not one.
    const empty = values.every((v) => Array.isArray(v) && v.length === 0);
    return { ok: false, reason: empty ? "empty" : "shape" };
  }
  return { ok: true, items };
}

/** Cookie AutoDelete's own glob -> regular expression ("*.x" also matches "x" itself). */
function globRegExp(glob) {
  const wild = glob.startsWith("*.");
  const body = `${wild ? "(^|.)" : "^"}${glob.slice(wild ? 2 : 0)}`;
  return new RegExp(`${body.replace(/[[\]\\/.]/g, "\\$&").replace(/\*/g, ".*")}$`);
}

function ipv4(text) {
  const p = String(text).split(".");
  if (p.length !== 4 || !p.every((x) => /^\d{1,3}$/.test(x) && Number(x) <= 255)) return null;
  return ((Number(p[0]) << 24) >>> 0) + (Number(p[1]) << 16) + (Number(p[2]) << 8) + Number(p[3]);
}

/**
 * What one expression is, for Dustpan:
 *   { kind: "host", host, wide }  a host name or IP address ("*.x" sets wide)
 *   { kind: "pattern", test }     a glob, regular expression or IPv4 range: test(host)
 *   { kind: "default" }           "_Default:...", not a site
 *   { kind: "file" }              a local file path
 *   { kind: "unsupported" }       an IPv6 range
 *   { kind: "invalid" }           something Cookie AutoDelete would refuse too
 */
export function classify(raw) {
  const t = String(raw == null ? "" : raw).trim();
  if (!t) return { kind: "invalid" };
  if (/^_Default:/i.test(t)) return { kind: "default" };
  if (t.length > 2 && t.startsWith("/") && t.endsWith("/")) {
    try {
      const re = new RegExp(t.slice(1, -1));
      return { kind: "pattern", test: (h) => re.test(h) };
    } catch {
      return { kind: "invalid" };
    }
  }
  if (/^file:/i.test(t) || t.startsWith("/")) return { kind: "file" };
  if (/\s/.test(t) || t.includes(",") || t.endsWith("/")) return { kind: "invalid" };
  const range = /^([\d.]+)\/(\d{1,2})$/.exec(t);
  if (range) {
    const base = ipv4(range[1]);
    const bits = Number(range[2]);
    if (base === null || bits > 32) return { kind: "invalid" };
    const mask = bits === 0 ? 0 : (0xffffffff << (32 - bits)) >>> 0;
    return { kind: "pattern", test: (h) => { const ip = ipv4(h); return ip !== null && ((ip & mask) >>> 0) === ((base & mask) >>> 0); } };
  }
  if (t.includes("/")) return { kind: "unsupported" };
  const lower = t.toLowerCase();
  let host = lower;
  let wide = false;
  if (lower.includes("*")) {
    if (lower.startsWith("*.") && !lower.slice(2).includes("*")) {
      host = lower.slice(2);
      wide = true;
    } else {
      try {
        const re = globRegExp(lower);
        return { kind: "pattern", test: (h) => re.test(h) };
      } catch {
        return { kind: "invalid" };
      }
    }
  }
  const bare = host.replace(/^\[|\]$/g, "");
  if (bare.includes(":")) {
    // An IPv6 address. Dustpan names such a site by the address itself.
    return /^[0-9a-f:.]+$/.test(bare) ? { kind: "host", host: bare, wide } : { kind: "invalid" };
  }
  if (!/^[\p{L}\p{N}._-]+$/u.test(host)) {
    // Other characters work as regular expression syntax in Cookie AutoDelete.
    try {
      const re = globRegExp(lower);
      return { kind: "pattern", test: (h) => re.test(h) };
    } catch {
      return { kind: "invalid" };
    }
  }
  try {
    return { kind: "host", host: new URL(`http://${host}`).hostname.replace(/\.+$/, ""), wide };
  } catch {
    return { kind: "invalid" };
  }
}

/**
 * What an import would do. Nothing is changed here.
 *   items   from readCadExport
 *   siteOf  host -> site (shared/psl.js siteOfHost)
 *   hosts   every host name and site this Firefox has cookies or tabs for now
 *   keep    the current keep list
 * Returns {
 *   add:      [{ site, level }]        new on the keep list
 *   already:  [{ site, level, wanted }] on it already: left as they are
 *   patterns: [{ text, sites }]        what each pattern matched
 *   skipped:  [{ text, why }]          why: private, none, file, nomatch, unsupported, invalid
 *   partial:  [site]                   Cookie AutoDelete kept only some of its cookies
 *   wider:    number of entries that named less than a whole site
 *   containers: whether any added site came from a container's list
 * }
 */
export function planImport(items, { siteOf, hosts, keep }) {
  const want = new Map(); // site -> { level, all, some, container }
  const patterns = [];
  const skipped = [];
  const seen = new Set();
  let wider = 0;
  const skip = (text, why) => {
    const key = `${why}\n${text}`;
    if (seen.has(key)) return;
    seen.add(key);
    skipped.push({ text, why });
  };
  const take = (site, item) => {
    const level = item.list === "GREY" ? KEEP_SESSION : KEEP_ALWAYS;
    const w = want.get(site) || { level, all: false, some: false, container: false };
    if (level === KEEP_ALWAYS) w.level = KEEP_ALWAYS;
    if (item.cookies === "some") w.some = true;
    else w.all = true;
    if (item.container) w.container = true;
    want.set(site, w);
  };
  const known = [...new Set(hosts || [])];
  const matched = new Map(); // pattern text -> sites, once per text

  for (const item of items || []) {
    const c = classify(item.text);
    if (c.kind === "default") continue;
    if (item.private) {
      skip(item.text, "private");
      continue;
    }
    if (item.cookies === "none") {
      skip(item.text, "none");
      continue;
    }
    if (c.kind === "host") {
      const site = siteOf(c.host);
      if (!site) {
        skip(item.text, "invalid");
        continue;
      }
      if (!(c.wide && c.host === site)) wider++;
      take(site, item);
    } else if (c.kind === "pattern") {
      let sites = matched.get(item.text);
      if (!sites) {
        const found = new Set();
        for (const h of known) {
          let hit = false;
          try {
            hit = c.test(h);
          } catch {
            hit = false;
          }
          if (hit) {
            const site = siteOf(h);
            if (site) found.add(site);
          }
        }
        sites = [...found].sort();
        matched.set(item.text, sites);
        if (sites.length) patterns.push({ text: item.text, sites });
      }
      if (!sites.length) {
        skip(item.text, "nomatch");
        continue;
      }
      for (const site of sites) take(site, item);
    } else {
      skip(item.text, c.kind);
    }
  }

  const add = [];
  const already = [];
  const partial = [];
  let containers = false;
  for (const [site, w] of [...want].sort((a, b) => a[0].localeCompare(b[0]))) {
    if (keep && keep[site]) {
      already.push({ site, level: keep[site], wanted: w.level });
      continue;
    }
    add.push({ site, level: w.level });
    if (w.some && !w.all) partial.push(site);
    if (w.container) containers = true;
  }
  return { add, already, patterns, skipped, partial, wider, containers };
}
