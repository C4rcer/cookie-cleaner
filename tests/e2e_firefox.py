"""End-to-end test of Dustpan in a real Firefox (Selenium + geckodriver).

  python -m pip install selenium pillow      (once, ideally in a venv)
  python tools/release.py build
  python tests/e2e_firefox.py [main] [fpi] [suspend] [access] [restart] [private] [control] [import] [data]

Installs the built zip (extracted, by path) as a temporary add-on in throwaway
profiles and visits pages served by tests/server.py under made-up host names
(network.dns.localDomains). Every browser runs headless and muted. Nothing here
touches a real Firefox profile.

Sessions (all run when none is named):
  main     the whole add-on with Firefox's default cookie settings (Total
           Cookie Protection on): off and preview, the setup, the grace delay,
           grouping by site, other windows, containers, restore, partitioned
           cookies, the log, clean now, keep levels, same-tab navigation
  fpi      the same core rules with first-party isolation switched on
  suspend  the background page is stopped by Firefox after 2 s without work,
           during the grace delay
  access   site access is switched off after install, and given back
  restart  the add-on is stopped and started again the way a browser restart
           does it: keep until Firefox closes, tabs that were open at the end
  private  a private window next to a normal one
  import   a keep list exported from Cookie AutoDelete, imported in the setup
           and in the dashboard; Dustpan's own keep list saved as a file and
           imported again
  data     what a site stores besides cookies: untouched as installed; with
           the setting switched on, local storage, IndexedDB and service
           workers go with the cookies (every host of the site, containers,
           a port), and what Firefox does not let an add-on clear stays
  control  the same add-on with the suffix list swapped for a guess based on
           dots: the grouping checks of "main" then fail, which proves they
           test the real thing
"""
import json
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server  # noqa: E402
from selenium.webdriver.common.by import By  # noqa: E402
from harness import ADDON_ID, EXT, Fx, check, latest_zip, results, wait  # noqa: E402

PORT = 8975
G = 3  # grace delay used by the tests, in seconds
st = server.STATE
SECRET = "ZQX"  # every secret cookie name and value of the test server contains this

HOSTS = [
    "mail.example.com", "accounts.example.com", "www.example.org",
    "shop.example.co.uk", "news.other.co.uk", "alice.github.io", "bob.github.io",
    "widget.tracker.test", "www.basic.test", "www.kept.test", "www.win.test", "www.box.test", "www.grace.test",
    "www.skip.test", "www.restore.test", "www.restore2.test", "www.expire.test", "top.test", "ptop.test",
    "www.manual.test", "www.session.test", "www.nav-a.test", "www.nav-b.test", "www.off.test", "www.defer.test",
    "www.real.test", "www.priv.test", "www.privonly.test", "www.one.test", "www.two.test", "www.three.test",
    "www.four.test", "www.five.test", "www.six.test", "www.seven.test",
    "www.cadglob1.test", "www.cadglob2.test", "www.cadrx.test", "www.cadnot.test", "www.cadlate.test",
]


def u(host, path="/"):
    return f"http://{host}:{PORT}{path}"


def snap(fx, host, **kw):
    """The cookies of a host, as comparable text."""
    return sorted(json.dumps(c, sort_keys=True) for c in fx.jar(host, **kw))


def gone(fx, host, timeout=G + 4, **kw):
    return wait(lambda: fx.names(host, **kw) == [], timeout, 0.2)


def settle(fx, extra=2.0):
    """Wait until every grace delay that is running now is over."""
    time.sleep(G + extra)


def last_log(fx, site):
    entries = fx.log(site=site)
    return entries[-1] if entries else None


def start(unpacked, prefs=None, grace=G, download_dir=None):
    fx = Fx(unpacked, HOSTS, prefs, download_dir)
    st.reset()
    fx.grace(grace)
    return fx


def enable(fx, keep=None):
    """Finish the setup through the same message the setup page sends."""
    return fx.send("setup:finish", keep=keep or {})


# =================================================================== main

