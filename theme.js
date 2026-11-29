const STORAGE_KEY = "eks-compatibility-theme";

function readTheme() {
    try {
        return localStorage.getItem(STORAGE_KEY) === "dark" ? "dark" : "light";
    } catch {
        return "light";
    }
}

function setTheme(theme) {
    const dark = theme === "dark";
    document.documentElement.dataset.theme = dark ? "dark" : "light";

    const toggle = document.getElementById("theme-toggle");
    if (toggle) {
        toggle.setAttribute("aria-pressed", String(dark));
        toggle.setAttribute("aria-label", dark ? "Light mode" : "Dark mode");
        toggle.title = dark ? "Switch to light mode" : "Switch to dark mode";
    }
}

setTheme(readTheme());

const actions = document.querySelector(".product-actions");
if (actions && !document.getElementById("theme-toggle")) {
    const toggle = document.createElement("button");
    toggle.id = "theme-toggle";
    toggle.className = "product-button theme-button";
    toggle.type = "button";
    toggle.setAttribute("aria-pressed", String(document.documentElement.dataset.theme === "dark"));
    toggle.innerHTML = '<span class="theme-icon theme-moon" aria-hidden="true">☾</span><span class="theme-icon theme-sun" aria-hidden="true">☼</span>';
    toggle.addEventListener("click", () => {
        const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
        setTheme(next);
        try {
            localStorage.setItem(STORAGE_KEY, next);
        } catch {
            // Theme switching still works when the browser blocks storage.
        }
    });
    actions.prepend(toggle);
    setTheme(document.documentElement.dataset.theme);
}
