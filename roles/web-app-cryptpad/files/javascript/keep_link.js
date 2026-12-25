(() => {
  const { returnPath } = document.currentScript.dataset;
  const { indexedDB, location, localStorage, sessionStorage } = window;
  const entry = "cryptpad_link";
  if (location.pathname === returnPath) {
    const link = sessionStorage.getItem(entry);
    sessionStorage.removeItem(entry);
    location.replace(link === null || new URL(link).pathname === "/" ? "/login/" : link);
    return;
  }
  sessionStorage.setItem(entry, location.href);
  Object.keys(localStorage)
    .filter((name) => !["CRYPTPAD_LANG", "CRYPTPAD_STORE|colortheme"].includes(name))
    .forEach((name) => localStorage.removeItem(name));
  ["cp_cache", "localforage"].forEach((name) => indexedDB.deleteDatabase(name));
  location.replace("/oauth2/start?".concat(new URLSearchParams({ rd: returnPath })));
})();
