// Settings collects browser preferences and server-owned controls without duplicating them.
import "./theme.js";
import "./locale.js";
import { closeMenus } from "../components/popup-menu.js";
import { t } from "./i18n.js";

const tr = (key, values) => t("settings." + key, values);
const trigger = document.getElementById("theme-toggle");
const dialog = document.createElement("dialog");
dialog.id = "settings-dialog";
dialog.setAttribute("aria-labelledby", "settings-title");
const sections = [
  ["appearance", "aperture"],
  ["generation", "sparkle"],
  ["phone", "qr"],
  ["library", "image"],
  ["storage", "download"],
];
const icon = (name) =>
  `<svg class="icon" aria-hidden="true"><use href="#i-${name}"></use></svg>`;
dialog.innerHTML = `<header class="settings-header"><h2 id="settings-title">${tr("title")}</h2><button type="button" class="settings-close" aria-label="${tr("close")}">${icon("x")}</button></header>
<div class="settings-layout"><nav class="settings-nav" role="tablist" aria-label="${tr("sections")}">${sections.map(([id, glyph]) => `<button type="button" role="tab" id="settings-tab-${id}" aria-controls="settings-panel-${id}" aria-selected="false" data-section="${id}">${icon(glyph)}<span>${tr(id)}</span><span class="settings-nav-arrow">›</span></button>`).join("")}</nav>
<div class="settings-content">
<section role="tabpanel" id="settings-panel-appearance" aria-labelledby="settings-tab-appearance" hidden><div class="settings-section-heading"><span class="settings-scope">${tr("browser")}</span><h3>${tr("appearanceTitle")}</h3><p>${tr("appearanceNote")}</p></div><h4>${tr("theme")}</h4><div class="settings-theme-grid" role="radiogroup" aria-label="${tr("theme")}"></div><div class="settings-card"><div><h4>${tr("language")}</h4><p>${tr("languageNote")}</p></div><div class="settings-languages" role="radiogroup" aria-label="${tr("language")}"></div></div><div class="settings-card"><div><h4>${tr("newPage")}</h4><p>${tr("newPageNote")}</p></div><a href="/">${tr("newPageOpen")}</a></div></section>
<section role="tabpanel" id="settings-panel-generation" aria-labelledby="settings-tab-generation" hidden><div class="settings-section-heading"><span class="settings-scope shared">${tr("everyone")}</span><h3>${tr("generationTitle")}</h3><p>${tr("generationNote")}</p></div><div class="settings-card"><div><h4>${tr("memoryTitle")}</h4><p>${t("settings.memory.help")}</p></div><button type="button" id="require-memory-estimate-toggle" role="switch" aria-checked="true" aria-label="${t("settings.memory.require")}" class="settings-switch" disabled></button></div><div class="settings-card"><div><h4>${tr("release.title")}</h4><p id="release-memory-state" aria-live="polite"></p></div><button type="button" id="release-memory" class="btn" disabled>${tr("release.action")}</button></div></section>
<section role="tabpanel" id="settings-panel-library" aria-labelledby="settings-tab-library" hidden><div class="settings-section-heading"><span class="settings-scope">${tr("browser")}</span><h3>${tr("libraryTitle")}</h3><p>${tr("libraryNote")}</p></div><div id="settings-library-controls" class="settings-tools"></div></section>
<section role="tabpanel" id="settings-panel-storage" aria-labelledby="settings-tab-storage" hidden><div class="settings-section-heading"><span class="settings-scope shared">${tr("everyone")}</span><h3>${tr("storageTitle")}</h3><p>${tr("storageNote")}</p></div><div class="settings-storage-summary"><div><span>${tr("diskUsage")}</span><strong id="settings-storage-total">${tr("loading")}</strong></div><button type="button" id="settings-storage-refresh">${tr("refresh")}</button></div><div id="settings-storage-models"></div><label class="settings-runtime"><span>${tr("includeRuntime")}</span><input type="checkbox" role="switch" id="settings-include-runtime" class="settings-switch"></label><p class="settings-note">${tr("protectedNote")}</p><button type="button" class="settings-primary" id="settings-review" disabled>${tr("review")}</button><div id="settings-cleanup-preview" hidden><h4>${tr("reviewTitle")}</h4><div id="settings-cleanup-items"></div><p class="settings-note">${tr("reinstallNote")}</p><button type="button" class="settings-danger" id="settings-remove">${tr("remove")}</button><button type="button" id="settings-back">${tr("back")}</button></div></section>
<section role="tabpanel" id="settings-panel-phone" aria-labelledby="settings-tab-phone" hidden><div class="settings-section-heading"><span class="settings-scope shared">${tr("everyone")}</span><h3>${tr("phoneTitle")}</h3><p>${tr("phoneNote")}</p></div><p id="settings-phone-local">${t("connect.local")}</p><div class="settings-card" id="settings-phone-pair"><div><h4>${tr("phoneCode")}</h4><p>${tr("phoneCodeNote")}</p></div><button type="button" id="settings-phone-open">${tr("phoneOpen")}</button></div><div class="settings-card" id="settings-phone-app" hidden><div><h4><span class="settings-phone-app-dot" aria-hidden="true"></span>${tr("phoneAppTitle")}</h4><p id="settings-phone-app-state" aria-live="polite"></p></div><button type="button" id="settings-phone-app-options" class="btn">${tr("phoneAppOptions")}</button></div></section>
<p id="settings-status" role="status" aria-live="polite"></p><p id="settings-error" role="alert" hidden></p></div></div>
<footer class="settings-footer"><div id="settings-api"></div><button type="button" id="settings-done">${tr("done")}</button></footer>`;
document.body.append(dialog);
const find = (selector) => dialog.querySelector(selector);
const menu = document.getElementById("theme-menu");
const target = find("#settings-library-controls");
// Existing controls keep their IDs, saved values and event handlers.
for (const node of [...menu.children]) {
  if (node.matches("[data-theme]")) {
    node.setAttribute("role", "radio");
    node.tabIndex = node.getAttribute("aria-checked") === "true" ? 0 : -1;
    const name = node.textContent.trim();
    node.replaceChildren();
    const swatch = document.createElement("span");
    swatch.className = "settings-theme-preview";
    swatch.setAttribute("aria-hidden", "true");
    swatch.innerHTML = "<i></i><i></i><i></i><i></i>";
    const label = document.createElement("span");
    label.textContent = name;
    node.append(swatch, label);
    find(".settings-theme-grid").append(node);
  } else if (node.matches("[data-locale], #locale-automatic")) {
    node.setAttribute("role", "radio");
    node.tabIndex = node.getAttribute("aria-checked") === "true" ? 0 : -1;
    find(".settings-languages").append(node);
  } else if (node.id === "api-spec") {
    node.setAttribute("role", "button");
    find("#settings-api").append(node);
  } else if (
    node.matches(".menu-head") &&
    [t("page.keep.images"), t("page.gallery.file")].includes(node.textContent)
  ) {
    target.append(node);
  } else if (node.matches("button")) {
    // An on/off item reads as the same switch as every other on/off setting here.
    if (node.getAttribute("role") === "menuitemcheckbox") {
      node.setAttribute("role", "switch");
      const track = document.createElement("span");
      track.className = "settings-switch";
      track.setAttribute("aria-hidden", "true");
      node.append(track);
    } else node.setAttribute("role", "button");
    target.append(node);
  }
}
let section = "appearance",
  saving = false,
  revision = 0,
  inventory = null,
  plan = null,
  planSelection = null,
  storageRevision = 0;
