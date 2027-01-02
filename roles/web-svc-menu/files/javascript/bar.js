(function (global) {
  const FOLD_KEY = "infinito-menu-folded";
  const HOST_ID = "infinito-menu";
  const LEGAL_ID = "legal";
  const SVG_NS = "http://www.w3.org/2000/svg";
  const ICONS = [
    ["fa-house", "M3 11l9-8 9 8M5 10v10h5v-6h4v6h5V10"],
    ["fa-th-large", "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z"],
    ["fa-id-card", "M3 5h18v14H3zM7 10a2 2 0 1 0 4 0 2 2 0 0 0-4 0M6 16c1-2 5-2 6 0M14 9h4M14 13h4"],
    ["fa-user-gear", "M10 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM3 21c0-4 3-6 7-6M18 14v2M18 20v2M15 18h-2M23 18h-2M18 18m-2 0a2 2 0 1 0 4 0a2 2 0 1 0-4 0"],
    ["fa-right-from-bracket", "M10 4H5v16h5M14 8l4 4-4 4M18 12H9"],
    ["fa-user", "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21c0-4 4-6 8-6s8 2 8 6"],
    ["fa-book", "M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2zM4 21V5"],
    ["fa-code", "M8 7l-5 5 5 5M16 7l5 5-5 5"],
    ["fa-newspaper", "M4 5h14v14H4zM7 8h8M7 12h8M7 16h5"],
    ["fa-envelope", "M3 6h18v12H3zM3 6l9 7 9-7"],
    ["fa-phone", "M6 3h4l2 5-3 2a12 12 0 0 0 5 5l2-3 5 2v4a2 2 0 0 1-2 2A17 17 0 0 1 4 5a2 2 0 0 1 2-2z"],
    ["fa-scale-balanced", "M12 3v18M6 21h12M4 7h16M7 7l-3 6h6zM17 7l-3 6h6z"],
    ["fa-cookie", "M12 3a9 9 0 1 0 9 9 4 4 0 0 1-5-5 4 4 0 0 1-4-4zM8 12h.01M12 16h.01M15 13h.01"],
  ];
  const DOT = "M12 12m-3 0a3 3 0 1 0 6 0a3 3 0 1 0-6 0";
  const MENU = "M4 6h16M4 12h16M4 18h16";
  const FOLD = "M6 9l6 6 6-6";

  function iconPath(iconClass) {
    const classes = String(iconClass || "").split(/\s+/);
    const match = ICONS.find(([name]) => classes.includes(name));
    return match ? match[1] : DOT;
  }

  function pickLanguage(labels, preferred) {
    for (const tag of preferred || []) {
      const code = String(tag || "").toLowerCase().split("-")[0];
      if (code && labels[code]) return code;
    }
    return "en";
  }

  function makeTranslator(labels, language) {
    const own = labels[language] || {};
    const source = labels.en || {};
    return function translate(key) {
      return own[key] || source[key] || key;
    };
  }

  function entryText(entry, translate) {
    const text = entry.label ? translate(entry.label) : entry.name;
    return entry.url || !entry.identifier ? text : `${text}: ${entry.identifier}`;
  }

  function entryTitle(entry, translate) {
    if (entry.description) return translate(entry.description);
    return entry.title || "";
  }

  function entryHref(entry, hostname) {
    if (!entry.url) return "";
    return entry.anchor === "site" ? `${entry.url}#${hostname}` : entry.url;
  }

  function splitEntries(entries) {
    return {
      legal: entries.filter((entry) => entry.id === LEGAL_ID),
      rest: entries.filter((entry) => entry.id !== LEGAL_ID),
    };
  }

  function openStorage(scope) {
    // Exception: a browser that blocks site data throws on the property itself, not only on its methods.
    try {
      return scope.localStorage;
    } catch {
      return null;
    }
  }

  function startFolded(storage, roleFolded) {
    let stored;
    try {
      stored = storage.getItem(FOLD_KEY);
    } catch {
      stored = null;
    }
    if (stored === "1") return true;
    if (stored === "0") return false;
    return Boolean(roleFolded);
  }

  function rememberFolded(storage, folded) {
    try {
      storage.setItem(FOLD_KEY, folded ? "1" : "0");
    } catch {
      return false;
    }
    return true;
  }

  function svgIcon(doc, path) {
    const svg = doc.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    svg.setAttribute("class", "icon");
    const shape = doc.createElementNS(SVG_NS, "path");
    shape.setAttribute("d", path);
    svg.appendChild(shape);
    return svg;
  }

  function closeAll(root, except) {
    root.querySelectorAll("[aria-expanded='true']").forEach((button) => {
      if (button === except) return;
      button.setAttribute("aria-expanded", "false");
      const panel = root.getElementById(button.getAttribute("aria-controls"));
      if (panel) panel.hidden = true;
    });
  }

  function buildList(doc, root, entries, context, depth) {
    const list = doc.createElement("ul");
    list.className = depth === 0 ? "entries" : "popup";
    entries.forEach((entry) => {
      const item = doc.createElement("li");
      item.className = `entry entry-${entry.id}`.replace(/[^\w -]/g, "-");
      item.appendChild(buildEntry(doc, root, entry, context, depth));
      list.appendChild(item);
    });
    return list;
  }

  function buildEntry(doc, root, entry, context, depth) {
    const text = entryText(entry, context.translate);
    const title = entryTitle(entry, context.translate);
    const children = entry.children || [];
    if (children.length === 0) {
      const href = entryHref(entry, context.hostname);
      const link = doc.createElement(href ? "a" : "span");
      if (href) link.href = href;
      else link.className = "plain";
      if (href && entry.target) link.target = entry.target;
      if (title) link.title = title;
      if (depth === 0) link.appendChild(svgIcon(doc, iconPath(entry.icon)));
      const label = doc.createElement("span");
      label.className = "label";
      label.textContent = text;
      link.appendChild(label);
      return link;
    }
    const wrapper = doc.createElement("div");
    wrapper.className = "group";
    const button = doc.createElement("button");
    const panelId = `${HOST_ID}-panel-${context.next()}`;
    button.type = "button";
    button.setAttribute("aria-expanded", "false");
    button.setAttribute("aria-controls", panelId);
    if (title) button.title = title;
    if (depth === 0) button.appendChild(svgIcon(doc, iconPath(entry.icon)));
    const label = doc.createElement("span");
    label.className = "label";
    label.textContent = text;
    button.appendChild(label);
    const panel = buildList(doc, root, children, context, depth + 1);
    panel.id = panelId;
    panel.hidden = true;
    button.addEventListener("click", () => {
      const open = button.getAttribute("aria-expanded") !== "true";
      if (depth === 0) closeAll(root, button);
      button.setAttribute("aria-expanded", open ? "true" : "false");
      panel.hidden = !open;
    });
    wrapper.appendChild(button);
    wrapper.appendChild(panel);
    return wrapper;
  }

  function hideUntilStyled(host, style) {
    const show = () => host.style.removeProperty("display");
    host.style.setProperty("display", "none");
    style.addEventListener("load", show);
    style.addEventListener("error", show);
  }

  function raiseTab(host, offset) {
    if (offset > 0) host.style.setProperty("--menu-tab-offset", `${offset}px`);
  }

  function dockTab(host, docked) {
    if (docked) host.dataset.tab = "docked";
  }

  function roomRules(height, fullHeight) {
    if (height <= 0) return "";
    const page = `html { box-sizing: border-box !important; padding-bottom: ${height}px !important; scroll-padding-bottom: ${height}px; }`;
    if (!fullHeight) return page;
    const rest = `calc(100dvh - ${height}px)`;
    return `${page} :is(${fullHeight}) { height: ${rest} !important; min-height: ${rest} !important; max-height: ${rest} !important; }`;
  }

  function reserveRoom(doc, scope, nav, fullHeight) {
    if (!scope.CSSStyleSheet || !("replaceSync" in scope.CSSStyleSheet.prototype)) return false;
    const sheet = new scope.CSSStyleSheet();
    doc.adoptedStyleSheets = [...doc.adoptedStyleSheets, sheet];
    new scope.ResizeObserver(() => sheet.replaceSync(roomRules(nav.offsetHeight, fullHeight))).observe(nav);
    return true;
  }

  function keepOnPage(doc, host, scope) {
    const putBack = () => {
      if (!doc.body || host.isConnected) return;
      host.style.setProperty("display", "none");
      doc.body.appendChild(host);
    };
    putBack();
    const observer = new scope.MutationObserver(() => {
      if (!host.isConnected) scope.requestAnimationFrame(putBack);
    });
    observer.observe(doc, { childList: true, subtree: true });
  }

  function render(doc, menu, options, environment) {
    const host = doc.createElement("div");
    host.id = HOST_ID;
    raiseTab(host, options.tabOffset);
    dockTab(host, options.tabDocked);
    const root = host.attachShadow({ mode: "open" });
    const style = doc.createElement("link");
    style.rel = "stylesheet";
    hideUntilStyled(host, style);
    style.href = options.stylesheet;
    root.appendChild(style);

    const language = pickLanguage(menu.labels, environment.languages);
    const translate = makeTranslator(menu.labels, language);
    let counter = 0;
    const context = {
      translate,
      hostname: environment.hostname,
      next: () => {
        counter += 1;
        return counter;
      },
    };

    const nav = doc.createElement("nav");
    nav.setAttribute("aria-label", translate("navigation"));
    nav.lang = language;
    const own = menu.labels[language];
    nav.dir = own && own.dir ? own.dir : "ltr";
    nav.className = "bar";

    if (menu.logo) {
      const logo = doc.createElement(menu.home ? "a" : "span");
      logo.className = "logo";
      if (menu.home) {
        logo.href = menu.home;
        logo.title = translate("home");
      }
      const image = doc.createElement("img");
      image.src = menu.logo;
      image.alt = "";
      logo.appendChild(image);
      nav.appendChild(logo);
    }

    const { legal, rest } = splitEntries(menu.entries || []);
    const main = buildList(doc, root, rest, context, 0);
    main.classList.add("wide");
    nav.appendChild(main);

    const more = doc.createElement("div");
    more.className = "group more";
    const moreButton = doc.createElement("button");
    const morePanelId = `${HOST_ID}-more`;
    moreButton.type = "button";
    moreButton.setAttribute("aria-expanded", "false");
    moreButton.setAttribute("aria-controls", morePanelId);
    moreButton.appendChild(svgIcon(doc, MENU));
    const moreLabel = doc.createElement("span");
    moreLabel.className = "label";
    moreLabel.textContent = translate("menu");
    moreButton.appendChild(moreLabel);
    const morePanel = buildList(doc, root, rest, context, 1);
    morePanel.id = morePanelId;
    morePanel.hidden = true;
    moreButton.addEventListener("click", () => {
      const open = moreButton.getAttribute("aria-expanded") !== "true";
      closeAll(root, moreButton);
      moreButton.setAttribute("aria-expanded", open ? "true" : "false");
      morePanel.hidden = !open;
    });
    more.appendChild(moreButton);
    more.appendChild(morePanel);
    nav.appendChild(more);

    const legalList = buildList(doc, root, legal, context, 0);
    legalList.classList.add("legal");
    nav.appendChild(legalList);

    const fold = doc.createElement("button");
    fold.type = "button";
    fold.className = "fold";
    fold.setAttribute("aria-label", translate("fold"));
    fold.title = translate("fold");
    fold.appendChild(svgIcon(doc, FOLD));
    nav.appendChild(fold);

    const tab = doc.createElement("button");
    tab.type = "button";
    tab.className = "tab";
    tab.setAttribute("aria-label", translate("unfold"));
    tab.title = translate("unfold");
    tab.appendChild(svgIcon(doc, MENU));
    const tabLabel = doc.createElement("span");
    tabLabel.className = "label";
    tabLabel.textContent = translate("menu");
    tab.appendChild(tabLabel);

    function apply(folded) {
      nav.hidden = folded;
      tab.hidden = !folded;
      host.dataset.folded = folded ? "true" : "false";
    }

    fold.addEventListener("click", () => {
      closeAll(root, null);
      rememberFolded(environment.storage, true);
      apply(true);
      tab.focus();
    });
    tab.addEventListener("click", () => {
      rememberFolded(environment.storage, false);
      apply(false);
      fold.focus();
    });
    root.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      const open = root.querySelector("[aria-expanded='true']");
      if (!open) return;
      closeAll(root, null);
      open.focus();
    });
    doc.addEventListener("click", (event) => {
      if (event.composedPath && event.composedPath().includes(host)) return;
      closeAll(root, null);
    });

    root.appendChild(nav);
    root.appendChild(tab);
    apply(startFolded(environment.storage, options.folded));
    keepOnPage(doc, host, environment.scope);
    reserveRoom(doc, environment.scope, nav, options.fullHeight);
    return host;
  }

  const script = global.document && global.document.currentScript;
  const stylesheet = script ? new URL("../css/bar.css", script.src).href : "";

  function initPlatformBar(options) {
    const doc = global.document;
    if (global.self !== global.top) return null;
    if (!global.infinitoMenu || doc.getElementById(HOST_ID)) return null;
    return render(
      doc,
      global.infinitoMenu,
      {
        folded: Boolean(options && options.folded),
        tabOffset: (options && options.tabOffset) || 0,
        tabDocked: Boolean(options && options.tabDocked),
        fullHeight: (options && options.fullHeight) || "",
        stylesheet,
      },
      {
        languages: global.navigator ? global.navigator.languages : [],
        hostname: global.location.hostname,
        storage: openStorage(global),
        scope: global,
      },
    );
  }

  global.initPlatformBar = initPlatformBar;

  if (typeof module !== "undefined" && module.exports) {
    module.exports = {
      FOLD_KEY,
      dockTab,
      entryHref,
      entryText,
      hideUntilStyled,
      iconPath,
      initPlatformBar,
      keepOnPage,
      makeTranslator,
      openStorage,
      pickLanguage,
      raiseTab,
      rememberFolded,
      reserveRoom,
      splitEntries,
      startFolded,
    };
  }
})(typeof window !== "undefined" ? window : globalThis);
