/** Loads the Google Identity Services script once (StrictMode-safe). */

const SCRIPT_SRC = "https://accounts.google.com/gsi/client";

export function loadGoogleIdentity(): Promise<boolean> {
  if (window.google) return Promise.resolve(true);
  return new Promise((resolve) => {
    const existing = document.querySelector<HTMLScriptElement>(`script[src="${SCRIPT_SRC}"]`);
    if (existing) {
      existing.addEventListener("load", () => resolve(Boolean(window.google)), { once: true });
      existing.addEventListener("error", () => resolve(false), { once: true });
      return;
    }
    const script = document.createElement("script");
    script.src = SCRIPT_SRC;
    script.async = true;
    script.onload = () => resolve(Boolean(window.google));
    script.onerror = () => resolve(false);
    document.body.appendChild(script);
  });
}
