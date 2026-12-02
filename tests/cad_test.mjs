// Unit test of shared/cad.js, the reader for Cookie AutoDelete's exported keep list.
//   node tests/cad_test.mjs
// Uses the real Public Suffix List for the sites, and tests/fixtures/, which holds
// files in the exact form Cookie AutoDelete 3.8.2 writes them.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { parsePsl, setPsl, siteOfHost } from "../src/shared/psl.js";
import { splitExpression, readCadExport, classify, planImport } from "../src/shared/cad.js";

const here = (p) => fileURLToPath(new URL(p, import.meta.url));
setPsl(parsePsl(readFileSync(here("../src/vendor/public_suffix_list.dat"), "utf8")));

let pass = 0;
const failed = [];
function eq(label, got, want) {
  const g = JSON.stringify(got);
  const w = JSON.stringify(want);
  if (g === w) pass++;
  else failed.push(`${label}\n    got  ${g}\n    want ${w}`);
}

// ---- splitting an entry, the way Cookie AutoDelete does it
eq("one expression", splitExpression("example.com"), ["example.com"]);
eq("comma separated, spaces trimmed", splitExpression(" a.com, b.com ,c.com"), ["a.com", "b.com", "c.com"]);
eq("a comma inside a regular expression stays", splitExpression("/a{1,3}\\.com/,b.com"), ["/a{1,3}\\.com/", "b.com"]);
eq("empty parts dropped", splitExpression("a.com,, ,b.com"), ["a.com", "b.com"]);
eq("an unclosed regular expression takes the rest", splitExpression("/a,b.com"), ["/a,b.com"]);

// ---- what one expression is
const kind = (t) => classify(t).kind;
const host = (t) => { const c = classify(t); return [c.kind, c.host, c.wide]; };
const hits = (t, list) => { const c = classify(t); return list.filter((h) => c.test(h)); };
eq("a host", host("example.com"), ["host", "example.com", false]);
eq("*.host is the host and below", host("*.example.com"), ["host", "example.com", true]);
eq("upper case is read as lower case", host("WWW.Example.COM"), ["host", "www.example.com", false]);
eq("Unicode names become punycode", host("m\u00fcnchen.de"), ["host", "xn--mnchen-3ya.de", false]);
eq("a trailing dot is dropped", host("example.com."), ["host", "example.com", false]);
eq("an IPv4 address", host("192.168.1.10"), ["host", "192.168.1.10", false]);
eq("an IPv6 address", host("::1"), ["host", "::1", false]);
eq("an IPv6 address in brackets", host("[2001:db8::1]"), ["host", "2001:db8::1", false]);
eq("the special default entries are not sites", [kind("_Default:WHITE"), kind("_Default:GREY")], ["default", "default"]);
eq("local files", [kind("file:///C:/x.html"), kind("/home/someone/x.html")], ["file", "file"]);
eq("an IPv6 range is not read", kind("fe80::/10"), "unsupported");
eq("what Cookie AutoDelete refuses too", [kind(""), kind("a b.com"), kind("x.com/"), kind("/(/")], ["invalid", "invalid", "invalid", "invalid"]);
eq("a glob in the middle", hits("mail.*.com", ["mail.example.com", "mail.a.b.com", "mail.com", "xmail.example.com"]), ["mail.example.com", "mail.a.b.com"]);
eq("*.name.* matches the name itself and below, any ending", hits("*.google.*", ["google.com", "accounts.google.de", "notgoogle.com", "google"]),
  ["google.com", "accounts.google.de"]);
eq("a bare * anywhere", hits("*cadglob*", ["www.cadglob1.test", "cadglob.test", "cad-glob.test"]), ["www.cadglob1.test", "cadglob.test"]);
eq("a regular expression", hits("/cadrx\\.test$/", ["www.cadrx.test", "cadrx.test", "cadrx.test.evil"]), ["www.cadrx.test", "cadrx.test"]);
eq("an IPv4 range", hits("10.0.0.0/8", ["10.2.3.4", "11.0.0.1", "example.com", "10.0.0"]), ["10.2.3.4"]);
eq("an IPv4 range of one address", hits("192.168.1.7/32", ["192.168.1.7", "192.168.1.8"]), ["192.168.1.7"]);
eq("a bad IPv4 range", [kind("300.1.1.1/8"), kind("10.0.0.0/33")], ["invalid", "invalid"]);
eq("regular expression characters in a plain entry work as in Cookie AutoDelete", hits("exa?mple.com", ["example.com", "exmple.com", "examplecom"]),
  ["example.com", "exmple.com"]);

// ---- reading a file
const real = readFileSync(here("fixtures/CAD_Expressions_2026-12-02_12.40.07.json"), "utf8");
const settingsFile = readFileSync(here("fixtures/CAD_CoreSettings_2026-12-02_12.40.11.json"), "utf8");
const read = readCadExport(real);
eq("a real export is read", [read.ok, read.items.length], [true, 17]);
eq("an item", read.items.find((i) => i.text === "alice.github.io"),
  { text: "alice.github.io", list: "GREY", private: false, container: false, cookies: "all" });