def session_main(unpacked):
    fx = start(unpacked)
    try:
        # ---- install
        man = json.loads((unpacked / "manifest.json").read_text(encoding="utf-8"))
        check("manifest: only cookies, tabs, storage, alarms and site access; clearing site data is asked for later, if at all",
              sorted(man["permissions"]) == ["alarms", "cookies", "storage", "tabs"] and man["host_permissions"] == ["*://*/*"]
              and man.get("optional_permissions") == ["browsingData"] and man["incognito"] == "not_allowed", man)
        check("manifest: no data collection, non-persistent background page",
              man["browser_specific_settings"]["gecko"]["data_collection_permissions"] == {"required": ["none"]}
              and man["background"] == {"scripts": ["background.js"], "type": "module"}, man)
        check("manifest: offered on Firefox for Android too, from Firefox 142 as on desktop",
              man["browser_specific_settings"].get("gecko_android") == {"strict_min_version": "142.0"}
              and man["browser_specific_settings"]["gecko"]["strict_min_version"] == "142.0", man["browser_specific_settings"])
        check("install opens no tab and no window", fx.handles_after_install == 1, fx.handles_after_install)
        check("fresh install: automatic cleaning is off", fx.state()["settings"]["enabled"] is False and fx.state()["settings"]["setupDone"] is False)
        check("site access is granted at install", fx.access() is True)
        check("fresh install: site data is not cleaned, and Firefox has not been asked for the permission to",
              fx.state()["settings"]["siteData"] is False and fx.may_clear_data() is False and "hosts" not in fx.store(None))

        # ---- off: nothing is deleted, only a preview is logged
        t = fx.open(u("mail.example.com", "/?d=example.com"))
        base = fx.names("example.com")
        check("the test site set four cookies, one of them HttpOnly", base == ["js", "sess", "sid_ZQXNAME", "wide"]
              and any(c["httpOnly"] for c in fx.jar("example.com")), base)
        fx.open_popup(t)
        check("popup while off: says so and offers the setup", fx.xtext("#statusTitle") == "Automatic cleaning is off"
              and fx.xtext("#statusBtn") == "Set up automatic cleaning" and "deletes nothing by itself" in fx.xtext("#statusText"), fx.xtext("#statusText"))
        check("popup while off: the site by its registrable domain, with its cookie count",
              fx.xtext("#siteName") == "example.com" and fx.xtext("#siteCount") == "4 cookies", (fx.xtext("#siteName"), fx.xtext("#siteCount")))
        check("popup while off: 'would be cleaned', not 'will be'", fx.xtext("#siteState").startswith("Would be cleaned 3 seconds after")
              and "if automatic cleaning were on" in fx.xtext("#siteState"), fx.xtext("#siteState"))
        check("popup: the gear button has a name for screen readers, the same as its tooltip",
              fx.xjs("const b = document.getElementById('btnOptions'); return [b.getAttribute('aria-label'), b.title];")
              == ["Keep list, activity and settings", "Keep list, activity and settings"])
        off_all = fx.xjs("return document.getElementById('cleanAll').disabled")
        why_all = fx.xtext("#cleanAllWhy")
        check("popup: with a mouse, why 'Clean everything not kept' is disabled stays in its tooltip (touch screens show it as a line)",
              why_all == ("Nothing to clean: every site with cookies is open or kept." if off_all else "") and not fx.shown("#cleanAllWhy"),
              (off_all, why_all))
        fx.close(t)
        p = wait(lambda: fx.pending().get("example.com"), 3)
        check("off: closing the tab only schedules a preview", bool(p) and p["preview"] is True, p)
        fx.open_popup(fx.page_tab_id())
        check("popup while off: the waiting list is labelled as a preview", fx.xtext("#pendingTitle") == "Would be cleaned (preview)"
              and fx.xtexts("#pendingList .site") == ["example.com"] and not fx.shown('#pendingList [data-act="skip"]'), fx.xtext("#pendingTitle"))
        settle(fx)
        check("off: nothing is deleted after the grace delay", fx.names("example.com") == base, fx.names("example.com"))
        log = fx.log()
        check("off: the log holds one preview entry with site and count", len(log) == 1 and log[0]["kind"] == "preview"
              and log[0]["site"] == "example.com" and log[0]["count"] == 4, log)
        check("off: turning it on is refused until the setup is done", fx.send("enabled:set", value=True) == {"ok": False, "reason": "setup"}
              and fx.settings().get("enabled") is not True, fx.settings())

        # ---- the setup
        t_acc = fx.open(u("accounts.example.com"))
        t_shop = fx.open(u("shop.example.co.uk"))
        t_org = fx.open(u("www.example.org"))
        fx.close(t_org)
        settle(fx)
        before = snap(fx, "example.com") + snap(fx, "example.co.uk") + snap(fx, "example.org")
        fx.open_app("#setup")
        check("setup opens on step 1 and nothing else is switched on", fx.shown("#step1") and not fx.shown("#step2") and fx.settings().get("enabled") is not True)
        words = fx.xtext("#step1")
        check("setup explains in plain words: what happens, signed out, never touched, restore, nothing deleted now",
              "waits 3 seconds and then deletes that site's cookies" in words and "You will be signed out." in words
              and "still open in any tab, window or container" in words and "Restore puts the cookies back" in words
              and "gone for good" in words and "Nothing is deleted when you turn it on." in words, words)
        fx.click("#toStep2")
        open_sites = fx.xtexts("#setupOpen .site")
        other_sites = fx.xtexts("#setupOther .site")
        check("setup lists the sites with open tabs first", sorted(open_sites) == ["example.co.uk", "example.com"] and other_sites == ["example.org"]
              and fx.xjs("return !!(document.querySelector('#openGroup').compareDocumentPosition(document.querySelector('#otherGroup')) & 4);"),
              (open_sites, other_sites))
        check("setup: nothing is ticked to begin with, and it says what that means",
              fx.xjs("return document.querySelectorAll('#step2 input:checked').length") == 0
              and "keeping no sites" in fx.xtext("#setupSummary") and "keeping no sites" in fx.xtext("#setupFinish"), fx.xtext("#setupSummary"))
        fx.click('#setupOpen li[data-site="example.co.uk"] input')
        check("setup: the summary and the button count the ticked sites", "keeping 1 site." in fx.xtext("#setupSummary")
              and "The other 2 sites" in fx.xtext("#setupSummary") and fx.xtext("#setupFinish") == "Turn on automatic cleaning, keeping 1 site",
              (fx.xtext("#setupSummary"), fx.xtext("#setupFinish")))
        fx.click("#setupFinish")
        check("setup done: cleaning is on and the ticked site is kept", wait(lambda: fx.settings().get("enabled") is True, 5)
              and fx.settings().get("setupDone") is True and fx.keep() == {"example.co.uk": "always"}, (fx.settings(), fx.keep()))
        check("turning it on deletes nothing and leaves nothing waiting",
              snap(fx, "example.com") + snap(fx, "example.co.uk") + snap(fx, "example.org") == before and fx.pending() == {})
        check("dashboard shows it is on", wait(lambda: fx.xtext("#statusTitle") == "Automatic cleaning is on", 5) and not fx.shown("#setup"), fx.xtext("#statusTitle"))
        fx.close(t_acc, t_shop)
        check("first real clean: example.com goes after its tab closed", gone(fx, "example.com"))
        check("the ticked site keeps its cookies", fx.names("example.co.uk") == ["js", "sess", "sid_ZQXNAME"], fx.names("example.co.uk"))

        # ---- the basic rule, with its timing
        t = fx.open(u("www.basic.test", "/?d=basic.test"))
        fx.open_popup(t)
        check("popup while on: 'will be cleaned 3 seconds after you close its last tab'", fx.xtext("#statusTitle") == "Automatic cleaning is on"
              and fx.xtext("#siteState") == "Will be cleaned 3 seconds after you close its last tab.", fx.xtext("#siteState"))
        t0 = time.time()
        fx.close(t)
        p = wait(lambda: fx.pending().get("basic.test"), 2)
        check("closing the last tab starts the wait", bool(p) and p["preview"] is False and p["reason"] == "closed"
              and abs(p["due"] / 1000 - (t0 + G)) < 1.2, p)
        time.sleep(max(0, t0 + G - 1.3 - time.time()))
        check("nothing is deleted before the wait is over", fx.names("basic.test") == ["js", "sess", "sid_ZQXNAME", "wide"], fx.names("basic.test"))
        ok = gone(fx, "basic.test")
        took = time.time() - t0
        check("all four cookies are deleted when it is over: HttpOnly, session and domain-wide ones too", ok and G - 0.5 <= took <= G + 3, took)
        e = last_log(fx, "basic.test")
        check("the log entry: site and number, nothing else", bool(e) and e["kind"] == "auto" and e["count"] == 4
              and sorted(e) == ["at", "count", "id", "kind", "site"], e)
        st.reset()
        t = fx.open(u("www.basic.test"))
        check("the site no longer knows the browser", st.requests("www.basic.test", "/")[-1]["cookie"] == "", st.requests("www.basic.test"))
        fx.close(t)
        gone(fx, "basic.test")

        # ---- keep always: one click in the popup, never cleaned
        t = fx.open(u("www.kept.test"))
        fx.open_popup(t)
        fx.click("#keepAlways")
        check("one click in the popup adds the current site to the keep list", wait(lambda: fx.keep().get("kept.test") == "always", 3), fx.keep())
        check("popup: the kept site says so and offers no clean button", wait(lambda: fx.xtext("#siteState") == "On your keep list. Dustpan never cleans it.", 3)
              and not fx.shown("#cleanSite") and not fx.shown("#keepAlways") and fx.shown("#unkeep"), fx.xtext("#siteState"))
        check("toolbar button shows a tick on a kept site's tab", wait(lambda: fx.badge(t) == "✓", 3), fx.badge(t))
        kept = snap(fx, "kept.test")
        fx.close(t)
        time.sleep(0.6)
        check("a kept site is not even put on the waiting list", "kept.test" not in fx.pending(), fx.pending())
        settle(fx)
        check("a kept site is never cleaned", snap(fx, "kept.test") == kept and fx.log(site="kept.test") == [])
        r = fx.send("clean:site", site="kept.test")
        check("'clean now' refuses a kept site", r == {"ok": False, "reason": "kept"} and snap(fx, "kept.test") == kept, r)
        fx.send("clean:all", sites=["kept.test"])
        check("'clean everything' skips a kept site even when asked for it", snap(fx, "kept.test") == kept)

        # ---- grouping by site
        m = fx.open(u("mail.example.com", "/?d=example.com"))
        a = fx.open(u("accounts.example.com"))
        both = snap(fx, "example.com")
        fx.close(m)
        time.sleep(0.6)
        check("two subdomains are one site: closing one of them schedules nothing", "example.com" not in fx.pending(), fx.pending())
        settle(fx)
        check("subdomains grouped: nothing cleaned while the other subdomain is open", snap(fx, "example.com") == both and len(both) == 7, len(both))
        fx.close(a)
        check("subdomains grouped: both are cleaned together once the last one closes",
              gone(fx, "example.com") and last_log(fx, "example.com")["count"] == 7, last_log(fx, "example.com"))
        n = fx.open(u("news.other.co.uk"))
        s = fx.open(u("shop.example.co.uk"))
        fx.keep_set("example.co.uk", None)
        other = snap(fx, "other.co.uk")
        fx.close(s)
        check("two sites under co.uk are two sites: one is cleaned", gone(fx, "example.co.uk") and last_log(fx, "example.co.uk")["count"] == 3)
        check("two sites under co.uk are two sites: the other, still open, is untouched", snap(fx, "other.co.uk") == other and len(other) == 3)
        fx.close(n)
        gone(fx, "other.co.uk")
        al = fx.open(u("alice.github.io"))
        bo = fx.open(u("bob.github.io"))
        bob = snap(fx, "bob.github.io")
        fx.close(al)
        check("alice.github.io and bob.github.io are two sites (private section of the suffix list)",
              gone(fx, "alice.github.io") and snap(fx, "bob.github.io") == bob and last_log(fx, "alice.github.io")["site"] == "alice.github.io")
        fx.close(bo)
        gone(fx, "bob.github.io")

        # ---- a tab in another window
        t1 = fx.open(u("www.win.test"))
        w2, t2 = fx.new_window(u("www.win.test"))
        win = snap(fx, "win.test")
        fx.close(t1)
        settle(fx)
        check("still open in another window: not cleaned, not waiting", snap(fx, "win.test") == win and "win.test" not in fx.pending())
        fx.close_window(w2)
        p = wait(lambda: fx.pending().get("win.test"), 2)
        check("closing that window starts the wait", bool(p) and p["reason"] == "window", p)
        check("cleaned once the other window is closed too", gone(fx, "win.test"))

        # ---- a tab in a container
        t1 = fx.open(u("www.box.test"))
        t2 = fx.open(u("www.box.test"), cookieStoreId="firefox-container-1")
        check("container tab has its own cookies", len(fx.jar("box.test", store="firefox-container-1")) == 3 and len(fx.jar("box.test", store="firefox-default")) == 3)
        box = snap(fx, "box.test")
        fx.close(t1)
        settle(fx)
        check("still open in a container: not cleaned in any cookie store", snap(fx, "box.test") == box and "box.test" not in fx.pending())
        fx.close(t2)
        check("cleaned in the default store and in the container once it is open nowhere",
              gone(fx, "box.test") and last_log(fx, "box.test")["count"] == 6, last_log(fx, "box.test"))
        t2 = fx.open(u("www.box.test"), cookieStoreId="firefox-container-2")
        fx.close(t2)
        check("a site that was only open in a container is cleaned there", gone(fx, "box.test", store="firefox-container-2"))

        # ---- the grace delay
        t = fx.open(u("www.grace.test"))
        grace = snap(fx, "grace.test")
        fx.close(t)
        wait(lambda: "grace.test" in fx.pending(), 2)
        time.sleep(1.0)
        t = fx.open(u("www.grace.test"))
        check("reopening inside the grace delay takes the site off the waiting list", "grace.test" not in fx.pending(), fx.pending())
        settle(fx)
        check("reopened inside the grace delay: nothing deleted", fx.names("grace.test") == ["js", "sess", "sid_ZQXNAME"] and len(grace) == 3
              and fx.log(site="grace.test") == [], fx.names("grace.test"))
        t0 = time.time()
        fx.close(t)
        time.sleep(G - 1.3)
        still = fx.names("grace.test")
        ok = gone(fx, "grace.test")
        check("closed again: a full new wait, then cleaned", len(still) == 3 and ok and time.time() - t0 >= G - 0.5, (still, time.time() - t0))
        t = fx.open(u("www.skip.test"))
        fx.close(t)
        wait(lambda: "skip.test" in fx.pending(), 2)
        fx.open_popup(fx.page_tab_id())
        check("popup shows what is waiting, with a countdown", fx.xtext("#pendingTitle") == "Waiting to be cleaned"
              and fx.xtexts("#pendingList .site") == ["skip.test"] and fx.xtext("#pendingList .when").startswith("in "), fx.xtext("#pendingList"))
        fx.click('#pendingList [data-act="skip"]')
        check("'Not now' takes it off the waiting list", wait(lambda: "skip.test" not in fx.pending(), 3))
        settle(fx)
        check("'Not now': the site keeps its cookies this time", len(fx.names("skip.test")) == 3)

        # ---- restore
        t = fx.open(u("www.restore.test", "/?d=restore.test"))
        want = snap(fx, "restore.test")
        fx.close(t)
        check("restore: the site is cleaned first", gone(fx, "restore.test") and len(want) == 4)
        fx.open_popup(fx.page_tab_id())
        check("popup lists the clean with a Restore button", fx.xtexts("#recentList .log-item .site")[0] == "restore.test"
              and fx.shown('#recentList .log-item[data-site="restore.test"] [data-restore="can"]'))
        mins = '#recentList .log-item[data-site="restore.test"] .log-meta .touch-only'
        check("with a mouse, the minutes left for Restore stay in the button's tooltip (touch screens show them after the line)",
              fx.xtext(mins) in ("(15 min left)", "(14 min left)") and not fx.shown(mins), fx.xtext(mins))
        fx.click('#recentList .log-item[data-site="restore.test"] [data-restore="can"]')
        check("restore puts every cookie back exactly as it was: HttpOnly, session and domain-wide included",
              wait(lambda: snap(fx, "restore.test") == want, 5), snap(fx, "restore.test"))
        check("popup says what was put back", fx.xtext("#noticeText") == "Put back 4 cookies for restore.test. Reload the page to be signed in again.", fx.xtext("#noticeText"))
        e = last_log(fx, "restore.test")
        check("the entry is marked restored, in the log and in the popup", e.get("restored") == 4
              and wait(lambda: fx.xtext('#recentList .log-item[data-site="restore.test"] [data-restore="done"]') == "Restored", 3), e)
        st.reset()
        t = fx.open(u("www.restore.test"))
        check("the site knows the browser again", "sid_ZQXNAME=ZQXVALUE7731-www.restore.test" in st.requests("www.restore.test", "/")[-1]["cookie"])
        fx.close(t)
        gone(fx, "restore.test")
        t = fx.open(u("www.restore2.test"))
        fx.close(t)
        gone(fx, "restore2.test")
        fx.open_popup(fx.page_tab_id())
        fx.click('#recentList .log-item[data-site="restore2.test"] [data-restore="can"]')
        wait(lambda: fx.shown("#keepRestored"), 3)
        check("after a restore the popup offers to keep the site", fx.xtext("#keepRestored") == "Keep restore2.test")
        fx.click("#keepRestored")
        check("one click keeps the restored site", wait(lambda: fx.keep().get("restore2.test") == "always", 3))

        t = fx.open(u("www.expire.test"))
        fx.close(t)
        gone(fx, "expire.test")
        eid = last_log(fx, "expire.test")["id"]
        fx.api("""
          const got = await browser.storage.session.get("restore");
          for (const e of got.restore) if (e.id === arguments[0]) e.at -= 16 * 60000;
          await browser.storage.session.set({ restore: got.restore });""", eid)
        fx.open_popup(fx.page_tab_id())
        gone_el = '#recentList .log-item[data-site="expire.test"] [data-restore="gone"]'
        check("after 15 minutes the popup says a restore is no longer possible, and why", fx.xtext(gone_el) == "Can no longer be restored"
              and "gone for good" in fx.xjs("return document.querySelector(arguments[0]).title", gone_el)
              and not fx.shown('#recentList .log-item[data-site="expire.test"] [data-restore="can"]'), fx.xtext(gone_el))
        r = fx.send("restore", ids=[eid])
        check("a late restore is refused and sets nothing", r["results"] == [{"id": eid, "ok": False}] and fx.names("expire.test") == [], r)
        fx.api("browser.alarms.create('purge', { when: Date.now() + 200 });")
        check("the expired cookies are dropped from memory", wait(lambda: all(e["id"] != eid for e in fx.sess("restore").get("restore", [])), 5))

        # ---- partitioned cookies (Total Cookie Protection)
        tw = fx.open(u("widget.tracker.test"))
        tt = fx.open(u("top.test", "/embed?w=widget.tracker.test"))
        wait(lambda: len(fx.jar("widget.tracker.test", top="top.test")) == 2, 5)
        part = fx.jar("widget.tracker.test", top="top.test")
        check("the embedded widget's cookies are partitioned under the visited site",
              sorted(c["name"] for c in part) == ["fhttp", "fjs"] and all(c["partitionKey"]["topLevelSite"] == "http://top.test" for c in part), part)
        own = snap(fx, "widget.tracker.test", top=False)
        fx.close(tw)
        check("closing the tracker's own tab cleans its own cookies", wait(lambda: fx.names("widget.tracker.test", top=False) == [], G + 4, 0.2) and len(own) == 3)
        check("but not the ones it holds inside a site that is still open", len(fx.jar("widget.tracker.test", top="top.test")) == 2)
        tw = fx.open(u("widget.tracker.test"))
        own = snap(fx, "widget.tracker.test", top=False)
        want = snap(fx, "top.test") + snap(fx, "widget.tracker.test", top="top.test")
        fx.close(tt)
        check("closing the visited site cleans its cookies and the partitioned ones under it",
              gone(fx, "top.test") and fx.jar("widget.tracker.test", top="top.test") == [] and last_log(fx, "top.test")["count"] == 3, last_log(fx, "top.test"))
        check("the tracker's own cookies, with its tab open, are untouched", snap(fx, "widget.tracker.test", top=False) == own and len(own) == 3)
        r = fx.send("restore", ids=[last_log(fx, "top.test")["id"]])
        check("restore puts partitioned cookies back into their partition",
              snap(fx, "top.test") + snap(fx, "widget.tracker.test", top="top.test") == want and r["results"][0]["set"] == 3, r)
        fx.send("clean:site", site="top.test")
        fx.keep_set("ptop.test", "always")
        tp = fx.open(u("ptop.test", "/embed?w=widget.tracker.test"))
        wait(lambda: len(fx.jar("widget.tracker.test", top="ptop.test")) == 2, 5)
        fx.close(tp, tw)
        gone(fx, "widget.tracker.test", top=False)
        settle(fx, 1.0)
        check("a kept site keeps the partitioned cookies of what it embeds, even when that tracker itself is cleaned",
              len(fx.jar("widget.tracker.test", top="ptop.test")) == 2 and fx.names("ptop.test") == ["top"], fx.jar("widget.tracker.test"))

        # ---- clean now: this site
        t = fx.open(u("www.manual.test"))
        fx.open_popup(t)
        fx.click("#cleanSite")
        check("clean now asks first and states the number of cookies", fx.shown("#confirm")
              and fx.xtext("#confirmText") == "Delete 3 cookies for manual.test now? You will be signed out of it."
              and fx.xtext("#confirmYes") == "Delete 3 cookies", fx.xtext("#confirmText"))
        fx.click("#confirmNo")
        check("Cancel deletes nothing", not fx.shown("#confirm") and len(fx.names("manual.test")) == 3)
        fx.click("#cleanSite")
        fx.click("#confirmYes")
        check("confirmed: the site is cleaned although its tab is open", wait(lambda: fx.names("manual.test") == [], 5)
              and last_log(fx, "manual.test")["kind"] == "manual" and last_log(fx, "manual.test")["count"] == 3)
        check("the popup reports it and offers Undo", wait(lambda: fx.xtext("#noticeText") == "Deleted 3 cookies for manual.test.", 3) and fx.shown("#undo"), fx.xtext("#noticeText"))
        fx.click("#undo")
        check("Undo puts them back", wait(lambda: len(fx.names("manual.test")) == 3, 5))
        fx.close(t)
        gone(fx, "manual.test")

        # ---- keep until Firefox closes (while Firefox stays open)
        t = fx.open(u("www.session.test"))
        fx.open_popup(t)
        fx.click("#keepSession")
        check("popup: keep until Firefox closes", wait(lambda: fx.keep().get("session.test") == "session", 3)
              and wait(lambda: fx.xtext("#siteState") == "Kept until Firefox closes. It is cleaned the next time Firefox starts.", 3), fx.xtext("#siteState"))
        sess = snap(fx, "session.test")
        fx.close(t)
        settle(fx)
        check("kept until Firefox closes: closing its tab cleans nothing", snap(fx, "session.test") == sess and "session.test" not in fx.pending()
              and fx.log(site="session.test") == [])

        # ---- moving on to another site in the same tab
        t = fx.open(u("www.nav-a.test"))
        fx.nav(t, u("www.nav-b.test"))
        settle(fx)
        check("default: a tab holds on to a site it has left, so Back still works", len(fx.names("nav-a.test")) == 3 and "nav-a.test" not in fx.pending(), fx.pending())
        fx.close(t)
        check("closing that tab cleans every site it had visited", gone(fx, "nav-a.test") and gone(fx, "nav-b.test"))
        fx.send("settings:set", patch={"onNavigate": True})
        t = fx.open(u("www.nav-a.test"))
        fx.nav(t, u("www.nav-b.test"))
        check("option on: leaving a site in the same tab starts its wait", wait(lambda: "nav-a.test" in fx.pending(), 2), fx.pending())
        check("option on: the site that was left is cleaned, the one being shown is not", gone(fx, "nav-a.test") and len(fx.names("nav-b.test")) == 3)
        fx.nav(t, u("www.nav-a.test"))
        fx.nav(t, u("www.nav-b.test"))
        wait(lambda: "nav-a.test" in fx.pending(), 2)
        fx.nav(t, u("www.nav-a.test"))
        check("option on: going back inside the grace delay stops the wait", "nav-a.test" not in fx.pending())
        fx.send("settings:set", patch={"onNavigate": False})
        fx.close(t)
        gone(fx, "nav-a.test")
        gone(fx, "nav-b.test")

        # ---- switched off in the middle of a wait
        t = fx.open(u("www.off.test"))
        fx.close(t)
        wait(lambda: "off.test" in fx.pending(), 2)
        fx.open_popup(fx.page_tab_id())
        fx.click("#statusBtn")
        check("Turn off in the popup stops everything that was waiting", wait(lambda: fx.settings()["enabled"] is False, 3) and fx.pending() == {}, fx.pending())
        settle(fx)
        check("switched off during the wait: nothing deleted", len(fx.names("off.test")) == 3)
        check("after the setup the popup offers a plain Turn on", fx.xtext("#statusBtn") == "Turn on")
        fx.click("#statusBtn")
        check("Turn on: on again, and nothing is cleaned for what happened while it was off",
              wait(lambda: fx.settings()["enabled"] is True, 3) and fx.pending() == {} and len(fx.names("off.test")) == 3)

        # ---- Firefox asking whether to restore the last session
        t = fx.open(u("www.defer.test"))
        fx.page_get("about:sessionrestore")
        fx.close(t)
        settle(fx)
        p = fx.pending().get("defer.test")
        check("while Firefox shows its 'restore session?' page nothing is cleaned, the wait is pushed back",
              len(fx.names("defer.test")) == 3 and bool(p) and p["due"] / 1000 - time.time() > 30, p)
        fx.send("pending:cancel", site="defer.test")
        fx.page_get("about:blank")

        # ---- clean everything not kept
        for i, host in enumerate(["www.one.test", "www.two.test"]):
            for k in range(i + 2):
                fx.set_cookie(url=f"http://{host}/", name=f"left{k}", value="x", expirationDate=int(time.time()) + 3600)
        to = fx.open(u("www.three.test"))
        s0 = fx.state()
        sweep = s0["sweep"]
        every = fx.jar()
        open_and_kept = snap(fx, "three.test") + snap(fx, "kept.test") + snap(fx, "session.test") + snap(fx, "ptop.test") + snap(fx, "restore2.test")
        check("the count for 'clean everything' leaves out open and kept sites",
              {"one.test", "two.test", "off.test", "skip.test", "defer.test", "example.org"} <= set(sweep["sites"])
              and not {"three.test", "kept.test", "session.test", "ptop.test", "restore2.test"} & set(sweep["sites"]), sweep)
        fx.open_app()
        fx.click("#cleanAll")
        n_sites, n_cookies = len(sweep["sites"]), sweep["cookies"]
        text = fx.xtext("#confirmText")
        check("clean everything asks first and states the number of sites and cookies",
              fx.shown("#confirm") and text.startswith(f"Delete {n_cookies} cookies from {n_sites} sites? You will be signed out of them.")
              and f"Sites with an open tab ({sweep['open']}) and sites on your keep list ({sweep['kept']}) are left alone." in text
              and fx.xtext("#confirmYes") == f"Delete {n_cookies} cookies from {n_sites} sites", text)
        fx.click("#confirmNo")
        check("Cancel deletes nothing", len(fx.jar()) == len(every))
        fx.click("#cleanAll")
        fx.click("#confirmYes")
        wait(lambda: fx.shown("#notice"), 8)
        left = fx.jar()
        check("confirmed: exactly the stated number of cookies is deleted", len(every) - len(left) == n_cookies
              and fx.xtext("#noticeText") == f"Deleted {n_cookies} cookies from {n_sites} sites.", (len(every), len(left), fx.xtext("#noticeText")))
        check("open and kept sites are untouched",
              snap(fx, "three.test") + snap(fx, "kept.test") + snap(fx, "session.test") + snap(fx, "ptop.test") + snap(fx, "restore2.test") == open_and_kept)
        check("every site that was neither open nor kept is empty", all(fx.names(s) == [] for s in ["one.test", "two.test", "off.test", "skip.test", "defer.test", "example.org"]))
        fx.click("#undo")
        check("Undo after clean everything puts all of it back",
              wait(lambda: sorted(json.dumps(c, sort_keys=True) for c in fx.jar()) == sorted(json.dumps(c, sort_keys=True) for c in every), 8), len(fx.jar()))
        fx.close(to)
        gone(fx, "three.test")

        # ---- the restore buffer has a size limit
        big = ["www.four.test", "www.five.test", "www.six.test", "www.seven.test", "www.one.test", "www.two.test", "www.three.test", "www.basic.test"]
        fx.send("clean:all", sites=[h[4:] for h in big])
        fx.api("""
          const exp = Math.floor(Date.now() / 1000) + 3600;
          const value = "v".repeat(3900);
          for (const host of arguments[0]) {
            for (let i = 0; i < 150; i++) await browser.cookies.set({ url: "http://" + host + "/", name: "big" + i, value, expirationDate: exp });
          }""", big)
        check("eight sites hold 150 large cookies each", all(len(fx.names(h)) == 150 for h in big))
        fx.send("log:clear")
        r = fx.send("clean:all", sites=[h[4:] for h in big])
        buf = fx.sess("restore")["restore"]
        size = sum(e["bytes"] for e in buf)
        can = [e for e in fx.state()["log"] if e["restoreUntil"]]
        check("more than the limit was deleted at once: the buffer stays under 4 MB by dropping the oldest",
              len(r["entries"]) == 8 and size <= 4 * 1024 * 1024 and 1 <= len([e for e in buf if e["site"] in [h[4:] for h in big]]) < 8, (size, len(buf)))
        check("the log says honestly which of them can still be restored", 1 <= len(can) < 8 and len(fx.state()["log"]) == 8, len(can))
        fx.send("restore", ids=[e["id"] for e in fx.state()["log"]])
        fx.send("clean:all", sites=[h[4:] for h in big])
        fx.api("await browser.storage.session.set({ restore: [] });")

        # ---- the log and what is written to disk
        dump = json.dumps(fx.store(None))
        check("storage.local holds no cookie name or value", SECRET not in dump and "fhttp" not in dump, dump[:300])
        keys = set().union(*[set(e) for e in fx.store("log")["log"]]) if fx.store("log")["log"] else set()
        t = fx.open(u("www.basic.test"))
        fx.close(t)
        gone(fx, "basic.test")
        keys |= set().union(*[set(e) for e in fx.log()])
        check("log entries have no field that could hold one", keys <= {"id", "at", "kind", "site", "count", "left", "restored", "restoredAt"}, keys)
        sess_dump = fx.sess(None)
        check("the deleted cookies exist only in storage.session (memory), under 'restore'",
              SECRET in json.dumps(sess_dump.get("restore")) and SECRET not in json.dumps({k: v for k, v in sess_dump.items() if k != "restore"})
              and SECRET not in json.dumps(fx.store(None)))
        fx.open_app()
        page_text = fx.body_text()
        check("the dashboard shows sites and numbers, never a cookie name or value", SECRET not in page_text and "basic.test" in page_text)
        fx.open_popup(fx.page_tab_id())
        check("neither does the popup", SECRET not in fx.body_text() and "basic.test" in fx.body_text())

        # ---- dashboard: keep list, filters, activity, settings
        fx.open_app()
        fx.xjs("document.getElementById('addInput').value = arguments[0];", "https://Mail.Example.com/inbox?x=1")
        fx.click('#addForm button[type="submit"]')
        check("typing an address keeps its whole site", wait(lambda: fx.keep().get("example.com") == "always", 3)
              and wait(lambda: fx.xtext("#addMsg") == "example.com is on your keep list.", 3), fx.xtext("#addMsg"))
        fx.xjs("document.getElementById('addInput').value = arguments[0];", "not a site !!")
        fx.click('#addForm button[type="submit"]')
        check("something that is not an address is refused with a hint", wait(lambda: "not a site address" in (fx.xtext("#addMsg") or ""), 3)
              and len(fx.keep()) == 5, (fx.xtext("#addMsg"), fx.keep()))
        fx.click('.chip[data-filter="kept"]')
        rows = fx.xtexts("#siteTable tbody td.site")
        check("the Kept filter lists exactly the keep list", sorted(rows) == sorted(fx.keep()), rows)
        fx.xjs("""const s = document.querySelector('#siteTable tr[data-site="example.com"] select');
                  s.value = ''; s.dispatchEvent(new Event('change', { bubbles: true }));""")
        check("a site can be taken off the keep list in the table", wait(lambda: "example.com" not in fx.keep(), 3))
        fx.click('.chip[data-filter="all"]')
        check("the activity list shows cleans with site and count", wait(lambda: len(fx.xtexts("#logList .log-item")) >= 1, 3)
              and "basic.test" in fx.xtext("#logList") and "3 cookies" in fx.xtext("#logList"), fx.xtext("#logList")[:200])
        fx.xjs("const g = document.getElementById('grace'); g.value = '60'; g.dispatchEvent(new Event('change', { bubbles: true }));")
        check("settings: the wait can be changed", wait(lambda: fx.settings()["graceSec"] == 60, 3)
              and wait(lambda: "1 minute after you close its last tab" in fx.xtext("#statusText"), 3), fx.xtext("#statusText"))
        fx.grace(G)
        fx.click("#cleanOpenAtQuit")
        check("settings: 'clean what was open when Firefox closed' is off by default and can be switched on", wait(lambda: fx.settings()["cleanOpenAtQuit"] is True, 3))
        fx.click("#cleanOpenAtQuit")
        wait(lambda: fx.settings()["cleanOpenAtQuit"] is False, 3)
        fx.click("#clearLog")
        check("the activity list can be cleared", wait(lambda: fx.log() == [], 3) and wait(lambda: fx.shown("#logEmpty"), 3))

        # ---- a row in the dashboard, and a tab closed by the browser itself
        t = fx.open(u("www.six.test"))
        fx.open_app()
        row = '#siteTable tr[data-site="six.test"]'
        check("dashboard: an open site is shown as open, with its cookie count", wait(lambda: fx.xtext(row + " .tag") == "Open", 3)
              and fx.xtext(row + " td.num") == "3", fx.xtext(row))
        fx.click(row + ' [data-act="clean"]')
        check("dashboard: clean now for a row asks first and says the site is open",
              fx.xtext("#confirmText") == "Delete 3 cookies for six.test now? You will be signed out of it. It is open in a tab right now.", fx.xtext("#confirmText"))
        fx.click("#confirmNo")
        check("dashboard: Cancel deletes nothing", len(fx.names("six.test")) == 3)
        closed = fx.chrome_close_tabs("www.six.test")
        check("a tab closed with the browser's own close-tab is noticed", closed == 1 and wait(lambda: "six.test" in fx.pending(), 2), fx.pending())
        check("dashboard: the row shows the countdown", wait(lambda: (fx.xtext(row + " .tag") or "").startswith("Cleaning in "), 2), fx.xtext(row))
        check("and the site is cleaned after the wait", gone(fx, "six.test"))

        # ---- going through the setup again
        fx.open_app()
        fx.click("#rerunSetup")
        fx.click("#toStep2")
        ticked = fx.xjs("return [...document.querySelectorAll('#step2 li')].filter((li) => li.querySelector('input').checked).map((li) => li.dataset.site).sort();")
        check("setup again: the sites already kept are ticked", ticked == sorted(fx.keep()) and "kept.test" in ticked, (ticked, fx.keep()))
        fx.click('#step2 li[data-site="restore2.test"] input')
        fx.click("#setupFinish")
        check("setup again: unticking takes a site off the keep list, the rest keep their level",
              wait(lambda: "restore2.test" not in fx.keep(), 3) and fx.keep().get("session.test") == "session" and fx.keep().get("kept.test") == "always"
              and fx.settings()["enabled"] is True, fx.keep())

        # ---- a page that is not a website, and the thank-you card
        fx.page_get("about:blank")
        # The run so far cleaned well over 1,000 cookies (the restore-limit test alone 1,200): step back below the first milestone.
        fx.api("await browser.storage.local.set({ stats: { cookies: 999 } }); await browser.storage.local.remove('supportNudge');")
        fx.open_popup(fx.page_tab_id())
        check("popup on a page that is not a website says so and offers nothing to click",
              fx.xtext("#siteName") == "This page" and "not a website" in fx.xtext("#siteState") and not fx.shown("#keepAlways") and not fx.shown("#cleanSite"), fx.xtext("#siteState"))
        check("no thank-you card before Dustpan has been of real use", not fx.shown("#supportCard"))
        fx.api("await browser.storage.local.set({ stats: { cookies: 1000 } });")
        fx.open_popup(fx.page_tab_id())
        check("after 1,000 cleaned cookies the popup thanks once, and asks for a rating with a link to its AMO page", wait(lambda: fx.shown("#supportCard"), 3)
              and "1,000 cookies" in fx.xtext("#supportCard") and "rating on Firefox Add-ons" in fx.xtext("#supportCard")
              and fx.xjs("return document.querySelector('#supportCard a').href") == "https://addons.mozilla.org/firefox/addon/dustpan-cookie-cleaner/", fx.xtext("#supportCard"))
        fx.xjs("[...document.querySelectorAll('#supportCard button')].find((b) => b.textContent === \"Don't ask again\").click();")
        time.sleep(0.4)
        fx.open_popup(fx.page_tab_id())
        time.sleep(0.4)
        check("'Don't ask again' is final", not fx.shown("#supportCard"))

        # ---- support links
        fx.open_popup(fx.page_tab_id())
        kofi = "https://ko-fi.com/carcer7378"
        check("Ko-fi pill in the popup header", fx.xjs("const a = document.querySelector('header a.support-pill'); return a && a.href") == kofi)
        fx.open_app()
        check("Support section in the dashboard, with the Ko-fi link and 'every feature is unlocked'",
              fx.xjs("const a = document.querySelector('#support a[data-support]'); return a && a.href") == kofi
              and "Every feature is unlocked for everyone" in fx.xtext("#support"))
        check_more_addons(fx.api)
        check_milestone_card(fx.api)

        # ---- the real toolbar button and popup
        fx.page_get(u("www.real.test"))
        where = fx.click_toolbar_button()
        got = wait(lambda: (lambda r: r if r and r.get("ready") == "1" else None)(fx.popup_read("#siteName")), 8)
        check("the real toolbar popup shows the site of the tab it was opened on", where == "nav-bar" and bool(got) and got["text"] == "real.test", (where, got))
        # In the real panel the viewport is as wide as the popup's body, so a phone rule such as
        # @media (max-width: 500px) would widen the panel. Only this check, on the first real open, sees that.
        widths = []

        def still():
            fx.to_page()
            with fx.d.context("chrome"):
                widths.append(fx.d.execute_script("""
                  const b = document.querySelector("browser.webextension-popup-browser");
                  return b ? Math.round(b.getBoundingClientRect().width) : null;"""))
            return len(widths) >= 3 and widths[-1] is not None and widths[-1] == widths[-2] == widths[-3]

        wait(still, 6, 0.25)
        check("the real toolbar panel stays 372 px wide: no phone rule widens it", widths[-1:] == [372], widths[-4:])
        fx.page_get("about:blank")
    finally:
        fx.quit()


