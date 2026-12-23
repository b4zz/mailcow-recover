"use strict";
// Runs before the page is drawn. Light or dark is mailcow's own setting (same address, same key), so one choice counts for
// both. "recover-theme" is only there when somebody chose automatic here: then the device decides.
try {
  const t = localStorage.getItem("recover-theme") === "auto" ? "" : localStorage.getItem("mailcow_theme");
  if (t === "dark" || t === "light") document.documentElement.setAttribute("data-theme", t);
} catch {}
