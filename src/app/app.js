import { wireSupportLinks } from "../shared/support.js";
import { renderMoreAddons } from "../shared/more-addons.js";
import { GRACE_CHOICES, graceLabel, KEEP_ALWAYS, KEEP_SESSION, DATA_PERMISSION } from "../shared/config.js";
import { onAndroid } from "../shared/platform.js";
import {
  $, el, send, cookieCount, siteCount, until, debounce, logItem, requestAccess, cleanedText, restoredText, RESTORE_MINUTES,
  keepLabel, cleanQuestion, sweepQuestion, showWhy,
} from "../shared/util.js";
import { readCadExport, CAD_MAX_BYTES } from "../shared/cad.js";
import { makeKeepFile, readKeepFile } from "../shared/keepfile.js";

const ROWS = 100;
let state = null;
let overview = null;
let filter = "all";
let showAll = false;
// Firefox for Android, found out before the first drawing (see forAndroid below).
let android = false;

// ------------------------------------------------------------ confirm / notice

let confirmAction = null;

function ask(text, yesLabel, action) {
  $("#notice").hidden = true;
  $("#confirmText").textContent = text;
  $("#confirmYes").textContent = yesLabel;
  confirmAction = action;
  $("#confirm").hidden = false;
  $("#confirm").scrollIntoView({ block: "nearest" });
}

function closeConfirm() {
  confirmAction = null;
  $("#confirm").hidden = true;
}

function notice(text, actions = []) {
  $("#noticeText").textContent = text;
  $("#noticeActions").replaceChildren(...actions);
  $("#notice").hidden = false;
}

function undoButton(entries) {
  const back = entries.filter((e) => e.count > 0); // cookies can be put back, site data can not
  if (!back.length) return [];
  return [el("button", {
    class: "btn small", type: "button", id: "undo",
    onclick: () => restore(back.map((e) => e.id)),
  }, back.some((e) => e.data === "cleared") ? "Undo: put the cookies back" : "Undo")];
}

async function restore(ids) {
  const res = await send("restore", { ids });
  const done = (res.results || []).filter((r) => r.ok);
  const actions = [];
  if (done.length === 1) {
    const site = done[0].site;
    actions.push(el("button", {
      class: "btn small", type: "button", id: "keepRestored",
      onclick: async () => {
        await send("keep:set", { site, level: KEEP_ALWAYS });
        notice(`${site} is on your keep list now.`);
        refresh();
      },
    }, `Keep ${site}`));
  }
  notice(restoredText(res.results || []), actions);
  $("#notice").scrollIntoView({ block: "nearest" });
  refresh();
}

// ------------------------------------------------------------ status

function drawStatus() {
  const s = state;
  const box = $("#status");
  const btn = $("#statusBtn");
  btn.className = "btn primary";
  $("#rerunSetup").hidden = !s.settings.setupDone || !$("#setup").hidden;
  if (!s.access) {
    box.dataset.state = "paused";
    $("#statusTitle").textContent = "Paused: no access to your sites";
    $("#statusText").textContent = "Firefox is not letting Dustpan see cookies, so nothing is cleaned and the lists below are empty. Site access was switched off in this add-on's permissions "
      + (android ? "(Firefox's menu, Extensions, Manage extensions, Dustpan, Permissions)." : "(Add-ons and themes, Dustpan, Permissions).");
    btn.textContent = "Give access back";
    btn.dataset.action = "access";
  } else if (s.settings.enabled) {
    box.dataset.state = "on";
    $("#statusTitle").textContent = "Automatic cleaning is on";
    $("#statusText").textContent = `A site is cleaned ${graceLabel(s.settings.graceSec)} after you close its last tab, unless it is on your keep list.`;
    btn.textContent = "Turn off";
    btn.className = "btn";
    btn.dataset.action = "off";
  } else {
    box.dataset.state = "off";
    $("#statusTitle").textContent = "Automatic cleaning is off";
    $("#statusText").textContent = "Dustpan deletes nothing by itself. It only shows what it would clean: look for Preview in the activity list.";
    btn.textContent = s.settings.setupDone ? "Turn on" : "Set up automatic cleaning";
    btn.dataset.action = s.settings.setupDone ? "on" : "setup";
  }
}

// ------------------------------------------------------------ setup

const picks = new Map(); // site -> true / false, only while the setup is open

