// Runs the real background page in Node against a working stand-in for
// Firefox's `browser`, with a clock the test moves by hand.
//   node tests/android_hold_test.mjs
//
// On Firefox for Android a tab that Android unloads in the background looks
// to an add-on exactly like a tab the user closed: tabs.onRemoved, and gone
// from tabs.query. When Android unloads every tab, Dustpan holds what is due
// until Firefox has a tab again, then the wait starts over: the tab the user
// comes back to is loaded by then, and its site keeps its cookies. While some
// tab is loaded, and on desktop always, a closed site is cleaned as before.
//
// Each scenario runs in a process of its own: the platform answer is
// remembered per process (shared/platform.js).

import { readFileSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const SRC = new URL("../src/", import.meta.url);
const scenario = process.argv[2];

if (!scenario) {
  let failed = 0;
  for (const name of ["android-all-unloaded", "android-one-closed", "desktop-all-closed"]) {
    const run = spawnSync(process.execPath, [fileURLToPath(import.meta.url), name], { encoding: "utf8" });
    process.stdout.write(run.stdout);
    if (run.stderr) process.stdout.write(run.stderr);
    if (run.status !== 0) failed++;
  }
  console.log(failed ? `${failed} scenario(s) failed` : "all scenarios passed");
  process.exit(failed ? 1 : 0);
}

const android = scenario.startsWith("android");
let pass = 0;
const failed = [];
function eq(label, got, want) {
  const g = JSON.stringify(got);
  const w = JSON.stringify(want);
  if (g === w) pass++;
  else failed.push(`${label}\n    got  ${g}\n    want ${w}`);
}

// ---------------------------------------------------------------- the stand-in

let now = Date.UTC(2026, 11, 15, 12, 0, 0);
Date.now = () => now;
const clone = (x) => (x === undefined ? undefined : JSON.parse(JSON.stringify(x)));

const tabs = [];
const local = {};
const sessionStore = {};
const alarms = {};
let cookies = [];
const listeners = {};

function event(name) {
  return {
    addListener(fn, filter) {
      if (android && name === "tabs.onUpdated" && filter) throw new Error("Incorrect argument types for tabs.onUpdated.");
      (listeners[name] ||= []).push(fn);
    },
    removeListener() {},
    hasListener() {
      return false;
    },
  };
}

function area(store) {
  return {
    async get(keys) {
      if (keys == null) return clone(store);
      const list = typeof keys === "string" ? [keys] : Array.isArray(keys) ? keys : Object.keys(keys);
      const out = {};
      for (const k of list) if (k in store) out[k] = clone(store[k]);
      return out;
    },
    async set(obj) {
      for (const [k, v] of Object.entries(obj)) store[k] = clone(v);
    },
    async remove(keys) {
      for (const k of [].concat(keys)) delete store[k];
    },
  };
}

const quiet = async () => {};
globalThis.browser = {
  runtime: {
    getPlatformInfo: async () => ({ os: android ? "android" : "win", arch: "x86-64" }),
    getURL: (path) => new URL(path, SRC).href,
    onStartup: event("runtime.onStartup"),
    onInstalled: event("runtime.onInstalled"),
    onMessage: event("runtime.onMessage"),
  },
  storage: { local: area(local), session: area(sessionStore) },
  tabs: {
    query: async () => clone(tabs),
    onCreated: event("tabs.onCreated"),
    onUpdated: event("tabs.onUpdated"),
    onRemoved: event("tabs.onRemoved"),
    onReplaced: event("tabs.onReplaced"),
  },
  alarms: {
    create(name, info) {
      alarms[name] = info;
    },
    async clear(name) {
      return delete alarms[name];
    },
    onAlarm: event("alarms.onAlarm"),
  },
  cookies: {
    async getAll({ storeId }) {
      return clone(cookies.filter((c) => c.storeId === storeId));
    },
    async remove(d) {
      const host = new URL(d.url).hostname;
      const before = cookies.length;
      cookies = cookies.filter((c) => !(c.name === d.name && c.storeId === d.storeId && c.domain.replace(/^\./, "") === host));
      return cookies.length < before ? { name: d.name, url: d.url, storeId: d.storeId } : null;
    },
  },
  permissions: {
    contains: async (p) => !!(p && p.origins), // site access yes, browsingData no
    onAdded: event("permissions.onAdded"),
    onRemoved: event("permissions.onRemoved"),
  },
  action: { setBadgeText: quiet, setBadgeBackgroundColor: quiet, setTitle: quiet },
};
globalThis.fetch = async (url) => ({ text: async () => readFileSync(new URL(url), "utf8") });

function cookie(name, domain) {
  return {
    name, value: "1", domain, hostOnly: !domain.startsWith("."), path: "/", secure: true, httpOnly: false,
    sameSite: "lax", session: true, storeId: "firefox-default", firstPartyDomain: "", partitionKey: null,
  };
}
function tab(id, url) {
  return { id, url, incognito: false, cookieStoreId: "firefox-default", active: false, discarded: false, status: "complete" };
}

await import("../src/background.js");
const settle = async () => {
  for (let i = 0; i < 6; i++) await new Promise((resolve) => setTimeout(resolve, 15));
};
const fire = async (name, ...args) => {
  for (const fn of listeners[name] || []) fn(...args);
  await settle();
};
const ask = async (msg) => {
  const [fn] = listeners["runtime.onMessage"];
  return fn(msg);
};
const cookieSites = () => cookies.map((c) => c.domain.replace(/^\./, "")).sort();
const pendingView = () => Object.fromEntries(Object.entries(local.pending || {}).map(([s, p]) => [s, p.held ? "held" : p.due - now]));

// ---------------------------------------------------------------- the story

local.settings = { enabled: true, setupDone: true, graceSec: 30 };
cookies = [cookie("sid", ".example.com"), cookie("sid", "news.example.org")];
tabs.push(tab(1, "https://www.example.com/"), tab(2, "https://news.example.org/"));
await fire("tabs.onCreated", tabs[0]);
await fire("tabs.onCreated", tabs[1]);
eq(`${scenario}: both sites count as open`, local.open, ["example.com", "example.org"]);

if (scenario === "android-one-closed") {
  // The user closes one tab while the other stays loaded: cleaned after the wait, as on desktop.
  tabs.splice(1, 1);
  await fire("tabs.onRemoved", 2, { windowId: 2, isWindowClosing: false });
  eq(`${scenario}: the closed site waits 30 s`, pendingView(), { "example.org": 30000 });
  now += 31000;
  await fire("alarms.onAlarm", { name: "sweep" });
  eq(`${scenario}: then it is cleaned, the open one is not`, cookieSites(), ["example.com"]);
  eq(`${scenario}: nothing is left waiting`, pendingView(), {});
} else {
  // Every tab goes at once: Android unloaded them in the background (or, on desktop, they were closed).
  tabs.length = 0;
  await fire("tabs.onRemoved", 1, { windowId: 1, isWindowClosing: false });
  await fire("tabs.onRemoved", 2, { windowId: 2, isWindowClosing: false });
  eq(`${scenario}: both sites wait 30 s`, pendingView(), { "example.com": 30000, "example.org": 30000 });
  now += 31000;
  await fire("alarms.onAlarm", { name: "sweep" });
  if (!android) {
    eq(`${scenario}: on desktop both are cleaned when their time is up`, cookieSites(), []);
    eq(`${scenario}: and nothing is left waiting`, pendingView(), {});
  } else {
    eq(`${scenario}: with no tab loaded nothing is cleaned`, cookieSites(), ["example.com", "news.example.org"]);
    eq(`${scenario}: both are held`, pendingView(), { "example.com": "held", "example.org": "held" });
    eq(`${scenario}: and no alarm is set for them`, "sweep" in alarms, false);
    const state = await ask({ type: "state" });
    eq(`${scenario}: the popup is told they are held`, state.pending.map((p) => [p.site, !!p.held]),
      [["example.com", true], ["example.org", true]]);
    const overview = await ask({ type: "overview" });
    eq(`${scenario}: so is the dashboard`, overview.sites.filter((s) => s.held).map((s) => s.site), ["example.com", "example.org"]);

    now += 3 * 3600 * 1000; // hours later the user is back: Firefox loads the tab it shows, first as about:blank
    tabs.push(tab(3, "about:blank"));
    await fire("tabs.onCreated", tabs[0]);
    eq(`${scenario}: a tab again: the wait starts over for both`, pendingView(), { "example.com": 30000, "example.org": 30000 });
    eq(`${scenario}: with an alarm for it`, alarms.sweep && alarms.sweep.when - now, 30000);
    tabs[0].url = "https://www.example.com/";
    await fire("tabs.onUpdated", 3, { url: tabs[0].url }, tabs[0]);
    eq(`${scenario}: the tab that came back keeps its site from being cleaned`, pendingView(), { "example.org": 30000 });
    now += 31000;
    await fire("alarms.onAlarm", { name: "sweep" });
    eq(`${scenario}: the other site, still unloaded, is cleaned`, cookieSites(), ["example.com"]);
    eq(`${scenario}: nothing is left waiting`, pendingView(), {});
    eq(`${scenario}: the clean is logged as automatic`, (local.log || []).map((e) => [e.site, e.kind]), [["example.org", "auto"]]);
  }
}

console.log(`${scenario}: ${pass}/${pass + failed.length} passed`);
for (const f of failed) console.log("  FAILED:", f);
process.exit(failed.length ? 1 : 0);
