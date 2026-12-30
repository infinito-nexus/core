(function () {
  const root = document.documentElement;

  function darkMode() {
    const meta = document.querySelector("osd-injected-metadata");
    if (!meta) return false;
    try {
      const setting = JSON.parse(meta.getAttribute("data")).legacyMetadata.uiSettings.user["theme:darkMode"];
      return Boolean(setting && setting.userValue === true);
    } catch (error) {
      return false;
    }
  }

  function sync() {
    if (darkMode()) {
      root.setAttribute("data-design-theme", "dark");
    } else {
      root.removeAttribute("data-design-theme");
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", sync);
  } else {
    sync();
  }
})();