function openSetup() {
  picks.clear();
  for (const s of overview.sites) if (s.keep) picks.set(s.site, true);
  $("#setup").hidden = false;
  $("#step1").hidden = false;
  $("#step2").hidden = true;
  $("#setupFilter").value = "";
  drawStatus();
  drawSetup();
  $("#setup").scrollIntoView({ block: "start" });
}

function closeSetup() {
  if (importFrom === "setup") closeImport();
  $("#setup").hidden = true;
  if (location.hash === "#setup") history.replaceState(null, "", location.pathname);
  drawStatus();
}

function pickRow(s) {
  const box = el("input", {
    type: "checkbox", checked: !!picks.get(s.site),
    onchange: () => {
      picks.set(s.site, box.checked);
      drawSummary();
    },
  });
  return el("li", { dataset: { site: s.site } }, el("label", {},
    box,
    el("span", { class: "site" }, s.site),
    s.keep === KEEP_SESSION ? el("span", { class: "tag" }, android ? "always on Android" : "until Firefox closes") : null,
    el("span", { class: "muted small-text" }, cookieCount(s.count)),
  ));
}

function setupSites() {
  // Sites worth asking about: they have cookies, or a tab, or are kept already.
  return overview.sites.filter((s) => s.count || s.open || s.keep);
}

function drawSetup() {
  if ($("#setup").hidden) return;
  for (const node of document.querySelectorAll("[data-grace]")) node.textContent = graceLabel(state.settings.graceSec);
  $("#setupData").hidden = !state.settings.siteData;
  const q = $("#setupFilter").value.trim().toLowerCase();
  const all = setupSites().filter((s) => !q || s.site.includes(q));
  const byCount = (a, b) => b.count - a.count || a.site.localeCompare(b.site);
  const open = all.filter((s) => s.open).sort(byCount);
  const other = all.filter((s) => !s.open).sort(byCount);
  $("#setupOpen").replaceChildren(...open.map(pickRow));
  $("#setupOther").replaceChildren(...other.map(pickRow));
  $("#openGroup").hidden = !open.length;
  $("#otherGroup").hidden = !other.length;
  $("#setupNone").hidden = all.length > 0;
  drawSummary();
}

function drawSummary() {
  const all = setupSites();
  const kept = all.filter((s) => picks.get(s.site)).length;
  const rest = all.length - kept;
  let text;
  if (!kept) text = "You are keeping no sites. Every site will be signed out after you close it.";
  else if (!rest) text = `You are keeping ${siteCount(kept)}. Sites you visit later will be signed out after you close them.`;
  else text = `You are keeping ${siteCount(kept)}. The other ${siteCount(rest)}, and sites you visit later, will be signed out after you close them.`;
  $("#setupSummary").textContent = text;
  $("#setupFinish").textContent = kept ? `Turn on automatic cleaning, keeping ${siteCount(kept)}` : "Turn on automatic cleaning, keeping no sites";
}

async function finishSetup() {
  const patch = {};
  for (const s of setupSites()) {
    if (picks.get(s.site)) patch[s.site] = s.keep || KEEP_ALWAYS;
    else if (s.keep) patch[s.site] = null;
  }
  await send("setup:finish", { keep: patch });
  closeSetup();
  await refresh();
  $("#status").scrollIntoView({ block: "start" });
}

// ------------------------------------------------------------ sites

function matches(s) {
  if (filter === "kept") return !!s.keep;
  if (filter === "open") return s.open;
  if (filter === "clean") return !s.keep && !s.open && s.count > 0;
  return true;
}