# ==================================================================== fpi

def session_fpi(unpacked):
    """privacy.firstparty.isolate: every cookie carries the visited site in firstPartyDomain."""
    fx = start(unpacked, {"privacy.firstparty.isolate": True})
    try:
        enable(fx, {"kept.test": "always"})
        tt = fx.open(u("top.test", "/embed?w=widget.tracker.test"))
        tw = fx.open(u("widget.tracker.test"))
        tk = fx.open(u("www.kept.test"))
        m = fx.open(u("mail.example.com", "/?d=example.com"))
        a = fx.open(u("accounts.example.com"))
        wait(lambda: len([c for c in fx.jar("widget.tracker.test") if c["firstPartyDomain"] == "top.test"]) == 2, 5)
        jar = fx.jar()
        check("first-party isolation is really on: every cookie names its first party",
              len(jar) >= 14 and all(c["firstPartyDomain"] for c in jar), [(c["name"], c["firstPartyDomain"]) for c in jar])
        embedded = [c for c in jar if c["domain"] == "widget.tracker.test" and c["firstPartyDomain"] == "top.test"]
        check("the embedded widget's cookies are filed under the visited site", sorted(c["name"] for c in embedded) == ["fhttp", "fjs"], embedded)
        fx.open_popup(tt)
        check("popup counts the embedded cookies with the visited site", fx.xtext("#siteName") == "top.test" and fx.xtext("#siteCount") == "3 cookies", fx.xtext("#siteCount"))

        own = sorted(json.dumps(c, sort_keys=True) for c in jar if c["firstPartyDomain"] == "tracker.test")
        want = sorted(json.dumps(c, sort_keys=True) for c in jar if c["firstPartyDomain"] == "top.test")
        t0 = time.time()
        fx.close(tt)
        time.sleep(G - 1.3)
        check("first-party isolation: nothing deleted before the wait is over", len([c for c in fx.jar() if c["firstPartyDomain"] == "top.test"]) == 3)
        ok = wait(lambda: [c for c in fx.jar() if c["firstPartyDomain"] == "top.test"] == [], G + 4, 0.2)
        check("first-party isolation: closing the site cleans everything filed under it", ok and time.time() - t0 >= G - 0.5
              and last_log(fx, "top.test")["count"] == 3, last_log(fx, "top.test"))
        check("the tracker's own first-party cookies, with its tab open, are untouched",
              sorted(json.dumps(c, sort_keys=True) for c in fx.jar() if c["firstPartyDomain"] == "tracker.test") == own and len(own) == 3)
        r = fx.send("restore", ids=[last_log(fx, "top.test")["id"]])
        check("first-party isolation: restore puts them back, HttpOnly ones included",
              sorted(json.dumps(c, sort_keys=True) for c in fx.jar() if c["firstPartyDomain"] == "top.test") == want
              and r["results"][0]["set"] == 3 and any(json.loads(c)["httpOnly"] for c in want), r)

        both = snap(fx, "example.com")
        fx.close(m)
        settle(fx)
        check("first-party isolation: subdomains are still one site", snap(fx, "example.com") == both and len(both) == 7)
        fx.close(a)
        check("first-party isolation: cleaned together when the last one closes", gone(fx, "example.com") and last_log(fx, "example.com")["count"] == 7)

        kept = snap(fx, "kept.test")
        fx.close(tk, tw)
        check("first-party isolation: the tracker is cleaned once its tab is closed",
              wait(lambda: [c for c in fx.jar() if c["firstPartyDomain"] == "tracker.test"] == [], G + 4, 0.2))
        settle(fx, 1.0)
        check("first-party isolation: a kept site is never cleaned", snap(fx, "kept.test") == kept and len(kept) == 3)
        check("first-party isolation: the cookies restored for top.test are still there (nothing cleans a restored site behind your back)",
              len([c for c in fx.jar() if c["firstPartyDomain"] == "top.test"]) == 3)

        # ---- what a site stores besides cookies, with first-party isolation on. These hosts are plain
        # http on a port of their own: local storage and IndexedDB work there, service workers do not.
        fx.open_app("#settings")
        fx.click("#siteData")
        on = wait(lambda: fx.settings().get("siteData") is True, 5)
        basic, kept_host = f"www.basic.test:{PORT}", f"www.kept.test:{PORT}"
        wrote = put(fx, basic, "FPI")
        e = cleaned_with_data(fx, "basic.test") or {}
        seen = look(fx, basic)
        check("first-party isolation: with site data switched on, a cleaned site loses its local storage and IndexedDB with its cookies",
              bool(on) and (wrote["ls"], wrote["idb"]) == ("FPI", "FPI") and e.get("count") == 3 and fx.names("basic.test") == []
              and (seen["ls"], seen["idb"]) == (None, None), (on, wrote, e, seen))
        put(fx, kept_host, "KEPT")
        settle(fx, 1)
        still = look(fx, kept_host)
        check("first-party isolation: a kept site keeps them", (still["ls"], still["idb"]) == ("KEPT", "KEPT") and len(fx.names("kept.test")) == 3, still)
    finally:
        fx.quit()


