# Dustpan: Auto Cookie Cleaner

Firefox add-on (desktop and Android) that deletes a site's cookies shortly after you close
its last tab, except for the sites you choose to keep. On request it clears
what the site stored besides cookies too. Free, every feature unlocked, no
ads, no tracking, optional Ko-fi tip.

Why this one: the add-on people use for this, Cookie AutoDelete, has about
158k daily users on AMO and has not been updated since 2022-12. The design goal
here is "never surprise the user": a wrong delete signs people out of sites
they care about, so correct behaviour matters more than feature count.

Not part of YouTube/Twitch Enhancer: that add-on only runs on youtube.com and
twitch.tv, has no cookie features at all, and this one needs cookie access for
every site (an "all websites" prompt that YTE's users should never be asked
for in an update).

Also on Firefox for Android since 0.3.0: see [Android](#android).

## Name

"Dustpan: Auto Cookie Cleaner", slug `dustpan-cookie-cleaner`, gecko id
`dustpan-cookie-cleaner@c4rcer`, MPL-2.0. AMO search on 2026-11-12: "delete
cookies" and "auto delete cookies" both put Cookie AutoDelete first; "cookie
cleaner" is the phrase most other add-ons use in their names, but its top
results are small (CyberGhost Cookie Cleaner 4.9k, 2022; Cookie Cleaner
(Cookie Eraser) 768). "Auto Cookie Cleaner" carries both "auto" and "cookie
cleaner" without echoing "Cookie AutoDelete". No AMO add-on is called Dustpan
(only "Dustman - AutoClose Tabs"), and an unauthenticated GET on the slug and
the guid returned 404 on 2026-11-12.

## What it does

- **Cleans a site after its last tab closes**, after a grace delay (30 s by
  default; 10 s, 30 s, 1 min or 5 min in the settings). Reopen the site within
  the delay and nothing is deleted.
- **Off after install.** Until the setup in the dashboard is finished, nothing
  is deleted: closing a tab only adds a "Preview" line to the activity list
  ("would have been cleaned: 4 cookies"). The setup explains in plain words
  what will happen and lets the user tick sites to keep, with the sites that
  have an open tab listed first. Turning it on deletes nothing; cleaning starts
  with the next tab closed. No tab opens on install.
- **Keep list with two levels**: keep always, and keep until Firefox closes
  (cleaned about a minute after the next start, unless it is open again by
  then). One click in the toolbar popup keeps the current site; a tick on the
  toolbar button shows a kept site.
- **Restore** for recent cleans: the deleted cookies are kept in
  `storage.session` (memory, never written to disk) for 15 minutes, at most
  4 MB and 500 cleans, and put back with `cookies.set`, HttpOnly, session,
  domain-wide, partitioned and first-party-isolated cookies included. After a
  restore the popup offers to keep that site. Once a restore is no longer
  possible the entry says "Can no longer be restored" (the tooltip says why).
- **Activity list**: site, number of cookies, when and how (automatic, by you,
  at start, preview). Never a cookie's name or value. Last 300 entries.
- **Clean now** for the current site and **Clean everything not kept**, both
  with a confirmation that states the number of cookies (and sites), and an
  Undo afterwards.
- **"Not now"** on the waiting list skips one clean; **Keep** on it keeps the
  site.
- **Import from Cookie AutoDelete**: its exported keep list, in the setup or
  under Sites. A preview shows every site and what was left out before
  anything changes. See [Moving from Cookie AutoDelete](#moving-from-cookie-autodelete).
- **The keep list as a file**: Export under Sites saves it, Import takes it
  back, in this Firefox or another one, through the same preview. See
  [The keep list as a file](#the-keep-list-as-a-file).
- **Site data, as an option** (off by default): with "Also clear what a site
  stored besides cookies" on, a cleaned site also loses its local storage, its
  IndexedDB databases and its service workers. That part can not be restored,
  and every question and message says so. See [Site data](#site-data).

## Moving from Cookie AutoDelete

Cookie AutoDelete (CAD) saves its keep list with "Export Expressions..." on the
"List of Expressions" page of its settings, as `CAD_Expressions_<date>.json`.
The format was read from CAD 3.8.2's source (`Expressions.tsx`, `Libs.ts`,
`CleanupService.ts`, `Global.d.ts`): one list per cookie store, each entry
`{ expression, listType, storeId, cookieNames, cleanSiteData, cleanAllCookies?, id }`.
`shared/cad.js` reads it; the dashboard reads the file, the background says
what an import would do (`import:plan`), and only the confirmed list is written
(`import:apply`, which only adds: a site already kept keeps its level).

| CAD | Dustpan |
| --- | --- |
| `WHITE` (whitelist) | keep always |
| `GREY` (greylist, cleaned at browser restart) | keep until Firefox closes |
| a site on both lists | keep always |
| `example.com`, `*.example.com`, `mail.example.com` | the whole site, example.com |
| a glob (`*` elsewhere), a `/regular expression/`, an IPv4 range | the sites it matches now among the hosts this Firefox has cookies or tabs for; the pattern itself is not kept |
| several expressions in one entry, comma-separated | split the way CAD splits them (not inside a regular expression) |
| `cleanAllCookies: false` with cookie names (keep only those) | the whole site, with a note |
| `cleanAllCookies: false` without names (CAD kept none) | left out |
| a container's list (`firefox-container-N`) | kept in every container, with a note |
| the private-window list (`firefox-private`, `private`) | left out: Dustpan does not run in private windows |
| `_Default:WHITE`, `_Default:GREY` | ignored: they are CAD's options for new entries, not sites |
| local files, IPv6 ranges, what CAD itself refuses | left out, each with its reason |

CAD's settings file (`CAD_CoreSettings_<date>.json`) has no sites in it; the
import recognises it and says which file to take instead. Nothing of the file
is stored, only the sites that were added.

## The keep list as a file

"Export keep list" under Sites saves the keep list as
`dustpan-keep-list-<date>.json`:

```json
{
  "kind": "dustpan-keep-list",
  "version": 1,
  "exported": "2026-12-05T08:30:00.000Z",
  "keep": { "bank.example": "session", "example.com": "always" }
}
```

The sites sorted by name, each with `always` or `session`, and nothing else:
no settings, no activity, no cookies. "Import a keep list" (and the import in
the setup) takes such a file or Cookie AutoDelete's export; `shared/keepfile.js`
knows its own by `kind`. The import goes through the same preview and the same
two messages (`import:plan`, `import:apply`), so it only adds: a site that is
kept already keeps its level, and nothing is ever removed.

A file may be edited by hand. A host name or an address becomes its site, the
same site twice is kept at the longer level (`always`), and an entry that is no
site or has another level is listed as left out, with the reason. A file with
a higher `version` is refused ("saved by a newer version of Dustpan"). Nothing
of the file is stored, only the sites that were added.

## Site data

Off by default: "Also clear what a site stored besides cookies" in the
settings. Ticking it asks Firefox for the optional `browsingData` permission
(Firefox's prompt reads "Clear recent browsing history, cookies, and related
data"), on that click and not before. Unticking it gives the permission back.
If the permission is switched off in about:addons, the setting switches itself
off.

With it on, a clean (automatic, by hand, at Firefox's start) also clears the
site's local storage, its IndexedDB databases and its service workers, and the
activity line reads "cleaned: 9 cookies and site data". None of that can be
put back: Restore is for cookies, its button then reads "Restore cookies", and
every confirmation and result says "Site data can not be put back." A site
without any cookies is cleaned and listed too ("cleaned: site data").

What `browsingData.remove` does in Firefox 147, measured with a test server
that doubles as an HTTP proxy (so that `http://any.name/` is a site on the
usual port):

| Data type | With `hostnames` | Containers and private windows |
| --- | --- | --- |
| `localStorage`, `indexedDB` | exactly the names passed, nothing above or below them; a site on a port of its own needs `host:port` | with `cookieStoreId`: that store only. Without it: every container, and a private window's IndexedDB as well |
| `serviceWorkers` | the name and everything below it, on any port | always everywhere, private windows included; naming a `cookieStoreId` is refused |
| `cache` | not cleared for a host name (a full clear does clear it) | naming a `cookieStoreId` is refused |
| Cache API (`caches`) | no data type removes it | |

More from the same measurements:

- A host name must be exactly what `new URL("http://" + name).host` gives
  back. One name that is not (upper case, Unicode, an IPv6 address without
  brackets, a port that is the usual one) makes Firefox refuse the whole call.
- What embedded content stored is cleared by its own host name, in every site
  it was embedded in. The host name of the embedding site does not reach it.
- A container that no longer exists is refused ("Invalid cookieStoreId").
- Clearing works with the page still open, and right after its tab closed.
- A call takes 10 to 15 ms; 600 host names in one call about 90 ms.
- After `permissions.request` in the dashboard, `browser.browsingData` is
  there at once, in that page and in the running background page.

What Dustpan does with that:

- **Which host names.** While the setting is on, the host names that tabs show
  (with the port, where it is not the usual one) are noted per site in
  `storage.local` (`hosts`, at most 40 per site and 500 sites). A clean passes
  those, the domains of the site's own cookies, and the site with and without
  `www`. A site's entry is dropped when the site has been cleaned, when a site
  that is always kept closes, and at Firefox's start for every site that is
  neither open nor waiting; all of it is dropped when the setting is switched
  off.
- **Every cookie store by name.** Local storage and IndexedDB are cleared with
  one call per readable cookie store, so a private window is never touched.
- **Service workers** are removed for the site's name in one call. That one
  reaches every container and private windows too, which the dashboard and
  the listing say.
- **A preview stays a preview.** With automatic cleaning off, nothing is
  cleared; the preview line says "would have been cleaned: 4 cookies and site
  data".

## The rules

Checked in this order every time before anything is deleted:

1. Dustpan must still have access to the sites' cookies.
2. The site must not be open in any tab, in any window or container.
3. The site must not be on the keep list.
4. Automatic cleaning must be on (otherwise it is only a preview).

**A site** is the registrable domain: the public suffix plus one label, from
the Public Suffix List (both sections, ICANN and private, as Firefox itself
uses them). So `mail.example.com` and `accounts.example.com` are one site,
`shop.example.co.uk` and `news.other.co.uk` are two, and `alice.github.io` and
`bob.github.io` are two. IP addresses and single-label hosts are their own
site. Reader view (also Firefox for Android's, a `readerview.html?url=` page of
its built-in reader add-on), view-source and blob: addresses count as their
page's site.

**Which site a cookie belongs to**: a cookie that Firefox keeps apart per
visited site belongs to that visited site. With first-party isolation that is
its `firstPartyDomain`; with Total Cookie Protection (Firefox's default, cookie
behaviour 5) it is `partitionKey.topLevelSite`. Every other cookie belongs to
the site of its own domain. So an embedded widget's cookies inside a kept site
are kept with it, and are cleaned with the site that embedded them.

**When is a site open**: by default a tab holds on to every site it has shown
since it was opened, until the tab closes. Going back in the tab, or a sign-in
that bounces through another site, then never loses its cookies. A setting
("Also clean a site when I leave it in the same tab") makes only the page a
tab shows now count.

**Firefox starting and quitting**:

- Nothing is cleaned in the first 60 s after Firefox starts, so session restore
  can bring tabs back first. Whatever is due then waits until that minute is
  over, and is dropped if its tab came back.
- While Firefox's "restore previous session?" page is showing, nothing is
  cleaned; the wait is pushed back.
- Quitting Firefox closes every window, which looks the same as the user
  closing windows. Sites that went away with their window and had not been
  cleaned yet are not cleaned at the next start, unless "When Firefox starts,
  clean the sites that were still open when it closed" is on. A site whose
  single tab was closed a moment before quitting is still cleaned (a minute
  after the start).
- With "clean what was still open" on, the sites that were open when Firefox
  closed and did not come back are cleaned a minute after the start.

**Containers**: every container's cookie store is checked, and a site is
cleaned in all of them at once, only when it is open in none of them.

**Private windows**: `"incognito": "not_allowed"`, so the user can not enable
Dustpan there. It never sees private tabs, and Firefox refuses it the private
cookie store. Firefox deletes private cookies itself when the last private
window closes. One thing does reach a private window, and only with site data
switched on: a cleaned site's service workers are removed there too (see
[Site data](#site-data)).

**Site access switched off** (about:addons, Dustpan, Permissions): every event
checks `permissions.contains`. Without access, whatever was waiting is
dropped, nothing new is scheduled, the toolbar button shows "!", and the popup
and the dashboard say "Paused: no access to your sites" with the reason and a
"Give access back" button (`permissions.request`). Getting access back cleans
nothing by itself; only tabs closed after that count.

## Privacy and permissions

- `cookies`, `tabs`, `storage`, `alarms`, and `host_permissions: ["*://*/*"]`.
  Firefox only shows an add-on the cookies of sites it has host access to, so
  the "Access your data for all websites" prompt at install is unavoidable for
  a cookie cleaner. `tabs` is for the addresses of open tabs. No content
  scripts: Dustpan never reads or changes pages.
- Optional: `browsingData`, asked for only when the user switches on the
  clearing of site data and given back when it is switched off. It is used
  for `browsingData.remove` with the host names of a site that is being
  cleaned, and for nothing else.
- `data_collection_permissions: none`, no remote code, no network requests at
  all (the only `fetch` reads the Public Suffix List from the add-on itself).
- `storage.local` holds the settings, the keep list, the waiting list, the
  sites open last time, the container ids seen, the activity list (site and
  count) and a total count of cleaned cookies. Only while site data is cleaned
  too, it also holds the host names of the sites that are open or waiting
  (`hosts`). It never holds a cookie name or value, or anything a page stored;
  the E2E checks that.

## Public Suffix List

`src/vendor/public_suffix_list.dat`, unmodified.

| | |
| --- | --- |
| Source | https://publicsuffix.org/list/public_suffix_list.dat |
| Downloaded | 2026-11-12 |
| Version line | `2026-11-11_17-18-20_UTC`, commit `529030148729033bc6c30dbb05753b805a7d2155` |
| SHA-256 | `c0c17430faf1d0edb352e165dd3e5e6dfe890b1305cf548e20a572e8c46ff399` |
| License | Mozilla Public License 2.0 (header of the file) |

To update it, download the file again from the same address (nowhere else, as
its header asks), replace it, update this table and run the tests.
`shared/psl.js` parses it at runtime (exact, wildcard and exception rules;
Unicode rules converted to punycode with `URL`).

## Known limits

- **Site data has the limits Firefox sets** (see [Site data](#site-data)). The
  HTTP cache and what a site saved with the Cache API can not be cleared for
  one site, and stay. Storage is cleared by host name: a host of the site that
  no tab showed while the setting was on and that no cookie names keeps its
  local storage and IndexedDB (its service workers go). Cleaning a site also
  clears what it stored while embedded in other sites, a kept one included,
  and leaves what other sites stored while embedded in it. Service workers are
  removed in private windows too. None of it can be restored, which is why it
  is off unless the user switches it on.
- **A site with site data but no cookies** is only known while it is open. It
  is cleaned when its last tab closes, but the Sites list and "Clean
  everything not kept" go by cookies and do not find it afterwards.
- **Containers used before install**: Dustpan learns a container's cookie
  store from its tabs. Cookies in a container that has had no tab open since
  Dustpan was installed are not cleaned (and not counted by "Clean everything")
  until a tab opens in it. Cookies created after install always come from a tab
  Dustpan has seen. The `contextualIdentities` permission would remove this
  limit; not shipped in v0.1.0.
- **Restore is for 15 minutes and does not survive closing Firefox** (memory
  only, on purpose). Cookies that expired in the meantime are not put back; the
  message says how many were.
- **Restore puts cookies back, not server sessions**: if a site ended the
  session on its own server in the meantime, the restored cookie is refused by
  the site and the user signs in again.
- Sites open only in a private window are never seen or cleaned (Firefox's job).
- On Android, a site whose tabs Android unloaded is cleaned like a closed
  one, see [Android](#android).

## Android

Listed for Firefox for Android since 0.3.0 (`gecko_android` in the manifest).
What is different there:

- The popup opens from Firefox's menu, Extensions, Dustpan, and fills the
  screen (`html.android` in `popup.css`; on a computer the panel stays 372 px).
- Android stops the content process of a tab in the background when it needs
  the memory. To an add-on that looks like the tab closing (`tabs.onRemoved`,
  `isWindowClosing` false), and `tabs.query` no longer lists the tab, although
  it stays in the tab tray and loads again when it is tapped. Only the tab in
  front is created again (with a new id) when Firefox comes back. So a site
  whose tabs are all unloaded is cleaned like a closed one, and the setup, the
  dashboard and the popup tell Android users to keep the sites they want to
  stay signed in to.
- While Firefox has no loaded tab at all, nothing is cleaned: `runDue` marks
  the due cleans `held` and schedules nothing for them. Once a tab is loaded
  again (`recompute`), every held site waits the full delay from then, so the
  tab the user comes back to saves its site, and the sites still unloaded are
  cleaned after the delay. The popup shows a held site as waiting "once a tab
  is open".
- No "keep until Firefox closes": Android stops and starts Firefox in the
  background, so the end of a session can not be seen. A site on that level
  (from an import or an older setting) is kept always (`keptForGood`), there
  are no session or quit cleans at start, and the setting for sites left open
  at quit and the level select are hidden.
- Restore works while Firefox keeps running: it is memory only, as on a
  computer, and Android may stop Firefox in the background.
- `tabs.onUpdated` with a filter throws there (bug 1713819): Dustpan listens
  without the filter when the filtered call fails.
- Site data is cleared with `browsingData` as on a computer; Firefox for
  Android asks for that permission with its own prompt. The keep list file:
  export goes through Firefox's "Download file?" dialog into Downloads, and
  import opens Android's file picker.

`tests/android_hold_test.mjs` runs `background.js` in Node with a fake
`browser` and a hand-set clock, in three scenarios: every tab unloaded on
Android (held, then cleaned after a tab is back), one tab closed on Android,
and every tab closed on a computer (cleaned as before).

Tested by hand on the Android emulator (Android 16, x86_64) with Firefox for
Android 162.0, with a debug copy under its own gecko id, driven over adb and
Firefox's remote debugging protocol: the setup, a site cleaned 30 s after its
tab was closed, every tab closed (held, then cleaned once a new tab was open),
Android stopping every content process while Firefox was in the background
(both sites held with their cookies; back in Firefox the tab in front came
back and kept its site, signed in, and the unloaded site was cleaned 30 s
later), the popup at 360 and 414 dp and the dashboard at 360 dp without
sideways scrolling, clearing site data after Firefox's prompt, and export and
import of the keep list.

## The background page

`background.js` is a non-persistent event page (an ES module). Firefox stops it
after about 30 s without work and starts it again for a tab event, the alarm or
a message, so no state lives in variables:

| Key | Where | Holds |
| --- | --- | --- |
| `settings` | local | enabled, setup done, grace, the three options |
| `keep` | local | `{ site: "always" \| "session" }` |
| `pending` | local | `{ site: { due, preview, reason } }`, the waiting list; one alarm is set to the earliest `due` |
| `open` | local | the sites in use at the last tab event |
| `prevOpen` | local | `open` as it was when Firefox closed (read once at start) |
| `stores` | local | container cookie store ids seen in tabs |
| `hosts` | local | `{ site: ["host", "host:port"] }`, only while site data is cleaned too |
| `log`, `stats` | local | activity (site and count), total cleaned |
| `boot` | session | set once per Firefox run; empty means Firefox just started |
| `visited` | session | per tab, the sites it has shown |
| `restore` | session | the deleted cookies, for Restore |

Every event and message runs one after another (a promise queue), and each one
first compares the sites in use now with the saved `open`: a site that dropped
out starts its wait, a site that is back stops waiting. The grace delay is an
`alarms` alarm, so a stopped background page is woken on time.

## Layout

```
src/                      everything that ships
  manifest.json
  background.js           tabs -> sites in use, waiting list, cleaning, restore, badge, messages
  popup/                  toolbar popup: status, this site, waiting, recent cleans
  app/                    dashboard (also the options page): setup, sites, activity, settings, support
  shared/psl.js           site of a host / address, from the Public Suffix List
  shared/cad.js           reading Cookie AutoDelete's exported keep list (no storage, no cookies)
  shared/keepfile.js      Dustpan's own keep list as a file: writing, reading, what an import would do
  shared/config.js        defaults and limits
  shared/util.js          small UI helpers, the activity line, texts
  shared/base.css         colors, buttons, lists
  shared/support.*        Ko-fi pill + one-time milestone card: a rating ask first, tips later (from the template)
  shared/more-addons.*    "More free add-ons" card + rate link (same file in every add-on; set `live: true` as listings are approved)
  vendor/                 public_suffix_list.dat (unmodified)
  icons/icon.svg
store-assets/listing.json AMO listing text, category, Ko-fi contributions_url
store-assets/screenshots/ 1280x800 listing images (made by tests/screenshots.py)
tests/                    real-Firefox E2E, suffix-list, CAD and keep-file unit tests, local test server, screenshots
tests/fixtures/           a CAD keep list and settings file, in the exact form CAD 3.8.2 writes them
tools/release.py          build / lint / submit / status / contrib / screenshots
```

## Develop and test

```powershell
python tools/release.py lint                 # build + web-ext lint the zip (expect 0/0/0)
node tests/psl_test.mjs                      # suffix list: 72 cases
node tests/cad_test.mjs                      # Cookie AutoDelete import: 52 cases
node tests/keepfile_test.mjs                 # the keep list as a file: 41 cases
node tests/background_test.mjs               # background helpers: 11 cases
node tests/android_hold_test.mjs             # Android's unloaded tabs: 3 scenarios, 21 checks
python -m pip install selenium pillow        # once, ideally in a venv, for the tests
python tests/e2e_firefox.py                  # all nine sessions, 330 checks, about 10 minutes
python tests/e2e_firefox.py access           # one session by name
python tests/screenshots.py                  # regenerate store screenshots
```

The E2E installs the extracted built zip in throwaway headless, muted Firefox
profiles and visits pages from `tests/server.py` under made-up host names
(`network.dns.localDomains`). The grace delay is set to 3 s (6 s in `suspend`).
In the `data` session the test server doubles as an HTTP proxy, so the made-up
names are sites on the usual port, which is where Firefox keeps storage by
host name; they are declared secure (`dom.securecontext.allowlist`), so that
service workers and the Cache API work over plain http. Never run it against
a real profile.

Result on Firefox 147.0.3 (2026-12-15, version 0.3.0): 330 of 330, plus
72 of 72 in `psl_test.mjs`, 52 of 52 in `cad_test.mjs`, 41 of 41 in
`keepfile_test.mjs`, 11 of 11 in `background_test.mjs` and all three
scenarios (21 checks) in `android_hold_test.mjs`.

| Session | Checks | What it covers |
| --- | --- | --- |
| `main` | 148 | Firefox's default cookie settings (Total Cookie Protection on). Manifest permissions, site data off and its permission not asked for; no tab on install. Off after install: closing a tab only logs a preview, nothing is deleted, "turn on" is refused until the setup is done. The setup: its words, open sites listed first, the summary and button count, nothing deleted when it is turned on. A site cleaned after its last tab closes, not before the delay, HttpOnly, session and domain-wide cookies included, and the server no longer sees the cookie. Keep always from one popup click, never cleaned, refused by both clean buttons. Subdomains grouped; `example.co.uk` vs `other.co.uk` and `alice.github.io` vs `bob.github.io` kept apart. A tab in another window, a tab in a container. The grace delay: reopening inside it, a full new wait after, "Not now". Restore: exact cookies back, HttpOnly too, the site knows the browser again, "Keep this site" after a restore, "Can no longer be restored" after 15 minutes, late restore refused, the memory buffer purged, the 4 MB cap. Partitioned cookies: cleaned and restored with the visited site, a tracker's own cookies apart from its partitioned ones, a kept site keeping what it embeds. Clean now (popup and dashboard) and clean everything: confirmation with the exact numbers, Cancel, Undo. Keep until Firefox closes while it stays open. Same-tab navigation both ways. Turning it off during a wait. The "restore session?" page. A tab closed by the browser itself. Going through the setup again. No cookie name or value in storage.local, the log, the popup or the dashboard. Dashboard keep list, filters, settings, activity. The thank-you card only after 1,000 cookies, "Don't ask again". Ko-fi links. The real toolbar popup, and that it stays 372 px wide. Offered on Firefox for Android too (`gecko_android`); the gear button's name for screen readers; with a mouse, why "Clean everything not kept" is off and the minutes left for Restore stay in tooltips (a touch screen shows them as lines). |
| `fpi` | 14 | `privacy.firstparty.isolate` on: every cookie carries `firstPartyDomain`; an embedded widget's cookies go with the visited site; grace delay, grouping, restore with HttpOnly, keep. Site data switched on: a cleaned site on a port of its own loses its local storage and IndexedDB, a kept one keeps them. |
| `suspend` | 13 | `extensions.background.idle.timeout` 2 s, grace 6 s. The background page is seen "stopped" during the wait; the alarm wakes it and the site is cleaned on time from storage; Restore works from the stopped state; reopening wakes it and cancels the wait; what a tab has visited survives the stop. |
| `access` | 14 | Site access switched off the way about:addons does it: noticed at once, the waiting list dropped, "!" on the button, nothing cleaned, both pages say "Paused" and why, clean buttons refuse; "Give access back" works and cleans nothing by itself; cleaning resumes for tabs closed after that. |
| `restart` | 22 | The add-on stopped and started with Firefox's start reason (`runtime.onStartup`, empty `storage.session`). Keep until Firefox closes ends at the start (cleaned after the minute, not before half of it), unless its tab came back; keep always untouched; a tab closed just before quitting is cleaned after the start; sites that were open at the end are left alone by default and cleaned with the option on; "Not now" still works; cleaning carries on afterwards. |
| `private` | 10 | A private window next to a normal one: Dustpan is not allowed there, sees no private tab, is refused the private store; the same site in a normal tab is cleaned while its private cookies stay; nothing about a private-only site is stored. |
| `import` | 46 | Cookie AutoDelete's keep list. In the setup: its settings file recognised and the right file named; the preview with sites by level, the one already kept left alone, what each pattern matched, what was left out and why, and the five notes; nothing changed until Add, Cancel changes nothing; Add ticks the sites in the setup and finishing keeps their levels. Afterwards the imported sites keep their cookies (a pattern's and the greylisted one's too) while a site in no list is cleaned. From the dashboard: a site waiting to be cleaned stops waiting when an import keeps it; the same list again adds nothing; a text file and an empty export are refused; nothing of the file is stored. Dustpan's own file: an empty keep list saves nothing; Export downloads the sites with their levels, sorted, and nothing else; importing it into a list that lost two sites adds those two and leaves a changed level alone; a file edited by hand (host names, an address, a site twice, upper case, a wrong level, a non-site) with what is added, what is there already and what is left out; an empty file, one from a newer version and one without a list of sites are refused. |
| `data` | 60 | Site data, with the test server as a proxy. The permission is optional and not asked for at install; with the setting off a clean touches cookies only and no host name is noted. Ticking the setting (a real click) asks for the permission and deletes nothing. Then a clean takes local storage, IndexedDB and service workers along: for every host a tab showed, for a host only an embedded frame used (named by a cookie), for a site on a port of its own; a host that nothing named keeps its storage; the Cache API stays; a kept site keeps everything; the noted host names are forgotten afterwards. The activity line, "Restore cookies" and what a restore says; a site without cookies. Containers, and a container that no longer exists. A private window: its local storage, IndexedDB and cookies stay, its service workers go, as the dashboard says. Embedded content both ways. The questions of the popup and the dashboard, "Clean everything not kept", Undo for the cookies. A preview with automatic cleaning off, a site without cookies included. Keep until Firefox closes: cleaned with its site data after the next start, from the host names noted before it. Switching off gives the permission back and forgets the host names; the permission taken away in Firefox switches the setting off. Nothing a page stored ends up in Dustpan's storage. |
| `control` | 3 | The same add-on with the Public Suffix List swapped for "the last two labels are the site": the grouping checks then fail (both `co.uk` sites become one, `github.io` users share one), which proves `main` tests the real list. |

Things measured in Firefox 147 while building this:

- `cookies.getAll({})` leaves out partitioned cookies (Total Cookie Protection
  is on by default, cookie behaviour 5). `partitionKey: {}` together with
  `firstPartyDomain: null` returns every cookie of a store.
- With first-party isolation on, `cookies.getAll` without `firstPartyDomain`
  throws ("the required 'firstPartyDomain' attribute was not set").
- `cookies.set` with the fields read from `getAll` (and `domain` only for
  domain cookies, no `expirationDate` for session cookies) recreates HttpOnly,
  partitioned and first-party-isolated cookies exactly: the JSON of the cookie
  read back is identical.
- In MV3 the install-time `*://*/*` can be switched off by the user. Afterwards
  `cookies.getAll` returns an empty list (no error) and `cookies.remove`
  returns `null`, so a cleaner that does not check would silently do nothing.
  `permissions.onRemoved` fires.
- The private cookie store throws "Extension disallowed access to the private
  cookies storeId" when the add-on is not allowed in private windows.
- `cookies.getAllCookieStores()` lists a container only while it has a tab.
- A browser restart can be simulated for an installed temporary add-on with
  `XPIInternal.BootstrapScope` (`shutdown`, then `startup` with
  `BOOTSTRAP_REASONS.APP_STARTUP`): `runtime.onStartup` fires and
  `storage.session` is empty, `storage.local` is kept. A temporary add-on does
  not survive a real restart, so this is as close as a test gets.

Manual: `about:debugging#/runtime/this-firefox` -> Load Temporary Add-on ->
`src/manifest.json`. Use a separate profile: Dustpan deletes real cookies.

## Release

Submitted to AMO on 2026-11-12: addon id 3126705, slug `dustpan-cookie-cleaner`,
v0.1.0 awaiting review. AMO validation 0 errors, 0 warnings, 0 notices. Read
back: 7 bold headings and no escaped tags, Ko-fi Contribute button, Firefox
desktop only, MPL-2.0, category privacy-security, 3 screenshots 1280x800
(preview ids 449474, 449475, 449476) with the captions from `listing.json`.

0.1.3 (the Cookie AutoDelete import) was submitted on 2026-12-02, with the new
summary and description (8 bold headings) and new screenshots 2 and 3. AMO's
Markdown reads a pair of asterisks as italics, so the description must not
quote a pattern like `*.google.*`.

```powershell
python tools/release.py submit --notes "First release"
python tools/release.py screenshots          # after the listing exists
python tools/release.py status
```

Bump `version` in `src/manifest.json` for every later submit.