function siteRow(s, now) {
  const select = el("select", {
    "aria-label": `Keep ${s.site}`,
    onchange: async () => {
      await send("keep:set", { site: s.site, level: select.value || null });
      refresh();
    },
  },
  el("option", { value: "" }, "Not kept"),
  el("option", { value: KEEP_ALWAYS }, "Keep always"),
  // Android offers no "until Firefox closes": a site that has it (from an import) is kept always there.
  !android ? el("option", { value: KEEP_SESSION }, "Keep until Firefox closes")
    : s.keep === KEEP_SESSION ? el("option", { value: KEEP_SESSION }, "Until Firefox closes: always") : null);
  select.value = s.keep || "";
  let status;
  if (s.open) status = el("span", { class: "tag ok" }, "Open");
  else if (s.held) status = el("span", { class: "tag warn" }, `${state.settings.enabled ? "Cleaning" : "Preview"} once a tab is open`);
  else if (s.due) status = el("span", { class: "tag warn", dataset: { due: String(s.due) } }, `${state.settings.enabled ? "Cleaning" : "Preview"} ${until(s.due, now)}`);
  else status = el("span", { class: "muted" }, "Not open");
  // With site data switched on there is something to clean even where there are no cookies.
  const canClean = !s.keep && state.access && (s.count > 0 || state.settings.siteData);
  const q = cleanQuestion(s.site, s.count, state.settings.siteData, s.open);
  return el("tr", { dataset: { site: s.site, keep: s.keep || "", open: s.open ? "1" : "0" } },
    el("td", { class: "site" }, s.site),
    el("td", { class: "num" }, s.count ? s.count.toLocaleString("en") : "0"),
    el("td", {}, status),
    el("td", {}, select),
    el("td", {}, canClean ? el("button", {
      class: "btn small danger", type: "button", dataset: { act: "clean" },
      onclick: () => ask(q.text, q.yes, async () => {
        const res = await send("clean:site", { site: s.site });
        const entries = (res && res.entries) || [];
        notice(res && res.ok ? cleanedText(entries, s.site) : "Nothing was deleted.", undoButton(entries));
      }),
    }, "Clean now") : null));
}

function drawSites() {
  const now = Date.now();
  const q = $("#siteFilter").value.trim().toLowerCase();
  const rows = overview.sites
    .filter((s) => matches(s) && (!q || s.site.includes(q)))
    .sort((a, b) => Number(b.open) - Number(a.open) || b.count - a.count || a.site.localeCompare(b.site));
  const shown = showAll ? rows : rows.slice(0, ROWS);
  $("#siteTable tbody").replaceChildren(...shown.map((s) => siteRow(s, now)));
  $("#siteTable").hidden = !rows.length;
  $("#sitesEmpty").hidden = rows.length > 0;
  $("#showAll").hidden = showAll || rows.length <= ROWS;
  $("#showAll").textContent = `Show all ${rows.length} sites`;
  for (const chip of document.querySelectorAll(".chip")) chip.setAttribute("aria-pressed", String(chip.dataset.filter === filter));
  const btn = $("#cleanAll");
  btn.disabled = !state.access || !state.sweep.sites.length;
  btn.title = state.sweep.sites.length
    ? `${cookieCount(state.sweep.cookies)} from ${siteCount(state.sweep.sites.length)} that are neither open nor kept. You will be asked first.`
    : "Nothing to clean: every site with cookies is open or kept.";
  // Without access the status at the top says why.
  showWhy($("#cleanAllWhy"), btn.disabled && state.access ? btn.title : "");
}

// ------------------------------------------------------------ the keep list as a file
// Export saves Dustpan's own list. Import takes such a file or the keep list of
// Cookie AutoDelete: the file is read here, the background says what importing
// it would do, and nothing is changed until the user has seen that and clicked Add.

let importPlan = null;   // { file, plan } while a preview is showing
let importFrom = "sites"; // where the panel shows: "sites" or "setup"

