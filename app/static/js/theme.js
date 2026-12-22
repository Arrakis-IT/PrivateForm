// PrivateForm — light/dark theme toggle.
// The initial theme is set by the inline script in the <head> (see
// templates/base/_theme_head.html) before the first paint; this file only
// wires the toggle buttons and follows the system setting while the user
// has not chosen a theme.
// Pages marked <html data-theme-store="off"> (the patient pages) never touch
// localStorage: the switch works but only lasts for the current page.
(function () {
    "use strict";
    var KEY = "pf-theme";
    var root = document.documentElement;
    var media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
    var persist = root.getAttribute("data-theme-store") !== "off";
    var manualChoice = false; // set on toggle when nothing may be stored

    function storedTheme() {
        if (!persist) return null;
        try {
            var value = localStorage.getItem(KEY);
            return value === "light" || value === "dark" ? value : null;
        } catch (e) {
            return null;
        }
    }

    function applyTheme(theme) {
        root.setAttribute("data-theme", theme);
        var pressed = theme === "dark" ? "true" : "false";
        document.querySelectorAll("[data-theme-toggle]").forEach(function (btn) {
            btn.setAttribute("aria-pressed", pressed);
        });
    }

    function toggleTheme() {
        var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
        if (persist) {
            try { localStorage.setItem(KEY, next); } catch (e) { /* storage blocked: theme lasts for this page only */ }
        } else {
            manualChoice = true;
        }
        applyTheme(next);
    }

    function init() {
        var current = root.getAttribute("data-theme");
        if (current !== "light" && current !== "dark") {
            current = storedTheme() || (media && media.matches ? "dark" : "light");
        }
        applyTheme(current);
        document.querySelectorAll("[data-theme-toggle]").forEach(function (btn) {
            btn.addEventListener("click", toggleTheme);
        });
    }

    if (media && media.addEventListener) {
        media.addEventListener("change", function (e) {
            if (!manualChoice && !storedTheme()) applyTheme(e.matches ? "dark" : "light");
        });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
