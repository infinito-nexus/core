(function () {
  "use strict";

  const MENU_CALLS = {
    "toggleFullscreen()": () => window.toggleFullscreen(),
    "openIframeInNewTab()": () => window.openIframeInNewTab(),
    "location.reload(true)": () => window.location.reload(true),
    "window.print()": () => window.print(),
    "setFullWidth(!initFullWidthFromUrl())": () => window.setFullWidth(!window.initFullWidthFromUrl()),
  };

  const CLICKS = {
    "data-portui-onclick": (call) => {
      if (!Object.hasOwn(MENU_CALLS, call)) {
        throw new Error(`The dashboard menu names the unknown call ${JSON.stringify(call)}`);
      }
      MENU_CALLS[call]();
    },
    "data-portui-popup": (item) => window.openDynamicPopup(JSON.parse(item)),
    "data-portui-close-modals": () => window.closeAllModals(),
  };
  const CLICK_ATTRIBUTES = Object.keys(CLICKS);
  const CLICK_SELECTOR = CLICK_ATTRIBUTES.map((name) => `[${name}]`).join(", ");

  document.addEventListener("click", (event) => {
    const trigger = event.target.closest(CLICK_SELECTOR);
    if (!trigger) {
      return;
    }
    const attribute = CLICK_ATTRIBUTES.find((name) => trigger.hasAttribute(name));
    CLICKS[attribute](trigger.getAttribute(attribute));
  }, true);

  document.addEventListener("error", (event) => {
    const image = event.target;
    if (!image.matches("[data-portui-image-fallback]")) {
      return;
    }
    image.style.display = "none";
    if (image.nextElementSibling) {
      image.nextElementSibling.style.display = "inline-block";
    }
  }, true);
})();
