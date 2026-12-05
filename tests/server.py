"""Local test server for Dustpan's E2E test and screenshots (stdlib only).

Answers on any Host name, so Firefox can reach it as mail.example.com,
shop.example.co.uk, ... through the network.dns.localDomains pref. Every
request is logged with its host, path and Cookie header, which is how the
tests see whether a site still knows the browser.

Routes:
  /                a page that signs the browser in. It sets
                     sid_ZQXNAME=ZQXVALUE7731-<host>   HttpOnly, one day
                     sess=1                            session cookie
                     wide=1; Domain=<d>                only with ?d=<domain>
                     js=1                              from a script, one day
                   and says "Signed in" when the request already carried sid
  /embed?w=<host>  sets top=1 and embeds http://<host>:<port>/frame in an iframe
  /frame           sets fhttp=1 (HttpOnly) and, from a script, fjs=1
  /go?to=<url>     302 to <url>
  /plain           a page that sets nothing
  /store?k=<v>&tag=<t>  a page that writes <v> into local storage, IndexedDB and the
                   Cache API and registers a service worker, as far as the browser
                   lets it, then tells the server what it wrote (POST /report).
                   It sets the same cookies as / unless c=0
  /read?tag=<t>    a page that only looks into the same places and reports
  /holds?w=<host>&p=store|read&k=&tag=
                   a page that embeds http://<host>/<p> in an iframe, the host
                   exactly as given (with a port or without one)
  /sw.js           a service worker that does nothing
  POST /report     what a /store or /read page found, kept under its tag
  /demo/...        the pages used for the listing screenshots (tests/demo/*.html);
                   they set a few cookies too
  anything else    404
"""
import http.server
import json
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

DEMO = Path(__file__).resolve().parent / "demo"
SECRET_NAME = "sid_ZQXNAME"
SECRET_VALUE = "ZQXVALUE7731"
DAY = 86400


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.log = []
        self.reports = {}

    def reset(self):
        with self.lock:
            self.log = []
            self.reports = {}

    def report(self, tag):
        with self.lock:
            return self.reports.get(tag)

    def requests(self, host=None, path=None):
        with self.lock:
            out = list(self.log)
        if host is not None:
            out = [r for r in out if r["host"] == host]
        if path is not None:
            out = [r for r in out if r["path"] == path]
        return out


STATE = State()

STORAGE_COMMON = """
const q = new URLSearchParams(location.search);
const k = q.get("k") || "x";
const out = { tag: q.get("tag"), origin: location.origin, secure: isSecureContext, framed: top !== self };
const done = async () => {
  await fetch("/report", { method: "POST", body: JSON.stringify(out) });
  document.body.dataset.state = JSON.stringify(out);
};
"""

# Writes the value of ?k= into every kind of storage a page has, then reports what it wrote.
STORE_PAGE = """<!doctype html><html lang=en><head><meta charset=utf-8><title>store</title></head><body><h1>stores</h1><script>
(async () => {
  %s
  try { localStorage.setItem("ls", k); out.ls = localStorage.getItem("ls"); } catch (e) { out.ls = "ERR " + e.name; }
  try {
    out.idb = await new Promise((res, rej) => {
      const r = indexedDB.open("db1", 1);
      r.onupgradeneeded = () => r.result.createObjectStore("s");
      r.onerror = () => rej(r.error);
      r.onsuccess = () => {
        const tx = r.result.transaction("s", "readwrite");
        tx.objectStore("s").put(k, "key");
        tx.oncomplete = () => { r.result.close(); res(k); };
        tx.onerror = () => rej(tx.error);
      };
    });
  } catch (e) { out.idb = "ERR " + (e && e.name); }
  try {
    if (navigator.serviceWorker) {
      await navigator.serviceWorker.register("/sw.js");
      out.sw = (await navigator.serviceWorker.getRegistrations()).length;
    } else out.sw = null;
  } catch (e) { out.sw = "ERR " + e.name; }
  try {
    if (self.caches) {
      await (await caches.open("c1")).put("/cached-thing", new Response(k));
      out.cached = k;
    } else out.cached = null;
  } catch (e) { out.cached = "ERR " + e.name; }
  await done();
})();
</script></body></html>""" % STORAGE_COMMON

