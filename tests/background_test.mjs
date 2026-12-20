// Loads the background page in Node with a stand-in for Firefox's `browser`.
//   node tests/background_test.mjs
// On Firefox for Android tabs.onUpdated takes no filter, and addListener throws
// when it gets one (bug 1713819). That error used to stop the background page
// at that line: no tab, alarm or message listener after it was ever added, so
// nothing was cleaned and the popup got no answer. The stand-in throws the same
// way, and every listener must still be in place. On desktop the filter stays.

const ANDROID_ERROR = "Incorrect argument types for tabs.onUpdated.";
const EVENTS = [
  "tabs.onCreated", "tabs.onUpdated", "tabs.onRemoved", "tabs.onReplaced", "alarms.onAlarm", "runtime.onStartup",
  "runtime.onInstalled", "permissions.onAdded", "permissions.onRemoved", "runtime.onMessage",
].sort();

let pass = 0;
const failed = [];
function eq(label, got, want) {
  const g = JSON.stringify(got);
  const w = JSON.stringify(want);
  if (g === w) pass++;
  else failed.push(`${label}\n    got  ${g}\n    want ${w}`);
}

/**
 * A stand-in for `browser`. Every addListener call is noted with its arguments.
 * Any other call is noted by name and answers with a promise that never
 * settles, so the work it belongs to stops at its first await.
 */
function fakeBrowser(android) {
  const added = [];      // [event, number of arguments] of every addListener call, in order
  const listeners = {};  // event: the arguments of each addListener call that was accepted
  const calls = [];      // every other call
  const node = (path) => new Proxy(function () {}, {
    get(_, key) {
      if (typeof key !== "string" || key === "then") return undefined;
      return node(path ? `${path}.${key}` : key);
    },
    apply(_, __, args) {
      if (path.endsWith(".addListener")) {
        const event = path.slice(0, -".addListener".length);
        added.push([event, args.length]);
        if (android && event === "tabs.onUpdated" && args.length > 1) throw new Error(ANDROID_ERROR);
        (listeners[event] ||= []).push(args);
        return undefined;
      }
      calls.push(path);
      return new Promise(() => {});
    },
  });
  return { browser: node(""), added, listeners, calls, error: null };
}

// The first event fetches the suffix list from the add-on itself: here that fetch never answers.
globalThis.fetch = () => new Promise(() => {});

/** A fresh copy of the background page (the query makes it a module of its own). */
async function load(name, android) {
  const fake = fakeBrowser(android);
  globalThis.browser = fake.browser;
  try {
    await import(`../src/background.js?${name}`);
  } catch (e) {
    fake.error = String((e && e.message) || e);
  }
  return fake;
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 30));

// ---- Firefox for Android
const a = await load("android", true);
eq("Android: the background page loads to the end", a.error, null);
eq("Android: every event has its listener", Object.keys(a.listeners).sort(), EVENTS);
eq("Android: closing a tab, an alarm and a message from the popup or the dashboard all have their listener",
  ["tabs.onRemoved", "alarms.onAlarm", "runtime.onMessage"].map((e) => (a.listeners[e] || []).length), [1, 1, 1]);
eq("Android: tabs.onUpdated is tried with the filter first, then added once without it",
  [a.added.filter(([e]) => e === "tabs.onUpdated"), (a.listeners["tabs.onUpdated"] || []).map((args) => args.length)],
  [[["tabs.onUpdated", 2], ["tabs.onUpdated", 1]], [1]]);
eq("Android: loading the page calls nothing but addListener", a.calls, []);
const [onUpdated] = (a.listeners["tabs.onUpdated"] || [[() => {}]])[0];
onUpdated(7, { status: "loading" }, { id: 7 });
onUpdated(7, { title: "News" }, { id: 7 });
onUpdated(7);
await settle();
eq("Android: a tab change without a new address does no work", a.calls, []);
onUpdated(7, { url: "https://www.example.com/" }, { id: 7, url: "https://www.example.com/" });
await settle();
eq("Android: a new address in a tab sets the work going", a.calls.length > 0, true);

// ---- desktop
const d = await load("desktop", false);
eq("desktop: the background page loads to the end", d.error, null);
eq("desktop: every event has its listener", Object.keys(d.listeners).sort(), EVENTS);
eq("desktop: tabs.onUpdated is added once, with the filter for address changes",
  [d.added.filter(([e]) => e === "tabs.onUpdated").length, (d.listeners["tabs.onUpdated"] || [[]])[0][1]], [1, { properties: ["url"] }]);
eq("desktop: loading the page calls nothing but addListener", d.calls, []);

console.log(`${pass}/${pass + failed.length} passed`);
for (const f of failed) console.log("  FAILED:", f);
process.exit(failed.length ? 1 : 0);
