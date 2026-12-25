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

  function wireSiteMenu(menu, opts = {}) {
    if (!menu || menu.dataset.siteMenuWired === "1") return;
    menu.dataset.siteMenuWired = "1";
    const { listbox = false, onSelect = null } = opts;
    const panel = menu.querySelector(".site-menu-panel");
    const trigger = menu.querySelector("summary");
    const position = () => {
      if (!menu.open || !panel) return;
      const bounds = floatBounds();
      const anchor = menu.getBoundingClientRect();
      alignFloat(panel, anchor, bounds, false, 220);
      const gap = listbox ? 10 : 8;
      const spaceBelow = Math.max(0, bounds.bottom - (anchor.bottom + gap));
      const spaceAbove = Math.max(0, anchor.top - bounds.top - gap);
      const vhCap = Math.min(380, Math.round((window.visualViewport?.height || innerHeight) * 0.6));
      if (spaceBelow < 110 && spaceAbove > spaceBelow) {
        panel.style.top = "auto";
        if (listbox) panel.style.bottom = "calc(100% + 10px)";
        else panel.style.bottom = "calc(100% + 8px)";
        panel.style.maxHeight = Math.min(vhCap, Math.max(80, spaceAbove)) + "px";
      } else {
        panel.style.top = "";
        panel.style.bottom = "";
        const panelTop = anchor.top + panel.offsetTop;
        panel.style.maxHeight = Math.min(vhCap, Math.max(80, bounds.bottom - panelTop)) + "px";
      }
    };
    const closeMenu = (restoreFocus = false) => {
      if (!menu.open) return;
      menu.open = false;
      if (restoreFocus && trigger?.isConnected) trigger.focus({ preventScroll: true });
    };
    watchViewport(position);
    document.addEventListener("click", e => {
      if (menu.open && !menu.contains(e.target)) closeMenu(false);
    });
    window.addEventListener("blur", () => {
      if (menu.open) closeMenu(false);
    });

    if (!listbox) {
      const links = () => [...menu.querySelectorAll(".site-menu-item")];
      const focusLink = index => {
        const list = links();
        if (!list.length) return;
        list[((index % list.length) + list.length) % list.length].focus({ preventScroll: true });
      };
      menu.addEventListener("toggle", position);
      position();
      links().forEach(link => {
        link.addEventListener("click", () => closeMenu(false));
      });
      menu.addEventListener("focusout", e => {
        if (!menu.open) return;
        if (e.relatedTarget) {
          if (!menu.contains(e.relatedTarget)) closeMenu(false);
          return;
        }
        setTimeout(() => {
          if (menu.open && (!document.hasFocus() || !menu.contains(document.activeElement))) {
            closeMenu(false);
          }
        }, 0);
      });
      menu.addEventListener("keydown", e => {
        if (e.isComposing || e.keyCode === 229) return;
        if (e.key === "Escape" && menu.open) {
          e.preventDefault();
          e.stopPropagation();
          closeMenu(true);
          return;
        }
        if (!menu.open) {
          if (e.target === trigger && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
            e.preventDefault();
            menu.open = true;
            position();
            focusLink(e.key === "ArrowDown" ? 0 : links().length - 1);
          }
          return;
        }
        const list = links();
        const at = list.indexOf(document.activeElement);
        if (e.key === "ArrowDown") { e.preventDefault(); focusLink(at < 0 ? 0 : at + 1); }
        else if (e.key === "ArrowUp") { e.preventDefault(); focusLink(at < 0 ? list.length - 1 : at - 1); }
        else if (e.key === "Home") { e.preventDefault(); focusLink(0); }
        else if (e.key === "End") { e.preventDefault(); focusLink(list.length - 1); }
      });
      return;
    }

    const options = () =>
      [...menu.querySelectorAll('.site-menu-panel [role="option"]')].filter(opt => !opt.disabled);
    const focusOption = index => {
      const list = options();
      if (!list.length || !panel) return;
      const target = list[((index % list.length) + list.length) % list.length];
      target.focus({ preventScroll: true });
      const delta = target.offsetTop - panel.scrollTop;
      if (delta < 0) panel.scrollTop = target.offsetTop;
      else if (delta + target.offsetHeight > panel.clientHeight)
        panel.scrollTop += delta + target.offsetHeight - panel.clientHeight;
    };
    const focusCurrent = mode => {
      const list = options();
      if (!list.length) return;
      if (mode === "last") return focusOption(list.length - 1);
      const selected = list.findIndex(opt => opt.getAttribute("aria-selected") === "true");
      focusOption(selected >= 0 ? selected : 0);
    };
    const choose = opt => {
      if (!opt || opt.disabled) return;
      if (typeof onSelect === "function") onSelect(opt);
      closeMenu(true);
    };

    let focusOnOpen = false;
    menu.addEventListener("toggle", () => {
      if (!menu.open) { focusOnOpen = false; return; }
      position();
      if (focusOnOpen) {
        focusOnOpen = false;
        focusCurrent("selected");
      }
    });
    position();

    trigger?.addEventListener("keydown", e => {
      if (e.isComposing || e.keyCode === 229) return;
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (!menu.open) {
          menu.open = true;
          position();
        }
        focusCurrent(e.key === "ArrowDown" ? "selected" : "last");
      } else if (e.key === "Escape" && menu.open) {
        e.preventDefault();
        closeMenu(true);
      } else if ((e.key === "Enter" || e.key === " ") && !menu.open) {
        focusOnOpen = true;
      }
    });
    panel?.addEventListener("click", e => {
      const opt = e.target.closest('[role="option"]');
      if (!opt || !panel.contains(opt)) return;
      choose(opt);
    });
    panel?.addEventListener("keydown", e => {
      if (e.isComposing || e.keyCode === 229) return;
      const list = options();
      const at = list.indexOf(document.activeElement);
      if (e.key === "ArrowDown") { e.preventDefault(); focusOption(at < 0 ? 0 : at + 1); }
      else if (e.key === "ArrowUp") { e.preventDefault(); focusOption(at < 0 ? list.length - 1 : at - 1); }
      else if (e.key === "Home") { e.preventDefault(); focusOption(0); }
      else if (e.key === "End") { e.preventDefault(); focusOption(list.length - 1); }
      else if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        if (at >= 0) choose(list[at]);
      } else if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        closeMenu(true);
      } else if (e.key === "Tab") {
        e.preventDefault();
        closeMenu(true);
      }
    });
  }

  window.ClawockSiteMenu = { floatBounds, alignFloat, watchViewport, wireSiteMenu };

  const init = () => wireSiteMenu(document.getElementById("site-menu"));
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init, { once: true });
  else init();
})();