function exportKeepList() {
  const keep = Object.fromEntries(overview.sites.filter((s) => s.keep).map((s) => [s.site, s.keep]));
  const file = makeKeepFile(keep);
  if (!file.count) {
    $("#exportMsg").textContent = "Your keep list is empty, so there is nothing to export.";
    return;
  }
  const a = el("a", { href: URL.createObjectURL(new Blob([file.text], { type: "application/json" })), download: file.name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  $("#exportMsg").textContent = `Exported ${siteCount(file.count)} as ${file.name}.`;
}

const HOW_TO_EXPORT = "In Cookie AutoDelete's settings, open List of Expressions and click Export Expressions. "
  + "The file it saves is called CAD_Expressions_ followed by a date.";
const NOT_A_LIST = "This file is not a keep list Dustpan can read. It takes a list saved here with Export keep list, or the keep list of Cookie AutoDelete. ";
const READ_ERRORS = {
  json: NOT_A_LIST + HOW_TO_EXPORT,
  shape: NOT_A_LIST + HOW_TO_EXPORT,
  ownShape: "This Dustpan keep list can not be read: there is no list of sites in it. Nothing was changed.",
  ownEmpty: "This Dustpan keep list is empty: there are no sites in it.",
  ownNewer: "This keep list was saved by a newer version of Dustpan than this one. Update Dustpan and import it again. Nothing was changed.",
  settings: "This is Cookie AutoDelete's settings file, which has no sites in it. Its keep list is saved separately: "
    + "in its settings, open List of Expressions and click Export Expressions. That file is called CAD_Expressions_ followed by a date.",
  empty: "This Cookie AutoDelete keep list is empty: there are no sites in it.",
  big: `This file is too large to be a Cookie AutoDelete keep list. ${HOW_TO_EXPORT}`,
  read: "Firefox could not read this file. Nothing was changed.",
  failed: "Something went wrong while reading the list. Nothing was changed.",
};
const WHY = {
  private: "from its list for private windows, where Dustpan does not run",
  none: "Cookie AutoDelete kept none of this site's cookies",
  file: "a local file, not a website",
  nomatch: "a pattern that matches none of the sites in this Firefox right now",
  unsupported: "an IPv6 address range, which Dustpan can not read",
  invalid: "not an address Dustpan can read",
  level: "neither kept always nor kept until Firefox closes",
};

function openImport(from) {
  importFrom = from;
  const input = $("#importFile");
  input.value = "";
  input.click();
}

function closeImport() {
  importPlan = null;
  $("#importBox").hidden = true;
}

function showImportBox() {
  const box = $("#importBox");
  (importFrom === "setup" ? $("#importSlotSetup") : $("#importSlotSites")).append(box);
  box.hidden = false;
  box.scrollIntoView({ block: "nearest" });
}

/** The panel with a message only, and a Close button. */
function importMessage(head, text) {
  importPlan = null;
  $("#importHead").textContent = head;
  $("#importText").textContent = text;
  $("#importLists").replaceChildren();
  $("#importNotes").replaceChildren();
  $("#importYes").hidden = true;
  $("#importNo").textContent = "Close";
  showImportBox();
}

function importGroup(name, title, items, body) {
  return el("details", { class: "import-group", dataset: { group: name } },
    el("summary", {}, `${title} (${items.length})`), body);
}

function siteTags(sites) {
  return el("div", { class: "tags" }, ...sites.map((s) => el("span", { class: "tag" }, s)));
}

function andMore(list, max = 5) {
  if (list.length <= max) return list.join(", ");
  return `${list.slice(0, max).join(", ")} and ${list.length - max} more`;
}

function drawPlan(file, plan) {
  const always = plan.add.filter((a) => a.level === KEEP_ALWAYS).map((a) => a.site);
  const session = plan.add.filter((a) => a.level === KEEP_SESSION).map((a) => a.site);
  $("#importHead").textContent = `From ${file}`;
  let text;
  if (plan.add.length) {
    // plan.own: a list saved by Dustpan itself. Otherwise it is Cookie AutoDelete's, with its own names for the two levels.
    const parts = [];
    if (always.length) parts.push(`${siteCount(always.length)} kept always${plan.own ? "" : " (from its whitelist)"}`);
    if (session.length) parts.push(`${siteCount(session.length)} kept until Firefox closes${plan.own ? "" : " (from its greylist)"}`);
    text = `${siteCount(plan.add.length)} will be added to your keep list: ${parts.join(" and ")}. Nothing is changed until you click Add.`;
  } else if (plan.already.length) {
    text = "Nothing new to add: every site in this list is on your keep list already.";
  } else {
    text = "Nothing to add: none of the entries in this list is a website Dustpan can keep.";
  }
  $("#importText").textContent = text;

  const groups = [];
  if (always.length) groups.push(importGroup("always", "Kept always", always, siteTags(always)));
  if (session.length) groups.push(importGroup("session", "Kept until Firefox closes", session, siteTags(session)));
  if (plan.already.length) {
    groups.push(importGroup("already", "Already on your keep list, left as they are", plan.already,
      el("ul", {}, ...plan.already.map((a) => {
        const label = keepLabel(a.level); // "Kept always", "Kept until Firefox closes"
        return el("li", {}, `${a.site}: ${label[0].toLowerCase()}${label.slice(1)}`);
      }))));
  }
  if (plan.patterns.length) {
    groups.push(importGroup("patterns", "Found by a pattern", plan.patterns,
      el("ul", {}, ...plan.patterns.map((p) => el("li", {}, el("code", {}, p.text), ` matches ${andMore(p.sites, 8)}`)))));
  }
  if (plan.skipped.length) {
    groups.push(importGroup("skipped", "Not imported", plan.skipped,
      el("ul", {}, ...plan.skipped.map((s) => el("li", {}, el("code", {}, s.text), `: ${WHY[s.why] || WHY.invalid}`)))));
  }
  $("#importLists").replaceChildren(...groups);

  const notes = [];
  if (plan.add.length && plan.wider) {
    notes.push(plan.own
      ? "Dustpan keeps whole sites. An entry for mail.example.com keeps everything under example.com."
      : "Dustpan keeps whole sites. An entry for mail.example.com, or for example.com alone, keeps everything under example.com.");
  }
  if (plan.patterns.length) {
    notes.push("A pattern becomes the sites it matches now, among those this Firefox has cookies or tabs for. A site that matches it later is not kept by itself: add it when you meet it.");
  }
  if (plan.partial.length) {
    notes.push(`Cookie AutoDelete kept only some of the cookies of ${andMore(plan.partial)}. Dustpan keeps all of a site's cookies.`);
  }
  if (plan.containers) {
    notes.push("Dustpan's keep list holds in every container, so the sites from Cookie AutoDelete's container lists are kept everywhere.");
  }
  // On Android the level needs a word even when its sites are only among those already kept.
  if (session.length || (android && plan.already.some((a) => a.level === KEEP_SESSION))) {
    notes.push(android
      ? "Kept until Firefox closes: on Android the site stays signed in like one kept always, because Android can stop Firefox in the background at any time."
      : "Kept until Firefox closes: the site stays signed in while Firefox is open and is cleaned about a minute after the next start"
        + (plan.own ? "." : ", like a greylisted site in Cookie AutoDelete."));
  }
  $("#importNotes").replaceChildren(...notes.map((n) => el("li", {}, n)));

  const yes = $("#importYes");
  yes.hidden = !plan.add.length;
  yes.textContent = `Add ${siteCount(plan.add.length)} to the keep list`;
  $("#importNo").textContent = plan.add.length ? "Cancel" : "Close";
  showImportBox();
}

async function importFile(file) {
  const head = `Not imported: ${file.name}`;
  if (file.size > CAD_MAX_BYTES) return importMessage(head, READ_ERRORS.big);
  let text;
  try {
    text = await file.text();
  } catch {
    return importMessage(head, READ_ERRORS.read);
  }
  // Dustpan's own file says what it is. Anything else is read as Cookie AutoDelete's.
  const own = readKeepFile(text);
  let query;
  if (own) {
    if (!own.ok) return importMessage(head, READ_ERRORS[{ empty: "ownEmpty", newer: "ownNewer" }[own.reason] || "ownShape"]);
    query = { own: own.entries };
  } else {
    const got = readCadExport(text);
    if (!got.ok) return importMessage(head, READ_ERRORS[got.reason] || READ_ERRORS.shape);
    query = { items: got.items };
  }
  let res = null;
  try {
    res = await send("import:plan", query);
  } catch {
    res = null;
  }
  if (!res || !res.ok) return importMessage(head, READ_ERRORS.failed);
  importPlan = { file: file.name, plan: res.plan };
  drawPlan(file.name, res.plan);
}

async function applyImport() {
  if (!importPlan) return;
  const { file, plan } = importPlan;
  const res = await send("import:apply", { sites: Object.fromEntries(plan.add.map((a) => [a.site, a.level])) });
  const added = (res && res.added) || [];
  // While the setup is open its ticks decide the keep list when it is finished: tick what was added.
  if (!$("#setup").hidden) for (const site of added) picks.set(site, true);
  const where = importFrom === "setup" ? " They are ticked in the list below." : " The Kept filter below shows them.";
  importMessage(`Imported from ${file}`, added.length
    ? `Added ${siteCount(added.length)} to your keep list.${where}`
    : "Nothing was added: those sites are on your keep list already.");
  await refresh();
}

// ------------------------------------------------------------ activity / settings

function drawLog() {
  const now = Date.now();
  const items = state.log.map((entry) => logItem(entry, now, (e) => restore([e.id])));
  $("#logList").replaceChildren(...items);
  $("#logEmpty").hidden = items.length > 0;
  $("#clearLog").hidden = !items.length;
}

function drawSettings() {
  const s = state.settings;
  const grace = $("#grace");
  const choices = GRACE_CHOICES.includes(s.graceSec) ? GRACE_CHOICES : [...GRACE_CHOICES, s.graceSec].sort((a, b) => a - b);
  if (document.activeElement !== grace) {
    grace.replaceChildren(...choices.map((sec) => el("option", { value: String(sec) }, graceLabel(sec))));
    grace.value = String(s.graceSec);
  }
  $("#onNavigate").checked = s.onNavigate;
  $("#cleanOpenAtQuit").checked = s.cleanOpenAtQuit;
  $("#siteData").checked = s.siteData;
}

/**
 * Site data is cleared with a permission Firefox is only asked for here, on
 * the click that switches the setting on, and that is given back when it is
 * switched off.
 */
async function setSiteData() {
  const box = $("#siteData");
  const msg = $("#siteDataMsg");
  const say = (text) => {
    msg.textContent = text;
    msg.hidden = false;
  };
  msg.hidden = true;
  if (box.checked) {
    let allowed = false;
    try {
      allowed = await browser.permissions.request(DATA_PERMISSION);
    } catch {
      allowed = false;
    }
    const res = allowed ? await send("settings:set", { patch: { siteData: true } }) : null;
    if (res && res.settings && res.settings.siteData) {
      say("On. From now on a cleaned site loses what it stored besides cookies too. Nothing was deleted just now.");
    } else {
      box.checked = false;
      say(allowed ? "Firefox gave the permission, but the setting could not be switched on. Only cookies are deleted."
        : "Firefox did not give the permission, so nothing was changed. Only cookies are deleted.");
    }
  } else {
    await send("settings:set", { patch: { siteData: false } });
    try {
      await browser.permissions.remove(DATA_PERMISSION);
    } catch {
      // Firefox keeps it: the setting is off all the same.
    }
    say("Off. Only cookies are deleted from now on, and the permission has been given back.");
  }
  refresh();
}

// ------------------------------------------------------------ refresh

async function refresh() {
  [state, overview] = await Promise.all([send("state", { tabId: null }), send("overview")]);
  drawStatus();
  drawSetup();
  drawSites();
  drawLog();
  drawSettings();
}

function tick() {
  const now = Date.now();
  for (const node of document.querySelectorAll("#siteTable [data-due]")) {
    node.textContent = `${state.settings.enabled ? "Cleaning" : "Preview"} ${until(Number(node.dataset.due), now)}`;
  }
}

// ------------------------------------------------------------ Firefox for Android

/**
 * What is different on Android, set once before the first drawing. Android can
 * stop Firefox in the background at any time, so "until Firefox closes" counts
 * as always there, is not offered for new sites, and the setting that cleans
 * what was open when Firefox closed does not apply. There are no containers,
 * private browsing happens in tabs, and Dustpan only sees the tabs Firefox has
 * loaded. The desktop text stays as it is in app.html.
 */
function forAndroid() {
  $("#cleanOpenAtQuit").closest(".setting").hidden = true;
  $(`#addLevel option[value="${KEEP_SESSION}"]`).remove();
  $("#addLevel").hidden = true;
  const about = (name) => $(`#about [data-about="${name}"]`);
  const point = (title, text) => [el("strong", {}, title), ` ${text}`];
  about("containers").hidden = true;
  about("private").replaceChildren(...point("Private tabs.", "Dustpan does not run there. Firefox deletes private cookies itself "
    + "when the last private tab closes. One thing reaches them when site data is cleared: Firefox removes a site's service workers "
    + "everywhere at once, private tabs included."));
  about("session").replaceChildren(...point("Kept until Firefox closes.", "Android can stop Firefox in the background at any time, "
    + "and an add-on can not tell that apart from you closing it. So on Android a site at this level, for example from an imported "
    + "greylist, stays signed in like one kept always, and new sites can only be kept always."));
  about("session").before(el("li", { dataset: { about: "unloaded" } }, ...point("Unloaded tabs.", "Dustpan only sees the tabs "
    + "Firefox has loaded. Android can unload tabs in the background, and to an add-on that looks like closing them. While no tab "
    + "is loaded at all, nothing is cleaned. Once a tab is loaded again, a site whose tabs are still unloaded is cleaned like a "
    + "closed one. Keep the sites you want to stay signed in to.")));
  about("unloaded").after(el("li", { dataset: { about: "restore" } }, ...point("Restore.", `It works for ${RESTORE_MINUTES} `
    + "minutes after a clean while Firefox keeps running. Android can stop Firefox in the background, and then what was cleaned "
    + "before can no longer be restored.")));
  $("#neverTouched").replaceChildren(...point("What it never touches.", "A site that is open in a tab Firefox has loaded, and any "
    + "site on your keep list. Android can unload the tabs you are not looking at, so keep the sites you want to stay signed in to."));
}

// ------------------------------------------------------------ wiring

$("#statusBtn").addEventListener("click", async () => {
  const action = $("#statusBtn").dataset.action;
  if (action === "setup") openSetup();
  else if (action === "access") {
    await requestAccess();
    refresh();
  } else {
    const res = await send("enabled:set", { value: action === "on" });
    if (res && res.reason === "setup") openSetup();
    refresh();
  }
});
$("#rerunSetup").addEventListener("click", openSetup);
$("#toStep2").addEventListener("click", () => {
  $("#step1").hidden = true;
  $("#step2").hidden = false;
  drawSetup();
});
$("#setupBack").addEventListener("click", () => {
  $("#step1").hidden = false;
  $("#step2").hidden = true;
});
$("#setupCancel").addEventListener("click", closeSetup);
$("#setupFinish").addEventListener("click", finishSetup);
$("#setupFilter").addEventListener("input", drawSetup);

$("#cleanAll").addEventListener("click", () => {
  const { sites } = state.sweep;
  const q = sweepQuestion(state.sweep, state.settings.siteData);
  ask(q.text, q.yes, async () => {
    const res = await send("clean:all", { sites });
    const entries = (res && res.entries) || [];
    notice(res && res.ok ? cleanedText(entries) : "Nothing was deleted.", undoButton(entries));
  });
});
$("#confirmYes").addEventListener("click", async () => {
  const action = confirmAction;
  closeConfirm();
  if (action) await action();
  refresh();
});
$("#confirmNo").addEventListener("click", closeConfirm);

$("#addForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = $("#addInput");
  const res = await send("keep:add", { input: input.value, level: $("#addLevel").value });
  if (res && res.ok) {
    $("#addMsg").textContent = `${res.site} is on your keep list.`;
    input.value = "";
  } else {
    $("#addMsg").textContent = "That is not a site address. Try something like example.com.";
  }
  refresh();
});

$("#exportBtn").addEventListener("click", exportKeepList);
$("#importBtn").addEventListener("click", () => {
  $("#exportMsg").textContent = "";
  openImport("sites");
});
$("#setupImport").addEventListener("click", () => openImport("setup"));
$("#importFile").addEventListener("change", () => {
  const file = $("#importFile").files[0];
  if (file) importFile(file);
});
$("#importYes").addEventListener("click", applyImport);
$("#importNo").addEventListener("click", closeImport);

for (const chip of document.querySelectorAll(".chip")) {
  chip.addEventListener("click", () => {
    filter = chip.dataset.filter;
    showAll = false;
    drawSites();
  });
}
$("#siteFilter").addEventListener("input", drawSites);
$("#showAll").addEventListener("click", () => {
  showAll = true;
  drawSites();
});

$("#clearLog").addEventListener("click", async () => {
  await send("log:clear");
  refresh();
});

$("#grace").addEventListener("change", async () => {
  await send("settings:set", { patch: { graceSec: Number($("#grace").value) } });
  refresh();
});
$("#siteData").addEventListener("change", setSiteData);
for (const key of ["onNavigate", "cleanOpenAtQuit"]) {
  $("#" + key).addEventListener("change", async () => {
    await send("settings:set", { patch: { [key]: $("#" + key).checked } });
    refresh();
  });
}

window.addEventListener("hashchange", () => {
  if (location.hash === "#setup" && $("#setup").hidden && overview) openSetup();
});

for (const node of document.querySelectorAll("[data-restore-min]")) node.textContent = String(RESTORE_MINUTES);
wireSupportLinks();
renderMoreAddons(document.getElementById("moreAddons")).catch(() => {});

(async () => {
  android = await onAndroid();
  if (android) forAndroid();
  await refresh();
  if (location.hash === "#setup") openSetup();
  const later = debounce(refresh, 200);
  browser.storage.onChanged.addListener((changes, area) => {
    if (area === "local" || "restore" in changes) later();
  });
  setInterval(tick, 500);
  document.body.dataset.ready = "1";
})();