const selected = new Set();
function notice(message, error = false) {
  find("#settings-status").textContent = error ? "" : message;
  find("#settings-error").textContent = error ? tr("requestError", {message}) : "";
  find("#settings-error").hidden = !error;
}
function selectSection(id, focus = false) {
  section = id;
  for (const [name] of sections) {
    const tab = find("#settings-tab-" + name);
    tab.setAttribute("aria-selected", String(name === id));
    tab.tabIndex = name === id ? 0 : -1;
    find("#settings-panel-" + name).hidden = name !== id;
  }
  try {
    sessionStorage.setItem("studio-settings-section", id);
  } catch (_) {}
  notice("");
  if (focus) find("#settings-tab-" + id).focus();
  if (id === "storage") refreshStorage();
}
async function json(path, body) {
  const response = await fetch(
    "/api/v1/" + path,
    body === undefined
      ? { cache: "no-store" }
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || response.statusText);
  return result;
}
const memory = find("#require-memory-estimate-toggle");
async function refreshMemory() {
  if (saving) return;
  const request = ++revision;
  try {
    const settings = await json("settings");
    if (request === revision) {
      memory.setAttribute(
        "aria-checked",
        String(settings.require_memory_estimate),
      );
      memory.disabled = false;
    }
  } catch (error) {
    if (request === revision) {
      memory.disabled = true;
      notice(error.message, true);
    }
  }
}
memory.addEventListener("click", async () => {
  if (saving) return;
  saving = true;
  revision++;
  memory.disabled = true;
  try {
    const settings = await json("settings", {
      require_memory_estimate: memory.getAttribute("aria-checked") !== "true",
    });
    memory.setAttribute(
      "aria-checked",
      String(settings.require_memory_estimate),
    );
    notice(tr("saved"));
  } catch (error) {
    notice(error.message, true);
  } finally {
    saving = false;
    memory.disabled = false;
  }
});
// The models the server holds in memory, by name. A release frees them for everyone using the
// server, so the card says what is loaded before the press and again after it.
const release = find("#release-memory");
const releaseState = find("#release-memory-state");
async function refreshResident() {
  try {
    const studio = await json("studio");
    const names = new Map();
    for (const workspace of ["image", "video", "voice", "music"]) {
      for (const backend of studio[workspace]?.backends || []) names.set(backend.id, backend.name);
    }
    // A kept prompt rewriter is listed under its backend's id with a ":rewriter" suffix.
    const named = (id) => {
      const [backend, part] = id.split(":");
      if (part === "rewriter" && names.has(backend)) return tr("release.rewriter", { name: names.get(backend) });
      return names.get(id) || id;
    };
    const resident = (studio.memory?.resident || []).map(named);
    releaseState.textContent = resident.length
      ? tr("release.loaded", {
          names: new Intl.ListFormat(document.documentElement.lang || undefined).format(resident),
        })
      : tr("release.none");
    release.disabled = !resident.length;
  } catch (error) {
    release.disabled = true;
    notice(error.message, true);
  }
}
release.addEventListener("click", async () => {
  release.disabled = true;
  try {
    const response = await fetch("/api/v1/memory/release", { method: "POST" });
    if (response.status === 409) {
      notice(tr("release.busy"), true);
    } else if (!response.ok) {
      const result = await response.json().catch(() => ({}));
      notice(result.error || response.statusText, true);
    } else {
      notice(tr("release.done"));
    }
  } catch (error) {
    notice(error.message, true);
  }
  await refreshResident();
});
// The Android app sets data-phone-app while it shows this page: "reachable" while the studio
// answers, "reconnecting" during an outage, "unreachable" once its recovery gives up. A browser sets neither the flag nor the bridge, so
// the card stays hidden there. Options opens the app's own connection sheet.
const phoneApp = find("#settings-phone-app");
const phoneAppState = find("#settings-phone-app-state");
const PHONE_APP_WORDS = {
  reachable: "phoneAppReachable",
  reconnecting: "phoneAppReconnecting",
  unreachable: "phoneAppUnreachable",
};
function showPhoneApp() {
  const words = PHONE_APP_WORDS[document.documentElement.dataset.phoneApp];
  phoneApp.hidden = !(words && window.PhoneBridge);
  if (words) phoneAppState.textContent = tr(words);
}
new MutationObserver(showPhoneApp).observe(document.documentElement, {
  attributes: true,
  attributeFilter: ["data-phone-app"],
});
showPhoneApp();
find("#settings-phone-app-options").addEventListener("click", () => window.PhoneBridge?.postMessage("connection"));

