(() => {
  "use strict";

  const {stylesheet, horizon, weather} = JSON.parse(document.currentScript.dataset.sky);
  const credit = make("div", {class: "sky-credit", popover: "manual", "data-weather-credit": ""});
  const haze = make("div", {class: "sky-haze", slot: "near"});
  const watch = new MutationObserver(update);
  let furnished = null;

  function make(tag, attributes) {
    const node = document.createElement(tag);
    Object.entries(attributes).forEach(([name, value]) => node.setAttribute(name, value));
    return node;
  }

  function furnish(sky) {
    furnished = sky;
    watch.disconnect();
    watch.observe(sky, {attributes: true, attributeFilter: ["data-mode", "data-covered"]});
    if (horizon) {
      sky.append(haze);
      sky.setAttribute("skyline", "on");
    }
  }

  function loadWeather() {
    if (!credit.isConnected) {
      document.documentElement.append(credit);
    }
    if (!document.querySelector("script[data-weather]")) {
      document.head.append(make("script", {type: "module", src: weather.src, "data-weather": JSON.stringify(weather.config)}));
    }
  }

  function update() {
    const sky = document.querySelector("cosmos-sky");
    if (!sky) {
      return;
    }
    if (sky !== furnished) {
      furnish(sky);
    }
    const chosen = window.cosmos.settings;
    haze.hidden = chosen.skyline !== "on" || chosen.horizon !== "on";
    if (weather && sky.dataset.mode === "full" && !sky.hasAttribute("data-covered")) {
      loadWeather();
    }
    if (credit.isConnected) {
      credit.togglePopover?.(chosen.open);
    }
  }

  function start() {
    document.head.append(make("link", {rel: "stylesheet", href: stylesheet}));
    ["cosmos:change", "cosmos:open", "cosmos:close"].forEach((name) => document.addEventListener(name, update));
    update();
  }

  function whenIdle() {
    if (window.requestIdleCallback) {
      window.requestIdleCallback(start);
    } else {
      window.setTimeout(start);
    }
  }

  if (document.readyState === "complete") {
    whenIdle();
  } else {
    window.addEventListener("load", whenIdle, {once: true});
  }
})();
