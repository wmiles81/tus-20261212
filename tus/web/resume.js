// The native shell can ask for a check, but cannot select a different device's receipt.
import {load, suspend} from "./main.js";

let foreground;
export function resume(requestId = null) {
  if (document.hidden) return Promise.resolve();
  if (!foreground) {
    const check = load(requestId, true).finally(() => {
      if (foreground === check) foreground = null;
    });
    foreground = check;
  }
  return foreground;
}

export function installLifecycle() {
  function cover() {
    foreground = null;
    suspend();
  }
  window.TUS = Object.freeze({suspend: cover, resume});
  window.addEventListener("pagehide", cover);
  window.addEventListener("pageshow", event => {
    if (event.persisted) resume();
  });
  document.addEventListener("visibilitychange", () => document.hidden ? cover() : resume());
}
