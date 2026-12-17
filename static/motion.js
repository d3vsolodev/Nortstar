(() => {
  const gsap = window.gsap;
  if (!gsap || !document.documentElement) return;
  if (window.Flip) gsap.registerPlugin(window.Flip);

  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let allowed = !reduced;
  const taskSnapshots = new WeakMap();
  const quickMenu = document.getElementById("quick-menu");
  let quickReturnFocus = null;

  window.WarehouseMotion = {
    dismissToast(toast) {
      if (!toast) return;
      if (allowed) gsap.to(toast, { y: -6, autoAlpha: 0, duration: .18, ease: "power2.out", onComplete: () => toast.remove() });
      else toast.remove();
    },
    toggleField(row, hidden) {
      if (!row) return;
      if (!allowed) { row.hidden = hidden; return; }
      if (hidden) {
        if (row.hidden) return;
        gsap.to(row, { height: 0, autoAlpha: 0, duration: .22, ease: "power2.out", onComplete() {
          row.hidden = true;
          gsap.set(row, { clearProps: "height,opacity,visibility" });
        }});
      } else {
        if (!row.hidden) return;
        row.hidden = false;
        gsap.fromTo(row, { height: 0, autoAlpha: 0 }, { height: "auto", autoAlpha: 1, duration: .28, ease: "power2.out", clearProps: "height,opacity,visibility" });
      }
    }
  };

  const numberParts = text => {
    const match = text.match(/-?\d[\d,]*(?:\.\d+)?/);
    if (!match) return null;
    const decimals = (match[0].split(".")[1] || "").length;
    return { value: Number(match[0].replaceAll(",", "")), prefix: text.slice(0, match.index), suffix: text.slice(match.index + match[0].length), decimals };
  };

  const animateRows = scope => {
    const rows = scope.querySelectorAll("tbody tr");
    if (!rows.length) return;
    gsap.from(rows, { y: 8, autoAlpha: 0, duration: .28, stagger: .03, ease: "power2.out", clearProps: "transform,opacity,visibility" });
  };

  const animateNewContent = target => {
    if (!target || target.id === "task-refresh") return;
    const fresh = [...target.children].filter(node => !node.matches(".htmx-indicator"));
    if (fresh.length) gsap.from(fresh, { y: 8, autoAlpha: 0, duration: .26, stagger: .03, ease: "power2.out", clearProps: "transform,opacity,visibility" });
    animateRows(target);
  };

  const indicator = () => {
    const nav = document.querySelector(".side-nav");
    const active = nav?.querySelector(".side-link.active");
    if (!nav || !active) return;
    let marker = nav.querySelector(".active-indicator");
    if (!marker) {
      marker = document.createElement("span");
      marker.className = "active-indicator";
      marker.setAttribute("aria-hidden", "true");
      nav.append(marker);
    }
    const positionAt = link => {
      const navRect = nav.getBoundingClientRect();
      const linkRect = link.getBoundingClientRect();
      gsap.set(marker, { top: linkRect.top - navRect.top + nav.scrollTop, height: linkRect.height, autoAlpha: 1 });
    };
    const priorHref = sessionStorage.getItem("northstar-active-link");
    const prior = priorHref && [...nav.querySelectorAll(".side-link")].find(link => link.getAttribute("href") === priorHref);
    if (prior && prior !== active) positionAt(prior);
    const move = () => {
      const state = window.Flip ? window.Flip.getState(marker) : null;
      positionAt(active);
      if (state && allowed) window.Flip.from(state, { duration: .3, ease: "power2.out", absolute: true });
    };
    sessionStorage.removeItem("northstar-active-link");
    move();
    window.addEventListener("resize", move, { passive: true });
  };

  const countKpis = () => document.querySelectorAll(".kpi-value").forEach(element => {
    const original = element.textContent.trim();
    const parts = numberParts(original);
    if (!parts || !Number.isFinite(parts.value)) return;
    const proxy = { value: 0 };
    gsap.to(proxy, { value: parts.value, duration: .75, ease: "power2.out", onUpdate() {
      const formatted = proxy.value.toLocaleString("en-US", { minimumFractionDigits: parts.decimals, maximumFractionDigits: parts.decimals });
      element.textContent = `${parts.prefix}${formatted}${parts.suffix}`;
    }, onComplete() { element.textContent = original; } });
  });

  const animateWorkflow = () => {
    const scene = document.querySelector(".workflow-scene");
    const route = scene?.querySelector(".workflow-route-flow");
    if (!scene || !route) return;
    gsap.to(route, { strokeDashoffset: -76, duration: 8, repeat: -1, ease: "none" });
    const length = route.getTotalLength();
    scene.querySelectorAll(".workflow-parcel").forEach((parcel, index) => {
      const progress = { value: 0 };
      gsap.to(progress, {
        value: 1, duration: 23, repeat: -1, delay: -7.5 * index, ease: "none",
        onUpdate() {
          const point = route.getPointAtLength(progress.value * length);
          parcel.setAttribute("transform", `translate(${point.x} ${point.y})`);
        },
      });
    });
  };

  const initialMotion = () => {
    if (!allowed) return;
    animateWorkflow();
    const heading = document.querySelector(".page-heading");
    if (heading) gsap.from(heading, { y: 12, autoAlpha: 0, duration: .38, ease: "power2.out", clearProps: "transform,opacity,visibility" });
    const cards = document.querySelectorAll(".kpi-card, .panel, .form-panel, .import-panel, .login-card, .table-wrap, .toast-message");
    if (cards.length) gsap.from(cards, { y: 12, autoAlpha: 0, duration: .36, stagger: .03, delay: .02, ease: "power2.out", clearProps: "transform,opacity,visibility" });
    const rows = document.querySelectorAll("tbody tr");
    if (rows.length) gsap.from([...rows].slice(0, 15), { y: 8, autoAlpha: 0, duration: .28, stagger: .03, delay: .08, ease: "power2.out", clearProps: "transform,opacity,visibility" });
    const lowStock = document.querySelector(".col-xl-4 > .panel");
    if (lowStock) gsap.from(lowStock, { x: 14, duration: .38, delay: .05, ease: "power2.out", clearProps: "transform" });
    document.querySelectorAll(".chart-line").forEach(line => {
      const length = line.getTotalLength();
      gsap.fromTo(line, { strokeDasharray: length, strokeDashoffset: length }, {
        strokeDashoffset: 0, duration: .7, delay: .12, ease: "power2.out", clearProps: "strokeDasharray,strokeDashoffset",
      });
    });
    document.querySelectorAll(".category-bar").forEach(bar => gsap.from(bar, {
      scaleX: 0, transformOrigin: "left center", duration: .5, stagger: .04, delay: .12,
      ease: "power2.out", clearProps: "transform",
    }));
    countKpis();
    document.querySelectorAll(".line-progress").forEach(progress => gsap.from(progress, { scaleX: 0, transformOrigin: "right center", duration: .45, delay: .12, ease: "power2.out", clearProps: "transform" }));
    const steps = document.querySelectorAll(".step-fill");
    if (steps.length) gsap.from(steps, { scaleX: 0, transformOrigin: "left center", duration: .35, stagger: .08, ease: "power2.out", clearProps: "transform" });
    const errors = document.querySelectorAll(".field-wrap:has(.field-error), .alert-danger");
    if (errors.length) gsap.from(errors, { x: -5, duration: .1, repeat: 1, yoyo: true, ease: "power2.inOut", delay: .12 });
    indicator();
  };

  const showQuickMenu = () => {
    if (!quickMenu) return;
    quickReturnFocus = document.activeElement;
    quickMenu.hidden = false;
    const input = quickMenu.querySelector("#quick-search");
    input.value = "";
    quickMenu.querySelectorAll("[data-search-result], [data-search-empty]").forEach(node => node.remove());
    quickMenu.querySelectorAll(".quick-links a").forEach(link => link.hidden = false);
    requestAnimationFrame(() => input.focus());
    if (allowed) gsap.fromTo(quickMenu.querySelector(".quick-dialog"), { y: -8, autoAlpha: 0 }, { y: 0, autoAlpha: 1, duration: .2, ease: "power2.out" });
  };
  const hideQuickMenu = () => {
    if (!quickMenu || quickMenu.hidden) return;
    const finish = () => { quickMenu.hidden = true; quickReturnFocus?.focus?.(); };
    if (allowed) gsap.to(quickMenu.querySelector(".quick-dialog"), { y: -6, autoAlpha: 0, duration: .15, ease: "power2.out", onComplete: finish });
    else finish();
  };

  document.addEventListener("keydown", event => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") { event.preventDefault(); quickMenu?.hidden ? showQuickMenu() : hideQuickMenu(); }
    if (event.key === "Escape") hideQuickMenu();
  });
  document.querySelectorAll("[data-quick-open]").forEach(button => button.addEventListener("click", showQuickMenu));
  quickMenu?.querySelectorAll("[data-quick-close]").forEach(element => element.addEventListener("click", hideQuickMenu));
  quickMenu?.querySelector(".quick-links")?.addEventListener("click", event => {
    if (event.target.closest("a, [data-assistant-toggle]")) hideQuickMenu();
  });
  quickMenu?.querySelectorAll("[data-assistant-toggle]").forEach(element => element.addEventListener("click", hideQuickMenu));
  let searchTimer;
  let searchController;
  quickMenu?.querySelector("#quick-search")?.addEventListener("input", event => {
    const query = event.target.value.trim().toLowerCase();
    const links = quickMenu.querySelector(".quick-links");
    links.querySelectorAll("[data-search-result], [data-search-empty]").forEach(node => node.remove());
    links.querySelectorAll("a:not([data-search-result])").forEach(link => link.hidden = !!query && !link.textContent.toLowerCase().includes(query));
    clearTimeout(searchTimer);
    searchController?.abort();
    if (query.length < 2) return;
    searchTimer = setTimeout(async () => {
      searchController = new AbortController();
      try {
        const response = await fetch(`${event.target.dataset.searchUrl}?q=${encodeURIComponent(query)}`, {
          credentials: "same-origin", headers: { "X-Requested-With": "XMLHttpRequest" }, signal: searchController.signal,
        });
        if (!response.ok) return;
        const data = await response.json();
        const results = data.results || [];
        results.forEach(result => {
          const target = new URL(result.url, window.location.origin);
          if (target.origin !== window.location.origin) return;
          const link = document.createElement("a");
          link.href = target.href;
          link.dataset.searchResult = "true";
          link.textContent = `${result.kind} · ${result.label}`;
          links.append(link);
        });
        if (!results.length) {
          const empty = document.createElement("span");
          empty.dataset.searchEmpty = "true";
          empty.className = "quick-empty";
          empty.textContent = "No matching products or purchase orders.";
          links.append(empty);
        }
      } catch (error) {
        if (error.name !== "AbortError") console.warn("Quick search is unavailable.", error);
      }
    }, 180);
  });

  document.querySelectorAll("[data-sidebar-toggle]").forEach(button => button.addEventListener("click", () => {
    const sidebar = document.querySelector(".sidebar");
    if (allowed && sidebar) gsap.fromTo(sidebar, { xPercent: -100 }, { xPercent: 0, duration: .3, ease: "power2.out", clearProps: "transform" });
  }));
  document.querySelectorAll("[data-sidebar-close], .side-link").forEach(element => element.addEventListener("click", () => {
    if (element.matches(".side-link")) sessionStorage.setItem("northstar-active-link", element.getAttribute("href"));
    if (!document.body.classList.contains("nav-open")) return;
    const sidebar = document.querySelector(".sidebar");
    if (allowed && sidebar && window.matchMedia("(max-width: 900px)").matches) gsap.to(sidebar, { xPercent: -100, duration: .24, ease: "power2.out", clearProps: "transform" });
  }));

  document.querySelectorAll(".dropdown").forEach(dropdown => dropdown.addEventListener("shown.bs.dropdown", () => {
    const menu = dropdown.querySelector(".dropdown-menu");
    if (allowed && menu) gsap.from(menu, { y: -5, autoAlpha: 0, duration: .18, ease: "power2.out", clearProps: "transform,opacity,visibility" });
  }));
  document.querySelectorAll(".modal").forEach(modal => modal.addEventListener("shown.bs.modal", () => {
    const dialog = modal.querySelector(".modal-dialog");
    if (allowed && dialog) gsap.from(dialog, { y: 10, scale: .985, duration: .22, ease: "power2.out", clearProps: "transform" });
  }));
  document.addEventListener("warehouse:assistant-open", event => {
    const panel = event.detail?.panel;
    if (allowed && panel) gsap.fromTo(panel, { y: 14, autoAlpha: 0, scale: .98 }, { y: 0, autoAlpha: 1, scale: 1, duration: .24, ease: "power2.out", clearProps: "transform,opacity,visibility" });
  });
  document.addEventListener("warehouse:assistant-close", event => {
    const panel = event.detail?.panel;
    if (!panel) return;
    if (allowed) gsap.to(panel, { y: 8, autoAlpha: 0, duration: .16, ease: "power2.out", onComplete: () => { panel.hidden = true; gsap.set(panel, { clearProps: "transform,opacity,visibility" }); } });
    else panel.hidden = true;
  });

  document.body.addEventListener("htmx:beforeRequest", event => {
    const target = event.detail?.target;
    if (target?.id === "task-refresh") {
      taskSnapshots.set(target, new Map([...target.querySelectorAll("[data-task-id]")].map(row => [row.dataset.taskId, row.dataset.taskStatus])));
    }
  });
  document.body.addEventListener("htmx:afterSwap", event => {
    const target = event.detail?.target;
    if (!target) return;
    if (target.id === "task-refresh") {
      if (!allowed) return;
      const before = taskSnapshots.get(target) || new Map();
      target.querySelectorAll("[data-task-id]").forEach(row => {
        if (before.has(row.dataset.taskId) && before.get(row.dataset.taskId) !== row.dataset.taskStatus) {
          gsap.from(row, { backgroundColor: "var(--accent-soft)", duration: .45, ease: "power2.out", clearProps: "backgroundColor" });
        }
      });
      return;
    }
    if (allowed) animateNewContent(target);
  });

  const media = gsap.matchMedia();
  media.add("(prefers-reduced-motion: no-preference)", () => {
    allowed = true;
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", initialMotion, { once: true });
    else initialMotion();
  });
  media.add("(prefers-reduced-motion: reduce)", () => { allowed = false; });
})();
