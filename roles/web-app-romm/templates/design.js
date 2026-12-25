(function () {
  const root = document.documentElement;
  const prefersDark = window.matchMedia("(prefers-color-scheme: dark)");
  const themeKey = "settings.theme";
  try {
    if (window.localStorage.getItem(themeKey) === null) {
      window.localStorage.setItem(themeKey, "auto");
    }
  } catch (error) {
    console.debug("The browser blocks storage, so RomM keeps its own dark theme.", error);
  }
  function follow() {
    const dark = root.classList.contains("r-dark");
    const chosen = dark || root.classList.contains("r-light");
    if (!chosen || dark === prefersDark.matches) {
      root.removeAttribute("data-design-theme");
    } else {
      root.setAttribute("data-design-theme", dark ? "dark" : "light");
    }
  }
  follow();
  new MutationObserver(follow).observe(root, {
    attributes: true,
    attributeFilter: ["class"],
  });
  prefersDark.addEventListener("change", function () {
    window.setTimeout(follow, 0);
  });
  function brand() {
    const title = INFINITO_DESIGN.title;
    if (title && !document.title.endsWith(title)) {
      document.title = document.title && document.title !== "RomM" ? document.title + " - " + title : title;
    }
    if (INFINITO_DESIGN.logo) {
      document.querySelectorAll("link[rel~='icon'], link[rel='apple-touch-icon']").forEach(function (icon) {
        if (icon.getAttribute("href") !== INFINITO_DESIGN.urls.favicon_ico) {
          icon.setAttribute("type", "image/x-icon");
          icon.setAttribute("href", INFINITO_DESIGN.urls.favicon_ico);
        }
      });
    }
  }
  new MutationObserver(brand).observe(document.head, {
    childList: true,
    subtree: true,
    characterData: true,
  });
  brand();
  document.addEventListener("DOMContentLoaded", brand);
})();
