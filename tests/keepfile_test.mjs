// Unit test of shared/keepfile.js, Dustpan's own keep list as a file.
//   node tests/keepfile_test.mjs
// Uses the real Public Suffix List for the sites.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { parsePsl, setPsl, siteOfInput, normalizeHost } from "../src/shared/psl.js";
import { makeKeepFile, readKeepFile, planKeepFile, KEEP_FILE_KIND, KEEP_FILE_VERSION, KEEP_FILE_MAX_SITES } from "../src/shared/keepfile.js";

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

// ---- the file that is saved
const when = new Date("2026-12-05T08:30:00.000Z");
const made = makeKeepFile({ "zeta.example": "session", "alpha.example": "always", "odd.example": "forever", "mid.example": "always" }, when);
const data = JSON.parse(made.text);
eq("the name carries the day", made.name, "dustpan-keep-list-2026-12-05.json");
eq("what is in it, and in which order", Object.keys(data), ["kind", "version", "exported", "keep"]);
eq("kind and version", [data.kind, data.version], [KEEP_FILE_KIND, KEEP_FILE_VERSION]);
eq("when it was saved", data.exported, "2026-12-05T08:30:00.000Z");
eq("the sites sorted, each with its level, and nothing that is not a level", Object.entries(data.keep),
  [["alpha.example", "always"], ["mid.example", "always"], ["zeta.example", "session"]]);
eq("the count is what was written", made.count, 3);
eq("readable by a person: indented, and it ends with a line break", [made.text.includes('\n  "keep": {\n    "alpha.example": "always"'), made.text.endsWith("}\n")], [true, true]);
eq("an empty keep list makes an empty file, which the dashboard does not save", makeKeepFile({}, when).count, 0);
eq("no keep list at all is an empty one", makeKeepFile(undefined, when).count, 0);

// ---- reading a file
eq("what was saved reads back", readKeepFile(made.text), { ok: true, entries: [["alpha.example", "always"], ["mid.example", "always"], ["zeta.example", "session"]] });
eq("a byte order mark in front is no obstacle", readKeepFile(String.fromCharCode(0xfeff) + made.text).ok, true);
eq("text that is not JSON is not Dustpan's file", readKeepFile("example.com\nother.com\n"), null);
eq("an empty file is not Dustpan's file", readKeepFile(""), null);
eq("JSON of another kind is not Dustpan's file (Cookie AutoDelete's is tried next)", readKeepFile('{"default":[{"expression":"a.com","listType":"WHITE"}]}'), null);
eq("a list at the top is not Dustpan's file", readKeepFile('["dustpan-keep-list"]'), null);
eq("a number is not Dustpan's file", readKeepFile("7"), null);
eq("null is not Dustpan's file", readKeepFile("null"), null);
eq("a file from a later version is refused, whatever is in it", readKeepFile(JSON.stringify({ kind: KEEP_FILE_KIND, version: KEEP_FILE_VERSION + 1, keep: { "a.example": "always" } })),
  { ok: false, reason: "newer" });
eq("a file without a version is read as this version", readKeepFile(JSON.stringify({ kind: KEEP_FILE_KIND, keep: { "a.example": "always" } })),
  { ok: true, entries: [["a.example", "always"]] });
eq("no list of sites", readKeepFile(JSON.stringify({ kind: KEEP_FILE_KIND, version: 1 })), { ok: false, reason: "shape" });
eq("a list where the sites should be", readKeepFile(JSON.stringify({ kind: KEEP_FILE_KIND, version: 1, keep: ["a.example"] })), { ok: false, reason: "shape" });
eq("text where the sites should be", readKeepFile(JSON.stringify({ kind: KEEP_FILE_KIND, version: 1, keep: "a.example" })), { ok: false, reason: "shape" });
eq("no sites in it", readKeepFile(JSON.stringify({ kind: KEEP_FILE_KIND, version: 1, keep: {} })), { ok: false, reason: "empty" });
const huge = {};
for (let i = 0; i < KEEP_FILE_MAX_SITES + 50; i++) huge[`site${i}.example`] = "always";
eq("no more sites are read than the limit", readKeepFile(JSON.stringify({ kind: KEEP_FILE_KIND, version: 1, keep: huge })).entries.length, KEEP_FILE_MAX_SITES);