# ================================================================ suspend

def session_suspend(unpacked):
    """Firefox stops the background page after 2 s of nothing to do. The grace delay is 6 s."""
    fx = start(unpacked, {"extensions.background.idle.timeout": 2000}, grace=6)
    try:
        enable(fx)
        t = fx.open(u("www.basic.test", "/?d=basic.test"))
        want = snap(fx, "basic.test")
        check("background page is stopped by Firefox when idle", wait(lambda: fx.bg_state() == "stopped", 15, 0.2), fx.bg_state())
        t0 = time.time()
        fx.close(t)
        p = wait(lambda: fx.pending().get("basic.test"), 3)
        check("closing the tab wakes it and the wait is written to storage", bool(p) and abs(p["due"] / 1000 - (t0 + 6)) < 1.5, p)
        asleep = wait(lambda: fx.bg_state() == "stopped", 5, 0.1)
        slept_at = time.time() - t0
        alarms = fx.api("return await browser.alarms.getAll();")
        check("the background page is stopped again during the grace delay", bool(asleep) and slept_at < 5.2 and len(fx.names("basic.test")) == 4, (asleep, slept_at))
        check("one alarm carries the wait", [a["name"] for a in alarms] == ["sweep"] and abs(alarms[0]["scheduledTime"] - p["due"]) < 100, alarms)
        ok = wait(lambda: fx.names("basic.test") == [], 10, 0.2)
        took = time.time() - t0
        check("the alarm wakes it and the site is cleaned on time, from what was stored", ok and 5.5 <= took <= 9.5, took)
        check("it is logged, and it goes back to sleep", last_log(fx, "basic.test")["count"] == 4 and wait(lambda: fx.bg_state() == "stopped", 15, 0.2))
        fx.open_popup(fx.page_tab_id())
        check("the popup still offers Restore after the background page was stopped",
              fx.shown('#recentList .log-item[data-site="basic.test"] [data-restore="can"]'))
        wait(lambda: fx.bg_state() == "stopped", 15, 0.2)
        fx.click('#recentList .log-item[data-site="basic.test"] [data-restore="can"]')
        check("restore works from the stopped state: the cookies were waiting in storage.session",
              wait(lambda: snap(fx, "basic.test") == want, 6), fx.names("basic.test"))

        t = fx.open(u("www.grace.test"))
        fx.close(t)
        wait(lambda: "grace.test" in fx.pending(), 3)
        check("stopped during the second wait", wait(lambda: fx.bg_state() == "stopped", 5, 0.1), fx.bg_state())
        t = fx.open(u("www.grace.test"))
        check("reopening the site wakes it and cancels the wait", wait(lambda: "grace.test" not in fx.pending(), 3), fx.pending())
        time.sleep(8)
        check("reopened while the page was stopped: nothing deleted", len(fx.names("grace.test")) == 3 and fx.log(site="grace.test") == [])

        t2 = fx.open(u("www.nav-a.test"))
        fx.nav(t2, u("www.nav-b.test"))
        wait(lambda: fx.bg_state() == "stopped", 15, 0.2)
        time.sleep(1)
        visited = fx.sess("visited").get("visited", {})
        check("what a tab has visited survives the stop (storage.session)", sorted(visited.get(str(t2), [])) == ["nav-a.test", "nav-b.test"], visited)
        fx.close(t)
        wait(lambda: fx.names("grace.test") == [], 12, 0.2)
        check("after waking up for another tab, the site left behind in an open tab is still held", len(fx.names("nav-a.test")) == 3 and "nav-a.test" not in fx.pending())
    finally:
        fx.quit()


# ================================================================= access

def session_access(unpacked):
    """The user switches "Access your data for all websites" off in about:addons, later on again."""
    fx = start(unpacked)
    try:
        enable(fx)
        t1 = fx.open(u("www.basic.test"))
        t2 = fx.open(u("www.grace.test"))
        fx.close(t1)
        wait(lambda: "basic.test" in fx.pending(), 2)
        check("before: access is there and a site is waiting", fx.access() is True and "basic.test" in fx.pending())
        fx.revoke_access()
        check("access switched off: Dustpan notices at once", wait(lambda: fx.access() is False, 3))
        check("whatever was waiting is dropped", wait(lambda: fx.pending() == {}, 3), fx.pending())
        check("the toolbar button shows a warning", wait(lambda: fx.badge() == "!", 3), fx.badge())
        fx.close(t2)
        time.sleep(0.6)
        check("closing a site now schedules nothing", fx.pending() == {})
        settle(fx)
        fx.grant_access()
        wait(lambda: fx.access() is True, 3)
        check("nothing was deleted while access was off", len(fx.names("basic.test")) == 3 and len(fx.names("grace.test")) == 3 and fx.log() == [])
        fx.revoke_access()
        wait(lambda: fx.access() is False, 3)

        fx.open_popup(fx.page_tab_id())
        check("popup says cleaning is paused, and why", fx.xtext("#statusTitle") == "Paused: no access to your sites"
              and "Site access was switched off in this add-on's permissions" in fx.xtext("#statusText")
              and fx.xjs("return document.getElementById('status').dataset.state") == "paused", fx.xtext("#statusText"))
        check("popup offers to fix it and disables the clean buttons", fx.xtext("#statusBtn") == "Give access back"
              and fx.xjs("return document.getElementById('cleanAll').disabled") is True)
        r = fx.send("clean:all", sites=["basic.test"])
        check("clean now refuses without access", r == {"ok": False, "reason": "access"}, r)
        fx.open_app()
        check("dashboard says the same", fx.xtext("#statusTitle") == "Paused: no access to your sites" and "Permissions" in fx.xtext("#statusText"))
        fx.click("#statusBtn")
        check("'Give access back' asks Firefox and access returns", wait(lambda: fx.access() is True, 5))
        check("status is back to on, warning gone", wait(lambda: fx.xtext("#statusTitle") == "Automatic cleaning is on", 5) and wait(lambda: fx.badge() == "", 3), fx.badge())
        settle(fx)
        check("getting access back cleans nothing by itself", len(fx.names("basic.test")) == 3 and len(fx.names("grace.test")) == 3 and fx.pending() == {})
        t = fx.open(u("www.basic.test"))
        fx.close(t)
        check("with access back, closing a site cleans it again", gone(fx, "basic.test") and len(fx.names("grace.test")) == 3)
    finally:
        fx.quit()


# ================================================================ restart

def restart(fx, close=()):
    """A browser restart as the add-on sees it. Tabs named in close go away while it is stopped."""
    fx.addon_shutdown()
    for needle in close:
        fx.chrome_close_tabs(needle)
    reason = fx.addon_startup()
    return reason, time.time()


