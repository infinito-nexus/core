(function () {
  "use strict";

  const calm = window.matchMedia("(prefers-reduced-motion: reduce)");

  document.addEventListener("pointermove", (event) => {
    const card = event.target.closest ? event.target.closest(".portui-dashboard .card") : null;
    if (!card || calm.matches) {
      return;
    }
    const box = card.getBoundingClientRect();
    card.style.setProperty("--dashboard-light-x", `${event.clientX - box.left}px`);
    card.style.setProperty("--dashboard-light-y", `${event.clientY - box.top}px`);
  }, { passive: true });
})();
