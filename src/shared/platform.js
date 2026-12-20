// Firefox for Android or desktop. runtime.getPlatformInfo() says "android" on
// Android, and "win", "mac", "linux" or "openbsd" on desktop. It is asked once
// per page, and once each time the background page starts, then remembered.

let asked = null;

/** Resolves to true on Firefox for Android. */
export function onAndroid() {
  if (!asked) asked = browser.runtime.getPlatformInfo().then((info) => info.os === "android", () => false);
  return asked;
}