def session_restart(unpacked):
    """Stops the add-on and starts it with Firefox's APP_STARTUP reason, which is what a browser restart
    looks like from inside: storage.session is empty, storage.local is as it was, runtime.onStartup fires.
    (A temporary add-on does not survive a real restart, so a real one can not be tested this way.)"""
    fx = start(unpacked)
    try:
        enable(fx, {"kept.test": "always", "session.test": "session", "restore2.test": "session"})
        for host in ["www.kept.test", "www.session.test", "www.basic.test"]:
            fx.close(fx.open(u(host)))
        gone(fx, "basic.test")
        check("while Firefox is open, 'keep until Firefox closes' keeps the site", len(fx.names("session.test")) == 3 and len(fx.names("kept.test")) == 3)
        t_back = fx.open(u("www.restore2.test"))     # kept for the session, and its tab comes back after the restart
        t_stay = fx.open(u("www.one.test"))          # not kept, its tab comes back
        fx.open(u("www.two.test"))                   # not kept, open at the end, does not come back
        w3, _ = fx.new_window(u("www.three.test"))   # its window is closed a moment before the end
        t_closed = fx.open(u("www.grace.test"))      # its tab is closed a moment before the end
        fx.close(t_closed)
        fx.close_window(w3)
        wait(lambda: {"grace.test", "three.test"} <= set(fx.pending()), 2)
        check("before the restart: one site waits after its tab closed, one after its window closed",
              fx.pending()["grace.test"]["reason"] == "closed" and fx.pending()["three.test"]["reason"] == "window", fx.pending())
        fx.api("await browser.storage.session.set({ marker: 1 });")
        reason, t0 = restart(fx, close=["www.two.test"])
        check("the add-on was started the way a browser start does it", reason == "APP_STARTUP" and fx.sess("marker") == {}, reason)
        check("its settings and keep list survived", fx.settings()["enabled"] is True and fx.keep()["session.test"] == "session")
        p = fx.pending()
        check("after the start: the session-kept site and the closed tab's site wait for a minute",
              {"session.test", "grace.test"} <= set(p) and all(55 <= x["due"] / 1000 - t0 <= 65 for x in p.values()), p)
        check("a site whose window closed at the very end is not cleaned by default (it may just have been open when Firefox quit)", "three.test" not in p, p)
        check("the session-kept site whose tab is back, the kept site and the open-at-quit site are not waiting",
              not {"restore2.test", "kept.test", "two.test", "one.test"} & set(p), p)
        fx.open_popup(fx.page_tab_id())
        check("the popup shows what will be cleaned after the start, with Keep and Not now",
              sorted(fx.xtexts("#pendingList .site")) == ["grace.test", "session.test"] and fx.shown('#pendingList [data-act="skip"]'))
        time.sleep(max(0, t0 + 30 - time.time()))
        check("half a minute after the start nothing has been deleted",
              len(fx.names("session.test")) == 3 and len(fx.names("grace.test")) == 3)
        ok = wait(lambda: fx.names("session.test") == [] and fx.names("grace.test") == [], 45, 0.5)
        took = time.time() - t0
        check("about a minute after the start: 'keep until Firefox closes' has ended and that site is cleaned", ok and 55 <= took <= 70, took)
        check("it is logged as cleaned at the start", last_log(fx, "session.test")["kind"] == "start" and last_log(fx, "session.test")["count"] == 3)
        check("the site stays on the keep list at that level for the next session", fx.keep()["session.test"] == "session")
        check("keep always survives the restart untouched", len(fx.names("kept.test")) == 3)
        check("the session-kept site whose tab came back is untouched", len(fx.names("restore2.test")) == 3)
        check("default: sites that were open when Firefox closed are left alone, tab back or not",
              len(fx.names("one.test")) == 3 and len(fx.names("two.test")) == 3 and len(fx.names("three.test")) == 3)
        fx.close(t_back)
        settle(fx)
        check("the session-kept site is kept again when its restored tab closes", len(fx.names("restore2.test")) == 3)

        # second restart, with "clean what was still open" switched on
        fx.send("settings:set", patch={"cleanOpenAtQuit": True})
        fx.open(u("www.four.test"))                  # open at the end, does not come back
        w5, _ = fx.new_window(u("www.five.test"))    # window closed at the very end
        fx.close_window(w5)
        wait(lambda: "five.test" in fx.pending(), 2)
        reason, t0 = restart(fx, close=["www.four.test"])
        p = fx.pending()
        check("option on: after the start the sites that were open at the end wait too",
              {"four.test", "five.test", "session.test", "restore2.test"} <= set(p) and p["four.test"]["reason"] == "quit"
              and "one.test" not in p and "kept.test" not in p, p)
        fx.send("pending:cancel", site="five.test")
        ok = wait(lambda: fx.names("four.test") == [], 75, 0.5)
        took = time.time() - t0
        check("option on: a site that was open when Firefox closed and did not come back is cleaned after a minute", ok and 55 <= took <= 70, took)
        check("option on: the site whose tab came back is untouched", len(fx.names("one.test")) == 3 and fx.tab_urls().count(u("www.one.test")) == 1)
        check("'Not now' on the waiting list holds after a start too", len(fx.names("five.test")) == 3)
        check("the earlier leftovers were never on the list and are untouched", len(fx.names("two.test")) == 3 and len(fx.names("three.test")) == 3)
        fx.close(t_stay)
        check("and normal cleaning carries on after the restart", gone(fx, "one.test"))
    finally:
        fx.quit()


# ================================================================ private

def session_private(unpacked):
    """Dustpan is not allowed in private windows at all ("incognito": "not_allowed")."""
    fx = start(unpacked)
    try:
        enable(fx)
        info = fx.open_private_window(u("www.priv.test"))
        check("a private window is open on a site", info.get("private") is True and "www.priv.test" in info.get("url", ""), info)
        priv = wait(lambda: fx.private_cookies("priv.test"), 5)
        check("the site set cookies in the private window", priv == ["js", "sess", "sid_ZQXNAME"], priv)
        check("Dustpan can not be allowed in private windows", fx.api("return await browser.extension.isAllowedIncognitoAccess();") is False)
        check("it sees no private tab", not any("priv.test" in (x or "") for x in fx.tab_urls()), fx.tab_urls())
        r = fx.api("try { return (await browser.cookies.getAll({ storeId: 'firefox-private', firstPartyDomain: null, partitionKey: {} })).length; } catch (e) { return String(e); }")
        check("and Firefox refuses it the private cookie store", isinstance(r, str) and "private" in r, r)
        fx.open_private_window(u("www.privonly.test"))
        t = fx.open(u("www.priv.test"))
        check("the same site in a normal tab has its own cookies", len(fx.names("priv.test")) == 3)
        fx.close(t)
        check("closing the normal tab cleans the normal cookies", gone(fx, "priv.test") and last_log(fx, "priv.test")["count"] == 3)
        check("the private window's cookies are untouched", fx.private_cookies("priv.test") == priv and fx.private_cookies("privonly.test") == priv)
        fx.send("clean:all", sites=["priv.test", "privonly.test"])
        check("clean everything does not reach them either", fx.private_cookies("priv.test") == priv and fx.private_cookies("privonly.test") == priv)
        dump = json.dumps(fx.store(None)) + json.dumps(fx.sess(None))
        check("a site that was only open in a private window appears nowhere in Dustpan's storage", "privonly" not in dump, dump[:300])
        fx.close_private_windows()
    finally:
        fx.quit()


# ================================================================ control

def session_control(unpacked):
    """Dustpan with the Public Suffix List swapped for "the last two labels are the site"."""
    broken = Path(tempfile.mkdtemp(prefix="dustpan-naive-"))
    shutil.copytree(unpacked, broken, dirs_exist_ok=True)
    psl = broken / "shared" / "psl.js"
    src = psl.read_text(encoding="utf-8")
    marker = "export function siteOfHost(host) {\n"
    assert src.count(marker) == 1
    psl.write_text(src.replace(marker, marker + "  { const g = normalizeHost(host); if (g.includes('.') && !isIp(g)) return g.split('.').slice(-2).join('.'); }\n"),
                   encoding="utf-8")
    fx = start(broken)
    try:
        enable(fx)
        n = fx.open(u("news.other.co.uk"))
        s = fx.open(u("shop.example.co.uk"))
        fx.open_popup(s)
        name = fx.xtext("#siteName")
        fx.close(s)
        settle(fx)
        check("control: a guess based on dots calls both sites 'co.uk' and never cleans the closed one while the other is open",
              name == "co.uk" and len(fx.names("example.co.uk")) == 3 and fx.log() == [], (name, fx.names("example.co.uk")))
        fx.keep_set("co.uk", "always")
        fx.close(n)
        settle(fx)
        check("control: with that guess, keeping one of them would keep every site under co.uk",
              len(fx.names("example.co.uk")) == 3 and len(fx.names("other.co.uk")) == 3)
        al = fx.open(u("alice.github.io"))
        bo = fx.open(u("bob.github.io"))
        fx.close(al)
        settle(fx)
        check("control: and alice.github.io is not cleaned while bob.github.io is open", len(fx.names("alice.github.io")) == 3)
        fx.close(bo)
    finally:
        fx.quit()
        shutil.rmtree(broken, ignore_errors=True)


# ================================================================= import

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CAD_FILE = FIXTURES / "CAD_Expressions_2026-12-02_12.40.07.json"
CAD_SETTINGS = FIXTURES / "CAD_CoreSettings_2026-12-02_12.40.11.json"


def choose(fx, button, path):
    """Click an import button and pick a file. The native file chooser can not be driven from a
    test, so its opening is recorded instead, and the file goes into the same input."""
    fx.xjs("""const i = document.getElementById('importFile');
              const page = i.wrappedJSObject || i;
              page.click = () => { i.dataset.asked = '1'; };
              delete i.dataset.asked;""")
    fx.click(button)
    asked = fx.xjs("return document.getElementById('importFile').dataset.asked === '1';")
    fx.d.find_element(By.CSS_SELECTOR, "#importFile").send_keys(str(path))
    return asked


def import_groups(fx):
    """{group: [texts]} of the import preview: site tags or list lines."""
    return fx.xjs("""const out = {};
      for (const g of document.querySelectorAll('#importLists details')) {
        out[g.dataset.group] = [...g.querySelectorAll('.tag, li')].map((e) => e.textContent.trim());
      }
      return out;""")


