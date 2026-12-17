(() => {
  const labelTables = container => container.querySelectorAll("table").forEach(table => {
    const labels = [...table.querySelectorAll("thead th")].map(cell => cell.textContent.trim());
    if (!labels.length) return;
    table.classList.add("mobile-card-table");
    table.querySelectorAll("tbody tr").forEach(row => [...row.cells].forEach((cell, index) => {
      if (!cell.hasAttribute("colspan") && labels[index]) cell.dataset.label = labels[index];
    }));
  });
  labelTables(document);
  const applyColumnVisibility = control => {
    const table = document.querySelector(control.dataset.columnTarget);
    const menu = control.querySelector("[data-column-menu]");
    if (!table || !menu) return;
    menu.replaceChildren();
    [...table.querySelectorAll("thead th")].forEach((header, index) => {
      const label = header.textContent.trim();
      if (!label) return;
      const key = `northstar-columns:${table.id}:${index}`;
      const saved = localStorage.getItem(key);
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.checked = saved !== "0";
      checkbox.addEventListener("change", () => {
        localStorage.setItem(key, checkbox.checked ? "1" : "0");
        applyColumnVisibility(control);
      });
      const labelElement = document.createElement("label");
      labelElement.className = "column-option";
      labelElement.append(checkbox, document.createTextNode(label));
      menu.append(labelElement);
      const visible = checkbox.checked;
      [...table.rows].forEach(row => {
        const cell = row.cells[index];
        if (cell) cell.hidden = !visible;
      });
    });
  };
  const initColumnControls = container => {
    const controls = container.matches?.("[data-column-controls]")
      ? [container] : [...container.querySelectorAll("[data-column-controls]")];
    controls.forEach(applyColumnVisibility);
  };
  initColumnControls(document);
  document.body.addEventListener("htmx:afterSwap", event => labelTables(event.detail?.target || document));
  document.body.addEventListener("htmx:afterSwap", () => initColumnControls(document));
  const root = document.documentElement;
  const savedTheme = localStorage.getItem("northstar-theme");
  if (savedTheme === "dark") root.dataset.theme = "dark";
  document.querySelectorAll("[data-theme-toggle]").forEach(button => button.addEventListener("click", () => {
    root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
    localStorage.setItem("northstar-theme", root.dataset.theme);
  }));
  document.querySelectorAll("[data-sidebar-toggle]").forEach(button => button.addEventListener("click", () => document.body.classList.add("nav-open")));
  document.querySelectorAll("[data-sidebar-collapse]").forEach(button => button.addEventListener("click", () => {
    const collapsed = document.body.classList.toggle("sidebar-collapsed");
    button.setAttribute("aria-expanded", String(!collapsed));
    button.setAttribute("aria-label", collapsed ? "Expand sidebar" : "Collapse sidebar");
    button.title = collapsed ? "Expand sidebar" : "Collapse sidebar";
    localStorage.setItem("northstar-sidebar-collapsed", collapsed ? "1" : "0");
  }));
  if (localStorage.getItem("northstar-sidebar-collapsed") === "1") {
    document.body.classList.add("sidebar-collapsed");
    const button = document.querySelector("[data-sidebar-collapse]");
    button?.setAttribute("aria-expanded", "false");
    if (button) { button.setAttribute("aria-label", "Expand sidebar"); button.title = "Expand sidebar"; }
  }
  document.querySelectorAll("[data-sidebar-close]").forEach(button => button.addEventListener("click", () => document.body.classList.remove("nav-open")));
  document.querySelectorAll(".side-link").forEach(link => link.addEventListener("click", () => document.body.classList.remove("nav-open")));
  document.querySelectorAll("[data-toast-dismiss]").forEach(button => button.addEventListener("click", () => {
    const toast = button.closest(".toast-message");
    if (window.WarehouseMotion) window.WarehouseMotion.dismissToast(toast);
    else toast.remove();
  }));
  const importDropZone = document.getElementById("import-drop-zone");
  const importFileInput = importDropZone?.querySelector('input[type="file"]');
  const importFileName = document.getElementById("upload-filename");
  if (importDropZone && importFileInput && importFileName) {
    const showSelectedFile = () => {
      importFileName.textContent = importFileInput.files?.[0]?.name || "No file selected";
      importDropZone.classList.toggle("has-file", Boolean(importFileInput.files?.length));
    };
    importFileInput.addEventListener("change", showSelectedFile);
    ["dragenter", "dragover"].forEach(type => importDropZone.addEventListener(type, event => {
      event.preventDefault();
      importDropZone.classList.add("is-dragging");
    }));
    ["dragleave", "drop"].forEach(type => importDropZone.addEventListener(type, event => {
      event.preventDefault();
      importDropZone.classList.remove("is-dragging");
    }));
    importDropZone.addEventListener("drop", event => {
      if (!event.dataTransfer?.files?.length) return;
      const transfer = new DataTransfer();
      [...event.dataTransfer.files].forEach(file => transfer.items.add(file));
      importFileInput.files = transfer.files;
      importFileInput.dispatchEvent(new Event("change", { bubbles: true }));
    });
  }
  document.body.addEventListener("htmx:beforeRequest", event => {
    const target = event.detail?.target;
    if (target && target.id !== "task-refresh") target.classList.add("htmx-loading");
  });
  document.body.addEventListener("htmx:afterRequest", event => event.detail?.target?.classList.remove("htmx-loading"));
})();
