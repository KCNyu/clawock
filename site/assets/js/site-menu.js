(function () {
  "use strict";

  function floatBounds() {
    const v = window.visualViewport;
    const gutter = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--gutter")) || 12;
    const x = v ? v.offsetLeft : 0;
    const y = v ? v.offsetTop : 0;
    const width = Math.min(document.documentElement.clientWidth, v?.width || innerWidth);
    return { left: x + gutter, right: x + width - gutter, top: y + 8, bottom: y + (v?.height || innerHeight) - 8 };
  }

  function alignFloat(element, anchor, bounds, centered = false, cap = Infinity) {
    element.style.maxWidth = Math.min(cap, bounds.right - bounds.left) + "px";
    const cssMin = parseFloat(getComputedStyle(element).minWidth);
    const minWidth = Number.isFinite(cssMin) && cssMin > 0 ? cssMin : 156;
    element.style.minWidth = Math.min(minWidth, bounds.right - bounds.left) + "px";
    // offsetWidth ignores any entrance transform.
    const width = element.offsetWidth;
    const preferred = centered ? anchor.left + (anchor.width - width) / 2 : anchor.right - width;
    const left = Math.max(bounds.left, Math.min(bounds.right - width, preferred));
    if (centered) element.style.left = left + "px";
    else element.style.right = (anchor.right - left - width) + "px";
    return left;
  }

  function watchViewport(update) {
    window.addEventListener("resize", update);
    window.addEventListener("scroll", update, { passive: true, capture: true });
    window.visualViewport?.addEventListener("resize", update);
    window.visualViewport?.addEventListener("scroll", update);
  }

  function wireSiteMenu(menu) {
    if (!menu || menu.dataset.siteMenuWired === "1") return;
    menu.dataset.siteMenuWired = "1";
    const panel = menu.querySelector(".site-menu-panel");
    const position = () => {
      if (!menu.open || !panel) return;
      const bounds = floatBounds();
      const anchor = menu.getBoundingClientRect();
      alignFloat(panel, anchor, bounds, false, 220);
      const panelTop = anchor.top + panel.offsetTop;
      panel.style.maxHeight = Math.max(0, bounds.bottom - panelTop) + "px";
    };
    watchViewport(position);
    menu.addEventListener("toggle", position);
    position();
    const closeMenu = () => {
      menu.open = false;
      position();
    };
    document.addEventListener("click", e => {
      if (menu.open && !menu.contains(e.target)) closeMenu();
    });
    menu.querySelectorAll(".site-menu-item").forEach(link => {
      link.addEventListener("click", closeMenu);
    });
    menu.addEventListener("keydown", e => {
      if (e.isComposing || e.keyCode === 229) return;
      if (e.key === "Escape" && menu.open) {
        e.preventDefault();
        closeMenu();
        const summary = menu.querySelector("summary");
        if (summary) summary.focus();
      }
    });
  }

  window.ClawockSiteMenu = { floatBounds, alignFloat, watchViewport, wireSiteMenu };

  const init = () => wireSiteMenu(document.getElementById("site-menu"));
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init, { once: true });
  else init();
})();