def session_import(unpacked):
    """Moving from Cookie AutoDelete: its exported keep list, imported in the setup and in the dashboard."""
    downloads = Path(tempfile.mkdtemp(prefix="dustpan-dl-"))
    fx = start(unpacked, download_dir=downloads)
    tmp = Path(tempfile.mkdtemp(prefix="dustpan-cad-"))
    try:
        fx.open_app()
        fx.click("#exportBtn")
        check("an empty keep list: Export says so and saves nothing",
              fx.xtext("#exportMsg") == "Your keep list is empty, so there is nothing to export." and list(downloads.iterdir()) == [], fx.xtext("#exportMsg"))
        added = {"alice.github.io": "session", "cadbox.test": "always", "cadcomma1.test": "always", "cadcomma2.test": "always",
                 "cadglob1.test": "always", "cadglob2.test": "always", "cadpart.test": "always", "cadrx.test": "always",
                 "example.co.uk": "always", "example.com": "always"}
        # Cookies for the list's patterns to be matched against, and a site that is in no list.
        tabs = [fx.open(u(h)) for h in ("www.cadglob1.test", "www.cadglob2.test", "www.cadrx.test", "www.cadnot.test", "mail.example.com")]
        fx.close(*tabs)
        fx.keep_set("cadkept.test", "session")
        before = {"cadkept.test": "session"}

        # ---- in the setup
        fx.open_app("#setup")
        fx.click("#toStep2")
        check("setup: step 2 offers the import to people coming from Cookie AutoDelete, or from Dustpan elsewhere",
              fx.shown("#setupImport") and fx.xtext(".import-hint").startswith("Coming from Cookie AutoDelete, or from Dustpan in another Firefox?")
              and fx.xtext("#setupImport") == "Import the keep list", fx.xtext(".import-hint"))
        asked = choose(fx, "#setupImport", CAD_SETTINGS)
        check("the button opens a file chooser", asked is True)
        check("Cookie AutoDelete's settings file is recognised, and the right file is named",
              wait(lambda: fx.shown("#importSlotSetup #importBox"), 4) and "settings file, which has no sites in it" in fx.xtext("#importText")
              and "List of Expressions" in fx.xtext("#importText") and "CAD_Expressions_" in fx.xtext("#importText")
              and not fx.shown("#importYes") and fx.xtext("#importNo") == "Close" and fx.keep() == before, fx.xtext("#importText"))
        fx.click("#importNo")
        choose(fx, "#setupImport", CAD_FILE)
        check("a real export: the preview shows inside the setup, with what it will do",
              wait(lambda: fx.shown("#importSlotSetup #importYes"), 4)
              and fx.xtext("#importHead") == f"From {CAD_FILE.name}"
              and fx.xtext("#importText") == "10 sites will be added to your keep list: 9 sites kept always (from its whitelist) and 1 site kept "
                                             "until Firefox closes (from its greylist). Nothing is changed until you click Add."
              and fx.xtext("#importYes") == "Add 10 sites to the keep list", (fx.xtext("#importText"), fx.xtext("#importYes")))
        groups = import_groups(fx)
        check("preview: the sites by level", groups.get("always") == sorted(s for s, lv in added.items() if lv == "always")
              and groups.get("session") == ["alice.github.io"], groups)
        check("preview: a site already kept is left as it is", groups.get("already") == ["cadkept.test: kept until Firefox closes"], groups.get("already"))
        check("preview: what each pattern matched among the sites with cookies",
              groups.get("patterns") == ["*cadglob* matches cadglob1.test, cadglob2.test", "/cadrx\\.test$/ matches cadrx.test"], groups.get("patterns"))
        skipped = groups.get("skipped") or []
        check("preview: what is left out, and why", sorted(skipped) == sorted([
            "*.cadnone.test: Cookie AutoDelete kept none of this site's cookies",
            "fe80::/10: an IPv6 address range, which Dustpan can not read",
            "file:///C:/Users/someone/notes.html: a local file, not a website",
            "nomatch-*.test: a pattern that matches none of the sites in this Firefox right now",
            "*.cadpriv.test: from its list for private windows, where Dustpan does not run"]), skipped)
        notes = fx.xtexts("#importNotes li")
        check("preview: notes on whole sites, patterns, kept cookies, containers and the greylist",
              len(notes) == 5 and notes[0].startswith("Dustpan keeps whole sites.") and "matches it later is not kept by itself" in notes[1]
              and notes[2] == "Cookie AutoDelete kept only some of the cookies of cadpart.test. Dustpan keeps all of a site's cookies."
              and "every container" in notes[3] and notes[4].startswith("Kept until Firefox closes:"), notes)
        check("preview: the special _Default entries are not shown as sites", "_Default" not in fx.xtext("#importBox"))
        check("preview: nothing is changed yet", fx.keep() == before, fx.keep())
        fx.click("#importNo")
        check("Cancel closes it and changes nothing", not fx.shown("#importBox") and fx.keep() == before)
        choose(fx, "#setupImport", CAD_FILE)
        wait(lambda: fx.shown("#importYes"), 4)
        fx.click("#importYes")
        check("Add puts the sites on the keep list with their level, and leaves the one already there alone",
              wait(lambda: fx.keep() == {**added, **before}, 4), fx.keep())
        check("the setup says so, and the sites are ticked in it", wait(lambda: fx.xtext("#importText") ==
              "Added 10 sites to your keep list. They are ticked in the list below.", 3)
              and fx.xjs("return [...document.querySelectorAll('#step2 li')].filter((li) => li.querySelector('input').checked).map((li) => li.dataset.site).sort();")
              == sorted({**added, **before}) and "keeping 11 sites" in fx.xtext("#setupFinish"), (fx.xtext("#importText"), fx.xtext("#setupFinish")))
        check("a site with cookies that is in no list stays unticked",
              fx.xjs("const li = document.querySelector('#step2 li[data-site=\"cadnot.test\"]'); return !!li && !li.querySelector('input').checked;"))
        fx.click("#setupFinish")
        check("finishing the setup keeps the imported sites, at their levels", wait(lambda: fx.settings().get("enabled") is True, 4)
              and fx.keep() == {**added, **before}, fx.keep())

        # ---- the keep list works: the imported sites stay, the other one goes
        ts = [fx.open(u(h)) for h in ("www.cadrx.test", "www.cadnot.test", "alice.github.io", "shop.example.co.uk", "www.cadglob2.test")]
        fx.close(*ts)
        check("a site in no list is cleaned after its tab closes", gone(fx, "cadnot.test"))
        settle(fx, 1)
        check("the sites from the list keep their cookies, a pattern's and the greylisted one's too",
              all(len(fx.names(h)) == 3 for h in ("cadrx.test", "alice.github.io", "example.co.uk", "cadglob2.test")),
              {h: fx.names(h) for h in ("cadrx.test", "alice.github.io", "example.co.uk", "cadglob2.test")})

        # ---- a site that is waiting to be cleaned stops waiting when an import keeps it
        fx.grace(30)
        t = fx.open(u("www.cadlate.test"))
        fx.close(t)
        check("a site waits to be cleaned", wait(lambda: "cadlate.test" in fx.pending(), 3), fx.pending())
        late = tmp / "CAD_Expressions_late.json"
        late.write_text(json.dumps({"default": [{"expression": "*.cadlate.test", "listType": "WHITE", "storeId": "default",
                                                 "cookieNames": [], "cleanSiteData": [], "id": "Late1"}]}, indent=2), encoding="utf-8")
        fx.open_app()
        choose(fx, "#importBtn", late)
        check("from the dashboard: the preview shows under Sites", wait(lambda: fx.shown("#importSlotSites #importYes"), 4)
              and fx.xtext("#importText").startswith("1 site will be added to your keep list: 1 site kept always"), fx.xtext("#importText"))
        fx.click("#importYes")
        check("importing it takes it off the waiting list", wait(lambda: fx.keep().get("cadlate.test") == "always", 4)
              and "cadlate.test" not in fx.pending() and len(fx.names("cadlate.test")) == 3, fx.pending())
        check("the dashboard says where to find them", wait(lambda: fx.xtext("#importText") == "Added 1 site to your keep list. The Kept filter below shows them.", 3),
              fx.xtext("#importText"))
        fx.grace(G)

        # ---- the same list again, and files that are not one
        kept_now = fx.keep()
        choose(fx, "#importBtn", CAD_FILE)
        check("the same list again: nothing new to add, and nothing to click but Close",
              wait(lambda: fx.xtext("#importText") == "Nothing new to add: every site in this list is on your keep list already.", 4)
              and not fx.shown("#importYes") and fx.xtext("#importNo") == "Close" and len(import_groups(fx).get("already") or []) == 11,
              (fx.xtext("#importText"), import_groups(fx).get("already")))
        notes_file = tmp / "sites.txt"
        notes_file.write_text("example.com\nother.com\n", encoding="utf-8")
        choose(fx, "#importBtn", notes_file)
        check("a file that is no keep list is refused, with what is taken and how to get Cookie AutoDelete's",
              wait(lambda: (fx.xtext("#importText") or "").startswith("This file is not a keep list Dustpan can read. It takes a list saved here "
                                                                      "with Export keep list, or the keep list of Cookie AutoDelete."), 4)
              and "click Export Expressions" in fx.xtext("#importText") and fx.xtext("#importHead") == "Not imported: sites.txt", fx.xtext("#importText"))
        empty = tmp / "CAD_Expressions_empty.json"
        empty.write_text("{}", encoding="utf-8")
        choose(fx, "#importBtn", empty)
        check("an empty export says it is empty", wait(lambda: fx.xtext("#importText") == "This Cookie AutoDelete keep list is empty: there are no sites in it.", 4),
              fx.xtext("#importText"))
        check("none of that changed the keep list", fx.keep() == kept_now, fx.keep())
        fx.click("#importNo")
        check("Close hides the panel", not fx.shown("#importBox"))

        # ---- nothing of the file is kept beyond the sites
        dump = json.dumps(fx.store(None)) + json.dumps(fx.sess(None))
        check("storage holds the sites, not the file or its other entries",
              not any(x in dump for x in ("cadpriv", "cadnone", "nomatch", "CAD_Expressions", "fe80", "notes.html", "Ja8Ks2dFg")), dump[:300])
        check("Good to know mentions the import", "Moving from Cookie AutoDelete." in fx.xtext("#about"))

        # ---- Dustpan's own keep list as a file: out...
        fx.open_app()
        check("Sites offers to export the keep list and to import one, and says what an import does",
              fx.xtext("#exportBtn") == "Export keep list" and fx.xtext("#importBtn") == "Import a keep list"
              and "for a backup or for another Firefox" in fx.xtext(".import-help") and "Cookie AutoDelete" in fx.xtext(".import-help")
              and "An import only adds sites" in fx.xtext(".import-help"), fx.xtext(".import-help"))
        kept_now = fx.keep()
        fx.click("#exportBtn")

        def saved_file():
            for p in downloads.glob("dustpan-keep-list-*.json"):
                return p, json.loads(p.read_text(encoding="utf-8"))
            return None

        path, saved = wait(saved_file, 10, 0.2) or (None, {})
        check("Export saves the sites and how long each is kept, in order, and nothing else",
              path is not None and len(list(downloads.iterdir())) == 1 and sorted(saved) == ["exported", "keep", "kind", "version"]
              and saved["kind"] == "dustpan-keep-list" and saved["version"] == 1 and saved["keep"] == kept_now
              and list(saved["keep"]) == sorted(kept_now) and len(kept_now) == 12 and saved["exported"].startswith(time.strftime("%Y-", time.gmtime())),
              (path, saved))
        check("the page says what was saved", path is not None and fx.xtext("#exportMsg") == f"Exported 12 sites as {path.name}.", fx.xtext("#exportMsg"))
        if path is None:  # keep going with a file of the same kind, so that one failure does not hide the rest
            path = tmp / "dustpan-keep-list-stand-in.json"
            path.write_text(json.dumps({"kind": "dustpan-keep-list", "version": 1, "keep": kept_now}), encoding="utf-8")

        # ...and in again, into a list that lost two sites and holds a third at another level
        fx.keep_set("example.com", None)
        fx.keep_set("cadrx.test", None)
        fx.keep_set("alice.github.io", "always")
        smaller = fx.keep()
        choose(fx, "#importBtn", path)
        check("a list saved by Dustpan is recognised, and previewed in its own words",
              wait(lambda: fx.shown("#importSlotSites #importYes"), 4) and fx.xtext("#importHead") == f"From {path.name}"
              and fx.xtext("#importText") == "2 sites will be added to your keep list: 2 sites kept always. Nothing is changed until you click Add."
              and fx.xtext("#importYes") == "Add 2 sites to the keep list" and fx.xtext("#exportMsg") == "", fx.xtext("#importText"))
        groups = import_groups(fx)
        check("preview: the two missing sites, and the ten that are there already, the changed one at the level it has here",
              groups.get("always") == ["cadrx.test", "example.com"] and "session" not in groups and len(groups.get("already") or []) == 10
              and "alice.github.io: kept always" in groups["already"] and "patterns" not in groups and "skipped" not in groups, groups)
        check("preview: no notes are needed for a list of whole sites, and nothing is changed yet", fx.xtexts("#importNotes li") == [] and fx.keep() == smaller,
              fx.xtexts("#importNotes li"))
        fx.click("#importYes")
        check("Add puts the missing sites back and leaves the others as they are",
              wait(lambda: fx.keep() == {**kept_now, "alice.github.io": "always"}, 4)
              and wait(lambda: fx.xtext("#importText") == "Added 2 sites to your keep list. The Kept filter below shows them.", 3), fx.keep())

        # a list someone edited by hand
        odd = tmp / "dustpan-keep-list-edited.json"
        odd.write_text(json.dumps({"kind": "dustpan-keep-list", "version": 1, "keep": {
            "mail.dnew1.test": "always", "https://www.dnew2.test/inbox?x=1": "always", "dnew3.test": "session", "www.dnew3.test": "always",
            "DNEW5.TEST": "session", "dnew4.test": "forever", "not a site!": "always", "example.com": "session", "dnew6.test": 7}}), encoding="utf-8")
        choose(fx, "#importBtn", odd)
        check("an edited list: host names and addresses become their sites, the longer promise wins, a site already kept stays as it is",
              wait(lambda: fx.shown("#importYes"), 4)
              and fx.xtext("#importText") == "4 sites will be added to your keep list: 3 sites kept always and 1 site kept until Firefox closes. "
                                             "Nothing is changed until you click Add.", fx.xtext("#importText"))
        groups = import_groups(fx)
        check("an edited list: what is added, what is there already and what is left out, with the reason",
              groups.get("always") == ["dnew1.test", "dnew2.test", "dnew3.test"] and groups.get("session") == ["dnew5.test"]
              and groups.get("already") == ["example.com: kept always"]
              and sorted(groups.get("skipped") or []) == ["dnew4.test: neither kept always nor kept until Firefox closes",
                                                          "dnew6.test: neither kept always nor kept until Firefox closes",
                                                          "not a site!: not an address Dustpan can read"], groups)
        notes = fx.xtexts("#importNotes li")
        check("an edited list: the notes say that whole sites are kept, without a word about Cookie AutoDelete",
              len(notes) == 2 and notes[0] == "Dustpan keeps whole sites. An entry for mail.example.com keeps everything under example.com."
              and notes[1].startswith("Kept until Firefox closes:") and not any("Cookie AutoDelete" in x for x in notes), notes)
        fx.click("#importYes")
        check("and Add does exactly that", wait(lambda: {k: v for k, v in fx.keep().items() if k.startswith("dnew")}
              == {"dnew1.test": "always", "dnew2.test": "always", "dnew3.test": "always", "dnew5.test": "session"}, 4)
              and fx.keep()["example.com"] == "always", fx.keep())

        # files of Dustpan's kind that can not be used
        kept_now = fx.keep()
        for name, body, want in (
            ("none.json", {"kind": "dustpan-keep-list", "version": 1, "keep": {}}, "This Dustpan keep list is empty: there are no sites in it."),
            ("later.json", {"kind": "dustpan-keep-list", "version": 2, "keep": {"dlater.test": "always"}},
             "This keep list was saved by a newer version of Dustpan than this one. Update Dustpan and import it again. Nothing was changed."),
            ("broken.json", {"kind": "dustpan-keep-list", "version": 1, "keep": ["dbroken.test"]},
             "This Dustpan keep list can not be read: there is no list of sites in it. Nothing was changed."),
        ):
            f = tmp / name
            f.write_text(json.dumps(body), encoding="utf-8")
            choose(fx, "#importBtn", f)
            check(f"{name}: refused with the reason, and nothing to click but Close",
                  wait(lambda: fx.xtext("#importText") == want, 4) and fx.xtext("#importHead") == f"Not imported: {name}"
                  and not fx.shown("#importYes") and fx.xtext("#importNo") == "Close" and fx.keep() == kept_now, fx.xtext("#importText"))
        fx.click("#importNo")
        dump = json.dumps(fx.store(None)) + json.dumps(fx.sess(None))
        check("nothing of those files is kept beyond the sites that were added", not any(x in dump for x in ("dlater", "dbroken", "dnew4", "dnew6", "inbox")), dump[:300])
        check("Good to know says what the file is for, and that an import only adds",
              "Your keep list as a file." in fx.xtext("#about") and "nothing is removed" in fx.xtext("#about"))
    finally:
        fx.quit()
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(downloads, ignore_errors=True)


# ==================================================================== data

# For this session the test server doubles as an HTTP proxy, so http://any.name/ is a site on the
# usual port. That is where sites keep their storage in real life, and Firefox clears storage by
# host name and port. Service workers and the Cache API need a secure context: these plain-http
# test hosts are declared to be one.
DATA_SECURE = [
    "www.dplain.test", "www.dsite.test", "app.dsite.test", "api.dsite.test", "quiet.dsite.test", "www.dport.test", "www.dkept.test",
    "www.dbare.test", "www.dbox.test", "www.dpriv.test", "top.dkeep.test", "widget.dtrack.test", "top.dclean.test", "widget.dstay.test",
    "www.dopen.test", "www.dsweep.test", "www.dprev.test", "www.dsess.test", "www.dafter.test",
]
KINDS = ("ls", "idb", "sw", "cached")
_tag = [0]


def data_prefs():
    return {
        "network.proxy.type": 1, "network.proxy.http": "127.0.0.1", "network.proxy.http_port": PORT,
        "network.proxy.no_proxies_on": "", "network.proxy.allow_hijacking_localhost": True,
        "dom.security.https_first": False, "dom.security.https_first_schemeless": False, "dom.security.https_only_mode": False,
        "dom.securecontext.allowlist": ",".join(DATA_SECURE),
        "dom.serviceWorkers.testing.enabled": True, "dom.caches.testing.enabled": True,
    }


def new_tag():
    _tag[0] += 1
    return f"s{_tag[0]}"


def reported(tag):
    rep = wait(lambda: st.report(tag), 15, 0.1) or {}
    return {key: rep.get(key) for key in KINDS}


def storage_tab(fx, url, close, **opts):
    """Open a /store, /read or /holds page and return what the storage page in it reported (and the tab, when it stays open)."""
    tag = new_tag()
    tab = fx.open(f"{url}&tag={tag}", **opts)
    out = reported(tag)
    if not close:
        return out, tab
    time.sleep(0.2)
    fx.close(tab)
    return out


def put(fx, host, k, close=True, cookies=True, **opts):
    """A page of that host writes k into local storage, IndexedDB and the Cache API and registers a service worker."""
    return storage_tab(fx, f"http://{host}/store?k={k}" + ("" if cookies else "&c=0"), close, **opts)


def put_inside(fx, top, host, k, close=True, cookies=True, **opts):
    """The same from an iframe: `host` embedded in a page of `top`."""
    return storage_tab(fx, f"http://{top}/holds?w={host}&p=store&k={k}" + ("" if cookies else "&c=0"), close, **opts)