// ---- what an import would do
const plan = (entries, keep = {}) => planKeepFile(entries, { siteOf: siteOfInput, normalize: normalizeHost, keep });
eq("sites that are new are added at their level", plan([["a.example", "always"], ["b.example", "session"]]).add,
  [{ site: "a.example", level: "always" }, { site: "b.example", level: "session" }]);
eq("added sites come sorted", plan([["zz.example", "always"], ["aa.example", "always"]]).add.map((a) => a.site), ["aa.example", "zz.example"]);
eq("it says it is Dustpan's own list, with none of Cookie AutoDelete's extras",
  (({ own, patterns, partial, containers }) => [own, patterns, partial, containers])(plan([["a.example", "always"]])), [true, [], [], false]);
eq("a site that is kept already stays as it is, and the plan says what the file wanted",
  plan([["a.example", "session"], ["b.example", "always"]], { "a.example": "always" }),
  { own: true, add: [{ site: "b.example", level: "always" }], already: [{ site: "a.example", level: "always", wanted: "session" }],
    patterns: [], skipped: [], partial: [], wider: 0, containers: false });
eq("a host name becomes its site, and is counted as wider", (({ add, wider }) => [add, wider])(plan([["mail.example.com", "always"]])),
  [[{ site: "example.com", level: "always" }], 1]);
eq("an address becomes its site", plan([["https://www.example.co.uk/inbox?x=1", "session"]]).add, [{ site: "example.co.uk", level: "session" }]);
eq("upper case is read as lower case, and is not wider", (({ add, wider }) => [add, wider])(plan([["EXAMPLE.COM", "always"]])),
  [[{ site: "example.com", level: "always" }], 0]);
eq("a user site under a public suffix stays itself", plan([["alice.github.io", "always"]]).add, [{ site: "alice.github.io", level: "always" }]);
eq("an IP address is its own site", plan([["192.168.1.10", "always"]]).add, [{ site: "192.168.1.10", level: "always" }]);
eq("the same site twice: always wins, whichever comes first",
  [plan([["a.example", "session"], ["www.a.example", "always"]]).add, plan([["a.example", "always"], ["www.a.example", "session"]]).add],
  [[{ site: "a.example", level: "always" }], [{ site: "a.example", level: "always" }]]);
eq("a level that is neither of the two is left out, with the reason", plan([["a.example", "forever"], ["b.example", 7], ["c.example", null]]).skipped,
  [{ text: "a.example", why: "level" }, { text: "b.example", why: "level" }, { text: "c.example", why: "level" }]);
eq("what is not a site is left out, with the reason", plan([["not a site!", "always"], ["", "always"], ["ftp://files.example/", "session"]]).skipped,
  [{ text: "not a site!", why: "invalid" }, { text: "", why: "invalid" }, { text: "ftp://files.example/", why: "invalid" }]);
eq("the same refusal is reported once", plan([["not a site!", "always"], ["not a site!", "always"]]).skipped, [{ text: "not a site!", why: "invalid" }]);
eq("a very long entry is cut short in the report", plan([["x".repeat(500) + " y", "always"]]).skipped[0].text.length, 200);
eq("nothing to add: only what is kept already", plan([["a.example", "always"]], { "a.example": "session" }).add, []);
eq("no entries at all", plan([]), { own: true, add: [], already: [], patterns: [], skipped: [], partial: [], wider: 0, containers: false });
eq("no entries given", plan(undefined).add, []);

console.log(`${pass}/${pass + failed.length} passed`);
if (failed.length) {
  console.log("FAILED:\n  " + failed.join("\n  "));
  process.exit(1);
}
