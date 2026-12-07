(() => {
  "use strict";

  const PROFILE_ENDPOINT = "api/v1/favorites/profiles";
  const PREVIEW_ENDPOINT = "api/v1/favorites/profile-previews";
  const DRAFT_ENDPOINT = "api/v1/favorites/profile-drafts";
  const PROFILE_PROTOCOL = "sdsctl.favorites-profiles";
  const PREVIEW_PROTOCOL = "sdsctl.favorites-profile-preview";
  const MAX_PROFILES = 64;
  const MAX_NODES = 100000;
  const PROFILE_KEYS = Object.freeze([
    "compatibility",
    "created_at_ns",
    "document_count",
    "name",
    "profile_id",
    "revision",
    "revision_count",
    "snapshot_bytes",
    "snapshot_sha256",
    "updated_at_ns",
  ]);
  const PREVIEW_KEYS = Object.freeze([
    "absolute_expires_at",
    "created_at",
    "diagnostic_count",
    "dirty",
    "document_count",
    "error_count",
    "idle_expires_at",
    "mutation_count",
    "read_only",
    "record_count",
    "revision",
    "snapshot_bytes",
    "source_label",
    "source_revision",
    "undo_count",
    "workspace_id",
  ]);
  const NODE_KEYS = Object.freeze([
    "child_count",
    "kind",
    "name",
    "node_id",
    "operations",
    "parent_node_id",
  ]);
  const COMPATIBILITY = new Set(["sds100", "sds200", "shared"]);
  const NODE_KINDS = new Set([
    "favorites_list",
    "conventional_system",
    "trunk_system",
    "conventional_department",
    "trunk_department",
    "trunk_site",
    "conventional_channel",
    "trunk_channel",
  ]);
  const root = document.documentElement;
  const picker = document.querySelector("#favorites-profile-select");
  const compatibilityFilter = document.querySelector("#favorites-compatibility-filter");
  const refresh = document.querySelector("#favorites-profiles-refresh");
  const count = document.querySelector("#favorites-profile-count");
  const sourceState = document.querySelector("#favorites-source-state");
  const selectionState = document.querySelector("#favorites-selection-state");
  const selectionMessage = document.querySelector("#favorites-selection-message");
  const selectedName = document.querySelector("#favorites-selected-name");
  const selectedRevision = document.querySelector("#favorites-selected-revision");
  const hierarchy = document.querySelector("#favorites-hierarchy");
  const hierarchySearch = document.querySelector("#favorites-hierarchy-search");
  const hierarchyResults = document.querySelector("#favorites-hierarchy-results");
  const metrics = Object.freeze({
    compatibility: document.querySelector("#favorites-metric-compatibility"),
    documents: document.querySelector("#favorites-metric-documents"),
    revision: document.querySelector("#favorites-metric-revision"),
    storage: document.querySelector("#favorites-metric-storage"),
  });
  let profiles = Object.freeze([]);
  let visibleProfiles = [];
  let profilesLoading = false;
  let selectedProfileId = null;
  let selectionGeneration = 0;
  let pendingSelection = null;
  let previewInProgress = false;
  let hierarchyPreview = null;
  const editing = document.body?.dataset.profileEditing === "true";
  const edit = editing ? Object.fromEntries([
    "edit-tools", "open-draft", "undo-draft", "reload-draft", "edit-status",
    "rename-form", "rename-entry", "rename-name", "review-state", "review-summary",
    "review-before", "review-after", "review-help", "review-draft", "save-draft", "discard-draft",
  ].map(id => [id, document.getElementById(`favorites-${id}`)])) : null;
  let activeProfile = null;
  let draft = null;
  let renameNode = null;
  let review = null;
  let draftBusy = false;
  let draftUncertain = false;

  function exactKeys(value, keys) {
    return Object.keys(value).sort().join("\u0000") === keys.join("\u0000");
  }

  function positiveInteger(value) {
    return Number.isSafeInteger(value) && value > 0;
  }

  function nonnegativeInteger(value) {
    return Number.isSafeInteger(value) && value >= 0;
  }

  function nonnegativeTimestamp(value) {
    return Number.isInteger(value) && value >= 0;
  }

  function finiteNumber(value) {
    return typeof value === "number" && Number.isFinite(value) && value >= 0;
  }

  function opaqueIdentifier(value, minimum = 16) {
    return typeof value === "string"
      && value.length >= minimum
      && value.length <= 128
      && /^[A-Za-z0-9_-]+$/.test(value);
  }

  function decodeProfile(value) {
    if (value === null
        || typeof value !== "object"
        || Array.isArray(value)
        || !exactKeys(value, PROFILE_KEYS)) {
      throw new Error("invalid profile summary");
    }
    if (!opaqueIdentifier(value.profile_id, 24)
        || typeof value.name !== "string"
        || value.name.length < 1
        || value.name.length > 80
        || value.name.trim() !== value.name
        || !COMPATIBILITY.has(value.compatibility)
        || !positiveInteger(value.revision)
        || !positiveInteger(value.revision_count)
        || value.revision_count < value.revision
        || !nonnegativeInteger(value.document_count)
        || !nonnegativeInteger(value.snapshot_bytes)
        || typeof value.snapshot_sha256 !== "string"
        || !/^[0-9a-f]{64}$/.test(value.snapshot_sha256)
        || !nonnegativeTimestamp(value.created_at_ns)
        || !nonnegativeTimestamp(value.updated_at_ns)) {
      throw new Error("invalid profile summary");
    }
    return Object.freeze({...value});
  }

  function decodePreview(value, profile, readOnly = true) {
    if (value === null
        || typeof value !== "object"
        || Array.isArray(value)
        || !exactKeys(value, PREVIEW_KEYS)
        || !opaqueIdentifier(value.workspace_id, 24)
        || value.source_label !== profile.profile_id
        || value.source_revision !== profile.revision
        || value.read_only !== readOnly
        || (readOnly && (value.revision !== 0 || value.dirty !== false
          || value.undo_count !== 0 || value.mutation_count !== 0))
        || !nonnegativeInteger(value.revision)
        || typeof value.dirty !== "boolean"
        || !nonnegativeInteger(value.undo_count)
        || !nonnegativeInteger(value.mutation_count)
        || !nonnegativeInteger(value.document_count)
        || !nonnegativeInteger(value.record_count)
        || !nonnegativeInteger(value.snapshot_bytes)
        || !nonnegativeInteger(value.diagnostic_count)
        || !nonnegativeInteger(value.error_count)
        || !finiteNumber(value.created_at)
        || !finiteNumber(value.idle_expires_at)
        || !finiteNumber(value.absolute_expires_at)
        || value.idle_expires_at > value.absolute_expires_at) {
      throw new Error("invalid preview summary");
    }
    return Object.freeze({...value});
  }

  function decodeNode(value, editable = false) {
    if (value === null
        || typeof value !== "object"
        || Array.isArray(value)
        || !exactKeys(value, NODE_KEYS)
        || !opaqueIdentifier(value.node_id)
        || (value.parent_node_id !== null && !opaqueIdentifier(value.parent_node_id))
        || !NODE_KINDS.has(value.kind)
        || (value.name !== null
          && (typeof value.name !== "string" || value.name.length > 1024))
        || !nonnegativeInteger(value.child_count)
        || value.operations === null
        || typeof value.operations !== "object"
        || Array.isArray(value.operations)
        || Object.keys(value.operations).sort().join("\u0000")
          !== "delete\u0000duplicate\u0000rename"
        || typeof value.operations.rename !== "boolean"
        || (!editable && value.operations.rename)
        || value.operations.duplicate !== false
        || value.operations.delete !== false) {
      throw new Error("invalid preview node");
    }
    return Object.freeze({...value, operations: Object.freeze({...value.operations})});
  }

  function status(element, state, value) {
    if (element === null) return;
    element.dataset.state = state;
    element.textContent = value;
  }

  function text(element, value) {
    if (element !== null) element.textContent = value;
  }

  function formatBytes(value) {
    if (value < 1024) return `${value} B`;
    if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KiB`;
    return `${(value / (1024 * 1024)).toFixed(1)} MiB`;
  }

  function hierarchyMessage(message) {
    const item = document.createElement("li");
    item.setAttribute("aria-disabled", "true");
    const marker = document.createElement("span");
    marker.setAttribute("aria-hidden", "true");
    marker.textContent = "▹";
    item.append(marker, document.createTextNode(message));
    return item;
  }

  function resetHierarchy(message) {
    hierarchyPreview = null;
    if (hierarchySearch instanceof HTMLInputElement) {
      hierarchySearch.value = "";
      hierarchySearch.disabled = true;
    }
    text(hierarchyResults, "");
    hierarchy?.replaceChildren(hierarchyMessage(message));
  }

  function nodeDepth(node, byId) {
    let depth = 0;
    let parent = node.parent_node_id;
    const visited = new Set([node.node_id]);
    while (parent !== null) {
      if (visited.has(parent)) throw new Error("cyclic preview hierarchy");
      visited.add(parent);
      const parentNode = byId.get(parent);
      if (parentNode === undefined) throw new Error("orphan preview hierarchy");
      parent = parentNode.parent_node_id;
      depth += 1;
    }
    return Math.min(depth, 3);
  }

  function renderHierarchy(nodes) {
    if (!(hierarchy instanceof HTMLElement)) return;
    const byId = new Map();
    const parentIds = new Set();
    nodes.forEach((node) => {
      if (byId.has(node.node_id)) throw new Error("duplicate preview node");
      byId.set(node.node_id, node);
      if (node.parent_node_id !== null) parentIds.add(node.parent_node_id);
    });
    if (nodes.length === 0) {
      resetHierarchy("No hierarchy entries");
      return;
    }
    const collapsed = new Set();
    const content = document.createDocumentFragment();
    const rows = nodes.map((node) => {
      const item = document.createElement("li");
      item.dataset.previewNode = "true";
      item.dataset.depth = String(nodeDepth(node, byId));
      const label = node.name ?? node.kind.replaceAll("_", " ");
      const name = document.createElement("span");
      appendHierarchyLabel(name, label, "•");
      item.append(name);

      let disclosure = null;
      let caret = null;
      if (parentIds.has(node.node_id)) {
        disclosure = document.createElement("button");
        disclosure.type = "button";
        caret = appendHierarchyLabel(disclosure, label, "▾");
        disclosure.addEventListener("click", () => {
          if (!collapsed.delete(node.node_id)) collapsed.add(node.node_id);
          filterHierarchy();
        });
        item.append(disclosure);
      }
      if (draft !== null && node.operations.rename) {
        const rename = document.createElement("button");
        rename.type = "button";
        rename.className = "rename-entry";
        rename.textContent = "Rename";
        rename.setAttribute("aria-label", `Rename ${label}`);
        rename.addEventListener("click", () => {
          if (draftBusy || draftUncertain) return;
          renameNode = node;
          edit["rename-entry"].textContent = label;
          edit["rename-name"].value = node.name ?? "";
          syncDraftControls();
          edit["rename-name"].focus();
          edit["rename-name"].select();
        });
        item.append(rename);
      }
      content.append(item);
      return {node, item, name, disclosure, caret, searchableName: label.toLowerCase()};
    });
    const noMatches = hierarchyMessage("No matching names");
    content.append(noMatches);
    hierarchy.replaceChildren(content);
    hierarchyPreview = {byId, rows, collapsed, noMatches};
    if (hierarchySearch instanceof HTMLInputElement) hierarchySearch.disabled = false;
    filterHierarchy();
  }

  function appendHierarchyLabel(element, label, markerText) {
    element.className = "hierarchy-row";
    const marker = document.createElement("span");
    marker.className = "hierarchy-marker";
    marker.setAttribute("aria-hidden", "true");
    marker.textContent = markerText;
    const name = document.createElement("span");
    name.textContent = label;
    element.append(marker, name);
    return marker;
  }

  function hasCollapsedAncestor(node, byId, collapsed) {
    let parent = node.parent_node_id;
    while (parent !== null) {
      if (collapsed.has(parent)) return true;
      parent = byId.get(parent).parent_node_id;
    }
    return false;
  }

  function filterHierarchy() {
    if (hierarchyPreview === null) return;
    const {byId, rows, collapsed, noMatches} = hierarchyPreview;
    const query = hierarchySearch instanceof HTMLInputElement
      ? hierarchySearch.value.trim().toLowerCase()
      : "";
    const visible = new Set();
    let matches = 0;
    if (query) {
      for (const {node, searchableName} of rows) {
        if (!searchableName.includes(query)) continue;
        matches += 1;
        let id = node.node_id;
        while (id !== null && !visible.has(id)) {
          visible.add(id);
          id = byId.get(id).parent_node_id;
        }
      }
    }
    text(hierarchyResults, query ? `${matches} ${matches === 1 ? "match" : "matches"}` : "");
    noMatches.hidden = !query || matches > 0;
    for (const {node, item, name, disclosure, caret} of rows) {
      item.hidden = query
        ? !visible.has(node.node_id)
        : collapsed.size > 0 && hasCollapsedAncestor(node, byId, collapsed);
      if (disclosure !== null) {
        const expanded = !collapsed.has(node.node_id);
        disclosure.hidden = Boolean(query);
        name.hidden = !query;
        disclosure.setAttribute("aria-expanded", String(expanded));
        caret.textContent = expanded ? "▾" : "▸";
      }
    }
  }

  function renderSelection(profile) {
    activeProfile = null;
    syncDraftControls();
    root.dataset.workspaceState = "preview-loading";
    status(selectionState, "foundation", "Opening preview");
    text(selectedName, profile.name);
    text(selectedRevision, `Revision ${profile.revision}`);
    text(metrics.compatibility, profile.compatibility.toUpperCase());
    text(metrics.documents, String(profile.document_count));
    text(metrics.revision, `${profile.revision} of ${profile.revision_count}`);
    text(metrics.storage, formatBytes(profile.snapshot_bytes));
    text(selectionMessage, "Opening the exact current revision as a bounded read-only preview.");
    resetHierarchy("Loading path-free hierarchy…");
  }

  function renderPreview(profile, preview, nodes) {
    root.dataset.workspaceState = "preview-ready";
    status(selectionState, "clean", "Preview ready");
    text(selectedName, profile.name);
    text(selectedRevision, `Revision ${preview.source_revision}`);
    text(metrics.compatibility, profile.compatibility.toUpperCase());
    text(metrics.documents, String(preview.document_count));
    text(metrics.revision, `${preview.source_revision} of ${profile.revision_count}`);
    text(metrics.storage, formatBytes(preview.snapshot_bytes));
    text(
      sourceState,
      `${preview.record_count} path-free records are available in this read-only preview.`,
    );
    text(
      selectionMessage,
      editing
        ? "Select Edit profile to rename an entry and save a new profile revision."
        : "Exact revision loaded. This profile is available for preview.",
    );
    renderHierarchy(nodes);
    activeProfile = profile;
    syncDraftControls();
  }

  function renderEmpty(hasProfiles) {
    activeProfile = null;
    syncDraftControls();
    root.dataset.workspaceState = hasProfiles ? "profiles-no-match" : "profiles-empty";
    status(selectionState, "unavailable", hasProfiles ? "No matches" : "No profiles");
    selectionGeneration += 1;
    pendingSelection = null;
    selectedProfileId = null;
    text(selectedName, "No saved profile selected");
    text(selectedRevision, "Revision —");
    Object.values(metrics).forEach((element) => text(element, "—"));
    text(sourceState, hasProfiles
      ? "No saved profiles match this scanner model."
      : "No saved profiles are available on this server.");
    text(selectionMessage, hasProfiles
      ? "Choose a different scanner model or show all profiles."
      : "Create or import remains deliberately unavailable in this read-only slice.");
    resetHierarchy("No hierarchy available");
  }

  function renderFailure() {
    activeProfile = null;
    syncDraftControls();
    root.dataset.workspaceState = "profiles-unavailable";
    status(selectionState, "unavailable", "Unavailable");
    status(count, "unavailable", "—");
    text(sourceState, "Saved profiles are unavailable.");
    text(selectionMessage, "Select Refresh profiles to try again.");
    resetHierarchy("Hierarchy unavailable");
    if (picker instanceof HTMLSelectElement) {
      picker.replaceChildren();
      const option = document.createElement("option");
      option.textContent = "Profiles unavailable";
      picker.append(option);
      picker.disabled = true;
    }
  }

  function renderPreviewFailure(profile) {
    activeProfile = null;
    syncDraftControls();
    root.dataset.workspaceState = "preview-unavailable";
    status(selectionState, "unavailable", "Preview unavailable");
    text(selectedName, profile.name);
    text(selectedRevision, `Revision ${profile.revision}`);
    text(
      sourceState,
      "The selected revision could not be opened. Select Refresh profiles to retry.",
    );
    text(selectionMessage, "No Favorites hierarchy or source data was retained in this browser.");
    resetHierarchy("Preview unavailable");
  }

  function decodeEnvelope(payload, expectedKey, protocol) {
    if (payload === null
        || typeof payload !== "object"
        || Array.isArray(payload)
        || Object.keys(payload).sort().join("\u0000")
          !== `${expectedKey}\u0000protocol\u0000version`
        || payload.protocol !== protocol
        || payload.version !== 1) {
      throw new Error("invalid response envelope");
    }
    return payload[expectedKey];
  }

  async function openPreview(profile, generation) {
    try {
      const response = await fetch(PREVIEW_ENDPOINT, {
        method: "POST",
        cache: "no-store",
        credentials: "same-origin",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
          "X-SDSCTL-Favorites-Preview": "1",
        },
        body: JSON.stringify({
          profile_id: profile.profile_id,
          profile_revision: profile.revision,
        }),
      });
      if (response.status !== 201) throw new Error("preview request failed");
      const preview = decodePreview(
        decodeEnvelope(await response.json(), "preview", PREVIEW_PROTOCOL),
        profile,
      );
      if (generation !== selectionGeneration) return;
      const nodesResponse = await fetch(
        `${PREVIEW_ENDPOINT}/${preview.workspace_id}/revisions/${preview.revision}/nodes`,
        {
          cache: "no-store",
          credentials: "same-origin",
          headers: {Accept: "application/json"},
        },
      );
      if (!nodesResponse.ok) throw new Error("preview navigation failed");
      const payload = await nodesResponse.json();
      if (payload === null
          || typeof payload !== "object"
          || Array.isArray(payload)
          || Object.keys(payload).sort().join("\u0000")
            !== "nodes\u0000protocol\u0000revision\u0000version\u0000workspace_id"
          || payload.protocol !== PREVIEW_PROTOCOL
          || payload.version !== 1
          || payload.workspace_id !== preview.workspace_id
          || payload.revision !== preview.revision
          || !Array.isArray(payload.nodes)
          || payload.nodes.length > MAX_NODES) {
        throw new Error("invalid preview navigation");
      }
      const nodes = Object.freeze(payload.nodes.map(node => decodeNode(node)));
      if (generation === selectionGeneration) renderPreview(profile, preview, nodes);
    } catch {
      if (generation === selectionGeneration) renderPreviewFailure(profile);
    }
  }

  async function openPendingPreviews() {
    // Each creation replaces the owner's previous preview on the server.
    previewInProgress = true;
    try {
      while (pendingSelection !== null) {
        const {profile, generation} = pendingSelection;
        pendingSelection = null;
        await openPreview(profile, generation);
      }
    } finally {
      previewInProgress = false;
    }
  }

  function selectProfile(profile) {
    selectedProfileId = profile.profile_id;
    selectionGeneration += 1;
    pendingSelection = {profile, generation: selectionGeneration};
    renderSelection(profile);
    if (!previewInProgress) void openPendingPreviews();
  }

  function renderProfiles({refreshPreview = false} = {}) {
    const model = compatibilityFilter?.value || "all";
    visibleProfiles = model === "all"
      ? profiles
      : profiles.filter(({compatibility}) => compatibility === model || compatibility === "shared");
    text(count, String(visibleProfiles.length));
    if (compatibilityFilter instanceof HTMLSelectElement) {
      compatibilityFilter.disabled = profiles.length === 0;
    }
    if (!(picker instanceof HTMLSelectElement)) throw new Error("profile picker unavailable");
    picker.replaceChildren();
    if (visibleProfiles.length === 0) {
      const option = document.createElement("option");
      option.textContent = profiles.length === 0 ? "No saved profiles" : "No matching profiles";
      picker.append(option);
      picker.disabled = true;
      renderEmpty(profiles.length > 0);
      return;
    }
    visibleProfiles.forEach((profile, index) => {
      const option = document.createElement("option");
      option.value = String(index);
      option.textContent = `${profile.name} — ${profile.compatibility.toUpperCase()}`;
      picker.append(option);
    });
    const index = Math.max(
      0,
      visibleProfiles.findIndex((profile) => profile.profile_id === selectedProfileId),
    );
    picker.value = String(index);
    picker.disabled = false;
    const profile = visibleProfiles[index];
    if (refreshPreview || profile.profile_id !== selectedProfileId) {
      text(sourceState, "Select a saved server-side profile to open its exact read-only preview.");
      selectProfile(profile);
    }
  }

  async function loadProfiles() {
    if (profilesLoading || draft !== null || draftBusy) return;
    activeProfile = null;
    syncDraftControls();
    profilesLoading = true;
    selectionGeneration += 1;
    pendingSelection = null;
    profiles = Object.freeze([]);
    visibleProfiles = [];
    refresh?.setAttribute("aria-disabled", "true");
    if (picker instanceof HTMLSelectElement) picker.disabled = true;
    if (compatibilityFilter instanceof HTMLSelectElement) compatibilityFilter.disabled = true;
    root.dataset.workspaceState = "profiles-loading";
    status(count, "foundation", "—");
    status(selectionState, "foundation", "Loading profiles");
    text(selectedName, "Profile summary");
    text(selectedRevision, "Revision —");
    Object.values(metrics).forEach((element) => text(element, "—"));
    text(sourceState, "Loading saved profiles…");
    text(selectionMessage, "Looking for current profile revisions.");
    resetHierarchy("Waiting for profile preview");
    try {
      const response = await fetch(PROFILE_ENDPOINT, {
        cache: "no-store",
        credentials: "same-origin",
        headers: {Accept: "application/json"},
      });
      if (!response.ok) throw new Error("profile request failed");
      const values = decodeEnvelope(await response.json(), "profiles", PROFILE_PROTOCOL);
      if (!Array.isArray(values) || values.length > MAX_PROFILES) {
        throw new Error("invalid profile response");
      }
      profiles = Object.freeze(values.map(decodeProfile));
      renderProfiles({refreshPreview: true});
    } catch {
      renderFailure();
    } finally {
      profilesLoading = false;
      refresh?.setAttribute("aria-disabled", "false");
    }
  }

  function syncDraftControls() {
    if (edit === null) return;
    const hasDraft = draft !== null;
    const locked = draftBusy || hasDraft;
    edit["edit-tools"].hidden = false;
    edit["open-draft"].hidden = hasDraft;
    edit["open-draft"].disabled = locked || activeProfile === null;
    edit["undo-draft"].hidden = !draft?.dirty;
    edit["undo-draft"].disabled = draftBusy || draftUncertain;
    edit["reload-draft"].hidden = !hasDraft || !draftUncertain;
    edit["reload-draft"].disabled = draftBusy;
    edit["rename-form"].hidden = renameNode === null || draftUncertain;
    edit["rename-form"].querySelector("button").disabled = draftBusy;
    edit["review-draft"].hidden = !hasDraft || review?.confirmation_token != null;
    edit["review-draft"].disabled = draftBusy || draftUncertain || !draft?.dirty;
    edit["save-draft"].hidden = review?.confirmation_token == null;
    edit["save-draft"].disabled = draftBusy || draftUncertain;
    edit["discard-draft"].hidden = !hasDraft;
    edit["discard-draft"].disabled = draftBusy || draftUncertain;
    edit["review-summary"].hidden = review === null;
    text(edit["review-before"], review?.before ?? "—");
    text(edit["review-after"], review?.after ?? "—");
    status(edit["review-state"], review?.blocked ? "unavailable" : "foundation",
      review === null ? "Not reviewed" : review.blocked ? "Blocked" : "Ready to save");
    text(edit["review-help"], review?.blocked
      ? "This change could not be validated. Undo the rename or discard the draft."
      : "Saving adds a new server-side revision. Earlier revisions are kept.");
    if (locked) {
      picker.disabled = compatibilityFilter.disabled = true;
      refresh.setAttribute("aria-disabled", "true");
    } else if (!profilesLoading && activeProfile !== null) {
      picker.disabled = compatibilityFilter.disabled = false;
      refresh.setAttribute("aria-disabled", "false");
    }
  }

  async function requestDraft(action, body) {
    const target = draft === null ? DRAFT_ENDPOINT : `${DRAFT_ENDPOINT}/${draft.workspace_id}${action}`;
    const headers = {Accept: "application/json"};
    const options = {headers, cache: "no-store", credentials: "same-origin"};
    if (body !== undefined) {
      options.method = "POST";
      headers["Content-Type"] = "application/json";
      headers["X-SDSCTL-Favorites-Preview"] = "1";
      options.body = JSON.stringify(body);
    }
    const response = await fetch(target, options);
    if (!response.ok) {
      const error = new Error((await response.json()).detail || "Favorites request failed.");
      error.status = response.status;
      throw error;
    }
    return response.json();
  }

  function showDraft(payload) {
    const next = decodePreview(payload.draft, activeProfile, false);
    if (!Array.isArray(payload.nodes) || payload.nodes.length > MAX_NODES
        || (draft !== null && next.workspace_id !== draft.workspace_id)) {
      throw new Error("The draft response was invalid.");
    }
    const nodes = payload.nodes.map(node => decodeNode(node, true));
    draft = next;
    draftUncertain = false;
    renameNode = review = null;
    status(selectionState, "foundation", "Editing draft");
    text(sourceState, "The hierarchy shows the current draft.");
    text(selectionMessage, draft.dirty
      ? "Review your rename before saving or undo it to edit another entry."
      : "Choose Rename next to an entry in the hierarchy.");
    if (hierarchySearch.value) hierarchySearch.value = "";
    renderHierarchy(nodes);
  }

  function finishDraft(message) {
    draft = renameNode = review = null;
    draftUncertain = false;
    text(edit["edit-status"], message);
    activeProfile = null;
    draftBusy = false;
    return loadProfiles();
  }

  async function runDraft(action, focusAfter) {
    if (draftBusy) return;
    draftBusy = true;
    text(edit["edit-status"], "");
    syncDraftControls();
    try {
      await action();
      if (focusAfter) {
        draftBusy = false;
        syncDraftControls();
        focusAfter()?.focus();
      }
    } catch (error) {
      review = null;
      if (draft !== null && (error.status === 401 || error.status === 404)) {
        await finishDraft("The draft is unavailable. Refresh completed profiles to confirm the saved revision.");
      } else {
        // On an interrupted response, reload before retrying a mutation.
        draftUncertain = draft !== null && (draftUncertain
          || error.status === undefined || error.status >= 500);
        text(edit["edit-status"], error.message || "The draft request failed.");
      }
    } finally {
      draftBusy = false;
      syncDraftControls();
    }
  }

  if (edit !== null) {
    const listen = (id, action, focusAfter) =>
      edit[id].addEventListener("click", () => void runDraft(action, focusAfter));
    listen("open-draft", async () => {
      showDraft(await requestDraft("", {
        profile_id: activeProfile.profile_id, profile_revision: activeProfile.revision,
      }));
      hierarchy.querySelector(".rename-entry")?.focus();
    });
    listen("undo-draft", async () => {
      showDraft(await requestDraft("/undo", {revision: draft.revision}));
      text(edit["edit-status"], "Rename undone.");
      hierarchy.querySelector(".rename-entry")?.focus();
    });
    listen("reload-draft", async () => showDraft(await requestDraft("")));
    listen("review-draft", async () => {
      const result = (await requestDraft("/review", {revision: draft.revision})).review;
      if (result.workspace_id !== draft.workspace_id || result.revision !== draft.revision
          || typeof result.after !== "string"
          || (result.before !== null && typeof result.before !== "string")
          || typeof result.blocked !== "boolean"
          || (result.blocked ? result.confirmation_token !== null
            : !opaqueIdentifier(result.confirmation_token, 43))) {
        throw new Error("The review response was invalid.");
      }
      review = result;
    }, () => review?.blocked ? edit["undo-draft"] : edit["save-draft"]);
    listen("save-draft", async () => {
      const saved = await requestDraft("/save", {
        revision: draft.revision, confirmation_token: review.confirmation_token,
      });
      if (saved.profile_id !== activeProfile.profile_id || saved.revision !== activeProfile.revision + 1) {
        throw new Error("The save response was invalid.");
      }
      await finishDraft(`Saved revision ${saved.revision}.`);
    });
    listen("discard-draft", async () => {
      await requestDraft("/discard", {revision: draft.revision});
      await finishDraft("Draft discarded.");
    });
    edit["rename-form"].addEventListener("submit", (event) => {
      event.preventDefault();
      if (renameNode === null) return;
      void runDraft(async () => {
        showDraft(await requestDraft("/rename", {
          revision: draft.revision, node_id: renameNode.node_id, name: edit["rename-name"].value,
        }));
        text(edit["edit-status"], "Rename is ready to review.");
      }, () => edit["review-draft"]);
    });
    syncDraftControls();
  }

  if (picker instanceof HTMLSelectElement) {
    picker.addEventListener("change", () => {
      const index = Number(picker.value);
      if (Number.isSafeInteger(index) && index >= 0 && index < visibleProfiles.length) {
        selectProfile(visibleProfiles[index]);
      }
    });
  }

  compatibilityFilter?.addEventListener("change", () => renderProfiles());
  hierarchySearch?.addEventListener("input", filterHierarchy);
  refresh?.addEventListener("click", loadProfiles);
  void loadProfiles();
})();