def not_now(fx, host):
    """Take a site off the waiting list, as "Not now" in the popup does, so that looking at it does not clean it."""
    site = ".".join(host.split(":")[0].split(".")[-2:])
    time.sleep(0.3)
    if fx.keep().get(site) or site in (fx.store("open").get("open") or []):
        return  # kept, or still open in another tab: it is not waiting
    if wait(lambda: site in fx.pending(), 1.5, 0.1):
        fx.send("pending:cancel", site=site)


def look(fx, host, **opts):
    """What a page of that host finds in its storage."""
    out = storage_tab(fx, f"http://{host}/read?k=x", True, **opts)
    not_now(fx, host)
    return out


def look_inside(fx, top, host, **opts):
    out = storage_tab(fx, f"http://{top}/holds?w={host}&p=read&k=x", True, **opts)
    not_now(fx, top)
    return out


def cleared(rep):
    return rep["ls"] is None and rep["idb"] is None and rep["sw"] == 0


def holds(k):
    return {"ls": k, "idb": k, "sw": 1, "cached": k}


def cleaned_with_data(fx, site, timeout=G + 5):
    """Wait for the activity entry of a clean that took the site data too."""
    return wait(lambda: (lambda e: e if e and e.get("data") == "cleared" else None)(last_log(fx, site)), timeout, 0.2)


def noted_hosts(fx):
    return fx.store("hosts").get("hosts") or {}


def session_data(unpacked):
    """What a site stores besides cookies: left alone as installed, cleared with the site once the user has switched that on."""
    fx = start(unpacked, data_prefs())
    try:
        man = json.loads((unpacked / "manifest.json").read_text(encoding="utf-8"))
        check("clearing site data is an optional permission: nothing is asked for at install",
              man.get("optional_permissions") == ["browsingData"] and "browsingData" not in man["permissions"] and fx.may_clear_data() is False, man)
        enable(fx, {"dkept.test": "always", "dkeep.test": "always"})

        # ---- as installed: cookies only
        first = put(fx, "www.dplain.test", "P1")
        check("the test page fills local storage, IndexedDB and the Cache API and registers a service worker", first == holds("P1"), first)
        e = wait(lambda: last_log(fx, "dplain.test"), G + 5, 0.2) or {}
        check("with the setting off, a site's cookies are cleaned as before", fx.names("dplain.test") == [] and e.get("count") == 3 and "data" not in e, e)
        seen = look(fx, "www.dplain.test")
        check("and nothing else of it is touched", seen == first, seen)
        check("no host names are noted while it is off", "hosts" not in fx.store(None), sorted(fx.store(None)))

        # ---- switching it on, the way a user does
        fx.open_app("#settings")
        words = fx.xtext("#settings")
        check("Settings has it, unticked, and says what it costs",
              fx.xjs("return document.getElementById('siteData').checked") is False and "Also clear what a site stored besides cookies" in words
              and "local storage" in words and "IndexedDB" in words and "service workers" in words
              and "This part can not be undone:" in words and "Restore only puts cookies back" in words, words[-600:])
        fx.click("#siteData")
        check("ticking it asks Firefox for the permission and switches it on",
              wait(lambda: fx.settings().get("siteData") is True, 5) and fx.may_clear_data() is True
              and fx.xjs("return document.getElementById('siteData').checked") is True, fx.settings())
        check("the page says that switching it on deleted nothing",
              fx.xtext("#siteDataMsg").startswith("On.") and "Nothing was deleted just now." in fx.xtext("#siteDataMsg"), fx.xtext("#siteDataMsg"))
        check("and that is true", look(fx, "www.dplain.test") == first)

        # ---- a clean takes the site data with the cookies
        _, ta = put(fx, "www.dsite.test", "A", close=False)
        _, tb = put(fx, "app.dsite.test", "B", close=False)
        # Two more hosts of the site that no tab shows, embedded in pages of it: one sets cookies, one does not.
        _, tc = put_inside(fx, "www.dsite.test", "api.dsite.test", "C", close=False)
        _, td = put_inside(fx, "www.dsite.test", "quiet.dsite.test", "D", close=False, cookies=False)
        _, tp = put(fx, "www.dport.test:8975", "PORT", close=False)
        kept = put(fx, "www.dkept.test", "K")
        time.sleep(0.5)
        noted = noted_hosts(fx)
        check("while it is on, the host names of the open sites are noted, with the port where there is one",
              sorted(noted.get("dsite.test", [])) == ["app.dsite.test", "www.dsite.test"] and noted.get("dport.test") == ["www.dport.test:8975"], noted)
        check("a site that is always kept is forgotten again as soon as it is closed", "dkept.test" not in noted, noted)
        n = len(fx.names("dsite.test"))
        fx.close(ta, tb, tc, td, tp)
        e = cleaned_with_data(fx, "dsite.test") or {}
        check("closing the site's tabs cleans it: its cookies and its site data, in one entry",
              n >= 9 and e.get("count") == n and e.get("kind") == "auto" and fx.names("dsite.test") == [], (n, e, last_log(fx, "dsite.test")))
        cleaned_with_data(fx, "dport.test")
        noted = noted_hosts(fx)
        check("the host names of a cleaned site are forgotten", "dsite.test" not in noted and "dport.test" not in noted, noted)
        got = {h: look(fx, h) for h in ("www.dsite.test", "app.dsite.test")}
        check("both hosts that the tabs showed have lost local storage, IndexedDB and service workers", all(cleared(v) for v in got.values()), got)
        api = look(fx, "api.dsite.test")
        check("so has a host that only an embedded frame used, because the site's cookies named it", cleared(api), api)
        quiet = look(fx, "quiet.dsite.test")
        check("a host of the site that no tab showed and no cookie named keeps its storage (Firefox clears by host name), though not its service worker",
              quiet["ls"] == "D" and quiet["idb"] == "D" and quiet["sw"] == 0, quiet)
        port = look(fx, "www.dport.test:8975")
        check("a site on a port of its own is cleared too", cleared(port), port)
        check("what the Cache API holds stays: Firefox gives an add-on no way to clear that for one site",
              got["www.dsite.test"]["cached"] == "A" and got["app.dsite.test"]["cached"] == "B" and port["cached"] == "PORT", (got, port))
        still = look(fx, "www.dkept.test")
        check("a kept site keeps everything", still == kept == holds("K") and len(fx.names("dkept.test")) == 3, still)

        # ---- the activity list, and Restore
        fx.open_app("#activity")
        row = '#logList .log-item[data-site="dsite.test"]'
        check("the activity list says that site data went too", (fx.xtext(row + " .log-meta") or "").startswith(f"cleaned: {n} cookies and site data"),
              fx.xtext(row + " .log-meta"))
        btn = row + ' [data-restore="can"]'
        title = fx.xjs("const b = document.querySelector(arguments[0]); return b ? b.title : null;", btn) or ""
        check("Restore is offered for the cookies, and says that the site data stays deleted",
              fx.xtext(btn) == "Restore cookies" and title.startswith("Puts the deleted cookies back.") and title.endswith("The site data stays deleted."), (fx.xtext(btn), title))
        fx.click(btn)
        check("restoring puts the cookies back and says what it can not put back",
              wait(lambda: len(fx.names("dsite.test")) == n, 5)
              and wait(lambda: (fx.xtext("#noticeText") or "").endswith("The site data that was cleared with them stays deleted."), 3), fx.xtext("#noticeText"))
        check("the entry then reads 'Restored: cookies'", wait(lambda: fx.xtext(row + ' [data-restore="done"]') == "Restored: cookies", 3),
              fx.xtext(row + ' [data-restore="done"]'))
        check("and the storage is still empty", cleared(look(fx, "www.dsite.test")))

        bare = put(fx, "www.dbare.test", "BARE", cookies=False)
        e = cleaned_with_data(fx, "dbare.test") or {}
        check("a site without any cookies is cleaned too while site data is on, and listed", bare == holds("BARE") and e.get("count") == 0, e)
        fx.open_app("#activity")
        row = '#logList .log-item[data-site="dbare.test"]'
        check("its line says 'site data', with nothing to restore",
              (fx.xtext(row + " .log-meta") or "").startswith("cleaned: site data") and fx.xtext(row + ' [data-restore="none"]') == "Nothing to restore"
              and not fx.shown(row + ' [data-restore="can"]'), fx.xtext(row))
        check("and its storage is gone", cleared(look(fx, "www.dbare.test")))

        # ---- containers; a container that no longer exists
        box = {"cookieStoreId": "firefox-container-1"}
        fx.api("const g = await browser.storage.local.get('stores');"
               "await browser.storage.local.set({ stores: [...(g.stores || []), 'firefox-container-99'] });")
        _, t1 = put(fx, "www.dbox.test", "DEF", close=False)
        _, t2 = put(fx, "www.dbox.test", "BOX", close=False, **box)
        both = (look(fx, "www.dbox.test"), look(fx, "www.dbox.test", **box))
        fx.close(t1, t2)
        e = cleaned_with_data(fx, "dbox.test") or {}
        after = (look(fx, "www.dbox.test"), look(fx, "www.dbox.test", **box))
        check("a container has storage of its own", both == (holds("DEF"), holds("BOX")), both)
        check("a site is cleared in every container at once", bool(e) and cleared(after[0]) and cleared(after[1]), (e, after))
        check("a container that was deleted since is no reason to report a failure", e.get("data") == "cleared" and "firefox-container-99" in fx.store("stores")["stores"], e)

        # ---- a private window
        _, tn = put(fx, "www.dpriv.test", "NORM", close=False)
        fx.open_private_window("http://www.dpriv.test/store?k=PRIV&tag=priv1")
        wrote = reported("priv1")
        fx.close(tn)
        e = cleaned_with_data(fx, "dpriv.test")
        fx.open_private_window("http://www.dpriv.test/read?k=x&tag=priv2")
        seen = reported("priv2")
        check("a private window has storage of its own", wrote == holds("PRIV"), wrote)
        check("cleaning the site leaves the private window's local storage, IndexedDB and cookies alone",
              bool(e) and seen["ls"] == "PRIV" and seen["idb"] == "PRIV" and len(fx.private_cookies("dpriv.test")) == 3
              and cleared(look(fx, "www.dpriv.test")), (e, seen, fx.private_cookies("dpriv.test")))
        fx.open_app("#about")
        check("its service workers are the exception, which the dashboard states: Firefox removes those everywhere at once",
              seen["sw"] == 0 and "private windows included" in fx.xtext("#about"), seen)
        fx.close_private_windows()

        # ---- embedded content: Firefox clears by host name, not by the site it was embedded in
        part, tk = put_inside(fx, "top.dkeep.test", "widget.dtrack.test", "PART", close=False)
        own = put(fx, "widget.dtrack.test", "OWN")
        e = cleaned_with_data(fx, "dtrack.test")
        inside = look_inside(fx, "top.dkeep.test", "widget.dtrack.test")
        check("embedded content has storage of its own, apart from the same host visited directly", part == holds("PART") and own == holds("OWN"), (part, own))
        check("cleaning a site also clears what it stored while embedded in another site, a kept one too",
              bool(e) and cleared(inside) and cleared(look(fx, "widget.dtrack.test")), (e, inside))
        check("the cookies Firefox keeps for that embedded content belong to the kept site, and stay",
              len(fx.names("dtrack.test", top="dkeep.test")) == 3 and fx.names("dtrack.test", top=False) == [], fx.names("dtrack.test"))
        fx.close(tk)
        stay = put_inside(fx, "top.dclean.test", "widget.dstay.test", "STAY")
        e = cleaned_with_data(fx, "dclean.test")
        jar = fx.names("dstay.test")
        inside = look_inside(fx, "top.dclean.test", "widget.dstay.test")
        check("cleaning a site deletes the cookies of what was embedded in it, and leaves what that content stored otherwise",
              stay == holds("STAY") and bool(e) and jar == [] and inside["ls"] == "STAY" and inside["idb"] == "STAY", (e, jar, inside))
        fx.open_app("#about")
        check("the dashboard says both", "also clears what it stored while embedded in other sites, and leaves what other sites stored while embedded in it"
              in fx.xtext("#about") and "Site data goes by host name." in fx.xtext("#about"))
        check("and that the Sites list and 'Clean everything not kept' find sites by their cookies",
              "go by cookies and do not find it afterwards" in fx.xtext("#about"))

        # ---- cleaning by hand: the question says what goes
        _, to = put(fx, "www.dopen.test", "OPEN", close=False, cookies=False)
        fx.open_popup(to)
        check("popup: the site's line says that its site data goes too",
              fx.xtext("#siteState") == "Its cookies and its site data will be deleted 3 seconds after you close its last tab.", fx.xtext("#siteState"))
        check("popup: a site without cookies can be cleaned while site data is on",
              fx.xtext("#siteCount") == "no cookies" and fx.xjs("return document.getElementById('cleanSite').disabled") is False)
        fx.click("#cleanSite")
        check("popup: the question says what goes and that it can not be put back",
              fx.xtext("#confirmText") == "Delete what dopen.test stored besides cookies? It has no cookies. Site data can not be put back."
              and fx.xtext("#confirmYes") == "Delete site data", (fx.xtext("#confirmText"), fx.xtext("#confirmYes")))
        fx.click("#confirmYes")
        check("popup: it is done, and there is no Undo to offer",
              wait(lambda: fx.xtext("#noticeText") == "Deleted the site data for dopen.test. There were no cookies. Site data can not be put back.", 4)
              and not fx.shown("#undo"), fx.xtext("#noticeText"))
        check("a page that is open loses its storage when its site is cleaned by hand", cleared(look(fx, "www.dopen.test")))
        fx.close(to)
        not_now(fx, "www.dopen.test")

        sweep = put(fx, "www.dsweep.test", "SWEEP")
        not_now(fx, "www.dsweep.test")
        fx.open_app()
        row = '#siteTable tr[data-site="dsweep.test"]'
        fx.click(row + ' [data-act="clean"]')
        check("dashboard: cleaning one site asks the same way",
              fx.xtext("#confirmText") == "Delete 3 cookies and the site data for dsweep.test now? You will be signed out of it. Site data can not be put back."
              and fx.xtext("#confirmYes") == "Delete 3 cookies and site data", (fx.xtext("#confirmText"), fx.xtext("#confirmYes")))
        fx.click("#confirmNo")
        fx.click("#cleanAll")
        text = fx.xtext("#confirmText")
        check("dashboard: 'Clean everything not kept' says that site data goes too, for good",
              ", and what those sites stored besides cookies? You will be signed out of them. Site data can not be put back. Sites with an open tab" in text
              and fx.xtext("#confirmYes").endswith(" and site data"), (text, fx.xtext("#confirmYes")))
        fx.click("#confirmYes")
        check("it reports both, and Undo is for the cookies",
              wait(lambda: " and the site data from " in (fx.xtext("#noticeText") or "") and fx.xtext("#noticeText").endswith("Site data can not be put back."), 5)
              and fx.xtext("#undo") == "Undo: put the cookies back", (fx.xtext("#noticeText"), fx.xtext("#undo")))
        check("the swept site's storage is gone, the kept site's is not",
              sweep == holds("SWEEP") and cleared(look(fx, "www.dsweep.test")) and look(fx, "www.dkept.test") == holds("K"))

        # ---- automatic cleaning off: a preview, and nothing touched
        fx.send("enabled:set", value=False)
        put(fx, "www.dprev.test", "PREV")
        put(fx, "www.dbare.test", "BARE2", cookies=False)
        e = wait(lambda: last_log(fx, "dprev.test"), G + 5, 0.2) or {}
        e0 = wait(lambda: (lambda x: x if x and x.get("kind") == "preview" else None)(last_log(fx, "dbare.test")), G + 5, 0.2) or {}
        fx.open_app("#activity")
        line = fx.xtext('#logList .log-item[data-site="dprev.test"] .log-meta') or ""
        line0 = fx.xtext('#logList .log-item[data-site="dbare.test"] .log-meta') or ""
        check("with automatic cleaning off, the preview says that site data would go too",
              e.get("kind") == "preview" and line.startswith("would have been cleaned: 3 cookies and site data"), (e, line))
        check("a site without cookies is previewed as well, the way a real clean would have listed it",
              e0.get("count") == 0 and e0.get("data") == "preview" and line0.startswith("would have been cleaned: site data"), (e0, line0))
        check("and nothing is touched", look(fx, "www.dprev.test") == holds("PREV") and len(fx.names("dprev.test")) == 3
              and look(fx, "www.dbare.test") == holds("BARE2"))
        fx.send("enabled:set", value=True)

        # ---- kept until Firefox closes: cleared after the next start, from the host names noted before it
        fx.keep_set("dsess.test", "session")
        put(fx, "www.dsess.test", "SESS")
        settle(fx, 1)
        before = noted_hosts(fx)
        check("kept until Firefox closes: nothing is cleared while Firefox is open, and its host names are remembered",
              before.get("dsess.test") == ["www.dsess.test"] and fx.log(site="dsess.test") == [], before)
        reason, t0 = restart(fx)
        after = noted_hosts(fx)
        check("at the start, the host names of sites that are neither open nor waiting are forgotten",
              reason == "APP_STARTUP" and len(before) > 1 and sorted(after) == ["dsess.test"] and fx.settings().get("siteData") is True, (sorted(before), after))
        e = wait(lambda: (lambda x: x if x and x.get("kind") == "start" else None)(last_log(fx, "dsess.test")), 80, 0.5) or {}
        check("about a minute after the start the site is cleaned, site data included", e.get("data") == "cleared" and e.get("count") == 3
              and 55 <= time.time() - t0 <= 75 and cleared(look(fx, "www.dsess.test")), (e, time.time() - t0))

        # ---- switching it off
        fx.open_app("#settings")
        check("the setting is still ticked after the restart", fx.xjs("return document.getElementById('siteData').checked") is True)
        fx.click("#siteData")
        check("unticking it switches it off, gives the permission back and forgets the noted host names",
              wait(lambda: fx.settings().get("siteData") is False, 5) and wait(lambda: fx.may_clear_data() is False, 3)
              and "hosts" not in fx.store(None) and fx.xtext("#siteDataMsg").startswith("Off.")
              and "the permission has been given back" in fx.xtext("#siteDataMsg"), (fx.settings(), fx.xtext("#siteDataMsg")))
        put(fx, "www.dafter.test", "AFTER")
        e = wait(lambda: last_log(fx, "dafter.test"), G + 5, 0.2) or {}
        check("from then on a clean deletes cookies only again", e.get("count") == 3 and "data" not in e and fx.names("dafter.test") == []
              and look(fx, "www.dafter.test") == holds("AFTER"), e)

        # ---- the permission taken away from Firefox's side
        fx.open_app("#settings")
        fx.click("#siteData")
        on = wait(lambda: fx.settings().get("siteData") is True, 5) and fx.may_clear_data() is True
        fx.revoke_data_permission()
        check("the permission switched off in Firefox's add-on settings switches the setting off too",
              bool(on) and wait(lambda: fx.settings().get("siteData") is False, 5) and fx.may_clear_data() is False, fx.settings())
        fx.open_app("#settings")
        check("and the dashboard shows it unticked", fx.xjs("return document.getElementById('siteData').checked") is False)
        dump = json.dumps(fx.store(None))
        check("nothing of what the pages stored ended up in Dustpan's own storage", not any(x in dump for x in ("PART", "SWEEP", "PRIV", "BARE")), dump[:200])
    finally:
        fx.quit()


