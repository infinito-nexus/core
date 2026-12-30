(function () {
  const root = document.documentElement;
  function mirror() {
    if (root.classList.contains("super-dark-editor")) {
      root.setAttribute("data-design-theme", "dark");
    } else if (root.hasAttribute("data-auto-dark")) {
      root.removeAttribute("data-design-theme");
    } else {
      root.setAttribute("data-design-theme", "light");
    }
  }
  new MutationObserver(mirror).observe(root, { attributes: true, attributeFilter: ["class", "data-auto-dark"] });
  mirror();
})();