eq("the container list", read.items.find((i) => i.text === "*.cadbox.test").container, true);
eq("the private list", read.items.find((i) => i.text === "*.cadpriv.test").private, true);
eq("some cookies kept / none kept", [read.items.find((i) => i.text === "*.cadpart.test").cookies, read.items.find((i) => i.text === "*.cadnone.test").cookies],
  ["some", "none"]);
eq("one entry with two sites gives two items", read.items.filter((i) => i.text.startsWith("cadcomma")).map((i) => i.text), ["cadcomma1.test", "cadcomma2.test"]);
eq("a byte order mark in front is fine", readCadExport(String.fromCharCode(0xfeff) + real).ok, true);
eq("its settings file is recognised", readCadExport(settingsFile), { ok: false, reason: "settings" });
eq("an empty export", [readCadExport("{}"), readCadExport('{"default": []}'), readCadExport("[]")].map((r) => r.reason), ["empty", "empty", "empty"]);
eq("not JSON", readCadExport("example.com\nother.com").reason, "json");
eq("JSON of another kind", [readCadExport('{"a": 1}'), readCadExport('"text"'), readCadExport('{"default": [{"x": 1}]}')].map((r) => r.reason),
  ["shape", "shape", "shape"]);
eq("a bare list of entries is read too", readCadExport('[{"expression": "a.com"}]').items, [{ text: "a.com", list: "WHITE", private: false, container: false, cookies: "all" }]);
eq("listType missing means WHITE, as in Cookie AutoDelete", readCadExport('{"default": [{"expression": "a.com", "storeId": "default"}]}').items[0].list, "WHITE");
eq("Chrome's private list name", readCadExport('{"private": [{"expression": "a.com", "storeId": "private"}]}').items[0].private, true);

// ---- what an import would do
const hosts = ["www.cadglob1.test", "cadglob1.test", "www.cadglob2.test", "cadglob2.test", "www.cadrx.test", "cadrx.test", "mail.example.com",
  "example.com", "www.cadnot.test", "cadnot.test"];
const plan = planImport(read.items, { siteOf: siteOfHost, hosts, keep: { "cadkept.test": "session" } });
eq("sites added, with their level", plan.add, [
  { site: "alice.github.io", level: "session" }, { site: "cadbox.test", level: "always" }, { site: "cadcomma1.test", level: "always" },
  { site: "cadcomma2.test", level: "always" }, { site: "cadglob1.test", level: "always" }, { site: "cadglob2.test", level: "always" },
  { site: "cadpart.test", level: "always" }, { site: "cadrx.test", level: "always" }, { site: "example.co.uk", level: "always" },
  { site: "example.com", level: "always" }]);
eq("a site already kept is left as it is", plan.already, [{ site: "cadkept.test", level: "session", wanted: "always" }]);
eq("what each pattern matched", plan.patterns, [{ text: "*cadglob*", sites: ["cadglob1.test", "cadglob2.test"] }, { text: "/cadrx\\.test$/", sites: ["cadrx.test"] }]);
eq("what was left out, and why", plan.skipped.map((s) => `${s.why}: ${s.text}`).sort(), [
  "file: file:///C:/Users/someone/notes.html", "nomatch: nomatch-*.test", "none: *.cadnone.test", "private: *.cadpriv.test", "unsupported: fe80::/10"]);
eq("a site where only some cookies were kept", plan.partial, ["cadpart.test"]);
eq("entries that named less than a whole site", plan.wider, 5);
eq("a site from a container's list", plan.containers, true);
eq("the special default entries are nowhere", JSON.stringify(plan).includes("_Default"), false);

const twice = planImport([
  { text: "a.com", list: "GREY", private: false, container: false, cookies: "all" },
  { text: "*.a.com", list: "WHITE", private: false, container: false, cookies: "all" },
  { text: "b.com", list: "WHITE", private: false, container: false, cookies: "some" },
  { text: "*.b.com", list: "GREY", private: false, container: false, cookies: "all" },
], { siteOf: siteOfHost, hosts: [], keep: {} });
eq("the same site twice: keep always wins", twice.add, [{ site: "a.com", level: "always" }, { site: "b.com", level: "always" }]);
eq("some cookies in one entry, all in another: not partial", twice.partial, []);
eq("nothing matched by a pattern when there are no hosts",
  planImport([{ text: "*x*", list: "WHITE", private: false, container: false, cookies: "all" }], { siteOf: siteOfHost, hosts: [], keep: {} }).skipped,
  [{ text: "*x*", why: "nomatch" }]);
eq("a pattern repeated is reported once", planImport([
  { text: "*x*", list: "WHITE", private: false, container: false, cookies: "all" },
  { text: "*x*", list: "WHITE", private: false, container: true, cookies: "all" },
], { siteOf: siteOfHost, hosts: ["x.com"], keep: {} }).patterns, [{ text: "*x*", sites: ["x.com"] }]);
eq("a host that is a public suffix stays itself", planImport([{ text: "github.io", list: "WHITE", private: false, container: false, cookies: "all" }],
  { siteOf: siteOfHost, hosts: [], keep: {} }).add, [{ site: "github.io", level: "always" }]);

console.log(`${pass}/${pass + failed.length} passed`);
if (failed.length) {
  console.log("FAILED:\n  " + failed.join("\n  "));
  process.exit(1);
}