SESSIONS = {"main": session_main, "fpi": session_fpi, "suspend": session_suspend, "access": session_access,
            "restart": session_restart, "private": session_private, "control": session_control, "import": session_import,
            "data": session_data}


def check_more_addons(api):
    """Rate pill and "More free add-ons" card on the settings page that is open now.
    The expected list comes from the shared file, so a new round only flips `live` flags."""
    more = wait(lambda: api("""
      const items = [...document.querySelectorAll('#moreAddons .more-item a')];
      if (!items.length) return null;
      const rate = document.querySelector('[data-rate]');
      const all = document.querySelector('[data-more-all]');
      const m = await import('/shared/more-addons.js');
      const me = browser.runtime.id;
      const self = m.ADDONS.find((a) => a.id === me);
      const fake = [{id: 'a', live: true, android: false}, {id: 'b', live: true, android: true},
                    {id: 'self', live: true, android: true}, {id: 'c', live: false, android: true}];
      return {
        names: items.map((a) => a.querySelector('.more-name').textContent),
        expected: m.ADDONS.filter((a) => a.live && a.id !== me).map((a) => a.name),
        left_out: m.ADDONS.filter((a) => !a.live || a.id === me).map((a) => a.name),
        self_slug: self ? self.slug : null, self_live: self ? self.live : null,
        hrefs: items.map((a) => a.href),
        newTab: items.every((a) => a.target === '_blank' && a.rel === 'noopener'),
        rate: rate.hidden ? null : rate.href, rateNewTab: rate.target === '_blank',
        all: all.href,
        androidPick: m.moreAddons('self', 'android', fake).map((x) => x.id),
        desktopPick: m.moreAddons('self', 'win', fake).map((x) => x.id),
      };
    """))
    more = more if isinstance(more, dict) else {}
    check("this add-on is marked live in the shared add-on list", more.get("self_live") is True, more.get("self_slug"))
    check("settings page lists every other live add-on, in order",
          bool(more.get("names")) and more.get("names") == more.get("expected"), (more.get("names"), more.get("expected")))
    check("it leaves out itself and add-ons still in review",
          bool(more.get("names")) and not set(more["names"]) & set(more.get("left_out") or []), more.get("left_out"))
    check("each listed add-on links to its AMO page in a new tab",
          bool(more.get("hrefs")) and all(h.startswith("https://addons.mozilla.org/firefox/addon/") for h in more["hrefs"])
          and more.get("newTab") is True, more.get("hrefs"))
    check("rate link opens this add-on's own AMO page",
          bool(more.get("self_slug")) and more.get("rate") == "https://addons.mozilla.org/firefox/addon/%s/" % more.get("self_slug")
          and more.get("rateNewTab") is True, more.get("rate"))
    check("see-all link opens the author's AMO page",
          more.get("all") == "https://addons.mozilla.org/firefox/user/20013808/", more.get("all"))
    check("list skips itself and unreleased add-ons, and desktop-only ones on Android",
          more.get("desktopPick") == ["a", "b"] and more.get("androidPick") == ["b"],
          (more.get("desktopPick"), more.get("androidPick")))


def check_milestone_card(api):
    """The shared thank-you card, driven directly on the extension page that is open now:
    the first card a user ever gets asks for a rating, later ones for a tip. Leaves storage as it found it."""
    out = api("""
      const m = await import('/shared/support.js');
      const lists = await import('/shared/more-addons.js');
      const self = lists.ADDONS.find((a) => a.id === browser.runtime.id);
      const KEY = 'supportNudge';
      const saved = (await browser.storage.local.get(KEY))[KEY];
      const box = document.createElement('div');
      document.body.append(box);
      box.addEventListener('click', (e) => e.preventDefault(), true);  // a test click must not open AMO or Ko-fi
      const fact = (n) => `Fact ${n}.`;
      const stored = async () => (await browser.storage.local.get(KEY))[KEY];
      const settle = async (pred) => {
        for (let i = 0; i < 60; i++) {
          const s = await stored();
          if (s && pred(s)) return s;
          await new Promise((r) => setTimeout(r, 50));
        }
        return (await stored()) || null;
      };
      const snap = () => {
        const rate = box.querySelector('a[data-rate-ask]');
        const tip = box.querySelector('a[data-support]');
        return {
          text: box.querySelector('p') ? box.querySelector('p').textContent : '',
          rate: rate ? rate.href : null, rateLabel: rate ? rate.textContent.trim() : null,
          rateNewTab: rate ? rate.target === '_blank' && rate.rel === 'noopener' : null,
          tip: tip ? tip.href : null,
          buttons: [...box.querySelectorAll('button')].map((b) => b.textContent),
        };
      };
      const out = { slug: self ? self.slug : null, name: self ? self.name : null };
      try {
        await browser.storage.local.remove(KEY);
        out.early = await m.maybeShowMilestone(box, 4, [5, 50], fact);
        out.shown1 = await m.maybeShowMilestone(box, 5, [5, 50], fact);
        out.first = snap();
        box.querySelectorAll('button')[0].click();  // Not now
        out.after1 = await settle((s) => (s.seen || []).includes(5));
        out.hidden1 = box.hidden;
        out.again = await m.maybeShowMilestone(box, 5, [5, 50], fact);
        out.shown2 = await m.maybeShowMilestone(box, 50, [5, 50], fact);
        out.second = snap();
        box.querySelectorAll('button')[1].click();  // Don't ask again
        out.after2 = await settle((s) => s.optOut === true);
        out.afterOptOut = await m.maybeShowMilestone(box, 500, [5, 50, 500], fact);
        // Someone who saw a tip card under an older version: no rating ask recorded yet.
        await browser.storage.local.set({ [KEY]: { seen: [5], optOut: false } });
        out.shown3 = await m.maybeShowMilestone(box, 50, [5, 50], fact);
        out.third = snap();
        const link = box.querySelector('a[data-rate-ask]');
        if (link) link.click();
        out.after3 = await settle((s) => s.rateAsked === true && (s.seen || []).includes(50));
      } finally {
        if (saved === undefined) await browser.storage.local.remove(KEY);
        else await browser.storage.local.set({ [KEY]: saved });
        box.remove();
      }
      return out;
    """)
    out = out if isinstance(out, dict) else {"error": out}
    amo = "https://addons.mozilla.org/firefox/addon/%s/" % out.get("slug")
    first, second, third = (out.get(k) or {} for k in ("first", "second", "third"))
    check("thank-you card: nothing before the first milestone", out.get("early") is False, out.get("error") or out.get("early"))
    check("thank-you card: the first one a user ever gets asks for a rating, not a tip",
          out.get("shown1") is True and bool(out.get("slug")) and first.get("rate") == amo and first.get("rateNewTab") is True
          and first.get("tip") is None and first.get("rateLabel") == "\u2605 Rate %s" % out.get("name")
          and first.get("text") == "Fact 5. It's free, with no ads and no tracking. If it's useful to you, a rating on Firefox Add-ons helps other people find it."
          and first.get("buttons") == ["Not now", "Don't ask again"], first)
    check("thank-you card: 'Not now' closes it and that milestone never comes back",
          out.get("hidden1") is True and 5 in ((out.get("after1") or {}).get("seen") or [])
          and (out.get("after1") or {}).get("rateAsked") is True and out.get("again") is False, (out.get("after1"), out.get("again")))
    check("thank-you card: the next milestone asks for a tip on Ko-fi",
          out.get("shown2") is True and second.get("tip") == "https://ko-fi.com/carcer7378" and second.get("rate") is None
          and second.get("text") == "Fact 50. It's free, with no ads and no tracking. If that's worth a coffee, tips keep it maintained.", second)
    check("thank-you card: 'Don't ask again' is final",
          (out.get("after2") or {}).get("optOut") is True and out.get("afterOptOut") is False, (out.get("after2"), out.get("afterOptOut")))
    check("thank-you card: someone who saw a tip card under an older version is asked to rate once",
          out.get("shown3") is True and third.get("rate") == amo and third.get("tip") is None
          and (out.get("after3") or {}).get("rateAsked") is True and 50 in ((out.get("after3") or {}).get("seen") or []), (third, out.get("after3")))


def main():
    names = [a for a in sys.argv[1:] if a in SESSIONS] or list(SESSIONS)
    unpacked = Path(tempfile.mkdtemp(prefix="dustpan-e2e-"))
    with zipfile.ZipFile(latest_zip()) as z:
        z.extractall(unpacked)
    httpd = server.start(PORT)
    try:
        for name in names:
            print(f"\n=== {name}", flush=True)
            n = len(results)
            try:
                SESSIONS[name](unpacked)
            except Exception as e:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(f"{name}: session ran to the end", False, repr(e)[:300])
            print(f"--- {name}: {sum(1 for _, ok in results[n:] if ok)}/{len(results) - n}", flush=True)
    finally:
        httpd.shutdown()
        shutil.rmtree(unpacked, ignore_errors=True)
    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    for n in failed:
        print("  FAILED:", n.encode("ascii", "replace").decode())
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
