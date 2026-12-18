/* Morph Client — Modern Drop Zone, iLovePDF-style Tool Landing, Icons, Inspector, Visual Tools, SSE Progress & Cancel */
(function () {
  "use strict";

  const GROUP_ORDER = ["Convert", "Compress", "Organize", "Edit", "Security", "Office", "Media", "Utilities"];

  const state = {
    tools: [],
    recipes: [],
    packs: [],
    selectedPackIds: new Set(),
    activePackJobId: null,
    packEventSource: null,
    capabilities: { python: {}, binaries: {} },
    watch: { active: false, config: {}, recent_log: [] },
    sessionId: null,
    files: [],
    selectedToolId: null,
    pendingToolId: null, // Pre-selected tool from landing page before user drops/picks files
    landingCategory: "All",
    landingReadyOnly: false,
    activeJobId: null,
    eventSource: null,
    lastRunPayload: null,
    organizePlan: [],
    editAnnotations: [],
    editPage: 1,
    signatureDataUrl: "",
    expandedInfoIds: new Set(),
    recentOutputs: [],
    lastCompletedJobId: null,
  };

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  function closeMobileMenu() {
    const sb = $("#sidebar");
    const bd = $("#mobile-backdrop");
    const btn = $("#btn-mobile-menu");
    if (sb) sb.classList.remove("is-open");
    if (bd) bd.hidden = true;
    if (btn) btn.setAttribute("aria-expanded", "false");
  }

  $("#btn-mobile-menu")?.addEventListener("click", () => {
    const sb = $("#sidebar");
    const bd = $("#mobile-backdrop");
    const btn = $("#btn-mobile-menu");
    const open = sb.classList.toggle("is-open");
    bd.hidden = !open;
    btn.setAttribute("aria-expanded", String(open));
  });
  $("#mobile-backdrop")?.addEventListener("click", closeMobileMenu);

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function iconBadge(toolId, group, size = "md") {
    return window.MorphIcons ? window.MorphIcons.badge(toolId, group, size) : "";
  }

  /* ---------------- Bootstrap & Navigation ---------------- */
  async function bootstrap() {
    $("#quick-qr-icon").innerHTML = iconBadge("qr_maker", "Utilities", "sm");
    $("#quick-html-icon").innerHTML = iconBadge("html_to_pdf", "Convert", "sm");

    const res = await fetch("/api/bootstrap");
    const data = await res.json();
    state.tools = data.tools || [];
    state.recipes = data.recipes || [];
    state.packs = data.packs || [];
    state.capabilities = data.capabilities || { python: {}, binaries: {} };
    state.watch = data.watch || {};

    renderLandingCategories();
    renderLandingToolsGrid();
    renderRecipesView();
    renderWatchView();
    renderCatalogView();
    renderHealthView();
    initRecipeStepBuilder();
  }

  function switchView(viewName) {
    closeMobileMenu();
    $$(".nav-item").forEach((b) => b.classList.toggle("is-active", b.dataset.view === viewName));
    $$(".view").forEach((v) => {
      const show = v.id === `view-${viewName}`;
      v.hidden = !show;
      v.classList.toggle("is-active", show);
    });
  }

  $$(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  function goHome() {
    closeMobileMenu();
    switchView("workspace");
    if (!state.files.length) {
      state.selectedToolId = null;
      clearPendingTool();
      renderWorkspace();
    }
  }
  $("#brand-home").addEventListener("click", goHome);
  $("#mobile-brand-home")?.addEventListener("click", goHome);

  $("#btn-back-home").addEventListener("click", () => {
    if (!state.files.length) {
      state.selectedToolId = null;
      clearPendingTool();
      renderWorkspace();
    } else {
      switchView("catalog");
    }
  });

  $("#quick-qr").addEventListener("click", () => openNoFileTool("qr_maker"));
  $("#quick-html").addEventListener("click", () => openNoFileTool("html_to_pdf"));

  $("#btn-cleanup").addEventListener("click", async () => {
    await fetch("/api/cleanup", { method: "POST" });
    state.sessionId = null;
    state.files = [];
    state.selectedToolId = null;
    clearPendingTool();
    hideStatusPanels();
    renderWorkspace();
  });

  $("#btn-quit-app")?.addEventListener("click", async () => {
    try {
      await fetch("/api/shutdown", { method: "POST" });
    } catch (_e) {}
    window.close();
    document.body.innerHTML =
      '<div style="display:flex;align-items:center;justify-content:center;min-height:100vh;font-family:IBM Plex Sans,sans-serif;color:#1C2738;text-align:center;padding:24px;"><div><h2 style="margin:0 0 8px;">Morph has stopped</h2><p style="margin:0;color:#55657A;">Temporary files were cleaned up. You can close this window.</p></div></div>';
  });

  function openNoFileTool(toolId) {
    switchView("workspace");
    clearPendingTool();
    $("#state-empty").hidden = true;
    $("#state-loaded").hidden = false;
    renderFileList();
    renderMatchingActions();
    selectTool(toolId);
  }

  /* ---------------- Landing Page: iLovePDF-Style Tool Grid ---------------- */
  function renderLandingCategories() {
    const tabs = ["All", ...GROUP_ORDER];
    const el = $("#landing-category-tabs");
    el.innerHTML = tabs
      .map(
        (cat) =>
          `<button type="button" class="cat-tab${state.landingCategory === cat ? " is-active" : ""}" data-cat="${esc(cat)}">${esc(cat)}</button>`
      )
      .join("");
    el.querySelectorAll("[data-cat]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.landingCategory = btn.dataset.cat;
        renderLandingCategories();
        renderLandingToolsGrid();
      });
    });
  }

  function renderLandingToolsGrid() {
    const grid = $("#landing-tools-grid");
    const q = ($("#landing-tool-search")?.value || "").trim().toLowerCase();

    const filtered = state.tools.filter((t) => {
      if (state.landingCategory !== "All" && t.group !== state.landingCategory) return false;
      if (state.landingReadyOnly && !t.ready) return false;
      if (q && !t.name.toLowerCase().includes(q) && !t.description.toLowerCase().includes(q) && !t.group.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });

    if (!filtered.length) {
      grid.innerHTML = `<div class="muted" style="grid-column:1/-1; padding: 24px 0;">No tools match your filter.</div>`;
      return;
    }

    grid.innerHTML = filtered
      .map((t) => {
        const tag = !t.ready
          ? `<span class="tool-tile-tag is-setup">Needs setup</span>`
          : `<span class="tool-tile-tag">${esc(t.group)}</span>`;
        return `<button type="button" class="tool-tile${t.ready ? "" : " is-missing"}" data-landing-tool="${esc(t.id)}">
          <div class="tool-tile-top">
            ${iconBadge(t.id, t.group, "lg")}
            ${tag}
          </div>
          <div class="tool-tile-name">${esc(t.name)}</div>
          <div class="tool-tile-desc">${esc(t.description)}</div>
        </button>`;
      })
      .join("");

    grid.querySelectorAll("[data-landing-tool]").forEach((btn) => {
      btn.addEventListener("click", () => handleToolTileClick(btn.dataset.landingTool));
    });
  }

  function handleToolTileClick(toolId) {
    const tool = state.tools.find((t) => t.id === toolId);
    if (!tool) return;
    switchView("workspace");

    // If tool needs no files (QR Code Maker, URL to PDF), open it immediately
    if (tool.min_files === 0) {
      openNoFileTool(toolId);
      return;
    }

    // If files are already loaded and match this tool, select it right away
    if (state.files.length >= tool.min_files) {
      const exts = state.files.map((f) => (f.ext || "").toLowerCase());
      const fits = tool.accepted_exts.includes("*") || exts.every((e) => tool.accepted_exts.includes(e));
      if (fits) {
        selectTool(toolId);
        return;
      }
    }

    // Otherwise, set pending tool, filter file picker to its accepted extensions, and prompt drop/browse
    setPendingTool(tool);
    window.scrollTo({ top: 0, behavior: "smooth" });
    fileInput.click();
  }

  function setPendingTool(tool) {
    state.pendingToolId = tool.id;
    const banner = $("#pending-tool-banner");
    banner.hidden = false;
    $("#pending-tool-icon").innerHTML = iconBadge(tool.id, tool.group, "md");
    $("#pending-tool-title").textContent = `${tool.name} selected`;
    const extsLabel = tool.accepted_exts.includes("*") ? "any file" : tool.accepted_exts.join(", ");
    const countLabel = tool.min_files > 1 ? `at least ${tool.min_files} files` : "a file";
    $("#pending-tool-sub").textContent = `Drop or choose ${countLabel} (${extsLabel}) to continue.`;
    $("#drop-title").textContent = `Drop files for ${tool.name}`;
    $("#drop-sub").textContent = `Accepted formats: ${extsLabel}. Press Ctrl+V to paste from clipboard.`;
    fileInput.accept = tool.accepted_exts.includes("*") ? "" : tool.accepted_exts.join(",");
  }

  function clearPendingTool() {
    state.pendingToolId = null;
    $("#pending-tool-banner").hidden = true;
    $("#drop-title").textContent = "Drop files here to begin";
    $("#drop-sub").innerHTML = 'Or browse from your computer, or press <kbd>Ctrl+V</kbd> to paste a screenshot.';
    fileInput.accept = "";
  }

  $("#btn-clear-pending").addEventListener("click", clearPendingTool);
  $("#landing-tool-search").addEventListener("input", renderLandingToolsGrid);
  $("#landing-ready-only").addEventListener("change", (e) => {
    state.landingReadyOnly = e.target.checked;
    renderLandingToolsGrid();
  });

  /* ---------------- Drop Zone, Global Drag Overlay & Ctrl+V Paste ---------------- */
  const dropZone = $("#drop-zone");
  const fileInput = $("#file-input");
  const globalOverlay = $("#global-drop-overlay");
  let dragDepth = 0;

  $("#btn-browse").addEventListener("click", (e) => {
    e.stopPropagation();
    fileInput.click();
  });
  $("#btn-add-more").addEventListener("click", () => {
    fileInput.accept = "";
    fileInput.click();
  });
  dropZone.addEventListener("click", () => fileInput.click());
  dropZone.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      fileInput.click();
    }
  });

  fileInput.addEventListener("change", () => {
    if (fileInput.files.length) uploadFiles(Array.from(fileInput.files));
    fileInput.value = "";
  });

  document.addEventListener("dragenter", (e) => {
    if (!e.dataTransfer?.types?.includes("Files")) return;
    dragDepth++;
    dropZone.classList.add("is-dragover");
    globalOverlay.hidden = false;
  });
  document.addEventListener("dragover", (e) => {
    e.preventDefault();
  });
  document.addEventListener("dragleave", () => {
    dragDepth = Math.max(0, dragDepth - 1);
    if (dragDepth === 0) {
      dropZone.classList.remove("is-dragover");
      globalOverlay.hidden = true;
    }
  });
  document.addEventListener("drop", (e) => {
    e.preventDefault();
    dragDepth = 0;
    dropZone.classList.remove("is-dragover");
    globalOverlay.hidden = true;
    if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
      switchView("workspace");
      uploadFiles(Array.from(e.dataTransfer.files));
    }
  });

  // Ctrl+V clipboard paste for screenshots or copied files
  document.addEventListener("paste", (e) => {
    const tag = document.activeElement?.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA") return;
    const items = e.clipboardData?.items;
    if (!items) return;
    const pasted = [];
    for (const item of items) {
      if (item.kind === "file") {
        const f = item.getAsFile();
        if (f) {
          const name = f.name && f.name !== "image.png" ? f.name : `clipboard_${Date.now()}.png`;
          pasted.push(new File([f], name, { type: f.type }));
        }
      }
    }
    if (pasted.length) {
      e.preventDefault();
      switchView("workspace");
      uploadFiles(pasted);
    }
  });

  async function uploadFiles(fileList) {
    if (!fileList || !fileList.length) return;
    dropZone.classList.add("is-uploading");
    const prevTitle = $("#drop-title").textContent;
    $("#drop-title").textContent = `Loading ${fileList.length} file${fileList.length > 1 ? "s" : ""}...`;
    try {
      const fd = new FormData();
      if (state.sessionId) fd.append("session_id", state.sessionId);
      fileList.forEach((f) => fd.append("files", f));
      const res = await fetch("/api/upload", { method: "POST", body: fd });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: "Upload failed" }));
        alert(err.detail || "Could not load selected file(s).");
        $("#drop-title").textContent = prevTitle;
        return;
      }
      const data = await res.json();
      state.sessionId = data.session_id;
      state.files = data.files || [];
      if (state.pendingToolId) {
        state.selectedToolId = state.pendingToolId;
      }
      clearPendingTool();
      hideStatusPanels();
      renderWorkspace();
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (e) {
      alert("Could not reach local Morph server. Check that Morph is running.");
      $("#drop-title").textContent = prevTitle;
    } finally {
      dropZone.classList.remove("is-uploading");
    }
  }

  $("#btn-clear-files").addEventListener("click", async () => {
    if (state.sessionId) {
      await fetch(`/api/sessions/${state.sessionId}`, { method: "DELETE" });
    }
    state.sessionId = null;
    state.files = [];
    state.selectedToolId = null;
    clearPendingTool();
    hideStatusPanels();
    renderWorkspace();
  });

  /* ---------------- Workspace Rendering & Instant File Inspector ---------------- */
  function renderWorkspace() {
    const hasFiles = state.files.length > 0;
    const badge = $("#nav-file-count");
    badge.hidden = !hasFiles;
    badge.textContent = String(state.files.length);

    if (!hasFiles && !state.selectedToolId) {
      if (!state.pendingToolId) {
        $("#drop-title").textContent = "Drop files here to begin";
        $("#drop-sub").innerHTML = 'Or browse from your computer, or press <kbd>Ctrl+V</kbd> to paste a screenshot.';
      }
      $("#state-empty").hidden = false;
      $("#state-loaded").hidden = true;
      return;
    }

    $("#state-empty").hidden = true;
    $("#state-loaded").hidden = false;
    renderFileList();
    renderMatchingActions();

    const matching = getMatchingTools();
    const stillValid =
      matching.some((t) => t.id === state.selectedToolId) ||
      (state.selectedToolId && state.tools.find((t) => t.id === state.selectedToolId && t.min_files === 0));
    if (!stillValid) {
      const firstReady = matching.find((t) => t.ready) || matching[0];
      if (firstReady) selectTool(firstReady.id);
      else clearSelectedTool();
    } else if (state.selectedToolId) {
      selectTool(state.selectedToolId);
    }
  }

  function renderFileList() {
    const list = $("#file-list");
    const heading = $("#files-heading");
    if (!state.files.length) {
      heading.textContent = "Standalone tool";
      list.innerHTML = `<div class="file-row"><span class="muted">No file required. Drop files anytime to switch to file actions.</span></div>`;
      return;
    }
    const totalBytes = state.files.reduce((a, f) => a + (f.size_bytes || 0), 0);
    heading.textContent = `${state.files.length} file${state.files.length > 1 ? "s" : ""} · ${formatBytes(totalBytes)}`;

    // Auto-expand full file info when 1 file is loaded
    if (state.files.length === 1 && !state.expandedInfoIds.has(`_dismissed_${state.files[0].id}`)) {
      state.expandedInfoIds.add(state.files[0].id);
    }

    list.innerHTML = state.files
      .map((f, idx) => {
        const details = [`<span class="meta-tag tabular">${esc(f.size_human)}</span>`];
        (f.details || []).forEach((d) => details.push(`<span class="meta-tag tabular">${esc(d)}</span>`));
        (f.warnings || []).forEach((w) => details.push(`<span class="meta-tag warn-badge">${esc(w)}</span>`));

        const props = f.properties || [];
        const isExpanded = props.length > 0 && state.expandedInfoIds.has(f.id);

        const moveBtns =
          state.files.length > 1
            ? `<button type="button" class="icon-btn" data-move="${idx}" data-dir="-1" title="Move up" ${idx === 0 ? "disabled" : ""}>↑</button>
               <button type="button" class="icon-btn" data-move="${idx}" data-dir="1" title="Move down" ${idx === state.files.length - 1 ? "disabled" : ""}>↓</button>`
            : "";

        const infoBtn = props.length
          ? `<button type="button" class="icon-btn${isExpanded ? " is-active" : ""}" data-toggle-info="${esc(f.id)}" title="Show all detected properties">${isExpanded ? "Hide info" : "File info"}</button>`
          : "";

        const propsHtml = isExpanded
          ? `<div class="file-props-grid">${props
              .map((p) => {
                const mono = p.label === "SHA-256" ? " is-mono" : " tabular";
                return `<div class="file-prop">
                  <span class="file-prop-label">${esc(p.label)}</span>
                  <span class="file-prop-value${mono}">${esc(p.value)}</span>
                </div>`;
              })
              .join("")}</div>`
          : "";

        return `<div class="file-row">
          <div class="file-row-top">
            <div class="file-main">
              <div class="file-name">${esc(f.name)}</div>
              <div class="file-meta">${details.join("")}</div>
            </div>
            <div class="file-row-actions">
              ${infoBtn}
              ${moveBtns}
              <button type="button" class="icon-btn" data-remove="${esc(f.id)}" title="Remove">Remove</button>
            </div>
          </div>
          ${propsHtml}
        </div>`;
      })
      .join("");

    list.querySelectorAll("[data-toggle-info]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const fid = btn.dataset.toggleInfo;
        if (state.expandedInfoIds.has(fid)) {
          state.expandedInfoIds.delete(fid);
          state.expandedInfoIds.add(`_dismissed_${fid}`);
        } else {
          state.expandedInfoIds.add(fid);
          state.expandedInfoIds.delete(`_dismissed_${fid}`);
        }
        renderFileList();
      });
    });

    list.querySelectorAll("[data-remove]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const res = await fetch(`/api/sessions/${state.sessionId}/files/${btn.dataset.remove}`, { method: "DELETE" });
        const data = await res.json();
        state.files = data.files || [];
        if (!state.files.length) state.selectedToolId = null;
        renderWorkspace();
      });
    });

    list.querySelectorAll("[data-move]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const idx = Number(btn.dataset.move);
        const dir = Number(btn.dataset.dir);
        const swap = idx + dir;
        if (swap < 0 || swap >= state.files.length) return;
        const copy = [...state.files];
        [copy[idx], copy[swap]] = [copy[swap], copy[idx]];
        const res = await fetch(`/api/sessions/${state.sessionId}/reorder`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ file_ids: copy.map((f) => f.id) }),
        });
        const data = await res.json();
        state.files = data.files || copy;
        renderFileList();
      });
    });
  }

  function getMatchingTools() {
    const q = ($("#action-search")?.value || "").trim().toLowerCase();
    const exts = state.files.map((f) => (f.ext || "").toLowerCase());
    const count = state.files.length;

    return state.tools.filter((t) => {
      if (q && !t.name.toLowerCase().includes(q) && !t.description.toLowerCase().includes(q) && !t.group.toLowerCase().includes(q)) {
        return false;
      }
      if (count === 0) return t.min_files === 0;
      if (t.min_files === 0 && t.accepted_exts.length === 0) return false;
      if (count < t.min_files) return false;
      if (t.max_files > 0 && count > t.max_files) return false;
      if (t.accepted_exts.includes("*")) return true;
      return exts.every((e) => t.accepted_exts.includes(e));
    });
  }

  function renderMatchingActions() {
    const container = $("#matching-tools");
    const recipesBox = $("#matching-recipes");
    const matching = getMatchingTools();

    const exts = state.files.map((f) => (f.ext || "").toLowerCase());
    const matchedRecipes = state.files.length
      ? state.recipes.filter((r) => r.accepted_exts.includes("*") || exts.every((e) => r.accepted_exts.includes(e)))
      : [];

    if (matchedRecipes.length) {
      recipesBox.hidden = false;
      recipesBox.innerHTML =
        `<div class="group-heading">Saved recipes</div>` +
        matchedRecipes
          .map(
            (r) => `<button type="button" class="action-row" data-run-recipe="${esc(r.id)}">
              <span class="action-row-main">
                ${iconBadge("image_convert", "Convert", "sm")}
                <span>${esc(r.name)}</span>
              </span>
              <span class="row-badge">${r.steps.length} steps</span>
            </button>`
          )
          .join("");
      recipesBox.querySelectorAll("[data-run-recipe]").forEach((btn) => {
        btn.addEventListener("click", () => runRecipeNow(btn.dataset.runRecipe));
      });
    } else {
      recipesBox.hidden = true;
      recipesBox.innerHTML = "";
    }

    if (!matching.length) {
      container.innerHTML = `<div class="file-row"><span class="muted">No matching actions for this combination of files.</span></div>`;
      return;
    }

    const grouped = {};
    matching.forEach((t) => {
      (grouped[t.group] = grouped[t.group] || []).push(t);
    });

    const groupsHtml = GROUP_ORDER.filter((g) => grouped[g]?.length)
      .map((g) => {
        const rows = grouped[g]
          .map((t) => {
            const sel = t.id === state.selectedToolId ? " is-selected" : "";
            const miss = !t.ready ? " is-missing" : "";
            const badge = !t.ready ? `<span class="row-badge">Setup</span>` : "";
            return `<button type="button" class="action-row${sel}${miss}" data-tool-id="${esc(t.id)}">
              <span class="action-row-main">
                ${iconBadge(t.id, t.group, "sm")}
                <span>${esc(t.name)}</span>
              </span>
              ${badge}
            </button>`;
          })
          .join("");
        return `<div class="group-heading">${esc(g)}</div>${rows}`;
      })
      .join("");

    container.innerHTML = groupsHtml;
    container.querySelectorAll("[data-tool-id]").forEach((btn) => {
      btn.addEventListener("click", () => selectTool(btn.dataset.toolId));
    });
  }

  $("#action-search").addEventListener("input", renderMatchingActions);

  /* ---------------- Selected Tool Config & Visual Surfaces ---------------- */
  function clearSelectedTool() {
    state.selectedToolId = null;
    $("#tool-panel-empty").hidden = false;
    $("#tool-panel").hidden = true;
  }

  function selectTool(toolId) {
    const tool = state.tools.find((t) => t.id === toolId);
    if (!tool) return;
    state.selectedToolId = toolId;

    $$(".action-row").forEach((r) => r.classList.toggle("is-selected", r.dataset.toolId === toolId));
    $("#tool-panel-empty").hidden = true;
    $("#tool-panel").hidden = false;

    $("#selected-tool-icon").innerHTML = iconBadge(tool.id, tool.group, "lg");
    $("#selected-tool-name").textContent = tool.name;
    $("#selected-tool-desc").textContent = tool.description;

    const missBox = $("#selected-tool-missing");
    if (!tool.ready && tool.missing?.length) {
      missBox.hidden = false;
      missBox.innerHTML = `<strong>Setup needed:</strong><br/>${tool.missing.map((m) => `<div>${esc(m)}</div>`).join("")}`;
    } else {
      missBox.hidden = true;
      missBox.innerHTML = "";
    }

    const runBtn = $("#btn-run-tool");
    runBtn.textContent = tool.action_label || "Run";
    runBtn.disabled = !tool.ready;

    ["surface-organize", "surface-edit", "surface-sign", "surface-forms"].forEach((id) => {
      const el = $(`#${id}`);
      el.hidden = true;
      el.innerHTML = "";
    });

    renderOptionsForm(tool);

    if (tool.ui_mode === "organize_pdf" && state.files[0]) initOrganizeSurface(state.files[0]);
    else if (tool.ui_mode === "edit_pdf" && state.files[0]) initEditSurface(state.files[0]);
    else if (tool.ui_mode === "sign_pdf") initSignSurface();
    else if (tool.ui_mode === "forms_pdf" && state.files[0]) initFormsSurface(state.files[0]);
  }

  function renderOptionsForm(tool) {
    const form = $("#tool-options-form");
    if (!tool.options?.length) {
      form.innerHTML = "";
      return;
    }
    form.innerHTML = tool.options
      .map((opt) => {
        const id = `opt_${opt.name}`;
        const condAttr = opt.show_when ? ` data-show-when='${esc(JSON.stringify(opt.show_when))}'` : "";
        if (opt.type === "checkbox") {
          return `<label class="field-check"${condAttr}>
            <input type="checkbox" id="${id}" name="${esc(opt.name)}" ${opt.default ? "checked" : ""} />
            <span>${esc(opt.label)}</span>
          </label>`;
        }
        let control = "";
        if (opt.type === "select") {
          const optsHtml = (opt.choices || [])
            .map((c) => `<option value="${esc(c.value)}" ${String(c.value) === String(opt.default) ? "selected" : ""}>${esc(c.label)}</option>`)
            .join("");
          control = `<select id="${id}" name="${esc(opt.name)}" class="input">${optsHtml}</select>`;
        } else if (opt.type === "textarea") {
          control = `<textarea id="${id}" name="${esc(opt.name)}" class="input" placeholder="${esc(opt.placeholder)}">${esc(opt.default)}</textarea>`;
        } else {
          const attrs = [
            `type="${esc(opt.type || "text")}"`,
            `id="${id}"`,
            `name="${esc(opt.name)}"`,
            `class="input"`,
            `value="${esc(opt.default)}"`,
            opt.placeholder ? `placeholder="${esc(opt.placeholder)}"` : "",
            opt.min != null ? `min="${opt.min}"` : "",
            opt.max != null ? `max="${opt.max}"` : "",
            opt.step != null ? `step="${opt.step}"` : "",
          ].join(" ");
          control = `<input ${attrs} />`;
        }
        const help = opt.help_text ? `<div class="field-help">${esc(opt.help_text)}</div>` : "";
        return `<div class="field"${condAttr}><label for="${id}">${esc(opt.label)}</label>${control}${help}</div>`;
      })
      .join("");

    function syncConditionalFields() {
      const vals = {};
      form.querySelectorAll("input, select, textarea").forEach((el) => {
        if (!el.name) return;
        vals[el.name] = el.type === "checkbox" ? String(el.checked) : String(el.value);
      });
      form.querySelectorAll("[data-show-when]").forEach((node) => {
        try {
          const rules = JSON.parse(node.dataset.showWhen);
          const visible = Object.entries(rules).every(([k, allowed]) => allowed.includes(vals[k]));
          node.hidden = !visible;
        } catch (_e) {
          node.hidden = false;
        }
      });
    }

    form.addEventListener("change", syncConditionalFields);
    form.addEventListener("input", syncConditionalFields);
    syncConditionalFields();
  }

  /* ---- Visual Surfaces ---- */
  function initOrganizeSurface(file) {
    const el = $("#surface-organize");
    el.hidden = false;
    const total = Math.min(file.pages || 1, 48);
    state.organizePlan = Array.from({ length: total }, (_, i) => ({ page: i + 1, rotate: 0 }));

    function draw() {
      const planInput = $("#opt_page_plan");
      if (planInput) planInput.value = JSON.stringify(state.organizePlan);
      el.innerHTML =
        `<div class="field-help" style="margin-bottom:8px;">Reorder, rotate, or delete pages (${state.organizePlan.length} active):</div>` +
        `<div class="page-thumbs">` +
        state.organizePlan
          .map(
            (item, idx) => `<div class="page-thumb">
              <img src="/api/sessions/${state.sessionId}/files/${file.id}/pdf-page/${item.page}?dpi=72"
                   alt="Page ${item.page}" style="transform: rotate(${item.rotate}deg);" />
              <div class="page-thumb-label tabular">Page ${item.page}${item.rotate ? ` · ${item.rotate}°` : ""}</div>
              <div class="page-thumb-btns">
                <button type="button" class="icon-btn" data-org-move="${idx}" data-dir="-1" ${idx === 0 ? "disabled" : ""}>←</button>
                <button type="button" class="icon-btn" data-org-rot="${idx}">↻</button>
                <button type="button" class="icon-btn" data-org-del="${idx}">×</button>
                <button type="button" class="icon-btn" data-org-move="${idx}" data-dir="1" ${idx === state.organizePlan.length - 1 ? "disabled" : ""}>→</button>
              </div>
            </div>`
          )
          .join("") +
        `</div>`;

      el.querySelectorAll("[data-org-move]").forEach((b) =>
        b.addEventListener("click", () => {
          const i = Number(b.dataset.orgMove);
          const j = i + Number(b.dataset.dir);
          [state.organizePlan[i], state.organizePlan[j]] = [state.organizePlan[j], state.organizePlan[i]];
          draw();
        })
      );
      el.querySelectorAll("[data-org-rot]").forEach((b) =>
        b.addEventListener("click", () => {
          const i = Number(b.dataset.orgRot);
          state.organizePlan[i].rotate = (state.organizePlan[i].rotate + 90) % 360;
          draw();
        })
      );
      el.querySelectorAll("[data-org-del]").forEach((b) =>
        b.addEventListener("click", () => {
          if (state.organizePlan.length <= 1) return;
          state.organizePlan.splice(Number(b.dataset.orgDel), 1);
          draw();
        })
      );
    }
    draw();
  }

  function initEditSurface(file) {
    const el = $("#surface-edit");
    el.hidden = false;
    state.editAnnotations = [];
    state.editPage = 1;
    const total = file.pages || 1;

    function draw() {
      const pageItems = state.editAnnotations.filter((a) => a.page === state.editPage);
      el.innerHTML = `
        <div class="edit-toolbar">
          <select id="edit-kind" class="input input-sm" style="min-width:120px;">
            <option value="text">Add text</option>
            <option value="rect">Highlight box</option>
          </select>
          <input id="edit-text" class="input input-sm" type="text" value="Approved" placeholder="Text to place" />
          <input id="edit-color" class="input" type="color" value="#1C2738" title="Color" />
          <span class="muted tabular">Page ${state.editPage} / ${total}</span>
          <button type="button" class="icon-btn" id="edit-prev" ${state.editPage <= 1 ? "disabled" : ""}>Prev</button>
          <button type="button" class="icon-btn" id="edit-next" ${state.editPage >= total ? "disabled" : ""}>Next</button>
          <button type="button" class="icon-btn" id="edit-undo" ${!state.editAnnotations.length ? "disabled" : ""}>Undo (${state.editAnnotations.length})</button>
        </div>
        <div class="field-help" style="margin-bottom:8px;">Click anywhere on the page below to place your text or box.</div>
        <div class="edit-canvas-wrap" id="edit-stage">
          <img src="/api/sessions/${state.sessionId}/files/${file.id}/pdf-page/${state.editPage}?dpi=110" alt="PDF Page" />
          ${pageItems
            .map(
              (a) =>
                `<div class="edit-marker" style="left:${(a.x * 100).toFixed(1)}%; top:${(a.y * 100).toFixed(1)}%;">${esc(a.kind === "text" ? a.text : "Highlight")}</div>`
            )
            .join("")}
        </div>`;

      $("#edit-prev").addEventListener("click", () => { if (state.editPage > 1) { state.editPage--; draw(); } });
      $("#edit-next").addEventListener("click", () => { if (state.editPage < total) { state.editPage++; draw(); } });
      $("#edit-undo").addEventListener("click", () => { state.editAnnotations.pop(); draw(); });
      $("#edit-stage").addEventListener("click", (ev) => {
        const rect = ev.currentTarget.getBoundingClientRect();
        const x = (ev.clientX - rect.left) / rect.width;
        const y = (ev.clientY - rect.top) / rect.height;
        const kind = $("#edit-kind").value;
        state.editAnnotations.push({
          page: state.editPage,
          kind,
          text: $("#edit-text").value || "Note",
          color: $("#edit-color").value || "#1C2738",
          x,
          y,
          w: 0.22,
          h: 0.05,
          fill: kind === "rect",
          font_size: 13,
        });
        draw();
      });
    }
    draw();
  }

  function initSignSurface() {
    const el = $("#surface-sign");
    el.hidden = false;
    state.signatureDataUrl = "";
    el.innerHTML = `
      <div class="field-help" style="margin-bottom:8px;">Draw your signature below:</div>
      <canvas id="sig-pad" class="sig-canvas" width="440" height="150"></canvas>
      <div style="margin-top:8px;">
        <button type="button" class="btn btn-secondary btn-sm" id="sig-clear">Clear signature</button>
      </div>`;

    const canvas = $("#sig-pad");
    const ctx = canvas.getContext("2d");
    ctx.strokeStyle = "#1C2738";
    ctx.lineWidth = 2.4;
    ctx.lineCap = "round";
    let drawing = false;

    const getPos = (e) => {
      const r = canvas.getBoundingClientRect();
      const pt = e.touches ? e.touches[0] : e;
      return { x: ((pt.clientX - r.left) / r.width) * canvas.width, y: ((pt.clientY - r.top) / r.height) * canvas.height };
    };
    const start = (e) => { drawing = true; const p = getPos(e); ctx.beginPath(); ctx.moveTo(p.x, p.y); };
    const move = (e) => {
      if (!drawing) return;
      e.preventDefault();
      const p = getPos(e);
      ctx.lineTo(p.x, p.y);
      ctx.stroke();
      state.signatureDataUrl = canvas.toDataURL("image/png");
    };
    const end = () => { drawing = false; };

    canvas.addEventListener("mousedown", start);
    canvas.addEventListener("mousemove", move);
    window.addEventListener("mouseup", end);
    canvas.addEventListener("touchstart", start, { passive: false });
    canvas.addEventListener("touchmove", move, { passive: false });
    window.addEventListener("touchend", end);
    $("#sig-clear").addEventListener("click", () => {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      state.signatureDataUrl = "";
    });
  }

  async function initFormsSurface(file) {
    const el = $("#surface-forms");
    el.hidden = false;
    el.innerHTML = `<div class="muted">Inspecting form fields...</div>`;
    const res = await fetch(`/api/sessions/${state.sessionId}/files/${file.id}/pdf-forms`);
    if (!res.ok) {
      el.innerHTML = `<div class="muted">Could not read form fields (enter password if encrypted).</div>`;
      return;
    }
    const data = await res.json();
    const fields = data.fields || [];
    if (!fields.length) {
      el.innerHTML = `<div class="muted">No interactive AcroForm fields were detected in this PDF.</div>`;
      return;
    }
    el.innerHTML =
      `<div class="field-help" style="margin-bottom:8px;">Detected ${fields.length} form field(s):</div>` +
      `<div class="options-form">` +
      fields
        .map((f) => {
          if (f.type === "checkbox") {
            return `<label class="field-check"><input type="checkbox" data-pdf-field="${esc(f.name)}" ${f.value ? "checked" : ""}/> <span>${esc(f.label)} (p.${f.page})</span></label>`;
          }
          return `<div class="field"><label>${esc(f.label)} <span class="muted">(p.${f.page})</span></label><input type="text" class="input" data-pdf-field="${esc(f.name)}" value="${esc(f.value)}"/></div>`;
        })
        .join("") +
      `</div>`;
  }

  /* ---------------- Run Jobs, SSE Progress & Cancel ---------------- */
  function collectOptions() {
    const opts = {};
    $("#tool-options-form")
      .querySelectorAll("input, select, textarea")
      .forEach((el) => {
        if (!el.name) return;
        if (el.type === "checkbox") opts[el.name] = el.checked;
        else if (el.type === "number") opts[el.name] = el.value === "" ? "" : Number(el.value);
        else opts[el.name] = el.value;
      });

    const tool = state.tools.find((t) => t.id === state.selectedToolId);
    if (tool?.ui_mode === "organize_pdf") opts.page_plan = state.organizePlan;
    if (tool?.ui_mode === "edit_pdf") opts.annotations = state.editAnnotations;
    if (tool?.ui_mode === "sign_pdf") opts.signature_b64 = state.signatureDataUrl;
    if (tool?.ui_mode === "forms_pdf") {
      const vals = {};
      $("#surface-forms")
        .querySelectorAll("[data-pdf-field]")
        .forEach((inp) => {
          vals[inp.dataset.pdfField] = inp.type === "checkbox" ? inp.checked : inp.value;
        });
      opts.field_values = vals;
    }
    return opts;
  }

  $("#btn-run-tool").addEventListener("click", () => {
    if (!state.selectedToolId) return;
    startToolJob({
      tool_id: state.selectedToolId,
      session_id: state.sessionId,
      file_ids: state.files.map((f) => f.id),
      options: collectOptions(),
    });
  });

  async function startToolJob(payload) {
    state.lastRunPayload = payload;
    hideStatusPanels();
    showWorking(payload.tool_id);

    const res = await fetch("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: "Request failed" }));
      showError(err.detail || "Could not start job", "Check your inputs and try again.");
      return;
    }
    const job = await res.json();
    watchJobEvents(job.id);
  }

  async function runRecipeNow(recipeId) {
    if (!state.sessionId || !state.files.length) return;
    hideStatusPanels();
    showWorking("Running recipe...");
    const res = await fetch("/api/recipes/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ recipe_id: recipeId, session_id: state.sessionId, file_ids: state.files.map((f) => f.id) }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: "Recipe failed" }));
      showError(err.detail || "Could not run recipe", "");
      return;
    }
    const job = await res.json();
    watchJobEvents(job.id);
  }

  function watchJobEvents(jobId) {
    if (state.eventSource) state.eventSource.close();
    state.activeJobId = jobId;
    const es = new EventSource(`/api/jobs/${jobId}/events`);
    state.eventSource = es;

    es.onmessage = (ev) => {
      const job = JSON.parse(ev.data);
      if (job.status === "working" || job.status === "queued") {
        $("#working-title").textContent = job.tool_name || "Working...";
        $("#working-msg").textContent = job.message || "Processing...";
        $("#working-pct").textContent = `${job.progress || 0}%`;
        $("#progress-fill").style.width = `${job.progress || 0}%`;
      } else if (job.status === "done") {
        es.close();
        showDone(job);
      } else if (job.status === "cancelled") {
        es.close();
        hideStatusPanels();
      } else if (job.status === "error") {
        es.close();
        showError(job.error_message, job.error_fix, job.error_code);
      }
    };
    es.onerror = () => es.close();
  }

  $("#btn-cancel-job").addEventListener("click", async () => {
    if (!state.activeJobId) return;
    await fetch(`/api/jobs/${state.activeJobId}/cancel`, { method: "POST" });
    if (state.eventSource) state.eventSource.close();
    hideStatusPanels();
  });

  function hideStatusPanels() {
    $("#state-working").hidden = true;
    $("#state-done").hidden = true;
    $("#state-error").hidden = true;
    $("#error-password-box").hidden = true;
  }

  function showWorking(title) {
    $("#state-working").hidden = false;
    $("#working-title").textContent = title;
    $("#working-msg").textContent = "Starting...";
    $("#working-pct").textContent = "0%";
    $("#progress-fill").style.width = "4%";
  }

  function showDone(job) {
    hideStatusPanels();
    $("#state-done").hidden = false;
    $("#done-title").textContent = `${job.tool_name} completed`;
    $("#done-summary").textContent = job.summary || "";
    $("#size-before").textContent = job.input_size ? job.input_size_human : "—";
    $("#size-after").textContent = job.output_size ? job.output_size_human : "—";
    $("#done-filename").textContent = job.output_filename || "—";

    const deltaEl = $("#size-delta");
    deltaEl.classList.remove("is-saved");
    if (job.delta_pct !== null && job.delta_pct !== undefined) {
      const sign = job.delta_pct > 0 ? "+" : "";
      deltaEl.textContent = `${sign}${job.delta_pct}%`;
      if (job.delta_pct < 0) deltaEl.classList.add("is-saved");
    } else {
      deltaEl.textContent = "—";
    }

    state.lastCompletedJobId = job.id;
    const dlBtn = $("#btn-save-file");
    const contBtn = $("#btn-continue-output");
    if (job.download_url) {
      dlBtn.hidden = false;
      dlBtn.href = job.download_url;
      dlBtn.setAttribute("download", job.output_filename || "output");
      dlBtn.textContent = job.output_count > 1 ? `Save ZIP (${job.output_count} files)` : "Save file";
      contBtn.hidden = false;

      // Record in session recent outputs
      if (!state.recentOutputs.some((r) => r.id === job.id)) {
        state.recentOutputs.unshift({
          id: job.id,
          tool_name: job.tool_name,
          filename: job.output_filename,
          size_human: job.output_size_human,
          download_url: job.download_url,
        });
        if (state.recentOutputs.length > 12) state.recentOutputs.pop();
        renderRecentOutputs();
      }
    } else {
      dlBtn.hidden = true;
      contBtn.hidden = true;
    }

    const prev = $("#done-preview");
    prev.hidden = true;
    prev.innerHTML = "";
    if (job.preview_html) {
      prev.hidden = false;
      prev.innerHTML = job.preview_html;
    } else if (job.preview_text) {
      prev.hidden = false;
      prev.innerHTML = `<pre>${esc(job.preview_text)}</pre>`;
    } else if (job.preview_url && job.output_filename) {
      const ext = job.output_filename.split(".").pop().toLowerCase();
      if (["png", "jpg", "jpeg", "webp", "gif", "svg"].includes(ext)) {
        prev.hidden = false;
        prev.innerHTML = `<img src="${job.preview_url}" alt="Output preview" />`;
      } else if (ext === "pdf") {
        prev.hidden = false;
        prev.innerHTML = `
          <div class="pdf-preview-bar">
            <span class="muted">PDF preview ready</span>
            <button type="button" class="btn btn-secondary btn-sm" id="btn-toggle-pdf-preview">Hide preview</button>
          </div>
          <iframe class="pdf-preview-frame" id="pdf-preview-iframe" src="${job.preview_url}" title="PDF output preview"></iframe>`;
        $("#btn-toggle-pdf-preview").addEventListener("click", (ev) => {
          const frame = $("#pdf-preview-iframe");
          frame.hidden = !frame.hidden;
          ev.currentTarget.textContent = frame.hidden ? "Show preview" : "Hide preview";
        });
      }
    }
  }

  async function continueWithOutput(jobId) {
    if (!jobId) return;
    const res = await fetch(`/api/jobs/${jobId}/continue`, { method: "POST" });
    if (!res.ok) {
      showError("Output file is no longer available.", "Re-run the tool or upload a new file.");
      return;
    }
    const data = await res.json();
    state.sessionId = data.session_id;
    state.files = data.files || [];
    state.selectedToolId = null;
    hideStatusPanels();
    renderWorkspace();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  $("#btn-continue-output").addEventListener("click", () => continueWithOutput(state.lastCompletedJobId));

  function renderRecentOutputs() {
    const box = $("#recent-outputs-box");
    const list = $("#recent-outputs-list");
    if (!state.recentOutputs.length) {
      box.hidden = true;
      list.innerHTML = "";
      return;
    }
    box.hidden = false;
    list.innerHTML = state.recentOutputs
      .map(
        (item) => `<div class="file-row">
          <div class="file-row-top">
            <div class="file-main">
              <div class="file-name">${esc(item.filename)}</div>
              <div class="file-meta">
                <span class="meta-tag">${esc(item.tool_name)}</span>
                <span class="meta-tag tabular">${esc(item.size_human)}</span>
              </div>
            </div>
            <div class="file-row-actions">
              <button type="button" class="icon-btn" data-recent-use="${esc(item.id)}">Use as input</button>
              <a class="icon-btn" href="${esc(item.download_url)}" download="${esc(item.filename)}" style="text-decoration:none;">Save</a>
            </div>
          </div>
        </div>`
      )
      .join("");
    list.querySelectorAll("[data-recent-use]").forEach((btn) => {
      btn.addEventListener("click", () => continueWithOutput(btn.dataset.recentUse));
    });
  }

  $("#btn-clear-recent").addEventListener("click", () => {
    state.recentOutputs = [];
    renderRecentOutputs();
  });

  function showError(msg, fix, code) {
    hideStatusPanels();
    $("#state-error").hidden = false;
    $("#error-title").textContent = msg || "Something went wrong.";
    $("#error-fix").textContent = fix || "";
    const pwBox = $("#error-password-box");
    pwBox.hidden = code !== "password_required";
    if (code === "password_required") {
      $("#retry-password-input").value = "";
      $("#retry-password-input").focus();
    }
  }

  $("#btn-done-dismiss").addEventListener("click", hideStatusPanels);
  $("#btn-error-dismiss").addEventListener("click", hideStatusPanels);

  $("#btn-retry-password").addEventListener("click", () => {
    const pw = $("#retry-password-input").value;
    if (!pw || !state.lastRunPayload) return;
    startToolJob({
      ...state.lastRunPayload,
      options: { ...(state.lastRunPayload.options || {}), password: pw },
    });
  });

  /* ---------------- Recipes, Watch Folder, Catalog & Health Views ---------------- */
  function renderRecipesView() {
    const list = $("#recipes-list");
    list.innerHTML = state.recipes
      .map((r) => {
        const steps = (r.steps || []).map((s) => s.tool_id).join(" → ");
        const delBtn = !r.builtin
          ? `<button type="button" class="btn btn-ghost btn-sm" data-del-recipe="${esc(r.id)}">Delete</button>`
          : `<span class="row-badge">Built-in</span>`;
        return `<div class="list-row">
          <div>
            <div class="list-row-title">${esc(r.name)}</div>
            <div class="list-row-sub">${esc(r.description)} · <code>${esc(steps)}</code></div>
          </div>
          <div>${delBtn}</div>
        </div>`;
      })
      .join("");

    list.querySelectorAll("[data-del-recipe]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const res = await fetch(`/api/recipes/${btn.dataset.delRecipe}`, { method: "DELETE" });
        const data = await res.json();
        state.recipes = data.recipes || state.recipes;
        renderRecipesView();
        renderMatchingActions();
        populateWatchTargets();
      });
    });
  }

  function initRecipeStepBuilder() {
    const wrap = $("#recipe-steps-builder");
    function addRow() {
      const row = document.createElement("div");
      row.className = "step-row";
      const opts = state.tools
        .filter((t) => t.min_files >= 1)
        .map((t) => `<option value="${esc(t.id)}">${esc(t.name)}</option>`)
        .join("");
      row.innerHTML = `<select class="input">${opts}</select><button type="button" class="icon-btn">×</button>`;
      row.querySelector("button").addEventListener("click", () => row.remove());
      wrap.appendChild(row);
    }
    wrap.innerHTML = "";
    addRow();
    $("#btn-add-recipe-step").onclick = addRow;

    $("#recipe-create-form").onsubmit = async (e) => {
      e.preventDefault();
      const steps = Array.from(wrap.querySelectorAll("select")).map((s) => ({ tool_id: s.value, options: {} }));
      const exts = $("#recipe-exts").value.split(",").map((s) => s.trim().toLowerCase()).filter(Boolean);
      const res = await fetch("/api/recipes", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: $("#recipe-name").value,
          description: $("#recipe-desc").value,
          accepted_exts: exts.length ? exts : ["*"],
          steps,
        }),
      });
      if (res.ok) {
        const data = await res.json();
        state.recipes = data.recipes || state.recipes;
        $("#recipe-name").value = "";
        $("#recipe-desc").value = "";
        renderRecipesView();
        renderMatchingActions();
        populateWatchTargets();
      }
    };
  }

  function populateWatchTargets() {
    const mode = $("#watch-mode").value;
    const sel = $("#watch-target");
    if (mode === "recipe") {
      sel.innerHTML = state.recipes.map((r) => `<option value="${esc(r.id)}">${esc(r.name)}</option>`).join("");
    } else {
      sel.innerHTML = state.tools
        .filter((t) => t.ready && t.min_files === 1)
        .map((t) => `<option value="${esc(t.id)}">${esc(t.name)}</option>`)
        .join("");
    }
    if (state.watch.config?.target_id) sel.value = state.watch.config.target_id;
  }

  function renderWatchView() {
    const cfg = state.watch.config || {};
    $("#watch-folder-path").value = cfg.folder || "";
    $("#watch-mode").value = cfg.mode || "tool";
    populateWatchTargets();
    $("#watch-dot").hidden = !state.watch.active;
    $("#watch-status-text").textContent = state.watch.active ? `Watching ${cfg.folder}` : "Idle";
    const logs = state.watch.recent_log || [];
    $("#watch-log").textContent = logs.length
      ? logs.map((l) => `[${l.time}] (${l.level}) ${l.message}`).join("\n")
      : "No watch folder activity yet.";
  }

  $("#watch-mode").addEventListener("change", populateWatchTargets);

  $("#watch-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const res = await fetch("/api/watch/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        folder: $("#watch-folder-path").value.trim(),
        mode: $("#watch-mode").value,
        target_id: $("#watch-target").value,
        options: {},
      }),
    });
    if (res.ok) {
      state.watch = await res.json();
      renderWatchView();
    } else {
      const err = await res.json().catch(() => ({ detail: "Invalid folder path" }));
      $("#watch-status-text").textContent = err.detail;
    }
  });

  $("#btn-watch-stop").addEventListener("click", async () => {
    const res = await fetch("/api/watch/stop", { method: "POST" });
    if (res.ok) {
      state.watch = await res.json();
      renderWatchView();
    }
  });

  function renderCatalogView() {
    const q = ($("#catalog-search")?.value || "").trim().toLowerCase();
    const groups = {};
    state.tools.forEach((t) => {
      if (q && !t.name.toLowerCase().includes(q) && !t.description.toLowerCase().includes(q)) return;
      (groups[t.group] = groups[t.group] || []).push(t);
    });

    $("#catalog-list").innerHTML = GROUP_ORDER.filter((g) => groups[g]?.length)
      .map((g) => {
        const rows = groups[g]
          .map((t) => {
            const status = t.ready
              ? `<span class="status-ok">Ready</span>`
              : `<span class="status-missing">Needs setup</span>`;
            return `<div class="list-row">
              <div class="list-row-left">
                ${iconBadge(t.id, t.group, "md")}
                <div>
                  <div class="list-row-title">${esc(t.name)}</div>
                  <div class="list-row-sub">${esc(t.description)}</div>
                </div>
              </div>
              <div class="status-actions">
                ${status}
                <button type="button" class="btn btn-secondary btn-sm" data-open-tool="${esc(t.id)}">Use</button>
              </div>
            </div>`;
          })
          .join("");
        return `<div><div class="section-title">${esc(g)}</div><div class="row-list">${rows}</div></div>`;
      })
      .join("");

    $("#catalog-list")
      .querySelectorAll("[data-open-tool]")
      .forEach((b) => b.addEventListener("click", () => handleToolTileClick(b.dataset.openTool)));
  }

  $("#catalog-search").addEventListener("input", renderCatalogView);

  function renderHealthView() {
    const packsWrap = $("#health-packs");
    if (packsWrap) {
      const catOrder = ["Python Pack", "System CLI", "Optional Extra"];
      const byCat = {};
      (state.packs || []).forEach((p) => {
        (byCat[p.category] = byCat[p.category] || []).push(p);
      });

      packsWrap.innerHTML = catOrder
        .filter((cat) => byCat[cat]?.length)
        .map((cat) => {
          const rows = byCat[cat]
            .map((p) => {
              const checked = state.selectedPackIds.has(p.id) ? "checked" : "";
              const disabled = p.installed ? "disabled" : "";
              const badge = p.installed
                ? `<span class="status-ok">Installed</span>`
                : `<span class="row-badge tabular">${esc(p.size_hint)}</span>`;
              return `<div class="pack-row">
                <label class="pack-check-wrap">
                  <input type="checkbox" data-pack-id="${esc(p.id)}" ${checked} ${disabled} />
                  <div>
                    <div class="list-row-title">${esc(p.name)} <code style="margin-left:4px;">${esc(p.id)}</code></div>
                    <div class="list-row-sub">${esc(p.description)}</div>
                  </div>
                </label>
                <div class="pack-meta">${badge}</div>
              </div>`;
            })
            .join("");
          return `<div class="group-heading">${esc(cat)}s</div>${rows}`;
        })
        .join("");

      const syncPackBtn = () => {
        const count = state.selectedPackIds.size;
        const btn = $("#btn-install-packs");
        if (btn) {
          btn.disabled = count === 0;
          btn.textContent = count ? `Install ${count} selected pack${count > 1 ? "s" : ""}` : "Install selected packs";
        }
      };

      packsWrap.querySelectorAll("[data-pack-id]").forEach((cb) => {
        cb.addEventListener("change", () => {
          if (cb.checked) state.selectedPackIds.add(cb.dataset.packId);
          else state.selectedPackIds.delete(cb.dataset.packId);
          syncPackBtn();
        });
      });
      syncPackBtn();
    }

    const bins = Object.entries(state.capabilities.binaries || {});
    $("#health-binaries").innerHTML = bins
      .map(
        ([name, info]) => `<div class="list-row">
          <div>
            <div class="list-row-title">${esc(name)}</div>
            <div class="list-row-sub">${info.available ? esc(info.path) : `<code>${esc(info.install)}</code>`}</div>
          </div>
          <span class="${info.available ? "status-ok" : "status-missing"}">${info.available ? "Installed" : "Optional"}</span>
        </div>`
      )
      .join("");

    const pys = Object.entries(state.capabilities.python || {});
    $("#health-python").innerHTML = pys
      .map(
        ([name, info]) => `<div class="list-row">
          <div>
            <div class="list-row-title">${esc(name)}</div>
            <div class="list-row-sub">${info.available ? "Available in environment" : `<code>${esc(info.install)}</code>`}</div>
          </div>
          <span class="${info.available ? "status-ok" : "status-missing"}">${info.available ? "Installed" : "Optional"}</span>
        </div>`
      )
      .join("");
  }

  $("#btn-copy-setup-cmd")?.addEventListener("click", async () => {
    const ids = Array.from(state.selectedPackIds);
    const cmd = ids.length ? `python setup.py --packs ${ids.join(",")}` : "python setup.py";
    try {
      await navigator.clipboard.writeText(cmd);
      const btn = $("#btn-copy-setup-cmd");
      const prev = btn.textContent;
      btn.textContent = `Copied: ${cmd}`;
      setTimeout(() => { btn.textContent = prev; }, 2200);
    } catch (_e) {
      window.prompt("Run this setup command in your Morph folder:", cmd);
    }
  });

  $("#btn-install-packs")?.addEventListener("click", async () => {
    const ids = Array.from(state.selectedPackIds);
    if (!ids.length) return;
    const statusBox = $("#pack-install-status");
    statusBox.hidden = false;
    $("#pack-status-title").textContent = `Installing ${ids.join(", ")}...`;
    $("#pack-status-msg").textContent = "Starting installer...";
    $("#pack-status-pct").textContent = "5%";
    $("#pack-progress-fill").style.width = "5%";

    const res = await fetch("/api/packs/install", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pack_ids: ids }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: "Could not start pack installer" }));
      $("#pack-status-msg").textContent = err.detail;
      return;
    }
    const job = await res.json();
    state.activePackJobId = job.id;
    if (state.packEventSource) state.packEventSource.close();
    const es = new EventSource(`/api/jobs/${job.id}/events`);
    state.packEventSource = es;
    es.onmessage = async (ev) => {
      const j = JSON.parse(ev.data);
      $("#pack-status-msg").textContent = j.message || j.summary || j.error_message || "";
      $("#pack-status-pct").textContent = `${j.progress || 0}%`;
      $("#pack-progress-fill").style.width = `${j.progress || 0}%`;
      if (j.status === "done") {
        es.close();
        $("#pack-status-title").textContent = "Installation complete";
        $("#pack-status-msg").textContent = j.summary || "Tools refreshed.";
        state.selectedPackIds.clear();
        await bootstrap();
      } else if (j.status === "error") {
        es.close();
        $("#pack-status-title").textContent = "Installation issue";
        $("#pack-status-msg").textContent = `${j.error_message} ${j.error_fix || ""}`.trim();
      } else if (j.status === "cancelled") {
        es.close();
        statusBox.hidden = true;
      }
    };
  });

  $("#btn-cancel-pack")?.addEventListener("click", async () => {
    if (!state.activePackJobId) return;
    await fetch(`/api/jobs/${state.activePackJobId}/cancel`, { method: "POST" });
    if (state.packEventSource) state.packEventSource.close();
    $("#pack-install-status").hidden = true;
  });

  function formatBytes(bytes) {
    if (!bytes) return "0 B";
    const units = ["B", "KB", "MB", "GB"];
    let v = bytes;
    let u = 0;
    while (v >= 1024 && u < units.length - 1) { v /= 1024; u++; }
    return u === 0 ? `${v} B` : `${v < 10 ? v.toFixed(2) : v.toFixed(1)} ${units[u]}`;
  }

  bootstrap();
})();