function open() {
  closeMenus();
  dialog.showModal();
  trigger.setAttribute("aria-expanded", "true");
  selectSection(section);
  refreshMemory();
  refreshResident();
  find(".settings-close").focus();
}
function close() {
  dialog.close();
}
trigger.addEventListener("click", open);
find(".settings-close").addEventListener("click", close);
find("#settings-done").addEventListener("click", close);
dialog.addEventListener("close", () => {
  trigger.setAttribute("aria-expanded", "false");
  try {
    sessionStorage.removeItem("studio-settings-section");
  } catch (_) {}
  trigger.focus();
});
dialog.addEventListener("click", (event) => {
  if (event.target === dialog) {
    const box = dialog.getBoundingClientRect();
    if (
      event.clientX < box.left ||
      event.clientX > box.right ||
      event.clientY < box.top ||
      event.clientY > box.bottom
    )
      close();
  }
});
for (const [id] of sections)
  find("#settings-tab-" + id).addEventListener("click", () =>
    selectSection(id),
  );
dialog.addEventListener("keydown", (event) => {
  const tab = event.target.closest("[role=tab]"),
    radio = event.target.closest("[role=radio]");
  if (!tab && !radio) return;
  if (
    ![
      "ArrowLeft",
      "ArrowRight",
      "ArrowUp",
      "ArrowDown",
      "Home",
      "End",
    ].includes(event.key)
  )
    return;
  event.preventDefault();
  const items = [
    ...(tab ? find(".settings-nav") : radio.parentElement).querySelectorAll(
      tab ? "[role=tab]" : "[role=radio]",
    ),
  ];
  const index = items.indexOf(tab || radio);
  const next =
    event.key === "Home"
      ? 0
      : event.key === "End"
        ? items.length - 1
        : (index +
            (["ArrowRight", "ArrowDown"].includes(event.key) ? 1 : -1) +
            items.length) %
          items.length;
  items[next].click();
  items[next].focus();
});
// Disk sizes count in GB of 1e9 bytes, as the download footer does. Memory alone reads GiB.
// Round before the unit is picked: 999,950,000 bytes rounds to 1,000.0 MB, which is 1 GB.
function bytes(value) {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let power = Math.min(units.length - 1, Math.max(0, Math.floor(Math.log10(value || 1) / 3)));
  if (power < units.length - 1 && Math.round((value / 1000 ** power) * 10) / 10 >= 1000) power++;
  return (
    new Intl.NumberFormat(document.documentElement.lang, {
      maximumFractionDigits: 1,
    }).format(value / 1000 ** power) +
    " " +
    units[power]
  );
}
function resetPlan() {
  storageRevision++;
  plan = null;
  planSelection = null;
  find("#settings-cleanup-preview").hidden = true;
  find("#settings-review").hidden = false;
  find("#settings-review").disabled = !selected.size;
}
// What a model's size is made of, folded under its row. A shared item names the other
// models that need it, because removing this model alone keeps that item on disk.
function storedFiles(model, assets) {
  const fold = document.createElement("details");
  fold.className = "settings-model-files";
  const summary = document.createElement("summary");
  summary.textContent = tr("storedItems", {count: assets.length});
  fold.append(summary);
  for (const asset of assets) {
    const item = document.createElement("div");
    item.className = "settings-model-file";
    const name = document.createElement("strong"),
      where = document.createElement("small"),
      size = document.createElement("span");
    name.textContent = asset.label;
    where.textContent = asset.location;
    size.className = "settings-model-size";
    size.textContent = bytes(asset.bytes);
    const copy = document.createElement("span");
    copy.append(name, where);
    const others = asset.models
      .filter((id) => id !== model.id)
      .map((id) => inventory.models.find((one) => one.id === id)?.name || id);
    if (others.length) {
      const shared = document.createElement("small");
      shared.textContent = tr("sharedWith", {models: others.join(", ")});
      copy.append(shared);
    }
    item.append(copy, size);
    fold.append(item);
  }
  return fold;
}
async function refreshStorage() {
  if (saving) return;
  find("#settings-storage-refresh").disabled = true;
  resetPlan();
  const request = storageRevision;
  try {
    const result = await json("model-storage");
    if (request !== storageRevision) return;
    inventory = result;
    selected.clear();
    resetPlan();
    find("#settings-storage-total").textContent = bytes(
      inventory.assets.reduce((sum, asset) => sum + asset.bytes, 0),
    );
    const list = find("#settings-storage-models");
    list.replaceChildren();
    const installed = inventory.models.filter((model) =>
      inventory.assets.some((asset) => asset.models.includes(model.id)),
    );
    if (!inventory.available || !installed.length) {
      const empty = document.createElement("p");
      empty.className = "settings-empty";
      empty.textContent = tr(inventory.available ? "noModels" : "stubStorage");
      list.append(empty);
    }
    for (const model of installed) {
      const assets = inventory.assets.filter((asset) =>
        asset.models.includes(model.id),
      );
      const row = document.createElement("label");
      row.className = "settings-model-row";
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.value = model.id;
      checkbox.addEventListener("change", () => {
        checkbox.checked ? selected.add(model.id) : selected.delete(model.id);
        resetPlan();
      });
      const copy = document.createElement("span"),
        title = document.createElement("strong"),
        detail = document.createElement("small");
      title.textContent = model.name;
      const workspace = tr("workspace." + model.workspace);
      detail.textContent = assets.some((asset) => asset.models.length > 1)
        ? tr("sharedWorkspace", {workspace, shared: tr("shared")})
        : workspace;
      copy.append(title, detail);
      const size = document.createElement("span");
      size.className = "settings-model-size";
      size.textContent = bytes(
        assets.reduce((sum, asset) => sum + asset.bytes, 0),
      );
      row.append(checkbox, copy, size);
      list.append(row, storedFiles(model, assets));
    }
  } catch (error) {
    notice(error.message, true);
  } finally {
    find("#settings-storage-refresh").disabled = false;
  }
}
find("#settings-storage-refresh").addEventListener("click", refreshStorage);
find("#settings-include-runtime").addEventListener("change", resetPlan);
find("#settings-back").addEventListener("click", resetPlan);
find("#settings-review").addEventListener("click", async () => {
  const button = find("#settings-review");
  button.disabled = true;
  notice("");
  const request = storageRevision;
  const selection = {
    models: [...selected],
    include_runtime: find("#settings-include-runtime").checked,
  };
  try {
    const result = await json("model-storage/plan", selection);
    if (request !== storageRevision) return;
    plan = result;
    planSelection = selection;
    const list = find("#settings-cleanup-items");
    list.replaceChildren();
    for (const [action, items] of [
      ["remove", plan.remove],
      ["retain", plan.retain],
    ])
      for (const asset of items) {
        const row = document.createElement("p");
        row.className = "settings-plan-row";
        const models = asset.models
            .map(
              (id) =>
                inventory.models.find((model) => model.id === id)?.name || id,
            )
            .join(", ");
        row.textContent = tr("planAsset", {
          action: tr(action === "remove" ? "willRemove" : "willRetain"),
          models, asset: asset.label, location: asset.location, size: bytes(asset.bytes),
        }) + (asset.reason ? " " + tr("planReason", {reason: tr("reason." + asset.reason)}) : "");
        list.append(row);
      }
    find("#settings-remove").textContent = tr("removeSized", {action: tr("remove"), size: bytes(plan.bytes)});
    find("#settings-remove").disabled = !plan.remove.length;
    find("#settings-cleanup-preview").hidden = false;
    button.hidden = true;
  } catch (error) {
    notice(error.message, true);
  } finally {
    button.disabled = false;
  }
});
find("#settings-remove").addEventListener("click", async () => {
  if (!plan || !planSelection || saving) return;
  saving = true;
  const selection = planSelection;
  for (const input of find("#settings-panel-storage").querySelectorAll(
    "input,button",
  ))
    input.disabled = true;
  const button = find("#settings-remove");
  button.disabled = true;
  try {
    await json("model-storage/remove", {
      ...selection,
      revision: plan.revision,
    });
    saving = false;
    await refreshStorage();
    notice(tr("removed"));
  } catch (error) {
    notice(error.message, true);
  } finally {
    saving = false;
    for (const input of find("#settings-panel-storage").querySelectorAll(
      "input,button",
    ))
      input.disabled = false;
    button.disabled = !plan?.remove.length;
    find("#settings-review").disabled = !selected.size;
  }
});
try {
  const restored = sessionStorage.getItem("studio-settings-section");
  if (sections.some(([id]) => id === restored)) {
    section = restored;
    open();
  }
} catch (_) {}