# Reads the same places without writing anything, and reports what is there.
READ_PAGE = """<!doctype html><html lang=en><head><meta charset=utf-8><title>read</title></head><body><h1>reads</h1><script>
(async () => {
  %s
  try { out.ls = localStorage.getItem("ls"); } catch (e) { out.ls = "ERR " + e.name; }
  try {
    const dbs = (await indexedDB.databases()).map((d) => d.name);
    out.idb = !dbs.includes("db1") ? null : await new Promise((res, rej) => {
      const r = indexedDB.open("db1");
      r.onerror = () => rej(r.error);
      r.onsuccess = () => {
        try {
          const g = r.result.transaction("s").objectStore("s").get("key");
          g.onsuccess = () => { r.result.close(); res(g.result === undefined ? null : g.result); };
          g.onerror = () => { r.result.close(); rej(g.error); };
        } catch (e) { r.result.close(); res("ERR " + e.name); }
      };
    });
  } catch (e) { out.idb = "ERR " + (e && e.name); }
  try {
    out.sw = navigator.serviceWorker ? (await navigator.serviceWorker.getRegistrations()).length : null;
  } catch (e) { out.sw = "ERR " + e.name; }
  try {
    out.cached = null;
    if (self.caches && (await caches.keys()).includes("c1")) {
      const hit = await (await caches.open("c1")).match("/cached-thing");
      out.cached = hit ? await hit.text() : null;
    }
  } catch (e) { out.cached = "ERR " + e.name; }
  await done();
})();
</script></body></html>""" % STORAGE_COMMON


def page(title, body):
    return (f"<!doctype html><html lang=en><head><meta charset=utf-8><title>{title}</title>"
            "<style>body{font:16px system-ui,sans-serif;margin:40px}</style></head>"
            f"<body>{body}</body></html>")


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def send(self, code, body="", cookies=(), headers=None, ctype="text/html; charset=utf-8"):
        raw = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        for c in cookies:
            self.send_header("Set-Cookie", c)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:  # noqa: BLE001
            data = None
        if urlparse(self.path).path == "/report" and isinstance(data, dict) and data.get("tag"):
            with STATE.lock:
                STATE.reports[str(data["tag"])] = data
        self.send(200, "ok")

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        port = self.server.server_address[1]
        cookie = self.headers.get("Cookie") or ""
        with STATE.lock:
            STATE.log.append({"t": time.time(), "host": host, "path": u.path, "cookie": cookie})
        p = u.path
        if p == "/":
            known = SECRET_NAME + "=" in cookie
            cookies = [
                f"{SECRET_NAME}={SECRET_VALUE}-{host}; Max-Age={DAY}; Path=/; HttpOnly",
                "sess=1; Path=/",
            ]
            if q.get("d"):
                cookies.append(f"wide=1; Domain={q['d']}; Max-Age={DAY}; Path=/")
            state = "Signed in" if known else "Signed out"
            self.send(200, page(host, f"<h1>{host}</h1><p id=who>{state}</p>"
                                      f"<script>document.cookie='js=1; max-age={DAY}; path=/';</script>"), cookies)
        elif p == "/embed":
            w = q.get("w", "widget.tracker.test")
            self.send(200, page(host, f"<h1>{host}</h1><p>with an embedded widget</p>"
                                      f"<iframe id=w src='http://{w}:{port}/frame' width=300 height=80></iframe>"),
                      [f"top=1; Max-Age={DAY}; Path=/"])
        elif p == "/frame":
            self.send(200, page("frame", f"<p>widget on {host}</p><script>document.cookie='fjs=1; max-age={DAY}; path=/';</script>"),
                      [f"fhttp=1; Max-Age={DAY}; Path=/; HttpOnly"])
        elif p == "/go":
            self.send(302, "", headers={"Location": q.get("to", "/")})
        elif p == "/plain":
            self.send(200, page(host, f"<h1>{host}</h1><p>no cookies here</p>"))
        elif p == "/store":
            cookies = [] if q.get("c") == "0" else [
                f"{SECRET_NAME}={SECRET_VALUE}-{host}; Max-Age={DAY}; Path=/; HttpOnly",
                "sess=1; Path=/",
                f"js=1; Max-Age={DAY}; Path=/",
            ]
            self.send(200, STORE_PAGE, cookies)
        elif p == "/read":
            self.send(200, READ_PAGE)
        elif p == "/holds":
            what = "store" if q.get("p") == "store" else "read"
            src = f"http://{q.get('w', '')}/{what}?k={q.get('k', 'x')}&tag={q.get('tag', '')}" + ("&c=0" if q.get("c") == "0" else "")
            self.send(200, page(host, f"<h1>{host}</h1><p>with something embedded</p><iframe id=w src='{src}' width=300 height=80></iframe>"),
                      [f"top=1; Max-Age={DAY}; Path=/"])
        elif p == "/sw.js":
            self.send(200, "self.addEventListener('install', () => self.skipWaiting());", ctype="text/javascript")
        elif p.startswith("/demo/"):
            f = (DEMO / p[len("/demo/"):]).resolve()
            if f.is_file() and DEMO in f.parents:
                n = int(q.get("n", "6"))
                cookies = [f"session_id=demo-{host}; Max-Age={DAY}; Path=/; HttpOnly"]
                cookies += [f"pref{i}=v{i}; Max-Age={DAY}; Path=/" for i in range(max(0, n - 1))]
                self.send(200, f.read_text(encoding="utf-8").replace("{{host}}", host), cookies)
            else:
                self.send(404, page("Not found", "<h1>Not found</h1>"))
        else:
            self.send(404, page("Not found", "<h1>Not found</h1>"))


def start(port):
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd
