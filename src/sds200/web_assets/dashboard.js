"use strict";

const FALLBACK_REFRESH_INTERVAL_MS = 2000;
const RECONCILE_INTERVAL_MS = 30000;
const RECORDING_REFRESH_INTERVAL_MS = 1000;
const CONNECTION_HISTORY_LIMIT = 6;
const PCMU_HEADER_BYTES = 82;
const PCMU_MAX_FRAME_BYTES = 128 * 1024;
const PCMU_VERSION = 1;
const PCMU_KNOWN_FLAGS = 0x0f;
const PCMU_TIMESTAMP_BACKWARDS = 1 << 3;
const PCMU_EXPECTED_SEQUENCE = 1 << 1;
const PCMU_EXPECTED_TIMESTAMP = 1 << 2;
const MAX_GAP_SAMPLES = 8000;
const PCMU_SAMPLE_RATE = 8000;
const AUDIO_FALLBACK_BUFFER_CAPACITY_SAMPLES = 16000;
const AUDIO_FALLBACK_START_THRESHOLD_SAMPLES = 480;
const AUDIO_FALLBACK_SCRIPT_BUFFER_SIZE = 1024;
const WORKSPACE_PANE_STORAGE_KEY = "sdsctl.web.pane";
const RADIO_SCAN_FALLBACK_STORAGE_KEY = "sdsctl.web.scan-fallback";
const THEME_ROTATION_STORAGE_KEY = "sdsctl.web.theme-rotation.v1";
const THEME_ROTATION_MINUTES_MIN = 5;
const THEME_ROTATION_MINUTES_MAX = 1440;
const THEME_ROTATION_MINUTES_DEFAULT = 30;
const THEME_EFFECTS_STORAGE_KEY = "sdsctl.web.theme-effects.v1";
const THEME_EFFECTS_DEFAULT = "full";
const DISPLAY_AUDIO_AUTO_START_STORAGE_KEY = "sdsctl.web.display-audio-auto-start.v1";
const DISPLAY_AUDIO_AUTO_SUPPRESSION_KEY = "sdsctl.web.display-audio-auto-suppressed.v1";
const THEME_TELEMETRY_EVENT = "sdsctl:theme-telemetry";
const THEME_TELEMETRY_VERSION = 1;
const THEME_TELEMETRY_SMOOTHING = 0.38;
const THEME_RSSI_FLOOR_DBM = -120;
const THEME_RSSI_CEILING_DBM = -40;
const WATERFALL_AUTO_SWITCH_STORAGE_KEY = "sdsctl.web.waterfall-auto-switch";
const WATERFALL_AUTO_SWITCH_DELAY_MS = 750;
const WATERFALL_AUTO_RETURN_DELAY_MS = 1250;
const RECORDINGS_PAGE_SIZE = 3;
const WATERFALL_PROTOCOL = "sdsctl.waterfall";
const WATERFALL_VERSION = 1;
const WATERFALL_NDJSON_MEDIA_TYPE = "application/x-ndjson";
const WATERFALL_SSE_MEDIA_TYPE = "text/event-stream";
const WATERFALL_BIN_COUNT = 240;
const WATERFALL_MAX_LINE_CHARACTERS = 64 * 1024;
const WATERFALL_HISTORY_CAPACITY = 240;
const WATERFALL_HISTORY_DURATIONS_SECONDS = Object.freeze([15, 30, 60]);
const WATERFALL_RECONNECT_DELAY_MS = 2000;
const WEB_PROTOCOL = "sdsctl.web";
const WEB_VERSION = 1;
const FRONT_PANEL_VERSION = 1;
const FRONT_PANEL_CODES = Object.freeze([
  "M", "F", "L", "1", "2", "3", "4", "5", "6", "7", "8", "9", "0",
  ".", "E", ">", "<", "^", "V", "Q", "Y", "A", "B", "C", "Z", "T", "R",
]);
const WORKSPACE_PANES = Object.freeze([
  "scanner",
  "controls",
  "waterfall",
  "recordings",
  "home-assistant",
  "diagnostics",
]);
const RADIO_INSPECTION_VIEWS = Object.freeze([
  "auto",
  "hierarchy",
  "rf",
  "identity",
  "special",
]);
const RADIO_FIELD_GROUPS = Object.freeze([
  "hierarchy",
  "rf",
  "identity",
  "special",
]);

let currentSnapshot = {};
let currentDaemonHello = {};
let mimicDisplay = null;
let mimicPageSuspended = false;
const connectionHistoryState = new Map();
let lastObservedDaemonTransition = 0;
let eventSource = null;
let eventStreamRestartTimer = null;
let eventStreamConnected = false;
let lastEventSequence = null;
let daemonEventGeneration = 0;
let lastStatusInvalidation = 0;
let refreshInProgress = false;
let currentRecording = {};
let recordingStatusAvailable = false;
let recordingRefreshInProgress = false;
let recordingsRefreshInProgress = false;
let recordingMutationInProgress = false;
let scannerControlMutationInProgress = false;
let frontPanelInventoryIdentity = null;
let frontPanelInventoryReady = false;
let frontPanelInventoryInProgress = false;
let activeWorkspacePane = "scanner";
let waterfallAutoSwitchEnabled = false;
let waterfallAutoSwitchTimer = null;
let waterfallAutoReturnTimer = null;
let waterfallAutoActive = false;
let waterfallAutoSuppressed = false;
let waterfallAutoModeCurrent = false;
let radioScanFallback = "detail";
let radioInspectionView = "auto";
let currentScreenKind = "unknown";
let themeEffectsMode = THEME_EFFECTS_DEFAULT;
let themeTelemetryState = null;
let pendingThemeTelemetry = null;
let recordingEntries = [];
let recordingTotalEntries = 0;
let recordingPageIndex = 0;
let recordingInventorySignature = "";
let recordingPaginationFocusId = null;
let savedPlaybackGeneration = 0;
let homeAssistantIntegrationBusy = false;
let homeAssistantIntegrationStatus = {};
let homeAssistantBridgeKeyClearTimer = null;
let homeAssistantIntegrationArmedAction = null;
let homeAssistantAdvancedBusy = false;
let homeAssistantAdvancedStatus = {};
let homeAssistantAdvancedSecretTimer = null;
let homeAssistantAdvancedEnrollment = null;
let homeAssistantAdvancedArmedAction = null;

let waterfallGeneration = 0;
let waterfallAbortController = null;
let waterfallReader = null;
let waterfallReconnectTimer = null;
let waterfallConnected = false;
let waterfallPaused = false;
let waterfallLastSequence = null;
let waterfallLastFrameAt = null;
let waterfallFrameTimes = [];
let waterfallHistory = [];
let waterfallHistoryPolicyState = Object.freeze({
  mode: "frames",
  frames: WATERFALL_HISTORY_CAPACITY,
  seconds: null,
});
let waterfallLatestFrame = null;
let waterfallCheckpoint = {};
let waterfallQueueLoss = 0;
let waterfallOverflows = 0;
let waterfallTransitions = 0;
let waterfallPointerEnabled = false;
let waterfallPointerRatio = null;

let audioPlaybackGeneration = 0;
let audioPlaybackActive = false;
let audioAbortController = null;
const dashboardScriptUrl = document.currentScript?.src;
if (!dashboardScriptUrl) {
  throw new Error("Dashboard script URL is unavailable.");
}
const webRootUrl = new URL("../", dashboardScriptUrl);
const nativeAccessMode = document.documentElement.dataset.accessMode;
const displayOnly = nativeAccessMode === "display";
const displayAudioAllowed = !displayOnly ||
  document.documentElement.dataset.displayAudio === "enabled";
const managedDeviceEntry = displayOnly &&
  window.location.href === new URL("device-display", webRootUrl).href;
let authenticationRequired = false;
let nativeSessionTimer = null;
let nativeMenuController = null;

function requireNativeLogin() {
  if (!nativeAccessMode || authenticationRequired) return;
  authenticationRequired = true;
  const focusDisplaced = nativeMenuController?.invalidate() ?? false;
  stopNativeSessionActivity("Sign in to resume Waterfall. Last data is stale.");
  document.documentElement.dataset.sessionState = "login-required";
  if (managedDeviceEntry) {
    // The fixed server entry rechecks device authority and otherwise waits.
    // Never choose a manual/operator password page for a managed device.
    window.location.replace(webUrl("device-display"));
    return;
  }
  const banner = element("native-session-status");
  const link = document.createElement("a");
  link.href = webUrl(displayOnly ? "auth/display/login" : "auth/login");
  link.textContent = "Sign in again";
  banner.replaceChildren(
    document.createTextNode("Login required — updates stopped; displayed data is stale. "),
    link,
  );
  banner.hidden = false;
  if (focusDisplaced) link.focus();
  setOverallStatus("offline", "Login required", "Sign in again. Displayed data is stale.");
}

function stopNativeSessionActivity(waterfallStatus) {
  mimicDisplay?.stop();
  if (nativeSessionTimer !== null) window.clearTimeout(nativeSessionTimer);
  nativeSessionTimer = null;
  stopEventStream();
  clearConnectionHistory();
  renderDaemonStateChange({});
  stopWaterfallStream({status: waterfallStatus});
  stopAudioPlayback();
  stopSavedRecording();
  currentDaemonHello = {};
  clearFrontPanelInventory("Front-panel inventory is unavailable.");
  setScannerControls();
}

async function dashboardFetch(url, options) {
  if (authenticationRequired) throw new Error("Login required.");
  if (nativeAccessMode && (options?.method ?? "GET") === "GET" && !options?.signal) {
    // Finite native reads must not stall reconnection indefinitely. Streaming
    // consumers supply their own lifecycle-bound AbortController instead.
    options = {...options, signal: AbortSignal.timeout(5000)};
  }
  const response = await fetch(url, options);
  if (authenticationRequired) throw new Error("Login required.");
  if (nativeAccessMode && response.status === 401) requireNativeLogin();
  return response;
}

async function refreshManagedNativeSession() {
  if (!managedDeviceEntry || authenticationRequired) return;
  let delay = 5000;
  try {
    const response = await dashboardFetch(webUrl("auth/session"), {
      credentials: "same-origin", cache: "no-store", redirect: "error",
    });
    if (response.ok) {
      const session = await response.json();
      if (authenticationRequired) return;
      if (session.device_enrolled !== true || session.display_only !== true ||
          !Number.isFinite(session.remaining_seconds) || session.remaining_seconds <= 0) {
        requireNativeLogin();
        return;
      }
      delay = Math.max(1000, Math.min(225000, session.remaining_seconds * 750));
    }
  } catch { /* A finite transient read retries; it does not perform authentication. */ }
  if (!authenticationRequired) {
    nativeSessionTimer = window.setTimeout(refreshManagedNativeSession, delay);
  }
}

function connectManagedSignOut(logout) {
  if (!managedDeviceEntry) return;
  const quiesce = () => {
    if (authenticationRequired) return;
    authenticationRequired = true;
    nativeMenuController?.invalidate();
    stopNativeSessionActivity("Sign-out requested. Last data is stale.");
    document.documentElement.dataset.sessionState = "signing-out";
    setOverallStatus("offline", "Sign-out requested", "Updates stopped. Await the sign-out result; displayed data is stale.");
  };
  // The selected, hidden same-origin logout document has no physical form
  // submission. Its isolated receiver asks this document to stop background
  // reads before POST, so a revoked read cannot erase a pending drain reply.
  // This deliberately untrusted, payload-free hint controls UI ONLY. It cannot
  // authorize HTTP/native work, prove Stop or supply an acknowledgement.
  window.addEventListener("sdsctl-device-signout-intent", event => {
    if (event.target === window) quiesce();
  }, true);
  // Window capture precedes the extension's isolated-world document receiver,
  // which stops propagation while its single Stop owner handles the request.
  // This is UI intent only, never a pause, logout ACK or authorization signal.
  window.addEventListener("submit", event => {
    if (!event.isTrusted || event.target !== logout || authenticationRequired ||
        logout.method.toLowerCase() !== "post" || logout.action !== webUrl("auth/logout")) return;
    quiesce();
    // Leave the menu and document in place for complete/pending/unconfirmed
    // results. Do not prevent submission, send a POST, read cookies or retry.
  }, true);
}

async function initializeNativeSession() {
  let logout = null;
  let button = null;
  if (nativeAccessMode) {
    const banner = document.createElement("div");
    banner.id = "native-session-status";
    banner.className = "notice notice-error";
    banner.setAttribute("role", "alert");
    banner.setAttribute("aria-live", "assertive");
    banner.setAttribute("aria-atomic", "true");
    banner.hidden = true;
    logout = document.createElement("form");
    logout.method = "post";
    logout.action = webUrl("auth/logout");
    button = document.createElement("button");
    button.type = "submit";
    button.textContent = "Sign out";
    logout.append(button);
    element("main-content").prepend(banner);
  }
  nativeMenuController = initializeNativeMenu(logout, button);
  if (displayOnly) initializeDisplayNavigation(nativeMenuController);
  if (!nativeAccessMode) return;
  connectManagedSignOut(logout);
  try {
    const response = await dashboardFetch(webUrl("auth/session"), {
      credentials: "same-origin", cache: "no-store", redirect: "error",
    });
    if (!response.ok || authenticationRequired) return;
    const session = await response.json();
    if (authenticationRequired) return;
    if (session.device_enrolled === true) {
      button.textContent = "Sign out and pause automatic login";
    }
    if (Number.isFinite(session.remaining_seconds) && session.remaining_seconds > 0) {
      const managed = managedDeviceEntry && session.device_enrolled === true;
      nativeSessionTimer = window.setTimeout(
        managed ? refreshManagedNativeSession : requireNativeLogin,
        session.remaining_seconds * (managed ? 750 : 1000),
      );
    }
  } catch {
    // Status polling handles transient outages without attempting automatic login.
  }
}

function initializeNativeMenu(logout, logoutButton) {
  const make = (tag, text, className) => {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  };
  const header = document.querySelector(".site-header");
  const heading = document.querySelector(".brand h1");
  const headingRow = make("div", null, "native-menu-heading");
  heading.before(headingRow);
  const trigger = make("button");
  trigger.id = "native-menu-toggle";
  trigger.type = "button";
  trigger.setAttribute("aria-label", "Open dashboard menu");
  trigger.setAttribute("aria-haspopup", "dialog");
  trigger.setAttribute("aria-controls", "native-menu");
  trigger.setAttribute("aria-expanded", "false");
  const triggerLabel = make("span", "Menu", "native-menu-label");
  const triggerIcon = make("span", "☰", "native-menu-icon");
  triggerIcon.setAttribute("aria-hidden", "true");
  trigger.append(triggerLabel, triggerIcon);
  headingRow.append(trigger, heading);
  if (displayOnly) header.append(make("span", "Display-only", "native-access-label"));

  const dialog = make("dialog", null, "native-menu");
  dialog.id = "native-menu";
  dialog.tabIndex = -1;
  dialog.setAttribute("aria-labelledby", "native-menu-title");
  const menuHeader = make("div", null, "native-menu-header");
  const title = make("h2", "Menu");
  title.id = "native-menu-title";
  const closeButton = make("button", "Close");
  closeButton.type = "button";
  closeButton.setAttribute("aria-label", "Close dashboard menu");
  menuHeader.append(title, closeButton);
  const views = make("nav", null, "native-menu-views");
  views.setAttribute("aria-label", "Dashboard navigation");
  const favoritesEditorPath = document.documentElement.dataset.favoritesEditorPath;
  views.hidden = !favoritesEditorPath;
  if (favoritesEditorPath) {
    const favoritesEditor = make("a", "Favorites editor");
    favoritesEditor.href = webUrl(favoritesEditorPath);
    views.append(favoritesEditor);
  }
  const appearance = make("section", null, "native-menu-appearance");
  appearance.setAttribute("aria-label", "Appearance");
  appearance.append(make("h3", "Appearance"));
  const presentation = make("section", null, "native-menu-presentation");
  presentation.setAttribute("aria-label", "Scanner presentation");
  presentation.append(make("h3", "Scanner presentation"));
  presentation.hidden = true;
  const waterfall = make("section", null, "native-menu-waterfall");
  waterfall.setAttribute("aria-label", "Waterfall behavior");
  waterfall.append(make("h3", "Waterfall"));
  const waterfallFollowLabel = make("label", null, "native-menu-checkbox");
  const waterfallFollow = make("input");
  waterfallFollow.id = "waterfall-auto-switch";
  waterfallFollow.type = "checkbox";
  waterfallFollowLabel.append(
    waterfallFollow,
    document.createTextNode(" Follow scanner Waterfall mode"),
  );
  const waterfallFollowHelp = make(
    "p",
    "Automatically open Waterfall after the scanner reports that mode. A manual view change overrides automation until the scanner leaves Waterfall mode.",
    "native-menu-help",
  );
  waterfall.append(waterfallFollowLabel, waterfallFollowHelp);
  const audio = make("section", null, "native-menu-audio");
  audio.setAttribute("aria-label", "Live audio playback");
  audio.append(make("h3", "Live audio playback"));
  if (displayOnly && displayAudioAllowed) {
    const automaticAudioLabel = make("label", null, "native-menu-checkbox");
    const automaticAudio = make("input");
    automaticAudio.id = "display-audio-auto-start";
    automaticAudio.type = "checkbox";
    automaticAudioLabel.append(
      automaticAudio,
      document.createTextNode(" Start live audio automatically in this display profile"),
    );
    const automaticAudioHelp = make(
      "p",
      "Off by default. Requires an automatic-audio kiosk profile; Stop suppresses automatic playback for this browser session.",
      "native-menu-help",
    );
    audio.append(automaticAudioLabel, automaticAudioHelp);
  }
  const audioPlayback = element("audio-playback-controls");
  audioPlayback.before(document.createComment("native drawer audio playback position"));
  if (!displayAudioAllowed) {
    audio.hidden = true;
    audioPlayback.hidden = true;
    element("audio-play").disabled = true;
    element("audio-stop").disabled = true;
  } else {
    audio.append(audioPlayback);
  }
  const page = make("section", null, "native-menu-page");
  page.setAttribute("aria-label", "Page information");
  page.append(make("h3", "Page"));
  const details = make("section", null, "native-menu-status-details");
  details.setAttribute("aria-label", "Status details");
  details.append(make("h3", "Status details"));
  const session = make("section", null, "native-menu-session");
  let sessionSummary = null;
  if (logout !== null) {
    sessionSummary = make(
      "p",
      displayOnly && !displayAudioAllowed
        ? "Display-only session — scanner controls, audio and recordings are disabled."
        : displayOnly
          ? "Display-only session — browser audio playback is enabled; scanner controls and recordings are disabled."
          : "Operator session — scanner controls, audio and recordings are enabled.",
    );
    sessionSummary.id = "native-session-summary";
    sessionSummary.setAttribute("role", "status");
    session.append(make("h3", "Session"), sessionSummary, logout);
  }
  dialog.append(
    menuHeader,
    views,
    appearance,
    presentation,
    waterfall,
    audio,
    page,
    details,
  );
  if (logout !== null) dialog.append(session);
  document.body.append(dialog);

  for (const node of [
    document.querySelector(".theme-picker"),
    element("system-palette-picker"),
    element("lcars-v2-appearance-pickers"),
    element("theme-typography-pickers"),
    element("theme-artwork-picker"),
    element("theme-effects-controls"),
    element("matrix-rain-controls"),
  ]) {
    if (!(node instanceof HTMLElement)) throw new Error("Native appearance control is unavailable.");
    node.before(document.createComment("native drawer control position"));
    appearance.append(node);
  }

  const mimicToolbar = document.querySelector(".mimic-toolbar");
  if (mimicToolbar instanceof HTMLElement) {
    mimicToolbar.before(document.createComment("native drawer presentation position"));
    presentation.append(mimicToolbar);
    const syncPresentationVisibility = () => {
      presentation.hidden = mimicToolbar.hidden;
    };
    new MutationObserver(syncPresentationVisibility).observe(mimicToolbar, {
      attributes: true,
      attributeFilter: ["hidden"],
    });
    syncPresentationVisibility();
  }

  const pageIdentity = element("dashboard-page-identity");
  pageIdentity.before(document.createComment("native drawer page identity position"));
  page.append(pageIdentity);
  const statusDetails = element("dashboard-status-details");
  statusDetails.before(document.createComment("native drawer status details position"));
  details.append(statusDetails);

  const dashboardMessage = element("dashboard-message");
  document.querySelector(".header-actions").append(dashboardMessage);
  document.querySelector(".overview").hidden = true;

  let invalidated = false;
  let restoreFocusOnClose = false;
  let backdropPointerStartedOutside = false;
  const outsideDialog = event => {
    const rect = dialog.getBoundingClientRect();
    return event.clientX < rect.left || event.clientX > rect.right ||
      event.clientY < rect.top || event.clientY > rect.bottom;
  };
  const focusableControls = () => [...dialog.querySelectorAll(
    "a[href], button, input, select, textarea, summary, [tabindex]:not([tabindex='-1'])",
  )].filter(node => !node.disabled &&
    node.getClientRects().length > 0 &&
    node.closest("[hidden], [inert], [aria-hidden='true']") === null);
  const close = ({restoreFocus = true} = {}) => {
    restoreFocusOnClose = restoreFocus;
    trigger.setAttribute("aria-expanded", "false");
    if (dialog.open) dialog.close();
    else {
      if (restoreFocus && !invalidated && !authenticationRequired &&
          trigger.getClientRects().length > 0) trigger.focus();
      restoreFocusOnClose = false;
    }
  };
  const open = () => {
    if (dialog.open || invalidated || authenticationRequired) return;
    restoreFocusOnClose = false;
    dialog.showModal();
    trigger.setAttribute("aria-expanded", "true");
    (focusableControls()[0] ?? dialog).focus();
  };
  const invalidate = () => {
    if (invalidated) return false;
    const active = document.activeElement;
    const focusDisplaced = active === trigger || (active instanceof Node && dialog.contains(active));
    invalidated = true;
    trigger.disabled = true;
    if (logoutButton !== null) logoutButton.disabled = true;
    if (logout !== null) logout.hidden = true;
    if (sessionSummary !== null) {
      sessionSummary.textContent = "Session ended — sign in again to resume updates.";
    }
    close({restoreFocus: false});
    return focusDisplaced;
  };

  trigger.addEventListener("click", () => {
    if (dialog.open) close();
    else open();
  });
  closeButton.addEventListener("click", () => close());
  dialog.addEventListener("cancel", event => {
    event.preventDefault();
    close();
  });
  dialog.addEventListener("close", () => {
    trigger.setAttribute("aria-expanded", "false");
    if (restoreFocusOnClose && !invalidated && !authenticationRequired &&
        trigger.getClientRects().length > 0) trigger.focus();
    restoreFocusOnClose = false;
  });
  dialog.addEventListener("keydown", event => {
    if (event.key !== "Tab") return;
    const controls = focusableControls();
    if (controls.length === 0) {
      event.preventDefault();
      dialog.focus();
      return;
    }
    const first = controls[0];
    const last = controls.at(-1);
    if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog)) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && (document.activeElement === last || document.activeElement === dialog)) {
      event.preventDefault();
      first.focus();
    }
  });
  // The window resize event can precede the dialog's new layout.
  function keepMenuFocusVisible() {
    const focused = document.activeElement;
    if (!dialog.open || !(focused instanceof HTMLElement) ||
        focused === dialog || !dialog.contains(focused)) return;

    const style = window.getComputedStyle(focused);
    const outline = style.outlineStyle === "none" ? 0 : Math.max(
      0, Number.parseFloat(style.outlineWidth) + Number.parseFloat(style.outlineOffset),
    );
    const viewportTop = dialog.getBoundingClientRect().top + dialog.clientTop;
    const bounds = focused.getBoundingClientRect();
    const top = bounds.top - outline - viewportTop;
    const bottom = bounds.bottom + outline - (viewportTop + dialog.clientHeight);
    if (top < 0 || bottom > 0) {
      dialog.scrollTop += top < 0 ? Math.floor(top) : Math.ceil(Math.min(top, bottom));
    }
  }

  if (typeof ResizeObserver === "function") {
    new ResizeObserver(keepMenuFocusVisible).observe(dialog);
  } else {
    window.addEventListener("resize", () => {
      window.requestAnimationFrame(() => {
        window.requestAnimationFrame(keepMenuFocusVisible);
      });
    });
  }
  dialog.addEventListener("pointerdown", event => {
    backdropPointerStartedOutside = event.target === dialog && outsideDialog(event);
  });
  dialog.addEventListener("pointercancel", () => { backdropPointerStartedOutside = false; });
  dialog.addEventListener("click", event => {
    const dismiss = backdropPointerStartedOutside && event.target === dialog && outsideDialog(event);
    backdropPointerStartedOutside = false;
    if (dismiss) close();
  });

  return {
    dialog,
    trigger,
    views,
    appearance,
    presentation,
    waterfall,
    audio,
    page,
    details,
    sessionSummary,
    open,
    close,
    invalidate,
  };
}

function syncDisplayNavigation() {
  const labels = {scanner: "Scanner", waterfall: "Waterfall", diagnostics: "Diagnostics"};
  const title = document.getElementById("native-view-title");
  if (title) title.textContent = labels[activeWorkspacePane] ?? "Scanner";
  for (const button of document.querySelectorAll("[data-kiosk-pane]")) {
    if (button.dataset.kioskPane === activeWorkspacePane) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
}

function initializeDisplayNavigation(menu) {
  // Presentation only: reuse the authorized pane switcher and existing controls.
  // No credential, request, or scanner-control capability is added here.
  const make = (tag, text, className) => {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  };
  const {views, close, trigger} = menu;
  for (const [pane, label] of Object.entries({scanner: "Scanner", waterfall: "Waterfall", diagnostics: "Diagnostics"})) {
    const button = make("button", label);
    button.type = "button";
    button.dataset.kioskPane = pane;
    button.addEventListener("click", () => {
      activateWorkspacePane(pane);
      close({restoreFocus: false});
      element("native-view-title").focus();
    });
    views.append(button);
  }

  const viewTitle = make("h2", "Scanner", "native-view-title");
  viewTitle.id = "native-view-title";
  viewTitle.tabIndex = -1;
  document.querySelector(".workspace-tabs").after(viewTitle);

  // Remember exact original positions: resizing restores desktop DOM order,
  // IDs, listeners, field inspection and current stream state.
  const relocations = [];
  const relocate = (node, destination) => {
    const anchor = document.createComment("native compact control position");
    node.before(anchor);
    relocations.push({node, destination, anchor});
  };
  const details = (parent, id, selectors) => {
    const disclosure = make("details", null, "native-details");
    disclosure.id = id;
    disclosure.append(make("summary", "Details"));
    const content = make("div", null, "native-details-content");
    disclosure.append(content);
    for (const selector of selectors) relocate(parent.querySelector(selector), content);
    parent.append(disclosure);
    return disclosure;
  };
  const scanner = element("radio-activity-panel");
  const scannerDetails = details(scanner, "native-scanner-details", [".radio-view-controls", ".radio-summary", ".radio-field-groups"]);
  const waterfall = element("waterfall-panel");
  const waterfallDetails = details(waterfall, "native-waterfall-details", [".waterfall-telemetry", ".waterfall-disclaimer", ".waterfall-raw"]);

  // Mirror only already-rendered text, with no extra polling or duplicate IDs.
  const summary = (id, fields) => {
    const list = make("dl", null, "native-summary");
    list.id = id;
    const observer = new MutationObserver(() => {
      for (const {source, value} of copies) value.textContent = source.textContent;
    });
    const copies = fields.map(([label, sourceId]) => {
      const source = element(sourceId);
      const value = make("dd", source.textContent);
      const row = make("div");
      row.append(make("dt", label), value);
      list.append(row);
      observer.observe(source, {childList: true, characterData: true, subtree: true});
      return {source, value};
    });
    return list;
  };
  scannerDetails.before(summary("native-scanner-summary", [["Frequency", "radio-frequency"], ["Modulation", "radio-modulation"], ["Signal", "radio-signal"], ["RSSI", "radio-rssi"]]));
  waterfallDetails.before(summary("native-waterfall-summary", [["Lower", "waterfall-frequency-lower"], ["Center", "waterfall-frequency-center"], ["Upper", "waterfall-frequency-upper"], ["Frame rate", "waterfall-frame-rate"]]));
  const compact = window.matchMedia("(max-width: 60rem) and (max-height: 40rem)");
  const update = () => {
    const focused = document.activeElement;
    close({restoreFocus: false});
    document.documentElement.dataset.kioskCompact = String(compact.matches);
    views.hidden = !compact.matches;
    for (const {node, destination, anchor} of relocations) {
      if (compact.matches) destination.append(node);
      else anchor.after(node);
    }
    if (focused instanceof HTMLElement && focused !== document.body && focused.getClientRects().length === 0) trigger.focus();
    syncDisplayNavigation();
  };
  compact.addEventListener("change", update);
  update();
}

function webUrl(path) {
  return new URL(path, webRootUrl).toString();
}

let audioReader = null;
let audioContext = null;
let audioWorkletNode = null;
let audioScriptProcessor = null;
let audioLastStreamSequence = null;
let audioLastPacketsDropped = null;
let audioLastPayloadBytesDropped = null;
let audioLastOverflows = null;
let audioPacketsReceived = 0;
let audioRtpMissingPackets = 0;
let audioLastTelemetryUpdate = 0;

function element(id) {
  const node = document.getElementById(id);
  if (node === null) {
    throw new Error(`Dashboard element not found: ${id}`);
  }
  return node;
}

function readStoredValue(key) {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function writeStoredValue(key, value) {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Storage may be unavailable in privacy modes or embedded WebViews.
  }
}

function readSessionValue(key) {
  try {
    return window.sessionStorage.getItem(key);
  } catch {
    return null;
  }
}

function writeSessionValue(key, value) {
  try {
    if (value === null) window.sessionStorage.removeItem(key);
    else window.sessionStorage.setItem(key, value);
  } catch {
    // Session storage may be unavailable in privacy modes or embedded WebViews.
  }
}

function normalizedWorkspacePane(value) {
  const candidate = value === "audio" ? "diagnostics" : value;
  return typeof candidate === "string" &&
    (!displayOnly || ["scanner", "waterfall", "diagnostics"].includes(candidate)) &&
    WORKSPACE_PANES.includes(candidate) &&
    document.getElementById(`pane-tab-${candidate}`) !== null
    ? candidate
    : "scanner";
}

function reconcileMimicDisplay() {
  mimicDisplay?.context({
    available: Array.isArray(currentDaemonHello.operations) && currentDaemonHello.operations.includes("display.frame"),
    active: activeWorkspacePane === "scanner" && !mimicPageSuspended,
    stopped: authenticationRequired,
  });
}

function clearAutomaticWaterfallTimer(name) {
  const timer = name === "switch"
    ? waterfallAutoSwitchTimer
    : waterfallAutoReturnTimer;
  if (timer !== null) window.clearTimeout(timer);
  if (name === "switch") waterfallAutoSwitchTimer = null;
  else waterfallAutoReturnTimer = null;
}

function activateWorkspacePane(
  value,
  {focus = false, persist = true, reason = "manual"} = {},
) {
  const pane = normalizedWorkspacePane(value);
  if (reason === "manual") {
    clearAutomaticWaterfallTimer("switch");
    clearAutomaticWaterfallTimer("return");
    if (currentScreenKind === "waterfall") waterfallAutoSuppressed = true;
    waterfallAutoActive = false;
  }
  activeWorkspacePane = pane;

  for (const tab of document.querySelectorAll("[data-workspace-tab]")) {
    const selected = tab.dataset.workspaceTab === pane;
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
  }
  for (const panel of document.querySelectorAll(
    ".workspace-pane[data-workspace-pane]",
  )) {
    panel.hidden = panel.dataset.workspacePane !== pane;
  }

  document.documentElement.dataset.workspacePane = pane;
  syncDisplayNavigation();
  if (persist) {
    writeStoredValue(WORKSPACE_PANE_STORAGE_KEY, pane);
  }
  if (focus) {
    element(`pane-tab-${pane}`).focus();
  }
  reconcileWaterfallDemand();
  reconcileMimicDisplay();
  if (pane === "diagnostics") {
    void refreshConnectedClients();
  }
}

function automaticWaterfallEnabledByDefault() {
  return displayOnly;
}

function storedAutomaticWaterfallPreference() {
  const stored = readStoredValue(WATERFALL_AUTO_SWITCH_STORAGE_KEY);
  if (stored === null) return automaticWaterfallEnabledByDefault();
  return stored === "enabled";
}

function automaticWaterfallModeIsCurrent() {
  return waterfallAutoModeCurrent && !authenticationRequired && !document.hidden;
}

function updateAutomaticWaterfallMode(snapshot) {
  waterfallAutoModeCurrent = snapshot?.scanner_connected === true &&
    snapshot.psi_active === true;
  reconcileAutomaticWaterfallSwitch();
}

function reconcileAutomaticWaterfallSwitch() {
  if (!waterfallAutoSwitchEnabled) {
    clearAutomaticWaterfallTimer("switch");
    clearAutomaticWaterfallTimer("return");
    waterfallAutoActive = false;
    waterfallAutoSuppressed = false;
    return;
  }

  // An unavailable scanner can still have useful last-known display values.
  // Only a current scanner report can change the pane automatically.
  if (!automaticWaterfallModeIsCurrent()) {
    clearAutomaticWaterfallTimer("switch");
    clearAutomaticWaterfallTimer("return");
    return;
  }

  const detected = currentScreenKind === "waterfall";
  clearAutomaticWaterfallTimer(detected ? "return" : "switch");

  if (!detected) {
    waterfallAutoSuppressed = false;
    if (waterfallAutoActive && activeWorkspacePane === "waterfall") {
      if (waterfallAutoReturnTimer === null) {
        waterfallAutoReturnTimer = window.setTimeout(() => {
          waterfallAutoReturnTimer = null;
          if (
            automaticWaterfallModeIsCurrent() &&
            currentScreenKind !== "waterfall" &&
            waterfallAutoActive &&
            activeWorkspacePane === "waterfall"
          ) {
            waterfallAutoActive = false;
            activateWorkspacePane("scanner", {
              persist: false,
              reason: "waterfall-auto",
            });
          }
        }, WATERFALL_AUTO_RETURN_DELAY_MS);
      }
    } else {
      waterfallAutoActive = false;
    }
    return;
  }

  if (
    waterfallAutoSuppressed ||
    waterfallAutoActive ||
    activeWorkspacePane !== "scanner" ||
    waterfallAutoSwitchTimer !== null
  ) {
    return;
  }
  waterfallAutoSwitchTimer = window.setTimeout(() => {
    waterfallAutoSwitchTimer = null;
    if (
      automaticWaterfallModeIsCurrent() &&
      waterfallAutoSwitchEnabled &&
      !waterfallAutoSuppressed &&
      currentScreenKind === "waterfall" &&
      activeWorkspacePane === "scanner"
    ) {
      waterfallAutoActive = true;
      activateWorkspacePane("waterfall", {
        persist: false,
        reason: "waterfall-auto",
      });
    }
  }, WATERFALL_AUTO_SWITCH_DELAY_MS);
}

function initializeAutomaticWaterfallSwitch() {
  const control = element("waterfall-auto-switch");
  waterfallAutoSwitchEnabled = storedAutomaticWaterfallPreference();
  control.checked = waterfallAutoSwitchEnabled;
  control.addEventListener("change", () => {
    waterfallAutoSwitchEnabled = control.checked;
    writeStoredValue(
      WATERFALL_AUTO_SWITCH_STORAGE_KEY,
      waterfallAutoSwitchEnabled ? "enabled" : "disabled",
    );
    reconcileAutomaticWaterfallSwitch();
  });
}

function initializeWorkspace() {
  const tabs = Array.from(
    document.querySelectorAll("[data-workspace-tab]"),
  ).filter((tab) => !displayOnly ||
    ["scanner", "waterfall", "diagnostics"].includes(tab.dataset.workspaceTab));
  const storedPane = readStoredValue(WORKSPACE_PANE_STORAGE_KEY);
  activateWorkspacePane(storedPane, {
    persist: false,
    reason: "restore",
  });
  if (storedPane === "audio") {
    writeStoredValue(WORKSPACE_PANE_STORAGE_KEY, "diagnostics");
  }

  for (const tab of tabs) {
    tab.addEventListener("click", () => {
      activateWorkspacePane(tab.dataset.workspaceTab);
    });
    tab.addEventListener("keydown", (event) => {
      const currentIndex = tabs.indexOf(tab);
      let nextIndex = currentIndex;
      if (event.key === "ArrowLeft" || event.key === "ArrowUp") {
        nextIndex = (currentIndex - 1 + tabs.length) % tabs.length;
      } else if (event.key === "ArrowRight" || event.key === "ArrowDown") {
        nextIndex = (currentIndex + 1) % tabs.length;
      } else if (event.key === "Home") {
        nextIndex = 0;
      } else if (event.key === "End") {
        nextIndex = tabs.length - 1;
      } else {
        return;
      }

      event.preventDefault();
      activateWorkspacePane(tabs[nextIndex].dataset.workspaceTab, {
        focus: true,
      });
    });
  }
}

function normalizedThemeEffectsMode(value) {
  return value === "off" || value === "subtle" || value === "full"
    ? value
    : THEME_EFFECTS_DEFAULT;
}

function themeMotionPreference() {
  if (typeof window.matchMedia !== "function") return "enabled";
  if (window.matchMedia("(forced-colors: active)").matches) return "forced-colors";
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches
    ? "reduced"
    : "enabled";
}

function applyThemeEffectsMode(value, {persist = true} = {}) {
  themeEffectsMode = normalizedThemeEffectsMode(value);
  document.documentElement.dataset.themeEffects = themeEffectsMode;
  document.documentElement.dataset.themeMotion = themeMotionPreference();
  element("theme-effects-select").value = themeEffectsMode;
  if (persist) writeStoredValue(THEME_EFFECTS_STORAGE_KEY, themeEffectsMode);
  updateThemeTelemetry(record(currentSnapshot.radio_state), {smooth: false});
  return themeEffectsMode;
}

function initializeThemeEffectsControl() {
  const select = element("theme-effects-select");
  applyThemeEffectsMode(readStoredValue(THEME_EFFECTS_STORAGE_KEY), {
    persist: false,
  });
  select.addEventListener("change", () => applyThemeEffectsMode(select.value));
  if (typeof window.matchMedia === "function") {
    for (const query of [
      "(prefers-reduced-motion: reduce)",
      "(forced-colors: active)",
    ]) {
      const media = window.matchMedia(query);
      if (typeof media.addEventListener === "function") {
        media.addEventListener("change", () => {
          document.documentElement.dataset.themeMotion = themeMotionPreference();
          updateThemeTelemetry(record(currentSnapshot.radio_state), {smooth: false});
        });
      }
    }
  }
}

function initializeThemeControl() {
  const select = element("theme-select");
  const systemPalettePicker = element("system-palette-picker");
  const systemPaletteSelect = element("system-palette-select");
  const rotationSettings = document.getElementById("theme-rotation-settings");
  const controller = window.sdsctlTheme;

  if (
    controller === undefined ||
    typeof controller.current !== "function" ||
    typeof controller.select !== "function" ||
    typeof controller.currentSystemPalette !== "function" ||
    typeof controller.selectSystemPalette !== "function"
  ) {
    select.disabled = true;
    systemPaletteSelect.disabled = true;
    systemPalettePicker.hidden = true;
    if (rotationSettings !== null) rotationSettings.hidden = true;
    return;
  }

  function synchronizePickers() {
    select.value = controller.pendingManual() ?? controller.current();
    systemPaletteSelect.value = controller.currentSystemPalette();
    systemPalettePicker.hidden = controller.current() !== "system";
  }

  synchronizePickers();
  select.addEventListener("change", () => {
    controller.select(select.value);
    synchronizePickers();
  });
  window.addEventListener("sdsctl:theme-committed", () => {
    synchronizePickers();
    window.requestAnimationFrame(() => {
      window.requestAnimationFrame(renderWaterfallCanvases);
    });
  });
  systemPaletteSelect.addEventListener("change", () => {
    controller.selectSystemPalette(systemPaletteSelect.value);
    synchronizePickers();
    window.requestAnimationFrame(() => {
      window.requestAnimationFrame(renderWaterfallCanvases);
    });
  });

  if (
    rotationSettings === null ||
    typeof controller.preview !== "function" ||
    !Array.isArray(controller.choices)
  ) {
    if (rotationSettings !== null) rotationSettings.hidden = true;
    return;
  }

  const rotationEnabled = element("theme-rotation-enabled");
  const rotationInterval = element("theme-rotation-interval");
  const rotationMode = element("theme-rotation-mode");
  const rotationThemes = element("theme-rotation-themes");
  const rotationThemeList = element("theme-rotation-theme-list");
  const rotationStatus = element("theme-rotation-status");
  const availableThemes = controller.choices.filter((identifier) =>
    Array.from(select.options).some((option) => option.value === identifier));
  const themeLabels = new Map(
    Array.from(select.options).map((option) => [option.value, option.textContent]),
  );
  const themeCheckboxes = new Map();
  let rotationTimer = null;
  let rotationBag = [];
  let rotationPolicy;

  for (const identifier of availableThemes) {
    const label = document.createElement("label");
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.value = identifier;
    checkbox.checked = true;
    label.append(
      checkbox,
      document.createTextNode(themeLabels.get(identifier) ?? identifier),
    );
    rotationThemeList.append(label);
    themeCheckboxes.set(identifier, checkbox);
  }

  function normalizeRotationPolicy(value) {
    const source = value !== null && typeof value === "object" ? value : {};
    const requestedThemes = Array.isArray(source.themes)
      ? source.themes
      : availableThemes;
    const themes = Array.from(new Set(requestedThemes)).filter(
      (identifier) => typeof identifier === "string" &&
        availableThemes.includes(identifier),
    );
    const requestedInterval = Number(source.intervalMinutes);
    const intervalMinutes = Number.isInteger(requestedInterval) &&
      requestedInterval >= THEME_ROTATION_MINUTES_MIN &&
      requestedInterval <= THEME_ROTATION_MINUTES_MAX
      ? requestedInterval
      : THEME_ROTATION_MINUTES_DEFAULT;
    const mode = source.mode === "shuffle" ? "shuffle" : "sequential";
    return Object.freeze({
      version: 1,
      enabled: source.enabled === true && themes.length >= 2,
      intervalMinutes,
      mode,
      themes: Object.freeze(themes),
    });
  }

  function readRotationPolicy() {
    const stored = readStoredValue(THEME_ROTATION_STORAGE_KEY);
    if (stored === null) return normalizeRotationPolicy({themes: availableThemes});
    try {
      return normalizeRotationPolicy(JSON.parse(stored));
    } catch {
      return normalizeRotationPolicy({themes: availableThemes});
    }
  }

  function rotationPolicySnapshot() {
    return Object.freeze({
      version: rotationPolicy.version,
      enabled: rotationPolicy.enabled,
      intervalMinutes: rotationPolicy.intervalMinutes,
      mode: rotationPolicy.mode,
      themes: Object.freeze([...rotationPolicy.themes]),
    });
  }

  function clearRotationTimer() {
    if (rotationTimer === null) return;
    window.clearTimeout(rotationTimer);
    rotationTimer = null;
  }

  function synchronizeRotationControls() {
    rotationEnabled.checked = rotationPolicy.enabled;
    rotationInterval.value = String(rotationPolicy.intervalMinutes);
    rotationMode.value = rotationPolicy.mode;
    for (const [identifier, checkbox] of themeCheckboxes) {
      checkbox.checked = rotationPolicy.themes.includes(identifier);
    }
    document.documentElement.dataset.themeRotation = rotationPolicy.enabled
      ? "enabled"
      : "off";
  }

  function updateRotationStatus() {
    if (rotationPolicy.themes.length < 2) {
      rotationStatus.textContent = "Select at least two themes to enable rotation.";
    } else if (!rotationPolicy.enabled) {
      rotationStatus.textContent = "Rotation is off. Your selected theme is unchanged.";
    } else if (document.hidden) {
      rotationStatus.textContent = "Rotation is paused while the dashboard is hidden.";
    } else if (rotationSettings.open) {
      rotationStatus.textContent = "Rotation is paused while these settings are open.";
    } else {
      const order = rotationPolicy.mode === "shuffle" ? "shuffled" : "sequential";
      rotationStatus.textContent =
        `Rotating ${rotationPolicy.themes.length} themes every ` +
        `${rotationPolicy.intervalMinutes} minutes in ${order} order. ` +
        "Operator interaction restarts the interval.";
    }
  }

  function nextRotationTheme() {
    const current = controller.current();
    if (rotationPolicy.mode === "sequential") {
      const currentIndex = rotationPolicy.themes.indexOf(current);
      return rotationPolicy.themes[
        currentIndex < 0 ? 0 : (currentIndex + 1) % rotationPolicy.themes.length
      ];
    }

    rotationBag = rotationBag.filter(
      (identifier) => rotationPolicy.themes.includes(identifier) &&
        identifier !== current,
    );
    if (rotationBag.length === 0) {
      rotationBag = rotationPolicy.themes.filter((identifier) => identifier !== current);
      for (let index = rotationBag.length - 1; index > 0; index -= 1) {
        const swapIndex = Math.floor(Math.random() * (index + 1));
        [rotationBag[index], rotationBag[swapIndex]] = [
          rotationBag[swapIndex], rotationBag[index],
        ];
      }
    }
    return rotationBag.shift() ?? current;
  }

  function scheduleThemeRotation() {
    clearRotationTimer();
    updateRotationStatus();
    if (
      !rotationPolicy.enabled ||
      rotationPolicy.themes.length < 2 ||
      document.hidden ||
      rotationSettings.open
    ) {
      return;
    }
    rotationTimer = window.setTimeout(
      advanceThemeRotation,
      rotationPolicy.intervalMinutes * 60_000,
    );
  }

  function advanceThemeRotation() {
    clearRotationTimer();
    if (!rotationPolicy.enabled || document.hidden || rotationSettings.open) {
      scheduleThemeRotation();
      return controller.current();
    }
    const applied = controller.preview(nextRotationTheme());
    synchronizePickers();
    scheduleThemeRotation();
    return applied;
  }

  function applyRotationPolicy(value, {persist = true} = {}) {
    const wasEnabled = rotationPolicy?.enabled === true;
    const nextPolicy = normalizeRotationPolicy(value);
    rotationPolicy = nextPolicy;
    rotationBag = [];
    synchronizeRotationControls();
    if (wasEnabled && !rotationPolicy.enabled) {
      controller.select(controller.pendingManual() ?? controller.manual());
      synchronizePickers();
    }
    if (persist) {
      writeStoredValue(THEME_ROTATION_STORAGE_KEY, JSON.stringify(rotationPolicy));
    }
    scheduleThemeRotation();
    return rotationPolicySnapshot();
  }

  function policyFromControls() {
    return {
      enabled: rotationEnabled.checked,
      intervalMinutes: Number(rotationInterval.value),
      mode: rotationMode.value,
      themes: Array.from(themeCheckboxes)
        .filter(([, checkbox]) => checkbox.checked)
        .map(([identifier]) => identifier),
    };
  }

  rotationPolicy = readRotationPolicy();
  synchronizeRotationControls();
  scheduleThemeRotation();

  for (const control of [rotationEnabled, rotationInterval, rotationMode]) {
    control.addEventListener("change", () => {
      applyRotationPolicy(policyFromControls());
    });
  }
  rotationThemes.addEventListener("change", (event) => {
    if (event.target instanceof HTMLInputElement && event.target.type === "checkbox") {
      applyRotationPolicy(policyFromControls());
    }
  });
  rotationSettings.addEventListener("toggle", scheduleThemeRotation);
  document.addEventListener(
    "visibilitychange",
    scheduleThemeRotation,
  );
  for (const eventName of ["pointerdown", "keydown", "input"]) {
    document.addEventListener(eventName, (event) => {
      if (event.isTrusted && rotationPolicy.enabled) scheduleThemeRotation();
    }, true);
  }
  window.addEventListener("pagehide", clearRotationTimer);

  select.addEventListener("change", () => {
    rotationBag = [];
    scheduleThemeRotation();
  });

  window.sdsctlThemeRotation = Object.freeze({
    advance: advanceThemeRotation,
    manualTheme: controller.manual,
    policy: rotationPolicySnapshot,
    setPolicy: (value) => applyRotationPolicy(value),
  });
}

function waterfallDemanded() {
  return activeWorkspacePane === "waterfall" && !document.hidden;
}

function setWaterfallStatus(state, message) {
  const status = element("waterfall-status");
  status.dataset.state = state;
  status.textContent = message;
}

function clearWaterfallReconnectTimer() {
  if (waterfallReconnectTimer !== null) {
    window.clearTimeout(waterfallReconnectTimer);
    waterfallReconnectTimer = null;
  }
}

function resetWaterfallLiveState({clearHistory = true} = {}) {
  waterfallConnected = false;
  waterfallLastSequence = null;
  waterfallLastFrameAt = null;
  waterfallFrameTimes = [];
  waterfallLatestFrame = null;
  waterfallCheckpoint = {};
  waterfallQueueLoss = 0;
  waterfallOverflows = 0;
  waterfallTransitions = 0;
  waterfallPointerRatio = null;
  if (clearHistory) {
    waterfallHistory = [];
  }
  element("waterfall-session-state").textContent = "Idle";
  for (const name of ["lower", "center", "upper", "marker"]) {
    element(`waterfall-frequency-${name}`).textContent = "Unavailable";
  }
  element("waterfall-frame-rate").textContent = "0.0 fps";
  element("waterfall-frame-age").textContent = "Unavailable";
  element("waterfall-sequence").textContent = "Unavailable";
  element("waterfall-queue-loss").textContent = "0 records";
  element("waterfall-overflows").textContent = "0";
  element("waterfall-poll-failures").textContent = "0";
  element("waterfall-gwf-timing").textContent = "Unavailable";
  element("waterfall-scheduler").textContent = "Unavailable";
  element("waterfall-status-refresh").textContent = "Unavailable";
  element("waterfall-transitions").textContent = "0";
  element("waterfall-raw-values").textContent = "Unavailable";
  renderWaterfallPointerReadout();
  renderWaterfallCanvases();
}

function stopWaterfallStream({clearHistory = true, status = "Idle"} = {}) {
  waterfallGeneration += 1;
  clearWaterfallReconnectTimer();
  const controller = waterfallAbortController;
  waterfallAbortController = null;
  if (controller !== null) {
    controller.abort();
  }
  const reader = waterfallReader;
  waterfallReader = null;
  if (reader !== null) {
    void reader.cancel().catch(() => {});
  }
  resetWaterfallLiveState({clearHistory});
  setWaterfallStatus("idle", status);
}

function scheduleWaterfallReconnect(generation) {
  if (!waterfallDemanded() || generation !== waterfallGeneration) {
    return;
  }
  clearWaterfallReconnectTimer();
  waterfallReconnectTimer = window.setTimeout(() => {
    waterfallReconnectTimer = null;
    if (waterfallDemanded() && generation === waterfallGeneration) {
      void startWaterfallStream();
    }
  }, WATERFALL_RECONNECT_DELAY_MS);
}

function nonnegativeInteger(value, name) {
  if (!Number.isSafeInteger(value) || value < 0) {
    throw new Error(`Waterfall ${name} is invalid.`);
  }
  return value;
}

function optionalNonnegativeNumber(value, name) {
  if (value === null || value === undefined) {
    return null;
  }
  if (!Number.isFinite(value) || value < 0) {
    throw new Error(`Waterfall ${name} is invalid.`);
  }
  return value;
}

function waterfallRecord(value) {
  if (record(value) !== value) {
    throw new Error("Waterfall record is not an object.");
  }
  if (value.protocol !== WATERFALL_PROTOCOL || value.version !== WATERFALL_VERSION) {
    throw new Error("Waterfall protocol is unsupported.");
  }
  if (!Number.isSafeInteger(value.sequence) || value.sequence <= 0) {
    throw new Error("Waterfall sequence is invalid.");
  }
  if (typeof value.observed_at !== "string" || !Number.isFinite(Date.parse(value.observed_at))) {
    throw new Error("Waterfall timestamp is invalid.");
  }
  if (typeof value.kind !== "string" || record(value.payload) !== value.payload) {
    throw new Error("Waterfall record shape is invalid.");
  }
  if (waterfallLastSequence === null) {
    if (value.kind !== "session.checkpoint") {
      throw new Error("Waterfall stream did not begin with a checkpoint.");
    }
  } else if (value.sequence !== waterfallLastSequence + 1) {
    throw new Error("Waterfall record sequence is not contiguous.");
  }
  waterfallLastSequence = value.sequence;
  return value;
}

function validFrequencyMetadata(status) {
  const fields = [
    status.lower_frequency,
    status.center_frequency,
    status.upper_frequency,
    status.marker_frequency,
  ];
  if (!fields.every((value) => typeof value === "string" && /^\d+(?:\.\d+)?$/.test(value))) {
    return null;
  }
  const numbers = fields.map(Number);
  const markerPosition = Number(status.marker_position);
  if (
    !numbers.every(Number.isFinite) ||
    !(numbers[0] < numbers[1] && numbers[1] < numbers[2]) ||
    numbers[3] < numbers[0] ||
    numbers[3] > numbers[2] ||
    !Number.isInteger(markerPosition) ||
    markerPosition < 0 ||
    markerPosition >= WATERFALL_BIN_COUNT
  ) {
    return null;
  }
  return {fields, numbers, markerPosition};
}

function waterfallHistoryPolicy(mode, value) {
  if (mode === "frames") {
    const frames = Number(value);
    if (![60, 120, WATERFALL_HISTORY_CAPACITY].includes(frames)) {
      throw new Error("Waterfall frame history is invalid.");
    }
    return Object.freeze({mode, frames, seconds: null});
  }
  if (mode === "duration") {
    const seconds = Number(value);
    if (!WATERFALL_HISTORY_DURATIONS_SECONDS.includes(seconds)) {
      throw new Error("Waterfall duration history is invalid.");
    }
    return Object.freeze({
      mode,
      frames: WATERFALL_HISTORY_CAPACITY,
      seconds,
    });
  }
  throw new Error("Waterfall history mode is invalid.");
}

function pruneWaterfallHistory(history, policy, now) {
  if (!Array.isArray(history) || !Number.isFinite(now)) {
    throw new Error("Waterfall history state is invalid.");
  }
  let retained = history.slice(-policy.frames);
  if (policy.mode === "duration") {
    const cutoff = now - policy.seconds * 1000;
    retained = retained.filter(
      (entry) => Number.isFinite(entry.receivedAt) && entry.receivedAt >= cutoff,
    );
  }
  return retained;
}

function waterfallHistoryRows(history, policy, height, now) {
  if (!Number.isFinite(height) || height <= 0) {
    return [];
  }
  const retained = pruneWaterfallHistory(history, policy, now);
  if (policy.mode === "frames") {
    const rowHeight = height / policy.frames;
    const startRow = policy.frames - retained.length;
    return retained.map((entry, index) => ({
      entry,
      y: (startRow + index) * rowHeight,
      height: Math.max(1, rowHeight),
    }));
  }
  const duration = policy.seconds * 1000;
  const cutoff = now - duration;
  return retained.map((entry, index) => {
    const nextAt = retained[index + 1]?.receivedAt ?? now;
    const start = Math.max(0, Math.min(1, (entry.receivedAt - cutoff) / duration));
    const end = Math.max(start, Math.min(1, (nextAt - cutoff) / duration));
    const y = Math.min(height - 1, start * height);
    return {
      entry,
      y,
      height: Math.max(1, Math.min(height - y, (end - start) * height)),
    };
  });
}

function waterfallPointerFrequency(status, ratio) {
  const frequencies = validFrequencyMetadata(record(status));
  if (frequencies === null || !Number.isFinite(ratio)) {
    return null;
  }
  const boundedRatio = Math.max(0, Math.min(1, ratio));
  const raw = frequencies.numbers[0] +
    (frequencies.numbers[2] - frequencies.numbers[0]) * boundedRatio;
  return Object.freeze({
    ratio: boundedRatio,
    raw,
    label: `${(raw / 10000).toFixed(4)} MHz`,
  });
}

function renderWaterfallPointerReadout() {
  const output = document.getElementById("waterfall-pointer-frequency");
  if (output === null) {
    return;
  }
  output.hidden = !waterfallPointerEnabled;
  if (!waterfallPointerEnabled) {
    output.textContent = "Frequency pointer off.";
    return;
  }
  const pointer = waterfallPointerFrequency(
    record(waterfallCheckpoint.waterfall_status),
    waterfallPointerRatio,
  );
  output.textContent = pointer === null
    ? "Frequency pointer unavailable."
    : `Frequency pointer: ${pointer.label}`;
}

function setWaterfallPointerRatio(value) {
  waterfallPointerRatio = Number.isFinite(value)
    ? Math.max(0, Math.min(1, value))
    : null;
  renderWaterfallPointerReadout();
  renderWaterfallCanvases();
}

function waterfallPointerRatioFromEvent(canvas, event) {
  const bounds = canvas.getBoundingClientRect();
  if (!Number.isFinite(bounds.width) || bounds.width <= 0) {
    return null;
  }
  return (Number(event.clientX) - bounds.left) / bounds.width;
}

function initializeWaterfallPointerCanvas(canvas) {
  canvas.tabIndex = waterfallPointerEnabled ? 0 : -1;
  canvas.dataset.pointerEnabled = String(waterfallPointerEnabled);
  canvas.setAttribute("role", "img");
  const updateFromPointer = (event) => {
    if (!waterfallPointerEnabled) {
      return;
    }
    setWaterfallPointerRatio(waterfallPointerRatioFromEvent(canvas, event));
  };
  canvas.addEventListener("pointerdown", updateFromPointer);
  canvas.addEventListener("pointermove", updateFromPointer);
  canvas.addEventListener("pointerleave", () => {
    if (document.activeElement !== canvas) {
      setWaterfallPointerRatio(null);
    }
  });
  canvas.addEventListener("blur", () => {
    setWaterfallPointerRatio(null);
  });
  canvas.addEventListener("keydown", (event) => {
    if (!waterfallPointerEnabled) {
      return;
    }
    const step = 1 / (WATERFALL_BIN_COUNT - 1);
    const current = waterfallPointerRatio ?? 0.5;
    let next = current;
    if (event.key === "ArrowLeft" || event.key === "ArrowDown") {
      next = current - step;
    } else if (event.key === "ArrowRight" || event.key === "ArrowUp") {
      next = current + step;
    } else if (event.key === "Home") {
      next = 0;
    } else if (event.key === "End") {
      next = 1;
    } else if (event.key === "Escape") {
      next = null;
    } else {
      return;
    }
    event.preventDefault();
    setWaterfallPointerRatio(next);
  });
}

function applyWaterfallSnapshot(snapshot) {
  if (record(snapshot) !== snapshot) {
    throw new Error("Waterfall session snapshot is invalid.");
  }
  waterfallCheckpoint = snapshot;
  const state = typeof snapshot.state === "string" ? snapshot.state : "Unavailable";
  element("waterfall-session-state").textContent = state;
  const failures = nonnegativeInteger(snapshot.gwf_poll_failures, "poll failures");
  element("waterfall-poll-failures").textContent = String(failures);
  const averageRoundTrip = optionalNonnegativeNumber(
    snapshot.average_gwf_round_trip_seconds,
    "average GWF round-trip time",
  );
  const maximumRoundTrip = optionalNonnegativeNumber(
    snapshot.maximum_gwf_round_trip_seconds,
    "maximum GWF round-trip time",
  );
  element("waterfall-gwf-timing").textContent =
    averageRoundTrip === null || maximumRoundTrip === null
      ? "Unavailable"
      : `${(averageRoundTrip * 1000).toFixed(0)} / ${(maximumRoundTrip * 1000).toFixed(0)} ms avg/max`;
  const schedulerLag = optionalNonnegativeNumber(
    snapshot.last_gwf_scheduler_lag_seconds,
    "scheduler lag",
  );
  const skippedDeadlines = snapshot.gwf_skipped_poll_deadlines === undefined
    ? null
    : nonnegativeInteger(
      snapshot.gwf_skipped_poll_deadlines,
      "skipped poll deadlines",
    );
  element("waterfall-scheduler").textContent =
    schedulerLag === null || skippedDeadlines === null
      ? "Unavailable"
      : `${(schedulerLag * 1000).toFixed(0)} ms lag · ${skippedDeadlines} skipped`;
  const statusRevision = snapshot.waterfall_status_revision === undefined
    ? null
    : nonnegativeInteger(
      snapshot.waterfall_status_revision,
      "status revision",
    );
  const statusFailures = snapshot.gst_poll_failures === undefined
    ? null
    : nonnegativeInteger(snapshot.gst_poll_failures, "GST poll failures");
  element("waterfall-status-refresh").textContent =
    statusRevision === null || statusFailures === null
      ? "Unavailable"
      : `revision ${statusRevision} · ${statusFailures} failures`;
  const status = record(snapshot.waterfall_status);
  const frequencies = validFrequencyMetadata(status);
  const frequencyValues = frequencies === null
    ? ["Unavailable", "Unavailable", "Unavailable", "Unavailable"]
    : frequencies.fields;
  for (const [index, name] of ["lower", "center", "upper", "marker"].entries()) {
    element(`waterfall-frequency-${name}`).textContent = frequencyValues[index];
  }
  renderWaterfallPointerReadout();
}

function normalizeWaterfallValues(values) {
  if (!Array.isArray(values) || values.length !== WATERFALL_BIN_COUNT) {
    throw new Error("Waterfall frame must contain exactly 240 values.");
  }
  const raw = values.map((value) => {
    if (typeof value !== "string") {
      throw new Error("Waterfall values must remain source strings.");
    }
    return value;
  });
  const numeric = raw.map((value) => (
    /^[0-9a-f]+$/i.test(value) ? Number.parseInt(value, 16) : Number.NaN
  ));
  if (!numeric.every(Number.isSafeInteger)) {
    throw new Error("Waterfall frame contains a non-hexadecimal value.");
  }
  const minimum = Math.min(...numeric);
  const maximum = Math.max(...numeric);
  const span = maximum - minimum;
  return {
    raw,
    normalized: numeric.map((value) => span === 0 ? 0.5 : (value - minimum) / span),
  };
}

function applyWaterfallRecord(value) {
  const envelope = waterfallRecord(value);
  element("waterfall-sequence").textContent = String(envelope.sequence);
  if (envelope.kind === "session.checkpoint") {
    applyWaterfallSnapshot(envelope.payload);
    return;
  }
  if (envelope.kind === "session.transition") {
    const snapshot = record(envelope.payload.snapshot);
    applyWaterfallSnapshot(snapshot);
    waterfallTransitions += 1;
    element("waterfall-transitions").textContent = String(waterfallTransitions);
    return;
  }
  if (envelope.kind === "waterfall.pwf") {
    return;
  }
  if (envelope.kind !== "waterfall.gwf") {
    throw new Error("Waterfall record kind is unsupported.");
  }

  if (envelope.payload.session !== undefined) {
    applyWaterfallSnapshot(record(envelope.payload.session));
  }
  const frame = normalizeWaterfallValues(envelope.payload.values);
  waterfallQueueLoss = nonnegativeInteger(envelope.payload.responses_dropped, "queue loss");
  waterfallOverflows = nonnegativeInteger(envelope.payload.overflows, "overflow count");
  waterfallLastFrameAt = Date.parse(envelope.payload.source_received_at);
  if (!Number.isFinite(waterfallLastFrameAt)) {
    throw new Error("Waterfall source timestamp is invalid.");
  }
  const now = performance.now();
  waterfallFrameTimes.push(now);
  waterfallFrameTimes = waterfallFrameTimes.filter((time) => now - time <= 5000);
  const duration = waterfallFrameTimes.length > 1
    ? (waterfallFrameTimes.at(-1) - waterfallFrameTimes[0]) / 1000
    : 0;
  const rate = duration > 0 ? (waterfallFrameTimes.length - 1) / duration : 0;
  element("waterfall-frame-rate").textContent = `${rate.toFixed(1)} fps`;
  element("waterfall-queue-loss").textContent = `${waterfallQueueLoss} records`;
  element("waterfall-overflows").textContent = String(waterfallOverflows);
  element("waterfall-raw-values").textContent = frame.raw.join(",");
  updateWaterfallFrameAge();

  if (!waterfallPaused) {
    waterfallLatestFrame = frame.normalized;
    waterfallHistory.push({values: frame.normalized, receivedAt: now});
    waterfallHistory = pruneWaterfallHistory(
      waterfallHistory,
      waterfallHistoryPolicyState,
      now,
    );
    renderWaterfallCanvases();
  }
}

function waterfallPayloadLine(line, mediaType) {
  if (mediaType === WATERFALL_NDJSON_MEDIA_TYPE) {
    if (line.length === 0) {
      throw new Error("Waterfall record size is invalid.");
    }
    return line;
  }
  if (mediaType !== WATERFALL_SSE_MEDIA_TYPE) {
    throw new Error("Waterfall response media type is unsupported.");
  }
  if (line.length === 0 || line.startsWith(":")) {
    return null;
  }
  if (line.startsWith("id:")) {
    return null;
  }
  if (!line.startsWith("data:")) {
    throw new Error("Waterfall event field is unsupported.");
  }
  return line.slice(5).trimStart();
}

async function consumeWaterfallBody(reader, generation, mediaType) {
  const decoder = new TextDecoder("utf-8", {fatal: true});
  let pending = "";
  while (generation === waterfallGeneration) {
    const result = await reader.read();
    if (generation !== waterfallGeneration) {
      return;
    }
    if (result.done) {
      pending += decoder.decode();
      if (pending.length !== 0) {
        throw new Error("Waterfall stream ended with an incomplete record.");
      }
      throw new Error("Waterfall stream ended.");
    }
    pending += decoder.decode(result.value, {stream: true});
    if (pending.length > WATERFALL_MAX_LINE_CHARACTERS && !pending.includes("\n")) {
      throw new Error("Waterfall record exceeds the browser size limit.");
    }
    let newline = pending.indexOf("\n");
    while (newline >= 0) {
      const line = pending.slice(0, newline);
      pending = pending.slice(newline + 1);
      if (line.length > WATERFALL_MAX_LINE_CHARACTERS) {
        throw new Error("Waterfall record size is invalid.");
      }
      const payload = waterfallPayloadLine(line, mediaType);
      if (payload !== null) {
        if (payload.length === 0 || payload.length > WATERFALL_MAX_LINE_CHARACTERS) {
          throw new Error("Waterfall record size is invalid.");
        }
        applyWaterfallRecord(JSON.parse(payload));
      }
      newline = pending.indexOf("\n");
    }
  }
}

async function startWaterfallStream() {
  if (authenticationRequired) return;
  if (!waterfallDemanded()) {
    return;
  }
  stopWaterfallStream({status: "Connecting to the waterfall stream…"});
  const generation = waterfallGeneration;
  const controller = new AbortController();
  waterfallAbortController = controller;
  try {
    const response = await dashboardFetch(webUrl("api/v1/waterfall"), {
      headers: {Accept: WATERFALL_SSE_MEDIA_TYPE},
      cache: "no-store",
      credentials: "same-origin",
      signal: controller.signal,
    });
    if (!response.ok || response.body === null) {
      throw new Error(response.ok ? "Waterfall response omitted its body." : `Waterfall stream unavailable (${response.status}).`);
    }
    if (generation !== waterfallGeneration) {
      return;
    }
    const mediaType = (response.headers.get("content-type") || "")
      .split(";", 1)[0]
      .trim()
      .toLowerCase();
    if (![WATERFALL_SSE_MEDIA_TYPE, WATERFALL_NDJSON_MEDIA_TYPE].includes(mediaType)) {
      throw new Error("Waterfall response media type is unsupported.");
    }
    waterfallConnected = true;
    setWaterfallStatus(
      waterfallPaused ? "paused" : "live",
      waterfallPaused
        ? "Display paused; scanner data continues to be consumed."
        : "Live relative waterfall data.",
    );
    const reader = response.body.getReader();
    waterfallReader = reader;
    await consumeWaterfallBody(reader, generation, mediaType);
  } catch (error) {
    if (generation !== waterfallGeneration || controller.signal.aborted) {
      return;
    }
    resetWaterfallLiveState();
    const message = error instanceof Error ? error.message : "Waterfall stream failed.";
    setWaterfallStatus("error", `${message} Reconnecting…`);
    scheduleWaterfallReconnect(generation);
  } finally {
    if (generation === waterfallGeneration) {
      waterfallReader = null;
      waterfallAbortController = null;
      waterfallConnected = false;
    }
  }
}

function reconcileWaterfallDemand() {
  if (authenticationRequired) return;
  if (typeof document === "undefined" || document.getElementById("waterfall-status") === null) {
    return;
  }
  if (waterfallDemanded()) {
    if (!waterfallConnected && waterfallAbortController === null && waterfallReconnectTimer === null) {
      void startWaterfallStream();
    }
  } else if (waterfallConnected || waterfallAbortController !== null || waterfallReconnectTimer !== null) {
    stopWaterfallStream({status: "Open this pane to start the waterfall stream."});
  }
}

function waterfallPalette() {
  const styles = getComputedStyle(element("waterfall-panel"));
  return {
    background: styles.getPropertyValue("--waterfall-background").trim() || "#07111c",
    grid: styles.getPropertyValue("--waterfall-grid").trim() || "#31516a",
    spectrum: styles.getPropertyValue("--waterfall-spectrum").trim() || "#42d7ff",
    marker: styles.getPropertyValue("--waterfall-marker").trim() || "#ffcf4a",
    history: styles.getPropertyValue("--waterfall-history").trim() || "#42d7ff",
    pointer: styles.getPropertyValue("--waterfall-pointer").trim() || "#ffffff",
  };
}

function resizeCanvas(canvas) {
  const ratio = Math.max(1, window.devicePixelRatio || 1);
  const width = Math.max(1, Math.round(canvas.clientWidth * ratio));
  const height = Math.max(1, Math.round(canvas.clientHeight * ratio));
  if (canvas.width !== width || canvas.height !== height) {
    canvas.width = width;
    canvas.height = height;
  }
  return {width, height, ratio};
}

function renderWaterfallCanvases() {
  const spectrum = element("waterfall-spectrum");
  const history = element("waterfall-history");
  if (spectrum.clientWidth === 0 || history.clientWidth === 0) {
    return;
  }
  const palette = waterfallPalette();
  const spectrumSize = resizeCanvas(spectrum);
  const spectrumContext = spectrum.getContext("2d");
  spectrumContext.fillStyle = palette.background;
  spectrumContext.fillRect(0, 0, spectrumSize.width, spectrumSize.height);
  spectrumContext.strokeStyle = palette.grid;
  spectrumContext.lineWidth = spectrumSize.ratio;
  for (let index = 1; index < 4; index += 1) {
    const y = spectrumSize.height * index / 4;
    spectrumContext.beginPath();
    spectrumContext.moveTo(0, y);
    spectrumContext.lineTo(spectrumSize.width, y);
    spectrumContext.stroke();
  }
  if (waterfallLatestFrame !== null) {
    spectrumContext.strokeStyle = palette.spectrum;
    spectrumContext.lineWidth = 2 * spectrumSize.ratio;
    spectrumContext.beginPath();
    waterfallLatestFrame.forEach((value, index) => {
      const x = index * spectrumSize.width / (WATERFALL_BIN_COUNT - 1);
      const y = spectrumSize.height - value * (spectrumSize.height - 2 * spectrumSize.ratio);
      if (index === 0) {
        spectrumContext.moveTo(x, y);
      } else {
        spectrumContext.lineTo(x, y);
      }
    });
    spectrumContext.stroke();
  }

  const historySize = resizeCanvas(history);
  const historyContext = history.getContext("2d");
  historyContext.fillStyle = palette.background;
  historyContext.fillRect(0, 0, historySize.width, historySize.height);
  if (waterfallHistory.length !== 0) {
    const historyNow = waterfallPaused
      ? (waterfallHistory.at(-1)?.receivedAt ?? performance.now())
      : performance.now();
    waterfallHistory = pruneWaterfallHistory(
      waterfallHistory,
      waterfallHistoryPolicyState,
      historyNow,
    );
    historyContext.fillStyle = palette.history;
    for (const row of waterfallHistoryRows(
      waterfallHistory,
      waterfallHistoryPolicyState,
      historySize.height,
      historyNow,
    )) {
      row.entry.values.forEach((value, binIndex) => {
        historyContext.globalAlpha = 0.08 + value * 0.92;
        const x1 = binIndex * historySize.width / WATERFALL_BIN_COUNT;
        const x2 = (binIndex + 1) * historySize.width / WATERFALL_BIN_COUNT;
        historyContext.fillRect(
          x1,
          row.y,
          Math.max(1, x2 - x1),
          row.height,
        );
      });
    }
    historyContext.globalAlpha = 1;
  }
  const frequencies = validFrequencyMetadata(record(waterfallCheckpoint.waterfall_status));
  if (frequencies !== null) {
    for (const [canvas, size] of [[spectrum, spectrumSize], [history, historySize]]) {
      const context = canvas.getContext("2d");
      const x = frequencies.markerPosition * size.width / (WATERFALL_BIN_COUNT - 1);
      context.strokeStyle = palette.marker;
      context.lineWidth = size.ratio;
      context.beginPath();
      context.moveTo(x, 0);
      context.lineTo(x, size.height);
      context.stroke();
    }
  }
  const pointer = waterfallPointerEnabled
    ? waterfallPointerFrequency(
      record(waterfallCheckpoint.waterfall_status),
      waterfallPointerRatio,
    )
    : null;
  if (pointer !== null) {
    for (const [canvas, size] of [[spectrum, spectrumSize], [history, historySize]]) {
      const context = canvas.getContext("2d");
      const x = pointer.ratio * size.width;
      context.save();
      context.strokeStyle = palette.pointer;
      context.lineWidth = 2 * size.ratio;
      context.setLineDash([4 * size.ratio, 3 * size.ratio]);
      context.beginPath();
      context.moveTo(x, 0);
      context.lineTo(x, size.height);
      context.stroke();
      context.restore();
    }
  }
}

function updateWaterfallFrameAge() {
  const target = element("waterfall-frame-age");
  if (waterfallLastFrameAt === null) {
    target.textContent = "Unavailable";
    return;
  }
  target.textContent = `${Math.max(0, (Date.now() - waterfallLastFrameAt) / 1000).toFixed(1)} s`;
  if (!waterfallPaused && waterfallHistoryPolicyState.mode === "duration") {
    const before = waterfallHistory.length;
    waterfallHistory = pruneWaterfallHistory(
      waterfallHistory,
      waterfallHistoryPolicyState,
      performance.now(),
    );
    if (waterfallHistory.length !== before || waterfallHistory.length !== 0) {
      renderWaterfallCanvases();
    }
  }
}

function initializeWaterfallWorkspace() {
  element("waterfall-pause").addEventListener("click", () => {
    waterfallPaused = !waterfallPaused;
    const button = element("waterfall-pause");
    button.setAttribute("aria-pressed", String(waterfallPaused));
    button.textContent = waterfallPaused ? "Resume display" : "Pause display";
    setWaterfallStatus(
      waterfallPaused ? "paused" : (waterfallConnected ? "live" : "idle"),
      waterfallPaused
        ? "Display paused; scanner data continues to be consumed."
        : (waterfallConnected ? "Live relative waterfall data." : "Waterfall display resumed."),
    );
    if (!waterfallPaused) {
      waterfallHistory = pruneWaterfallHistory(
        waterfallHistory,
        waterfallHistoryPolicyState,
        performance.now(),
      );
      renderWaterfallCanvases();
    }
  });
  element("waterfall-clear").addEventListener("click", () => {
    waterfallHistory = [];
    waterfallLatestFrame = null;
    renderWaterfallCanvases();
  });
  element("waterfall-history-policy").addEventListener("change", (event) => {
    const [mode, value] = String(event.currentTarget.value).split(":", 2);
    waterfallHistoryPolicyState = waterfallHistoryPolicy(mode, value);
    waterfallHistory = pruneWaterfallHistory(
      waterfallHistory,
      waterfallHistoryPolicyState,
      performance.now(),
    );
    renderWaterfallCanvases();
  });
  element("waterfall-pointer").addEventListener("click", () => {
    waterfallPointerEnabled = !waterfallPointerEnabled;
    const button = element("waterfall-pointer");
    button.setAttribute("aria-pressed", String(waterfallPointerEnabled));
    button.textContent = waterfallPointerEnabled
      ? "Hide frequency pointer"
      : "Frequency pointer";
    if (!waterfallPointerEnabled) {
      waterfallPointerRatio = null;
    }
    for (const canvas of [
      element("waterfall-spectrum"),
      element("waterfall-history"),
    ]) {
      canvas.tabIndex = waterfallPointerEnabled ? 0 : -1;
      canvas.dataset.pointerEnabled = String(waterfallPointerEnabled);
    }
    renderWaterfallPointerReadout();
    renderWaterfallCanvases();
  });
  initializeWaterfallPointerCanvas(element("waterfall-spectrum"));
  initializeWaterfallPointerCanvas(element("waterfall-history"));
  const fullscreenButton = element("waterfall-fullscreen");
  if (
    typeof element("waterfall-panel").requestFullscreen !== "function" ||
    typeof document.exitFullscreen !== "function"
  ) {
    fullscreenButton.disabled = true;
    fullscreenButton.title = "Full-screen display is unavailable in this browser.";
  }
  fullscreenButton.addEventListener("click", async () => {
    const panel = element("waterfall-panel");
    if (document.fullscreenElement === panel) {
      await document.exitFullscreen();
    } else {
      await panel.requestFullscreen();
    }
  });
  document.addEventListener("fullscreenchange", () => {
    element("waterfall-fullscreen").textContent = document.fullscreenElement === element("waterfall-panel")
      ? "Exit full screen"
      : "Full screen";
    renderWaterfallCanvases();
  });
  if (typeof ResizeObserver === "function") {
    const observer = new ResizeObserver(renderWaterfallCanvases);
    observer.observe(element("waterfall-panel"));
  } else {
    window.addEventListener("resize", renderWaterfallCanvases);
  }
  if (typeof MutationObserver === "function") {
    const themeObserver = new MutationObserver(renderWaterfallCanvases);
    themeObserver.observe(document.documentElement, {attributes: true, attributeFilter: ["data-theme"]});
  }
  if (typeof window.matchMedia === "function") {
    for (const query of [
      "(prefers-color-scheme: dark)",
      "(forced-colors: active)",
      "(prefers-contrast: more)",
    ]) {
      const media = window.matchMedia(query);
      if (typeof media.addEventListener === "function") {
        media.addEventListener("change", renderWaterfallCanvases);
      }
    }
  }
  window.setInterval(updateWaterfallFrameAge, 1000);
  resetWaterfallLiveState();
}

function record(value) {
  if (
    value !== null &&
    typeof value === "object" &&
    !Array.isArray(value)
  ) {
    return value;
  }
  return {};
}

function hasExactFields(value, expected) {
  if (record(value) !== value) return false;
  const actual = Object.keys(value).sort();
  const wanted = [...expected].sort();
  return actual.length === wanted.length &&
    actual.every((name, index) => name === wanted[index]);
}

function boundedAsciiText(value) {
  if (typeof value !== "string" || value.length === 0 || value.length > 256) {
    return false;
  }
  return [...value].every(character => {
    const codePoint = character.codePointAt(0);
    return codePoint >= 32 && codePoint <= 126;
  });
}

function decodeFrontPanelInventory(value) {
  const failure = () => {
    throw new Error("Invalid front-panel inventory.");
  };
  if (!hasExactFields(value, ["version", "controls_available", "keys"]) ||
      value.version !== FRONT_PANEL_VERSION ||
      typeof value.controls_available !== "boolean" ||
      !Array.isArray(value.keys) ||
      value.keys.length !== FRONT_PANEL_CODES.length) {
    return failure();
  }

  const entryFields = [
    "code", "label", "context_note", "reference_status", "control_status",
    "available", "unavailable_reason",
  ];
  const entries = value.keys.map((entry, index) => {
    if (!hasExactFields(entry, entryFields) ||
        entry.code !== FRONT_PANEL_CODES[index] ||
        !boundedAsciiText(entry.label) ||
        !boundedAsciiText(entry.context_note) ||
        !boundedAsciiText(entry.unavailable_reason) ||
        !["listed", "absent_for_model", "model_not_listed"].includes(
          entry.reference_status,
        ) ||
        typeof entry.available !== "boolean") {
      return failure();
    }
    const qualifiedMenu = entry.code === "M" &&
      entry.reference_status === "model_not_listed" &&
      entry.control_status === "qualified" &&
      entry.available === true;
    const expectedControlStatus = entry.reference_status === "absent_for_model"
      ? "unsupported"
      : "unqualified";
    if (!qualifiedMenu && (
      entry.control_status !== expectedControlStatus ||
      entry.available !== false
    )) {
      return failure();
    }
    return entry;
  });
  if (value.controls_available !== entries.some(entry => entry.available)) {
    return failure();
  }
  return entries;
}

function clearFrontPanelInventory(message) {
  element("front-panel-key-grid").replaceChildren();
  element("front-panel-status").textContent = message;
  frontPanelInventoryIdentity = null;
  frontPanelInventoryReady = false;
}

function renderFrontPanelInventory(entries) {
  const unsupported = entries.filter(
    entry => entry.control_status === "unsupported",
  ).length;
  const buttons = entries.map(entry => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "front-panel-key";
    button.disabled = !entry.available ||
      !daemonControlSupported("scanner.front_panel.press");
    button.dataset.controlStatus = entry.control_status;
    button.setAttribute("aria-describedby", "front-panel-status");
    button.title = entry.unavailable_reason;

    const code = document.createElement("span");
    code.className = "front-panel-key-code";
    code.textContent = entry.code;
    const label = document.createElement("span");
    label.className = "front-panel-key-label";
    label.textContent = entry.label;
    button.append(code, label);
    if (entry.available) {
      button.addEventListener("click", () => {
        button.disabled = true;
        void performScannerControl(
          "front-panel/menu",
          "Qualified Menu press",
        ).finally(() => refreshFrontPanelInventory({force: true}));
      });
    }
    return button;
  });
  const qualified = entries.filter(entry => entry.available).length;
  element("front-panel-key-grid").replaceChildren(...buttons);
  element("front-panel-status").textContent =
    `${entries.length} keys shown; ${qualified === 1 ? "Menu is qualified" : "all controls remain unavailable"}` +
    (unsupported > 0 ? ` (${unsupported} unsupported for this model).` : ".");
}

async function refreshFrontPanelInventory({force = false} = {}) {
  if (displayOnly) {
    clearFrontPanelInventory("Front-panel controls are hidden in display-only mode.");
    return;
  }
  if (authenticationRequired || document.hidden || frontPanelInventoryInProgress) {
    return;
  }
  const radio = record(currentSnapshot.radio_state);
  const identity = JSON.stringify([
    currentSnapshot.scanner_model ?? null,
    currentSnapshot.scanner_firmware ?? null,
    currentSnapshot.scanner_connected === true,
    radio.mode ?? null,
    radio.screen ?? null,
    daemonControlSupported("scanner.front_panel.press"),
  ]);
  if (!force && frontPanelInventoryReady &&
      Object.is(frontPanelInventoryIdentity, identity)) {
    return;
  }

  frontPanelInventoryInProgress = true;
  try {
    const response = await dashboardFetch(webUrl("api/v1/scanner/front-panel"), {
      method: "GET",
      headers: {Accept: "application/json"},
      cache: "no-store",
      credentials: "same-origin",
    });
    let payload = {};
    try {
      payload = await response.json();
    } catch {
      payload = {};
    }
    if (!response.ok || payload.protocol !== WEB_PROTOCOL ||
        payload.version !== WEB_VERSION) {
      throw new Error("Front-panel inventory is unavailable.");
    }
    const entries = decodeFrontPanelInventory(payload.front_panel);
    const currentRadio = record(currentSnapshot.radio_state);
    const currentIdentity = JSON.stringify([
      currentSnapshot.scanner_model ?? null,
      currentSnapshot.scanner_firmware ?? null,
      currentSnapshot.scanner_connected === true,
      currentRadio.mode ?? null,
      currentRadio.screen ?? null,
      daemonControlSupported("scanner.front_panel.press"),
    ]);
    if (identity !== currentIdentity) {
      return;
    }
    renderFrontPanelInventory(entries);
    frontPanelInventoryIdentity = identity;
    frontPanelInventoryReady = true;
  } catch {
    clearFrontPanelInventory(
      "Front-panel inventory is unavailable; retrying automatically.",
    );
  } finally {
    frontPanelInventoryInProgress = false;
  }
}

function displayValue(value, fallback = "Unavailable") {
  if (value === null || value === undefined || value === "") {
    return fallback;
  }
  return String(value);
}

function setText(id, value, fallback = "Unavailable") {
  element(id).textContent = displayValue(value, fallback);
}

const RADIO_STATE_FIELD_TARGETS = Object.freeze({
  mode: "radio-mode",
  screen: "radio-screen-raw",
  screen_kind: "radio-screen",
  favorites_list: "radio-favorites-list",
  system: "radio-system",
  department: "radio-department",
  site: "radio-site",
  system_index: "radio-system-index",
  system_hold: "radio-system-hold",
  department_index: "radio-department-index",
  department_hold: "radio-department-hold",
  site_index: "radio-site-index",
  site_hold: "radio-site-hold",
  channel: "radio-channel",
  channel_index: "radio-channel-index",
  channel_number: "radio-channel-number",
  channel_kind: "radio-channel-kind",
  channel_hold: "radio-channel-hold",
  frequency: "radio-frequency",
  modulation: "radio-modulation",
  sub_audio_detected: "radio-sub-audio-detected",
  tone_out_tone_a: "radio-tone-out-tone-a",
  tone_out_tone_b: "radio-tone-out-tone-b",
  weather_mode: "radio-weather-mode",
  weather_same: "radio-weather-same",
  service_type: "radio-service-type",
  talkgroup_id: "radio-talkgroup-id",
  unit_id: "radio-unit-id",
  volume: "radio-volume",
  squelch: "radio-squelch",
  signal: "radio-signal",
  rssi: "radio-rssi",
  battery: "radio-battery",
  p25_status: "radio-p25-status",
  mute: "radio-mute",
  recording: "radio-recording",
});

const RADIO_SCREEN_PROFILES = Object.freeze({
  scanning: "Now scanning",
  search: "Quick Search",
  close_call: "Close Call",
  weather: "Weather",
  tone_out: "Tone-Out",
  waterfall: "Waterfall",
  unknown: "Scanner activity",
});

const RADIO_SCREEN_PRESENTATIONS = Object.freeze({
  search: Object.freeze({layout: "search", group: "rf"}),
  close_call: Object.freeze({layout: "search", group: "rf"}),
  weather: Object.freeze({layout: "weather", group: "special"}),
  tone_out: Object.freeze({layout: "tone_out", group: "special"}),
});

function normalizedScreenKind(value) {
  return typeof value === "string" && Object.hasOwn(RADIO_SCREEN_PROFILES, value)
    ? value
    : "unknown";
}

function normalizedRadioScanFallback(value) {
  return value === "simple" || value === "detail" ? value : "detail";
}

function normalizedRadioInspectionView(value) {
  return typeof value === "string" && RADIO_INSPECTION_VIEWS.includes(value)
    ? value
    : "auto";
}

function automaticRadioPresentation(screenKind = currentScreenKind) {
  const adaptive = Object.hasOwn(RADIO_SCREEN_PRESENTATIONS, screenKind)
    ? RADIO_SCREEN_PRESENTATIONS[screenKind]
    : undefined;
  if (adaptive !== undefined) {
    return adaptive;
  }
  return {
    layout: radioScanFallback,
    group: radioScanFallback === "detail" ? "hierarchy" : null,
  };
}

function applyRadioPresentation() {
  const panel = element("radio-activity-panel");
  const automatic = automaticRadioPresentation();
  const group =
    radioInspectionView === "auto" ? automatic.group : radioInspectionView;

  panel.dataset.displayLayout = automatic.layout;
  panel.dataset.radioView = radioInspectionView;
  panel.dataset.activeRadioGroup = group === null ? "none" : group;

  for (const view of RADIO_INSPECTION_VIEWS) {
    element(`radio-view-${view}`).setAttribute(
      "aria-pressed",
      String(view === radioInspectionView),
    );
  }
  for (const fieldGroup of RADIO_FIELD_GROUPS) {
    element(`radio-group-${fieldGroup}`).hidden = fieldGroup !== group;
  }
}

function initializeRadioViewControls() {
  radioScanFallback = normalizedRadioScanFallback(
    readStoredValue(RADIO_SCAN_FALLBACK_STORAGE_KEY),
  );
  const fallbackSelect = element("radio-scan-fallback-select");
  fallbackSelect.value = radioScanFallback;
  fallbackSelect.addEventListener("change", () => {
    radioScanFallback = normalizedRadioScanFallback(fallbackSelect.value);
    fallbackSelect.value = radioScanFallback;
    writeStoredValue(RADIO_SCAN_FALLBACK_STORAGE_KEY, radioScanFallback);
    applyRadioPresentation();
  });

  for (const view of RADIO_INSPECTION_VIEWS) {
    element(`radio-view-${view}`).addEventListener("click", () => {
      radioInspectionView = normalizedRadioInspectionView(view);
      applyRadioPresentation();
    });
  }
  applyRadioPresentation();
}

function toneOutDisplayValue(value) {
  if (typeof value === "number" && Number.isFinite(value) && value === 0) {
    return "Detect";
  }
  if (typeof value === "string") {
    const numeric = value.trim().match(
      /^([+-]?(?:\d+(?:\.\d*)?|\.\d+))(?:\s*hz)?$/i,
    );
    if (numeric !== null && Number(numeric[1]) === 0) {
      return "Detect";
    }
  }
  return value;
}

function specialRadioChannelDisplayValue(radio) {
  const text = (value) => {
    if (value === null || value === undefined || value === "") {
      return "";
    }
    return String(value);
  };
  const channel = text(radio.channel);
  const channelNumber = text(radio.channel_number);
  const frequency = text(radio.frequency);

  if (radio.screen_kind === "weather") {
    const prefix = channelNumber === "" ? "" : `WX ${channelNumber}`;
    return prefix === ""
      ? channel || frequency
      : channel === "" ? prefix : `${prefix}: ${channel}`;
  }
  if (radio.screen_kind === "tone_out") {
    const prefix = channelNumber === "" ? "" : `FTO ${channelNumber}`;
    return prefix === ""
      ? channel || frequency
      : channel === "" ? prefix : `${prefix}: ${channel}`;
  }
  if (radio.screen_kind === "search" || radio.screen_kind === "close_call") {
    return channel || frequency;
  }
  return channel;
}

function renderRadioProfile(value) {
  const screenKind = normalizedScreenKind(value);
  currentScreenKind = screenKind;
  element("radio-activity-panel").dataset.screenKind = screenKind;
  element("activity-title").textContent = RADIO_SCREEN_PROFILES[screenKind];
  applyRadioPresentation();
}

function renderRadioState(radio) {
  for (const [field, target] of Object.entries(RADIO_STATE_FIELD_TARGETS)) {
    let value = radio[field];
    let fallback = "Unavailable";

    if (field === "system") {
      fallback = "No active system";
    } else if (field === "channel") {
      value = specialRadioChannelDisplayValue(radio);
      fallback = "No active channel";
    } else if (field === "signal") {
      value = signalLabel(value);
    } else if (field === "rssi") {
      value = rssiLabel(value);
    } else if (field === "tone_out_tone_a" || field === "tone_out_tone_b") {
      value = toneOutDisplayValue(value);
    }

    setText(target, value, fallback);
  }
  renderRadioProfile(radio.screen_kind);
  updateThemeTelemetry(radio);
}

function booleanLabel(value, trueLabel, falseLabel) {
  if (value === true) {
    return trueLabel;
  }
  if (value === false) {
    return falseLabel;
  }
  return "Unavailable";
}

function signalLabel(value) {
  if (typeof value === "number" && Number.isFinite(value)) {
    return `${value} / 5`;
  }
  return "Unavailable";
}

function themeClamp(value, minimum = 0, maximum = 1) {
  return Math.max(minimum, Math.min(maximum, value));
}

function normalizedThemeSignal(value) {
  return typeof value === "number" && Number.isFinite(value)
    ? themeClamp(value / 5)
    : null;
}

function normalizedThemeRssi(value) {
  return typeof value === "number" && Number.isFinite(value)
    ? themeClamp(
      (value - THEME_RSSI_FLOOR_DBM) /
        (THEME_RSSI_CEILING_DBM - THEME_RSSI_FLOOR_DBM),
    )
    : null;
}

function smoothedThemeValue(previous, target, smooth) {
  if (target === null || previous === null || !smooth) return target;
  return previous + (target - previous) * THEME_TELEMETRY_SMOOTHING;
}

function themeTelemetryBand(value) {
  if (value === null) return "unknown";
  if (value <= 0.04) return "none";
  if (value < 0.32) return "weak";
  if (value < 0.58) return "fair";
  if (value < 0.82) return "good";
  return "strong";
}

function themeTelemetryActivity(radio, signal) {
  if (signal !== null && signal > 0.04) return "active";
  for (const field of ["channel", "frequency", "talkgroup_id", "unit_id"]) {
    if (radio[field] !== null && radio[field] !== undefined && radio[field] !== "") {
      return "active";
    }
  }
  return "idle";
}

function applyThemeTelemetry(detail) {
  const root = document.documentElement;
  pendingThemeTelemetry = null;
  root.dataset.themeTelemetry = "live";
  root.dataset.themeSignal = detail.signalBand;
  root.dataset.themeRssi = detail.rssiBand;
  root.dataset.themeActivity = detail.activity;
  root.dataset.themeScreen = detail.screenKind;
  root.dataset.themeSignalState = detail.signal === null ? "unavailable" : "available";
  root.dataset.themeRssiState = detail.rssi === null ? "unavailable" : "available";
  root.style.setProperty(
    "--theme-signal-normalized",
    detail.signal === null ? "0.5" : detail.signal.toFixed(4),
  );
  root.style.setProperty(
    "--theme-rssi-normalized",
    detail.rssi === null ? "0.5" : detail.rssi.toFixed(4),
  );
  root.style.setProperty(
    "--theme-activity-level",
    detail.activity === "active" ? "1" : "0",
  );
  window.dispatchEvent(new CustomEvent(THEME_TELEMETRY_EVENT, {detail}));
}

function updateThemeTelemetry(radio, {smooth = true} = {}) {
  const signalTarget = normalizedThemeSignal(radio.signal);
  const rssiTarget = normalizedThemeRssi(radio.rssi);
  const signal = smoothedThemeValue(
    themeTelemetryState?.signal ?? null,
    signalTarget,
    smooth,
  );
  const rssi = smoothedThemeValue(
    themeTelemetryState?.rssi ?? null,
    rssiTarget,
    smooth,
  );
  const detail = Object.freeze({
    version: THEME_TELEMETRY_VERSION,
    effects: themeEffectsMode,
    signal,
    rssi,
    signalBand: themeTelemetryBand(signal),
    rssiBand: themeTelemetryBand(rssi),
    activity: themeTelemetryActivity(radio, signal),
    screenKind: normalizedScreenKind(radio.screen_kind),
    mode: typeof radio.mode === "string" ? radio.mode : null,
    modulation: typeof radio.modulation === "string" ? radio.modulation : null,
  });
  themeTelemetryState = detail;
  if (document.hidden) {
    pendingThemeTelemetry = detail;
    document.documentElement.dataset.themeTelemetry = "paused";
    return detail;
  }
  applyThemeTelemetry(detail);
  return detail;
}

function finiteNumber(value, fallback = 0) {
  if (typeof value === "number" && Number.isFinite(value)) {
    return value;
  }
  return fallback;
}

function wholeNumber(value, fallback = 0) {
  const number = finiteNumber(value, fallback);
  return Math.max(0, Math.trunc(number));
}

function formatDuration(value) {
  const seconds = Math.max(0, finiteNumber(value));
  const wholeSeconds = Math.floor(seconds);
  const hours = Math.floor(wholeSeconds / 3600);
  const minutes = Math.floor((wholeSeconds % 3600) / 60);
  const remainder = wholeSeconds % 60;

  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(2, "0")}:${String(
      remainder,
    ).padStart(2, "0")}`;
  }
  return `${minutes}:${String(remainder).padStart(2, "0")}`;
}

function formatBytes(value) {
  const bytes = wholeNumber(value);
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KiB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
}

function formatRecordedAt(value) {
  if (typeof value !== "string" || value === "") {
    return "Unknown time";
  }
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return "Unknown time";
  }
  return parsed.toLocaleString();
}

function recordingName(identifier) {
  const parts = identifier.split("/");
  return parts[parts.length - 1] || identifier;
}

function recordingFileUrl(identifier) {
  const encoded = identifier
    .split("/")
    .map((component) => encodeURIComponent(component))
    .join("/");
  return webUrl(`api/v1/recordings/file/${encoded}`);
}

function setRecordingControls(recording) {
  const status = displayValue(recording.status, "unavailable").toLowerCase();
  const active = recording.active === true;
  const canStart =
    recordingStatusAvailable &&
    !recordingMutationInProgress &&
    recording.closed !== true &&
    !active &&
    ["idle", "stopped", "failed"].includes(status);
  const canStop =
    recordingStatusAvailable &&
    !recordingMutationInProgress &&
    active &&
    status === "recording";

  element("recording-start").disabled = !canStart;
  element("recording-stop").disabled = !canStop;
  element("recordings-refresh").disabled = recordingsRefreshInProgress;
  updateRecordingPaginationControls();
}

function renderRecording(recording, available = true) {
  currentRecording = record(recording);
  recordingStatusAvailable = available;
  const reliability = record(currentRecording.reliability);
  const status = displayValue(currentRecording.status, "Unavailable");

  element("recording-status").textContent = status;
  setText(
    "recording-elapsed",
    formatDuration(currentRecording.elapsed_seconds),
    "0:00",
  );
  setText("recording-packets", wholeNumber(currentRecording.packets), "0");
  setText("recording-samples", wholeNumber(currentRecording.samples), "0");
  setText(
    "recording-audio-duration",
    formatDuration(currentRecording.audio_duration_seconds),
    "0:00",
  );
  setText(
    "recording-rtp-loss",
    `${wholeNumber(reliability.packets_lost)} packets`,
  );
  setText(
    "recording-rtp-order",
    `${wholeNumber(reliability.duplicate_packets)} / ${wholeNumber(
      reliability.late_packets,
    )}`,
  );
  setText(
    "recording-rtp-invalid",
    `${wholeNumber(reliability.malformed_packets)} / ${wholeNumber(
      reliability.unexpected_source_packets,
    )}`,
  );
  setText(
    "recording-discontinuities",
    wholeNumber(reliability.timestamp_discontinuities),
    "0",
  );
  setText("recording-file", currentRecording.recording, "None");
  setRecordingControls(currentRecording);
}

function clearChildren(node) {
  while (node.firstChild !== null) {
    node.removeChild(node.firstChild);
  }
}

function makeRecordingActionLink(label, identifier, download = false) {
  const link = document.createElement("a");
  link.className = "recording-action";
  link.textContent = label;
  link.href = recordingFileUrl(identifier);
  if (download) {
    link.download = recordingName(identifier);
  }
  return link;
}

function playSavedRecording(identifier) {
  if (authenticationRequired || displayOnly) return;
  const player = element("saved-recording-player");
  const name = recordingName(identifier);
  savedPlaybackGeneration++;
  player.src = recordingFileUrl(identifier);
  player.load();
  element("saved-playback-status").textContent = `Loading ${name}.`;
  resumeSavedRecording();
}

function syncSavedPlaybackControls() {
  const player = element("saved-recording-player");
  const available = Boolean(player.getAttribute("src")) &&
    !authenticationRequired && !displayOnly;
  const toggle = element("saved-playback-toggle");
  toggle.disabled = !available || Boolean(player.error);
  toggle.textContent = player.ended ? "Replay saved recording" :
    player.paused ? "Resume saved recording" : "Pause saved recording";
  element("saved-playback-stop").disabled = !available;
}

function renderSavedPlaybackState() {
  const player = element("saved-recording-player");
  syncSavedPlaybackControls();
  // Events from an earlier source can still be queued after load()/Stop.
  // Inspect current element state rather than trusting an old event's name.
  if (!player.getAttribute("src")) return;
  element("saved-playback-status").textContent = player.error
    ? "Saved recording playback failed."
    : player.ended ? "Saved recording playback finished."
    : player.paused ? "Saved recording playback paused."
    : "Playing finalized recording.";
}

function resumeSavedRecording() {
  const player = element("saved-recording-player");
  if (authenticationRequired || displayOnly || !player.getAttribute("src")) return;
  const generation = ++savedPlaybackGeneration;
  void player.play().catch(() => {
    // A replaced source, explicit pause/stop or ended session owns the newer
    // status. An old play() rejection must not overwrite it or restart media.
    if (generation !== savedPlaybackGeneration) return;
    element("saved-playback-status").textContent = "Saved recording playback failed.";
    syncSavedPlaybackControls();
  });
  syncSavedPlaybackControls();
}

function pauseSavedRecording() {
  savedPlaybackGeneration++;
  element("saved-recording-player").pause();
  renderSavedPlaybackState();
}

function stopSavedRecording() {
  savedPlaybackGeneration++;
  const player = element("saved-recording-player");
  const selected = Boolean(player.getAttribute("src"));
  player.pause();
  player.removeAttribute("src");
  player.load();
  if (selected) element("saved-playback-status").textContent = "Saved recording playback stopped.";
  syncSavedPlaybackControls();
}

function recordingsPageCount(entries = recordingEntries) {
  return Math.max(1, Math.ceil(entries.length / RECORDINGS_PAGE_SIZE));
}

function normalizedRecordingPageIndex(value, entries = recordingEntries) {
  const numeric = Number.isFinite(value) ? Math.trunc(value) : 0;
  return Math.min(Math.max(0, numeric), recordingsPageCount(entries) - 1);
}

function recordingPageEntries(entries, pageIndex) {
  const normalized = normalizedRecordingPageIndex(pageIndex, entries);
  const start = normalized * RECORDINGS_PAGE_SIZE;
  return entries.slice(start, start + RECORDINGS_PAGE_SIZE);
}

function updateRecordingPaginationControls() {
  const pageCount = recordingsPageCount();
  recordingPageIndex = normalizedRecordingPageIndex(recordingPageIndex);
  const pageStatus = element("recordings-page-status");
  const pageStatusText = `Page ${recordingPageIndex + 1} of ${pageCount}`;
  if (pageStatus.textContent !== pageStatusText) {
    pageStatus.textContent = pageStatusText;
  }

  const previous = element("recordings-previous-page");
  const next = element("recordings-next-page");
  if (document.activeElement === previous || document.activeElement === next) {
    recordingPaginationFocusId = document.activeElement.id;
  }

  previous.disabled = recordingPageIndex === 0;
  next.disabled =
    recordingEntries.length === 0 || recordingPageIndex >= pageCount - 1;

  if (recordingPaginationFocusId === null) {
    return;
  }
  const focusedControl = element(recordingPaginationFocusId);
  if (!focusedControl.disabled) {
    recordingPaginationFocusId = null;
    return;
  }

  const alternate = focusedControl === previous ? next : previous;
  const refresh = element("recordings-refresh");
  const focusTarget = !alternate.disabled
    ? alternate
    : !refresh.disabled
      ? refresh
      : null;
  if (focusTarget !== null) {
    focusTarget.focus();
    recordingPaginationFocusId = null;
  }
}

function initializeRecordingPaginationControls() {
  element("recordings-previous-page").addEventListener("click", () => {
    recordingPageIndex = normalizedRecordingPageIndex(recordingPageIndex - 1);
    renderRecordingsPage();
  });
  element("recordings-next-page").addEventListener("click", () => {
    recordingPageIndex = normalizedRecordingPageIndex(recordingPageIndex + 1);
    renderRecordingsPage();
  });
}

function appendRecordingEntry(list, entry) {
  const identifier = entry.audio;
  const item = document.createElement("li");
  item.className = "recording-item";

  const details = document.createElement("div");
  details.className = "recording-item-details";

  const name = document.createElement("strong");
  name.className = "technical-value";
  name.textContent = recordingName(identifier);
  details.appendChild(name);

  const metadata = document.createElement("span");
  metadata.className = "recording-item-meta";
  metadata.textContent =
    `${formatRecordedAt(entry.recorded_at)} · ${
      entry.duration_seconds === null || entry.duration_seconds === undefined
        ? "Unknown duration"
        : formatDuration(entry.duration_seconds)
    } · ${formatBytes(entry.audio_size_bytes)}`;
  details.appendChild(metadata);
  item.appendChild(details);

  const actions = document.createElement("div");
  actions.className = "recording-item-actions";

  if (entry.playable === true) {
    const play = document.createElement("button");
    play.type = "button";
    play.className = "recording-action";
    play.textContent = "Play";
    play.addEventListener("click", () => {
      playSavedRecording(identifier);
    });
    actions.appendChild(play);
    actions.appendChild(makeRecordingActionLink("Download", identifier, true));
  } else {
    const unavailable = document.createElement("span");
    unavailable.className = "recording-unavailable";
    unavailable.textContent = "Not playable";
    actions.appendChild(unavailable);
  }

  item.appendChild(actions);
  list.appendChild(item);
}

function renderRecordingsPage() {
  const list = element("recordings-list");
  if (list.contains(document.activeElement)) {
    element("recordings-refresh").focus();
  }
  clearChildren(list);

  if (recordingEntries.length === 0) {
    const empty = document.createElement("li");
    empty.className = "recording-empty";
    empty.textContent = "No finalized recordings are available.";
    list.appendChild(empty);
    element("recordings-message").textContent = "No finalized recordings.";
    updateRecordingPaginationControls();
    return;
  }

  element("recordings-message").textContent =
    `${recordingEntries.length} recent of ${recordingTotalEntries} finalized ` +
    `recording${recordingTotalEntries === 1 ? "" : "s"}.`;
  for (const entry of recordingPageEntries(recordingEntries, recordingPageIndex)) {
    appendRecordingEntry(list, entry);
  }
  updateRecordingPaginationControls();
}

function renderRecordings(inventory) {
  const entries = (Array.isArray(inventory.entries) ? inventory.entries : [])
    .map((entry) => record(entry))
    .filter((entry) => typeof entry.audio === "string" && entry.audio !== "");
  const signature = JSON.stringify(entries);
  if (signature !== recordingInventorySignature) {
    recordingPageIndex = 0;
    recordingInventorySignature = signature;
  }
  recordingEntries = entries;
  recordingTotalEntries = wholeNumber(inventory.total_entries);
  recordingPageIndex = normalizedRecordingPageIndex(recordingPageIndex);
  renderRecordingsPage();
}

async function refreshRecordingStatus() {
  if (displayOnly || authenticationRequired) return;
  if (recordingRefreshInProgress || document.hidden) {
    return;
  }

  recordingRefreshInProgress = true;
  try {
    const response = await dashboardFetch(webUrl("api/v1/recording"), {
      method: "GET",
      headers: {Accept: "application/json"},
      cache: "no-store",
      credentials: "same-origin",
    });

    let payload = {};
    try {
      payload = await response.json();
    } catch {
      payload = {};
    }
    if (!response.ok) {
      throw new Error(errorMessage(payload, response));
    }
    renderRecording(record(payload).recording);
  } catch (error) {
    const message =
      error instanceof Error
        ? error.message
        : "Daemon recording status is unavailable.";
    element("recording-status").textContent = message;
    recordingStatusAvailable = false;
    setRecordingControls(currentRecording);
  } finally {
    recordingRefreshInProgress = false;
  }
}

async function refreshRecordings() {
  if (displayOnly || authenticationRequired) return;
  if (recordingsRefreshInProgress || document.hidden) {
    return;
  }

  recordingsRefreshInProgress = true;
  setRecordingControls(currentRecording);
  try {
    const response = await dashboardFetch(webUrl("api/v1/recordings"), {
      method: "GET",
      headers: {Accept: "application/json"},
      cache: "no-store",
      credentials: "same-origin",
    });

    let payload = {};
    try {
      payload = await response.json();
    } catch {
      payload = {};
    }
    if (!response.ok) {
      throw new Error(errorMessage(payload, response));
    }
    renderRecordings(record(payload).recordings);
  } catch (error) {
    const message =
      error instanceof Error
        ? error.message
        : "Finalized recordings are unavailable.";
    element("recordings-message").textContent = message;
  } finally {
    recordingsRefreshInProgress = false;
    setRecordingControls(currentRecording);
  }
}

async function performRecordingAction(action) {
  if (displayOnly || authenticationRequired) return;
  if (recordingMutationInProgress) {
    return;
  }

  recordingMutationInProgress = true;
  setRecordingControls(currentRecording);
  element("recording-status").textContent =
    action === "start" ? "Starting…" : "Stopping…";

  try {
    const response = await dashboardFetch(webUrl(`api/v1/recording/${action}`), {
      method: "POST",
      headers: {Accept: "application/json"},
      cache: "no-store",
      credentials: "same-origin",
    });

    let payload = {};
    try {
      payload = await response.json();
    } catch {
      payload = {};
    }
    if (!response.ok) {
      throw new Error(errorMessage(payload, response));
    }

    const wasActive = currentRecording.active === true;
    renderRecording(record(payload).recording);
    if (
      action === "stop" ||
      (wasActive && currentRecording.active !== true)
    ) {
      await refreshRecordings();
    }
  } catch (error) {
    const message =
      error instanceof Error
        ? error.message
        : "Daemon recording operation failed.";
    element("recording-status").textContent = message;
    await refreshRecordingStatus();
  } finally {
    recordingMutationInProgress = false;
    setRecordingControls(currentRecording);
  }
}

function daemonControlSupported(operation) {
  if (displayOnly || authenticationRequired) return false;
  const operations = Array.isArray(currentDaemonHello.control_operations)
    ? currentDaemonHello.control_operations
    : [];
  return (
    currentDaemonHello.read_only === false &&
    operations.includes(operation)
  );
}

function scannerIndexAvailable(value) {
  return Number.isInteger(value) && value >= 0 && value < 0xffffffff;
}

function setScannerCurrentSelection(scope, value) {
  const output = element(`scanner-current-${scope}`);
  const text = displayValue(value);
  output.textContent = text;
  output.title = text === "Unavailable" ? "" : text;
}

function setScannerFieldHoldState(scope, known, held) {
  const field = element(`radio-${scope}`).parentElement;
  if (field === null || field.dataset.holdScope !== scope) {
    throw new Error(`Missing scanner hold field for ${scope}`);
  }
  field.dataset.holdState = !known ? "unknown" : held ? "held" : "released";
}

function setScannerHoldControl(id, scope, available, known, held) {
  const button = element(id);
  const indicator = element(`${id}-state`);
  button.disabled = !available;
  button.textContent = held ? `Release ${scope}` : `Hold ${scope}`;
  button.setAttribute("aria-pressed", held ? "true" : "false");
  indicator.textContent = !known ? "Unknown" : held ? "Held" : "Not held";
  indicator.dataset.state = !known ? "unknown" : held ? "held" : "released";
}

function scannerNavigationControlId(direction, scope) {
  return scope === "channel"
    ? `scanner-${direction}`
    : `scanner-${direction}-${scope}`;
}

function setScannerNavigationControl(direction, scope, available) {
  element(scannerNavigationControlId(direction, scope)).disabled = !available;
}

function setScannerControls() {
  const radio = record(currentSnapshot.radio_state);
  const idle = !scannerControlMutationInProgress;
  const running = currentSnapshot.state === "running";
  const connected = currentSnapshot.scanner_connected === true;
  const canSelect = idle && running && connected;
  const canHold = daemonControlSupported("scanner.hold_state");
  const canNavigateForward = daemonControlSupported("scanner.next");
  const canNavigateBackward = daemonControlSupported("scanner.previous");
  const channelAvailable =
    scannerIndexAvailable(radio.channel_index) &&
    ["TGID", "ConvFrequency"].includes(radio.channel_kind);
  const navigationAvailable = {
    system: scannerIndexAvailable(radio.system_index),
    department:
      scannerIndexAvailable(radio.system_index) &&
      scannerIndexAvailable(radio.department_index),
    site: scannerIndexAvailable(radio.site_index),
    channel: channelAvailable,
  };
  const systemHeld = radio.system_hold === "On";
  const departmentHeld = radio.department_hold === "On";
  const siteHeld = radio.site_hold === "On";
  const channelHeld = radio.channel_hold === "On";
  const systemHoldKnown = systemHeld || radio.system_hold === "Off";
  const departmentHoldKnown =
    departmentHeld || radio.department_hold === "Off";
  const siteHoldKnown = siteHeld || radio.site_hold === "Off";
  const channelHoldKnown = channelHeld || radio.channel_hold === "Off";

  setScannerFieldHoldState("system", systemHoldKnown, systemHeld);
  setScannerFieldHoldState("department", departmentHoldKnown, departmentHeld);
  setScannerFieldHoldState("site", siteHoldKnown, siteHeld);
  setScannerFieldHoldState("channel", channelHoldKnown, channelHeld);

  setScannerCurrentSelection("system", radio.system);
  setScannerCurrentSelection("department", radio.department);
  setScannerCurrentSelection("site", radio.site);
  setScannerCurrentSelection("channel", radio.channel);

  setScannerHoldControl(
    "scanner-hold-system",
    "system",
    canSelect &&
      canHold &&
      systemHoldKnown &&
      (systemHeld || scannerIndexAvailable(radio.system_index)),
    systemHoldKnown,
    systemHeld,
  );
  setScannerHoldControl(
    "scanner-hold-department",
    "department",
    canSelect &&
      canHold &&
      departmentHoldKnown &&
      (departmentHeld || scannerIndexAvailable(radio.department_index)),
    departmentHoldKnown,
    departmentHeld,
  );
  setScannerHoldControl(
    "scanner-hold-site",
    "site",
    canSelect &&
      canHold &&
      siteHoldKnown &&
      (siteHeld || scannerIndexAvailable(radio.site_index)),
    siteHoldKnown,
    siteHeld,
  );
  setScannerHoldControl(
    "scanner-hold-channel",
    "channel",
    canSelect &&
      canHold &&
      channelHoldKnown &&
      (channelHeld || channelAvailable),
    channelHoldKnown,
    channelHeld,
  );
  for (const scope of ["system", "department", "site", "channel"]) {
    setScannerNavigationControl(
      "next",
      scope,
      canSelect && canNavigateForward && navigationAvailable[scope],
    );
    setScannerNavigationControl(
      "previous",
      scope,
      canSelect && canNavigateBackward && navigationAvailable[scope],
    );
  }
  element("scanner-reconnect").disabled = !(
    idle &&
    running &&
    daemonControlSupported("scanner.reconnect")
  );
}

function scannerControlAvailabilityMessage() {
  const operations = Array.isArray(currentDaemonHello.control_operations)
    ? currentDaemonHello.control_operations
    : [];
  if (
    currentDaemonHello.read_only !== false ||
    operations.length === 0
  ) {
    return "Scanner controls are unavailable.";
  }
  if (currentSnapshot.state !== "running") {
    return "Scanner controls require a running daemon runtime.";
  }
  if (currentSnapshot.scanner_connected !== true) {
    return daemonControlSupported("scanner.reconnect")
      ? "Scanner disconnected; reconnect remains available."
      : "Scanner controls are unavailable while disconnected.";
  }
  return "Scanner controls ready.";
}

async function performScannerControl(path, label, body = null) {
  if (displayOnly || authenticationRequired) return;
  if (scannerControlMutationInProgress) {
    return;
  }

  const eventGenerationAtStart = daemonEventGeneration;
  scannerControlMutationInProgress = true;
  setScannerControls();
  element("scanner-control-status").textContent = `${label}…`;

  try {
    const headers = {Accept: "application/json"};
    const options = {
      method: "POST",
      headers,
      cache: "no-store",
      credentials: "same-origin",
    };
    if (body !== null) {
      headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    const response = await dashboardFetch(webUrl(`api/v1/scanner/${path}`), options);

    let payload = {};
    try {
      payload = await response.json();
    } catch {
      payload = {};
    }
    if (!response.ok) {
      throw new Error(errorMessage(payload, response));
    }

    const control = record(record(payload).control);
    const snapshot = record(control.snapshot);
    if (Object.keys(snapshot).length === 0) {
      throw new Error("Scanner control omitted its authoritative snapshot.");
    }

    if (daemonEventGeneration === eventGenerationAtStart) {
      currentSnapshot = snapshot;
      renderSnapshot(currentSnapshot, `${label} completed.`);
    } else {
      await reconcileStatusAfterControl();
    }
    element("scanner-control-status").textContent = `Completed: ${label}.`;
  } catch (error) {
    const message =
      error instanceof Error
        ? error.message
        : "Scanner control failed.";
    await refreshStatus();
    element("scanner-control-status").textContent = message;
  } finally {
    scannerControlMutationInProgress = false;
    setScannerControls();
  }
}

function rssiLabel(value) {
  if (typeof value === "number" && Number.isFinite(value)) {
    return `${value} dBm`;
  }
  return "Unavailable";
}

function psiLabel(snapshot) {
  if (snapshot.psi_active === true) {
    const interval = displayValue(snapshot.psi_interval_ms, "?");
    return `Active · ${interval} ms`;
  }
  if (snapshot.psi_active === false) {
    return "Inactive";
  }
  return "Unavailable";
}

function setDashboardMessage(state, message) {
  const node = element("dashboard-message");
  node.dataset.state = state;
  node.textContent = message;
}

function setOverallStatus(state, label, message) {
  if (authenticationRequired) {
    state = "offline";
    label = "Login required";
    message = "Sign in again. Displayed data is stale.";
  }
  const badge = element("status-badge");
  document.documentElement.dataset.connectionState = state;
  badge.dataset.state = state;
  badge.textContent = label;
  setDashboardMessage(state, message);
}

function recordConnectionChange(source, label) {
  if (authenticationRequired || document.hidden || connectionHistoryState.get(source) === label) {
    return;
  }
  connectionHistoryState.set(source, label);
  appendConnectionHistoryEntry(label, new Date());
}

function appendConnectionHistoryEntry(label, date) {
  const time = document.createElement("time");
  time.dateTime = date.toISOString();
  time.textContent = date.toLocaleTimeString();
  const row = document.createElement("li");
  row.append(time, document.createTextNode(` · ${label}`));

  const events = element("scanner-connection-events");
  events.append(row);
  if (events.children.length > CONNECTION_HISTORY_LIMIT) events.removeChild(events.firstChild);
  element("scanner-connection-history").hidden = false;
}

function clearConnectionHistory() {
  connectionHistoryState.clear();
  lastObservedDaemonTransition = 0;
  const history = element("scanner-connection-history");
  history.open = false;
  history.hidden = true;
  element("scanner-connection-events").replaceChildren();
}

function recordScannerConnection(snapshot) {
  if (typeof snapshot.scanner_connected === "boolean") {
    recordConnectionChange(
      "status",
      snapshot.scanner_connected ? "Scanner connected" : "Scanner disconnected",
    );
  }
}

const DAEMON_LIFECYCLE_STATES = new Set([
  "idle", "starting", "running", "stopping", "stopped", "failed",
]);
const DAEMON_STATE_CHANGE_TIMESTAMP =
  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/;

function daemonStateChangeTime(snapshot) {
  const timestamp = snapshot.state_changed_at;
  const sequence = snapshot.transition_sequence;
  if (!DAEMON_LIFECYCLE_STATES.has(snapshot.state) ||
      !Number.isSafeInteger(sequence) || sequence <= 0 ||
      typeof timestamp !== "string" || !DAEMON_STATE_CHANGE_TIMESTAMP.test(timestamp)) {
    return null;
  }

  const wallTime = timestamp.slice(0, 19);
  const wallTimeAsUtc = new Date(`${wallTime}Z`);
  // Date can roll some invalid calendar dates into the following day or month.
  if (!Number.isFinite(wallTimeAsUtc.getTime()) ||
      wallTimeAsUtc.toISOString().slice(0, 19) !== wallTime) {
    return null;
  }
  const date = new Date(timestamp);
  return Number.isFinite(date.getTime()) ? date : null;
}

function recordDaemonTransition(snapshot) {
  if (authenticationRequired || document.hidden) return;
  const date = daemonStateChangeTime(snapshot);
  if (date === null || snapshot.transition_sequence <= lastObservedDaemonTransition) return;
  lastObservedDaemonTransition = snapshot.transition_sequence;
  appendConnectionHistoryEntry(`Daemon ${snapshot.state}`, date);
}

function renderDaemonStateChange(snapshot) {
  const target = element("daemon-state-changed-at");
  const date = daemonStateChangeTime(snapshot);
  if (date === null) {
    if (target.textContent !== "Unavailable") target.textContent = "Unavailable";
    return;
  }

  const canonical = date.toISOString();
  if (target.firstChild?.dateTime === canonical) return;
  const time = document.createElement("time");
  time.dateTime = canonical;
  time.textContent = date.toLocaleString(undefined, {dateStyle: "short", timeStyle: "medium"});
  target.replaceChildren(time);
}

function renderSnapshot(snapshot, message = null) {
  if (authenticationRequired) return;
  const radio = record(snapshot.radio_state);
  const audio = record(snapshot.audio);
  const router = record(snapshot.router);
  const recording = record(snapshot.recording);

  const connected = snapshot.scanner_connected === true;
  const defaultMessage = connected
    ? "Daemon and scanner status are available."
    : "The daemon is available, but the scanner is disconnected.";

  setOverallStatus(
    connected ? "online" : "offline",
    connected ? "Connected" : "Disconnected",
    message ?? defaultMessage,
  );

  setText(
    "scanner-connected",
    booleanLabel(snapshot.scanner_connected, "Connected", "Disconnected"),
  );
  setText("scanner-model", snapshot.scanner_model, "Unknown model");
  setText("scanner-firmware", snapshot.scanner_firmware, "Unknown firmware");
  setText("scanner-endpoint", snapshot.scanner_endpoint);

  renderRadioState(radio);
  updateAutomaticWaterfallMode(snapshot);

  setText("daemon-state", snapshot.state);
  setText("psi-state", psiLabel(snapshot));
  setText("audio-state", booleanLabel(audio.running, "Running", "Stopped"));
  setText("router-state", booleanLabel(router.running, "Running", "Stopped"));
  setText("transition-sequence", snapshot.transition_sequence);
  renderDaemonStateChange(snapshot);

  if (Object.keys(recording).length > 0) {
    renderRecording(recording);
  }

  setScannerControls();

  const updatedAt = new Date();
  const updateNode = element("last-update");
  updateNode.dateTime = updatedAt.toISOString();
  updateNode.textContent = updatedAt.toLocaleString();
}

function renderStatus(payload, {replaceSnapshot = true} = {}) {
  const daemon = record(payload.daemon);
  currentDaemonHello = record(daemon.hello);
  reconcileMimicDisplay();
  if (replaceSnapshot) {
    currentSnapshot = record(daemon.snapshot);
    recordScannerConnection(currentSnapshot);
    renderSnapshot(currentSnapshot);
  }
  if (!scannerControlMutationInProgress) {
    element("scanner-control-status").textContent =
      scannerControlAvailabilityMessage();
  }
  void refreshFrontPanelInventory();
}

function eventSequence(envelope, message) {
  if (
    typeof envelope.sequence === "number" &&
    Number.isInteger(envelope.sequence)
  ) {
    return envelope.sequence;
  }

  const parsed = Number.parseInt(message.lastEventId, 10);
  if (Number.isInteger(parsed)) {
    return parsed;
  }

  throw new Error("Daemon event omitted a valid sequence.");
}

function applyDaemonEvent(envelope, message) {
  const kind = envelope.kind;
  const payload = record(envelope.payload);
  const sequence = eventSequence(envelope, message);

  if (kind === "stream.snapshot") {
    currentSnapshot = payload;
    lastEventSequence = sequence;
    // A replacement stream can belong to a daemon with a fresh lifecycle sequence.
    lastObservedDaemonTransition = daemonStateChangeTime(payload) === null
      ? 0
      : payload.transition_sequence;
    const firstSnapshot = daemonEventGeneration === 0;
    daemonEventGeneration += 1;
    // The first snapshot and the initial status read may arrive in either order.
    if (!firstSnapshot) lastStatusInvalidation = daemonEventGeneration;
    recordScannerConnection(currentSnapshot);
    renderSnapshot(currentSnapshot, "Live daemon events are connected.");
    recordConnectionChange("events", "Live updates connected");
    return;
  }

  if (lastEventSequence !== null && sequence !== lastEventSequence + 1) {
    throw new Error(
      `Daemon event sequence gap: expected ${
        lastEventSequence + 1
      }, received ${sequence}.`,
    );
  }
  lastEventSequence = sequence;
  daemonEventGeneration += 1;

  if (kind === "daemon.transition") {
    lastStatusInvalidation = daemonEventGeneration;
    currentSnapshot = record(payload.snapshot);
    recordScannerConnection(currentSnapshot);
    recordDaemonTransition(currentSnapshot);
  } else if (kind === "scanner.connection") {
    // Transport recovery does not confirm the retained scanner screen.
    currentSnapshot = {
      ...currentSnapshot,
      scanner_connected: payload.connected,
      psi_active: false,
      scanner_endpoint: payload.endpoint ?? currentSnapshot.scanner_endpoint,
    };
    recordScannerConnection(currentSnapshot);
  } else if (kind === "scanner.psi") {
    currentSnapshot = {
      ...currentSnapshot,
      psi_active: true,
      radio_state: record(payload.state),
    };
  } else if (kind === "radio.state") {
    currentSnapshot = {
      ...currentSnapshot,
      radio_state: record(payload.current),
    };
  } else if (kind === "audio.state") {
    currentSnapshot = {
      ...currentSnapshot,
      audio: payload,
    };
  } else if (kind === "recording.state") {
    const wasActive = currentRecording.active === true;
    currentSnapshot = {
      ...currentSnapshot,
      recording: payload,
    };
    renderRecording(payload);
    if (wasActive && currentRecording.active !== true) {
      void refreshRecordings();
    }
    return;
  } else if (kind === "destination.health") {
    void refreshStatus();
    return;
  } else {
    return;
  }

  renderSnapshot(currentSnapshot, "Live daemon events are connected.");
}

function errorMessage(payload, response) {
  const detail = record(payload).detail;
  if (typeof detail === "string" && detail !== "") {
    return detail;
  }
  return `Status request failed with HTTP ${response.status}.`;
}

async function fetchStatusPayload() {
  const response = await dashboardFetch(webUrl("api/v1/status"), {
    method: "GET",
    headers: {Accept: "application/json"},
    cache: "no-store",
    credentials: "same-origin",
  });

  let payload = {};
  try {
    payload = await response.json();
  } catch {
    payload = {};
  }

  if (!response.ok) {
    throw new Error(errorMessage(payload, response));
  }
  return payload;
}

async function reconcileStatusAfterControl() {
  for (let attempt = 0; attempt < 3; attempt += 1) {
    const generation = daemonEventGeneration;
    let payload;
    try {
      payload = await fetchStatusPayload();
    } catch {
      // The scanner control has already completed successfully. Preserve the
      // event-derived projection and let normal status refresh reconcile later.
      return;
    }
    if (daemonEventGeneration === generation) {
      renderStatus(payload);
      return;
    }
  }

  // A busy event stream remained authoritative throughout reconciliation.
  // Preserve its ordered projection; periodic status refresh supplies the
  // next complete authoritative snapshot boundary.
}

async function refreshStatus() {
  if (authenticationRequired) return;
  if (refreshInProgress || document.hidden) {
    return;
  }

  refreshInProgress = true;
  const generation = daemonEventGeneration;

  try {
    const payload = await fetchStatusPayload();
    if (authenticationRequired || document.hidden || generation < lastStatusInvalidation) return;
    // Same-stream updates can supersede the snapshot while capabilities are still current.
    renderStatus(payload, {replaceSnapshot: daemonEventGeneration === generation});
  } catch (error) {
    if (authenticationRequired || document.hidden || daemonEventGeneration !== generation) return;
    updateAutomaticWaterfallMode(null);
    const message =
      error instanceof Error
        ? error.message
        : "The scanner daemon is unavailable.";

    setOverallStatus("offline", "Unavailable", nativeAccessMode
      ? `${message} Displayed data may be stale; retrying automatically.` : message);
    recordConnectionChange("status", "Status unavailable");
    setText("scanner-connected", "Unavailable");
    setText("daemon-state", "Unavailable");
    renderDaemonStateChange({});
    setText("psi-state", "Unavailable");
    setText("audio-state", "Unavailable");
    setText("router-state", "Unavailable");
    currentDaemonHello = {};
    reconcileMimicDisplay();
    clearFrontPanelInventory(
      "Front-panel inventory is unavailable while daemon status is unavailable.",
    );
    setScannerControls();
    if (!scannerControlMutationInProgress) {
      element("scanner-control-status").textContent =
        "Scanner controls are unavailable while daemon status is unavailable.";
    }
  } finally {
    refreshInProgress = false;
  }
}

function clearEventStreamRestartTimer() {
  if (eventStreamRestartTimer !== null) {
    window.clearTimeout(eventStreamRestartTimer);
    eventStreamRestartTimer = null;
  }
}

function scheduleEventStreamRestart(source) {
  if (eventSource !== source) {
    return;
  }

  const receivedEvent = lastEventSequence !== null;
  eventSource = null;
  eventStreamConnected = false;
  lastEventSequence = null;
  source.close();
  // An empty replacement stream has not superseded a valid HTTP status report.
  if (receivedEvent) {
    daemonEventGeneration += 1;
    lastStatusInvalidation = daemonEventGeneration;
    updateAutomaticWaterfallMode(null);
  }
  recordConnectionChange("events", "Live updates reconnecting");

  if (
    authenticationRequired ||
    document.hidden ||
    typeof EventSource === "undefined" ||
    eventStreamRestartTimer !== null
  ) {
    return;
  }

  eventStreamRestartTimer = window.setTimeout(() => {
    eventStreamRestartTimer = null;
    startEventStream();
  }, FALLBACK_REFRESH_INTERVAL_MS);
}

function stopEventStream() {
  clearEventStreamRestartTimer();

  const source = eventSource;
  eventSource = null;
  eventStreamConnected = false;
  lastEventSequence = null;
  source?.close();
  // Explicit shutdown retires an in-flight status read even between retries.
  daemonEventGeneration += 1;
  lastStatusInvalidation = daemonEventGeneration;
  updateAutomaticWaterfallMode(null);
}

function startEventStream() {
  if (eventSource === null) clearEventStreamRestartTimer();
  else stopEventStream();

  if (authenticationRequired || document.hidden || typeof EventSource === "undefined") {
    return;
  }

  const source = new EventSource(webUrl("api/v1/events"));
  eventSource = source;

  source.onopen = () => {
    if (eventSource !== source) {
      return;
    }
    eventStreamConnected = true;
  };

  source.onmessage = (message) => {
    if (eventSource !== source) {
      return;
    }
    try {
      const envelope = JSON.parse(message.data);
      if (record(envelope) !== envelope) {
        throw new Error("Daemon event envelope is not an object.");
      }
      eventStreamConnected = true;
      applyDaemonEvent(envelope, message);
    } catch {
      scheduleEventStreamRestart(source);
      void refreshStatus();
    }
  };

  source.onerror = () => {
    if (eventSource !== source) {
      return;
    }
    setDashboardMessage(
      "attention",
      "Live events are reconnecting; status polling remains active.",
    );
    scheduleEventStreamRestart(source);
    if (nativeAccessMode) void refreshStatus();
  };
}

function setAudioControls(status, active) {
  element("audio-playback-status").textContent = status;
  element("audio-play").disabled = active;
  element("audio-stop").disabled = !active;
}

function resetAudioTelemetry() {
  audioLastStreamSequence = null;
  audioLastPacketsDropped = null;
  audioLastPayloadBytesDropped = null;
  audioLastOverflows = null;
  audioPacketsReceived = 0;
  audioRtpMissingPackets = 0;
  audioLastTelemetryUpdate = 0;
  setText("audio-source", "Unavailable");
  setText("audio-packets", 0);
  setText("audio-queue-loss", "0 packets · 0 overflows");
  setText("audio-rtp-loss", "0 packets");
}

function pcmuMagicMatches(view) {
  return (
    view.getUint8(0) === 0x53 &&
    view.getUint8(1) === 0x44 &&
    view.getUint8(2) === 0x53 &&
    view.getUint8(3) === 0x50
  );
}

function parsePcmuFrame(frame) {
  if (!(frame instanceof Uint8Array) || frame.byteLength < PCMU_HEADER_BYTES) {
    throw new Error("PCMU frame is shorter than its fixed header.");
  }

  const view = new DataView(
    frame.buffer,
    frame.byteOffset,
    frame.byteLength,
  );

  if (!pcmuMagicMatches(view)) {
    throw new Error("PCMU frame magic is incompatible.");
  }

  const version = view.getUint8(4);
  const flags = view.getUint8(5);
  const headerSize = view.getUint16(6, false);
  const frameSize = view.getUint32(8, false);

  if (version !== PCMU_VERSION) {
    throw new Error(`Unsupported PCMU stream version: ${version}.`);
  }
  if ((flags & ~PCMU_KNOWN_FLAGS) !== 0) {
    throw new Error("PCMU frame contains unsupported flags.");
  }
  if (headerSize !== PCMU_HEADER_BYTES) {
    throw new Error("PCMU frame header size is invalid.");
  }
  if (frameSize !== frame.byteLength) {
    throw new Error("PCMU frame size is inconsistent.");
  }
  if (frameSize > PCMU_MAX_FRAME_BYTES) {
    throw new Error("PCMU frame exceeds the browser maximum.");
  }

  const streamSequence = view.getBigUint64(12, false);
  const expectedSequence = view.getUint16(38, false);
  const missingPackets = view.getUint32(40, false);
  const expectedTimestamp = view.getUint32(44, false);
  const missingSamples = view.getUint32(48, false);
  const packetsDropped = view.getBigUint64(52, false);
  const payloadBytesDropped = view.getBigUint64(60, false);
  const overflows = view.getBigUint64(68, false);
  const endpointSize = view.getUint16(76, false);
  const payloadSize = view.getUint32(78, false);

  if (streamSequence === 0n) {
    throw new Error("PCMU stream sequence must be greater than zero.");
  }
  if (
    (flags & PCMU_EXPECTED_SEQUENCE) === 0 &&
    expectedSequence !== 0
  ) {
    throw new Error("PCMU frame has an unexpected sequence value.");
  }
  if (missingPackets > 0 && (flags & PCMU_EXPECTED_SEQUENCE) === 0) {
    throw new Error("PCMU packet loss omitted its expected sequence.");
  }
  if (
    (flags & PCMU_EXPECTED_TIMESTAMP) === 0 &&
    expectedTimestamp !== 0
  ) {
    throw new Error("PCMU frame has an unexpected timestamp value.");
  }
  if (
    (missingSamples > 0 || (flags & PCMU_TIMESTAMP_BACKWARDS) !== 0) &&
    (flags & PCMU_EXPECTED_TIMESTAMP) === 0
  ) {
    throw new Error("PCMU timestamp discontinuity omitted its expectation.");
  }
  if (
    missingSamples > 0 &&
    (flags & PCMU_TIMESTAMP_BACKWARDS) !== 0
  ) {
    throw new Error("PCMU timestamp loss and backwards movement conflict.");
  }
  if (headerSize + endpointSize + payloadSize !== frameSize) {
    throw new Error("PCMU frame body sizes are inconsistent.");
  }

  const endpointStart = headerSize;
  const endpointEnd = endpointStart + endpointSize;
  const endpointBytes = frame.slice(endpointStart, endpointEnd);
  const payload = frame.slice(endpointEnd);
  const endpoint = new TextDecoder("utf-8", {fatal: true}).decode(
    endpointBytes,
  );

  if (endpoint.trim() === "") {
    throw new Error("PCMU packet endpoint is empty.");
  }

  return {
    streamSequence,
    flags,
    missingPackets,
    missingSamples,
    packetsDropped,
    payloadBytesDropped,
    overflows,
    endpoint,
    payload,
  };
}

class PcmuFrameParser {
  constructor(onFrame) {
    this.buffer = new Uint8Array(0);
    this.onFrame = onFrame;
  }

  push(chunk) {
    if (!(chunk instanceof Uint8Array)) {
      throw new Error("PCMU HTTP stream yielded non-binary data.");
    }

    const combined = new Uint8Array(this.buffer.byteLength + chunk.byteLength);
    combined.set(this.buffer, 0);
    combined.set(chunk, this.buffer.byteLength);
    this.buffer = combined;

    while (this.buffer.byteLength >= PCMU_HEADER_BYTES) {
      const view = new DataView(
        this.buffer.buffer,
        this.buffer.byteOffset,
        this.buffer.byteLength,
      );

      if (!pcmuMagicMatches(view)) {
        throw new Error("PCMU HTTP stream lost frame alignment.");
      }

      const frameSize = view.getUint32(8, false);
      if (
        frameSize < PCMU_HEADER_BYTES ||
        frameSize > PCMU_MAX_FRAME_BYTES
      ) {
        throw new Error("PCMU HTTP stream advertised an invalid frame size.");
      }

      if (this.buffer.byteLength < frameSize) {
        break;
      }

      const frame = this.buffer.slice(0, frameSize);
      this.buffer = this.buffer.slice(frameSize);
      this.onFrame(parsePcmuFrame(frame));
    }

    if (this.buffer.byteLength > PCMU_MAX_FRAME_BYTES) {
      throw new Error("PCMU HTTP stream exceeded the pending-frame limit.");
    }
  }

  finish() {
    if (this.buffer.byteLength !== 0) {
      throw new Error("PCMU HTTP stream ended with an incomplete frame.");
    }
  }
}

function decodePcmuSample(value) {
  const inverted = (~value) & 0xff;
  const sign = inverted & 0x80;
  const exponent = (inverted >> 4) & 0x07;
  const mantissa = inverted & 0x0f;
  let sample = ((mantissa << 3) + 0x84) << exponent;
  sample -= 0x84;
  if (sign !== 0) {
    sample = -sample;
  }
  return Math.max(-1, Math.min(1, sample / 32768));
}

class PcmuScriptProcessor {
  constructor(context) {
    this.buffer = new Float32Array(
      AUDIO_FALLBACK_BUFFER_CAPACITY_SAMPLES,
    );
    this.readIndex = 0;
    this.writeIndex = 0;
    this.queuedSamples = 0;
    this.phase = 0;
    this.started = false;
    this.sourceStep = PCMU_SAMPLE_RATE / context.sampleRate;

    this.node = context.createScriptProcessor(
      AUDIO_FALLBACK_SCRIPT_BUFFER_SIZE,
      0,
      1,
    );
    this.node.onaudioprocess = (event) => {
      this.process(event.outputBuffer.getChannelData(0));
    };
  }

  connect(destination) {
    this.node.connect(destination);
  }

  disconnect() {
    this.node.onaudioprocess = null;
    this.node.disconnect();
  }

  reset() {
    this.readIndex = 0;
    this.writeIndex = 0;
    this.queuedSamples = 0;
    this.phase = 0;
    this.started = false;
  }

  enqueueSample(sample) {
    if (this.queuedSamples === this.buffer.length) {
      this.readIndex = (this.readIndex + 1) % this.buffer.length;
      this.queuedSamples -= 1;
      this.phase = 0;
    }

    this.buffer[this.writeIndex] = sample;
    this.writeIndex = (this.writeIndex + 1) % this.buffer.length;
    this.queuedSamples += 1;
  }

  enqueueSilence(count) {
    const bounded = Math.min(count, this.buffer.length);
    for (let index = 0; index < bounded; index += 1) {
      this.enqueueSample(0);
    }
  }

  enqueuePayload(payload) {
    for (let index = 0; index < payload.length; index += 1) {
      this.enqueueSample(decodePcmuSample(payload[index]));
    }
  }

  enqueuePacket(payload, gapSamples, reset) {
    if (reset) {
      this.reset();
    }

    this.enqueueSilence(gapSamples);
    this.enqueuePayload(payload);
  }

  peek(offset) {
    const index = (this.readIndex + offset) % this.buffer.length;
    return this.buffer[index];
  }

  consumeOne() {
    if (this.queuedSamples === 0) {
      return;
    }
    this.readIndex = (this.readIndex + 1) % this.buffer.length;
    this.queuedSamples -= 1;
  }

  process(output) {
    if (
      !this.started &&
      this.queuedSamples >= AUDIO_FALLBACK_START_THRESHOLD_SAMPLES
    ) {
      this.started = true;
    }

    for (let index = 0; index < output.length; index += 1) {
      if (!this.started || this.queuedSamples < 2) {
        output[index] = 0;
        this.started = false;
        this.phase = 0;
        continue;
      }

      const first = this.peek(0);
      const second = this.peek(1);
      output[index] = first + (second - first) * this.phase;

      this.phase += this.sourceStep;
      while (this.phase >= 1 && this.queuedSamples > 1) {
        this.consumeOne();
        this.phase -= 1;
      }
    }
  }
}

function renderAudioTelemetry(frame) {
  const now = performance.now();
  if (now - audioLastTelemetryUpdate < 500 && audioPacketsReceived !== 1) {
    return;
  }

  audioLastTelemetryUpdate = now;
  setText("audio-source", frame.endpoint);
  setText("audio-packets", audioPacketsReceived);
  setText(
    "audio-queue-loss",
    `${frame.packetsDropped} packets · ${frame.overflows} overflows`,
  );
  setText("audio-rtp-loss", `${audioRtpMissingPackets} packets`);
}

function deliverPcmuFrame(frame) {
  if (audioWorkletNode === null && audioScriptProcessor === null) {
    throw new Error("Browser audio processor is unavailable.");
  }

  if (
    audioLastStreamSequence !== null &&
    frame.streamSequence <= audioLastStreamSequence
  ) {
    throw new Error("PCMU stream sequence did not advance.");
  }

  if (
    audioLastPacketsDropped !== null &&
    frame.packetsDropped < audioLastPacketsDropped
  ) {
    throw new Error("PCMU dropped-packet counter regressed.");
  }

  if (
    audioLastStreamSequence !== null &&
    audioLastPacketsDropped !== null
  ) {
    const skippedPublications =
      frame.streamSequence - audioLastStreamSequence - 1n;
    const newlyDroppedPackets =
      frame.packetsDropped - audioLastPacketsDropped;
    if (skippedPublications !== newlyDroppedPackets) {
      throw new Error(
        "PCMU stream gap does not match daemon queue-loss counters.",
      );
    }
  }
  if (
    audioLastPayloadBytesDropped !== null &&
    frame.payloadBytesDropped < audioLastPayloadBytesDropped
  ) {
    throw new Error("PCMU dropped-byte counter regressed.");
  }
  if (
    audioLastOverflows !== null &&
    frame.overflows < audioLastOverflows
  ) {
    throw new Error("PCMU overflow counter regressed.");
  }

  const localDroppedSamples =
    audioLastPayloadBytesDropped === null
      ? 0n
      : frame.payloadBytesDropped - audioLastPayloadBytesDropped;
  let gapSamples = BigInt(frame.missingSamples) + localDroppedSamples;
  let reset = (frame.flags & PCMU_TIMESTAMP_BACKWARDS) !== 0;

  if (gapSamples > BigInt(MAX_GAP_SAMPLES)) {
    reset = true;
    gapSamples = 0n;
  }

  audioLastStreamSequence = frame.streamSequence;
  audioLastPacketsDropped = frame.packetsDropped;
  audioLastPayloadBytesDropped = frame.payloadBytesDropped;
  audioLastOverflows = frame.overflows;
  audioPacketsReceived += 1;
  audioRtpMissingPackets += frame.missingPackets;

  if (audioWorkletNode !== null) {
    const payloadBuffer = frame.payload.buffer;
    audioWorkletNode.port.postMessage(
      {
        type: "packet",
        payload: payloadBuffer,
        gapSamples: Number(gapSamples),
        reset,
      },
      [payloadBuffer],
    );
  } else {
    audioScriptProcessor.enqueuePacket(
      frame.payload,
      Number(gapSamples),
      reset,
    );
  }

  if (audioPacketsReceived === 1) {
    setAudioControls("Playing", true);
  }
  renderAudioTelemetry(frame);
}

function releaseAudioResources() {
  if (audioAbortController !== null) {
    audioAbortController.abort();
    audioAbortController = null;
  }

  if (audioReader !== null) {
    void audioReader.cancel().catch(() => {});
    audioReader = null;
  }

  if (audioWorkletNode !== null) {
    audioWorkletNode.disconnect();
    audioWorkletNode = null;
  }

  if (audioScriptProcessor !== null) {
    audioScriptProcessor.disconnect();
    audioScriptProcessor = null;
  }

  if (audioContext !== null) {
    void audioContext.close().catch(() => {});
    audioContext = null;
  }
}

function stopAudioPlayback({suppressAutomatic = false} = {}) {
  if (suppressAutomatic && displayOnly && displayAudioAllowed) {
    writeSessionValue(DISPLAY_AUDIO_AUTO_SUPPRESSION_KEY, "suppressed");
  }
  audioPlaybackGeneration += 1;
  audioPlaybackActive = false;
  releaseAudioResources();
  setAudioControls("Stopped", false);
}

async function startAudioPlayback({automatic = false} = {}) {
  if (!displayAudioAllowed || authenticationRequired) return;
  if (audioPlaybackActive) {
    return;
  }

  if (typeof AudioContext === "undefined") {
    setAudioControls("Web Audio is not supported by this browser.", false);
    element("audio-play").disabled = true;
    return;
  }

  audioPlaybackActive = true;
  const generation = audioPlaybackGeneration + 1;
  audioPlaybackGeneration = generation;
  resetAudioTelemetry();
  setAudioControls("Connecting…", true);

  try {
    const context = new AudioContext({latencyHint: "interactive"});
    audioContext = context;

    if (
      context.audioWorklet !== undefined &&
      typeof AudioWorkletNode !== "undefined"
    ) {
      await context.audioWorklet.addModule(
        webUrl("assets/audio-worklet.js"),
      );
      if (generation !== audioPlaybackGeneration) {
        return;
      }

      const worklet = new AudioWorkletNode(context, "sds200-pcmu", {
        numberOfInputs: 0,
        numberOfOutputs: 1,
        outputChannelCount: [1],
      });
      audioWorkletNode = worklet;
      worklet.connect(context.destination);
    } else if (typeof context.createScriptProcessor === "function") {
      const processor = new PcmuScriptProcessor(context);
      audioScriptProcessor = processor;
      processor.connect(context.destination);
    } else {
      throw new Error(
        "Browser audio playback requires HTTPS or a compatible " +
        "Web Audio fallback.",
      );
    }

    await context.resume();

    if (generation !== audioPlaybackGeneration) {
      return;
    }

    const controller = new AbortController();
    audioAbortController = controller;

    const response = await dashboardFetch(webUrl("api/v1/audio"), {
      method: "GET",
      headers: {Accept: "application/octet-stream"},
      cache: "no-store",
      credentials: "same-origin",
      signal: controller.signal,
    });

    if (!response.ok) {
      let payload = {};
      try {
        payload = await response.json();
      } catch {
        payload = {};
      }
      throw new Error(errorMessage(payload, response));
    }

    if (response.body === null) {
      throw new Error("Audio response omitted its streaming body.");
    }

    setAudioControls("Buffering…", true);
    const reader = response.body.getReader();
    audioReader = reader;
    const parser = new PcmuFrameParser(deliverPcmuFrame);

    while (generation === audioPlaybackGeneration) {
      const result = await reader.read();
      if (result.done) {
        parser.finish();
        throw new Error("Audio stream ended.");
      }
      parser.push(result.value);
    }
  } catch (error) {
    if (generation !== audioPlaybackGeneration) {
      return;
    }

    const message =
      error instanceof Error
        ? error.message
        : "Browser audio playback failed.";
    setAudioControls(
      automatic
        ? `Automatic playback stopped: ${message} Use Play audio to retry.`
        : message,
      false,
    );
  } finally {
    if (generation === audioPlaybackGeneration) {
      audioPlaybackActive = false;
      releaseAudioResources();
      element("audio-play").disabled = false;
      element("audio-stop").disabled = true;
    }
  }
}

function initializeAudioPlayback() {
  resetAudioTelemetry();

  if (!displayAudioAllowed) {
    setAudioControls("Unavailable in a display-only session.", false);
    element("audio-play").disabled = true;
    element("audio-stop").disabled = true;
    return;
  }

  if (
    typeof AudioContext === "undefined" ||
    typeof AudioWorkletNode === "undefined"
  ) {
    setAudioControls("AudioWorklet is not supported by this browser.", false);
    element("audio-play").disabled = true;
    return;
  }

  setAudioControls("Stopped", false);
  const automaticAudio = document.getElementById("display-audio-auto-start");
  if (!(automaticAudio instanceof HTMLInputElement)) return;
  automaticAudio.checked =
    readStoredValue(DISPLAY_AUDIO_AUTO_START_STORAGE_KEY) === "enabled";
  automaticAudio.addEventListener("change", () => {
    writeStoredValue(
      DISPLAY_AUDIO_AUTO_START_STORAGE_KEY,
      automaticAudio.checked ? "enabled" : "disabled",
    );
    writeSessionValue(DISPLAY_AUDIO_AUTO_SUPPRESSION_KEY, null);
    if (automaticAudio.checked) void startAudioPlayback();
    else stopAudioPlayback();
  });
  if (
    automaticAudio.checked &&
    readSessionValue(DISPLAY_AUDIO_AUTO_SUPPRESSION_KEY) !== "suppressed"
  ) {
    void startAudioPlayback({automatic: true});
  }
}

function homeAssistantIntegrationPanelAvailable() {
  return document.getElementById(
    "home-assistant-integration-message",
  ) !== null;
}

function setHomeAssistantIntegrationMessage(message, state = "ready") {
  const node = element("home-assistant-integration-message");
  node.textContent = message;
  node.dataset.state = state;
}

function renderHomeAssistantIntegrationRecommendation() {
  const artifact = record(homeAssistantIntegrationStatus.artifact);
  const publication = record(homeAssistantIntegrationStatus.publication);
  const artifactDigest = artifact.digest;
  const available = typeof artifactDigest === "string";
  const currentDigest = publication.current_digest;
  const rollbackDigest = publication.rollback_digest;
  const recommended = element("home-assistant-integration-recommended");
  const state = element("home-assistant-integration-state");
  let action = null;
  let buttonLabel = "No action needed";
  let title = "Integration files are current";
  let copy =
    "If you just changed the installed files, restart Home Assistant Core. To add scanner audio, follow step 3.";
  let stateText = "Installed files match the packaged integration.";
  let stateKind = "ready";

  if (!available) {
    buttonLabel = "Status unavailable";
    title = "Setup status is unavailable";
    copy = "Use Refresh status to retry. Integration file actions become available after a successful refresh.";
    stateText = "Packaged integration identity is unavailable.";
    stateKind = "error";
  } else if (typeof currentDigest !== "string") {
    action = "install";
    buttonLabel = "Install integration";
    title = "Install the Home Assistant integration";
    copy =
      "This copies the packaged sdsctl integration into Home Assistant. Restart Home Assistant Core afterward.";
    stateText = "The sdsctl integration is not installed.";
    stateKind = "warning";
  } else if (currentDigest !== artifactDigest && typeof rollbackDigest === "string") {
    action = "maintenance";
    buttonLabel = "Review retained rollback";
    title = "Finish the previous maintenance step";
    copy =
      "A rollback copy already exists. Review it before installing another update so the recovery copy is not overwritten.";
    stateText = "An update is available, but a retained rollback needs review first.";
    stateKind = "warning";
  } else if (currentDigest !== artifactDigest) {
    action = "update";
    buttonLabel = `Update to ${displayValue(artifact.version, "packaged version")}`;
    title = "Update the Home Assistant integration";
    copy =
      "This replaces the installed files and retains the current version for rollback. Restart Home Assistant Core afterward.";
    stateText = "The installed integration differs from the packaged version.";
    stateKind = "warning";
  }

  state.textContent = stateText;
  state.dataset.state = stateKind;
  setText("home-assistant-next-step-title", title);
  setText("home-assistant-next-step-copy", copy);
  setText(
    "home-assistant-integration-version-summary",
    available
      ? `Packaged ${displayValue(artifact.version)} · Installed ${displayValue(publication.current_version, "not installed")}`
      : "Current versions unavailable",
  );
  recommended.textContent = buttonLabel;
  recommended.disabled = homeAssistantIntegrationBusy || action === null;
  delete recommended.dataset.confirming;
  if (action === null) {
    delete recommended.dataset.homeAssistantRecommendedAction;
  } else {
    recommended.dataset.homeAssistantRecommendedAction = action;
  }
}

function clearHomeAssistantIntegrationActionConfirmation() {
  const actions = {
    remove: ["home-assistant-integration-remove", "Remove"],
    "discard-rollback": [
      "home-assistant-integration-discard-rollback",
      "Discard rollback",
    ],
    "rotate-bridge-key": [
      "home-assistant-integration-rotate-key",
      "Rotate key",
    ],
  };
  for (const [buttonId, label] of Object.values(actions)) {
    const button = element(buttonId);
    button.textContent = label;
    delete button.dataset.confirming;
  }
  homeAssistantIntegrationArmedAction = null;
  renderHomeAssistantIntegrationRecommendation();
}

function confirmHomeAssistantIntegrationAction(action, guidance) {
  const buttons = {
    remove: "home-assistant-integration-remove",
    "discard-rollback": "home-assistant-integration-discard-rollback",
    "rotate-bridge-key": "home-assistant-integration-rotate-key",
  };
  if (homeAssistantIntegrationArmedAction === action) {
    clearHomeAssistantIntegrationActionConfirmation();
    return true;
  }

  clearHomeAssistantIntegrationActionConfirmation();
  homeAssistantIntegrationArmedAction = action;
  const button = element(buttons[action]);
  button.textContent = `Confirm ${button.textContent.toLowerCase()}`;
  button.dataset.confirming = "true";
  setHomeAssistantIntegrationMessage(
    `${guidance} Press “${button.textContent}” to continue.`,
    "warning",
  );
  return false;
}

function clearHomeAssistantBridgeKey() {
  if (!homeAssistantIntegrationPanelAvailable()) {
    return;
  }
  if (homeAssistantBridgeKeyClearTimer !== null) {
    window.clearTimeout(homeAssistantBridgeKeyClearTimer);
    homeAssistantBridgeKeyClearTimer = null;
  }
  const field = element("home-assistant-integration-bridge-key");
  field.value = "";
  field.type = "password";
  element("home-assistant-integration-show-key").disabled = true;
  element("home-assistant-integration-show-key").textContent = "Show";
  element("home-assistant-integration-copy-key").disabled = true;
}

function retainHomeAssistantBridgeKey(value) {
  clearHomeAssistantBridgeKey();
  const field = element("home-assistant-integration-bridge-key");
  field.value = value;
  element("home-assistant-integration-show-key").disabled = false;
  element("home-assistant-integration-copy-key").disabled = false;
  homeAssistantBridgeKeyClearTimer = window.setTimeout(
    clearHomeAssistantBridgeKey,
    60000,
  );
}

function setHomeAssistantIntegrationBusy(busy) {
  homeAssistantIntegrationBusy = busy;
  const artifact = record(homeAssistantIntegrationStatus.artifact);
  const publication = record(homeAssistantIntegrationStatus.publication);
  const unavailable = busy || typeof artifact.digest !== "string";
  const current = typeof publication.current_digest === "string";
  const rollback = typeof publication.rollback_digest === "string";

  element("home-assistant-integration-refresh").disabled = busy;
  element("home-assistant-integration-install").disabled = unavailable || current;
  element("home-assistant-integration-update").disabled =
    unavailable || !current || rollback;
  element("home-assistant-integration-rollback").disabled = unavailable || !rollback;
  element("home-assistant-integration-remove").disabled =
    unavailable || !current || rollback;
  element("home-assistant-integration-discard-rollback").disabled =
    busy || !rollback;
  element("home-assistant-integration-reveal-key").disabled = busy;
  element("home-assistant-integration-rotate-key").disabled = busy;
  element("home-assistant-integration-use-artifact").disabled =
    busy || typeof artifact.digest !== "string";
  element("home-assistant-integration-use-current").disabled =
    busy || !current;
  element("home-assistant-integration-use-rollback").disabled =
    busy || !rollback;
  element("home-assistant-integration-use-bridge").disabled =
    busy || typeof homeAssistantIntegrationStatus.bridge_key_digest !== "string";
  renderHomeAssistantIntegrationRecommendation();
}

function renderHomeAssistantIntegrationStatus(payload) {
  homeAssistantIntegrationStatus = record(payload);
  const artifact = record(homeAssistantIntegrationStatus.artifact);
  const publication = record(homeAssistantIntegrationStatus.publication);
  const missing = typeof artifact.digest === "string" ? "Absent" : "Unavailable";
  setText(
    "home-assistant-integration-artifact-version",
    artifact.version,
  );
  setText(
    "home-assistant-integration-artifact-digest",
    artifact.digest,
  );
  setText(
    "home-assistant-integration-current-version",
    publication.current_version,
    missing,
  );
  setText(
    "home-assistant-integration-current-digest",
    publication.current_digest,
    missing,
  );
  setText(
    "home-assistant-integration-rollback-version",
    publication.rollback_version,
    missing,
  );
  setText(
    "home-assistant-integration-rollback-digest",
    publication.rollback_digest,
    missing,
  );
  setText(
    "home-assistant-integration-bridge-digest",
    homeAssistantIntegrationStatus.bridge_key_digest,
  );
  setHomeAssistantIntegrationBusy(homeAssistantIntegrationBusy);
}

async function performRecommendedHomeAssistantIntegrationAction() {
  if (homeAssistantIntegrationBusy) {
    return;
  }
  const button = element("home-assistant-integration-recommended");
  const action = button.dataset.homeAssistantRecommendedAction;
  if (action === "maintenance") {
    const maintenance = element("home-assistant-integration-maintenance");
    maintenance.open = true;
    element("home-assistant-integration-discard-rollback").focus();
    setHomeAssistantIntegrationMessage(
      "Review the retained rollback. Choose Rollback to restore it or Discard rollback to remove it before updating.",
      "warning",
    );
    return;
  }
  if (!["install", "update"].includes(action)) {
    return;
  }
  if (button.dataset.confirming !== "true") {
    button.dataset.confirming = "true";
    button.textContent = `Confirm ${action}`;
    setHomeAssistantIntegrationMessage(
      `${action === "install" ? "Install" : "Update"} the packaged integration files? Home Assistant Core will not be restarted automatically. Press “${button.textContent}” to continue.`,
      "warning",
    );
    return;
  }

  const artifact = record(homeAssistantIntegrationStatus.artifact);
  if (typeof artifact.digest !== "string") {
    setHomeAssistantIntegrationMessage(
      "The packaged integration identity is unavailable. Refresh status before trying again.",
      "error",
    );
    return;
  }
  element("home-assistant-integration-confirm").value = artifact.digest;
  await performHomeAssistantIntegrationAction(action);
}

async function homeAssistantIntegrationRequest(path, options = {}) {
  const response = await dashboardFetch(webUrl(path), {
    cache: "no-store",
    credentials: "same-origin",
    ...options,
    headers: {
      Accept: "application/json",
      ...(options.headers || {}),
    },
  });
  let payload = {};
  try {
    payload = await response.json();
  } catch {
    payload = {};
  }
  if (!response.ok) {
    throw new Error(errorMessage(payload, response));
  }
  return payload;
}

async function refreshHomeAssistantIntegrationStatus() {
  if (!homeAssistantIntegrationPanelAvailable() || homeAssistantIntegrationBusy) {
    return;
  }
  clearHomeAssistantIntegrationActionConfirmation();
  setHomeAssistantIntegrationBusy(true);
  setHomeAssistantIntegrationMessage("Reading exact lifecycle status.", "working");
  try {
    const payload = await homeAssistantIntegrationRequest(
      "api/v1/home-assistant/integration",
      {method: "GET"},
    );
    renderHomeAssistantIntegrationStatus(payload);
    setHomeAssistantIntegrationMessage(
      "Lifecycle status is current. Core was not restarted or reloaded.",
    );
  } catch (error) {
    renderHomeAssistantIntegrationStatus({});
    setHomeAssistantIntegrationMessage(
      error instanceof Error ? error.message : "Lifecycle status failed.",
      "error",
    );
  } finally {
    setHomeAssistantIntegrationBusy(false);
  }
}

async function performHomeAssistantIntegrationAction(action) {
  if (homeAssistantIntegrationBusy) {
    return;
  }
  const confirmation = element("home-assistant-integration-confirm").value;
  if (confirmation.length !== 64) {
    setHomeAssistantIntegrationMessage(
      "Select or paste the exact 64-character SHA-256 confirmation first.",
      "error",
    );
    return;
  }
  if (["remove", "discard-rollback"].includes(action)) {
    const guidance =
      action === "remove"
        ? "Move the exact installed integration into the rollback slot?"
        : "Permanently discard the exact retained rollback integration?";
    if (!confirmHomeAssistantIntegrationAction(action, guidance)) {
      return;
    }
  }

  setHomeAssistantIntegrationBusy(true);
  setHomeAssistantIntegrationMessage(`Executing ${action}.`, "working");
  try {
    const payload = await homeAssistantIntegrationRequest(
      `api/v1/home-assistant/integration/${action}`,
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({confirm: confirmation}),
      },
    );
    element("home-assistant-integration-confirm").value = "";
    renderHomeAssistantIntegrationStatus({
      ...homeAssistantIntegrationStatus,
      publication: record(payload.publication),
    });
    setHomeAssistantIntegrationMessage(
      `${displayValue(payload.action, action)} completed. ` +
        "Restart Home Assistant Core explicitly before relying on the change.",
    );
  } catch (error) {
    setHomeAssistantIntegrationMessage(
      error instanceof Error ? error.message : `${action} failed.`,
      "error",
    );
  } finally {
    setHomeAssistantIntegrationBusy(false);
  }
}

async function revealHomeAssistantIntegrationBridgeKey() {
  if (homeAssistantIntegrationBusy) {
    return;
  }
  setHomeAssistantIntegrationBusy(true);
  clearHomeAssistantBridgeKey();
  setHomeAssistantIntegrationMessage("Reading bridge key.", "working");
  try {
    const payload = await homeAssistantIntegrationRequest(
      "api/v1/home-assistant/integration/bridge-key/reveal",
      {method: "POST"},
    );
    if (typeof payload.bridge_key !== "string") {
      throw new Error("Bridge-key response was invalid.");
    }
    retainHomeAssistantBridgeKey(payload.bridge_key);
    setHomeAssistantIntegrationMessage(
      "Bridge key is concealed below and will be cleared in 60 seconds.",
    );
  } catch (error) {
    setHomeAssistantIntegrationMessage(
      error instanceof Error ? error.message : "Bridge-key reveal failed.",
      "error",
    );
  } finally {
    setHomeAssistantIntegrationBusy(false);
  }
}

async function rotateHomeAssistantIntegrationBridgeKey() {
  if (homeAssistantIntegrationBusy) {
    return;
  }
  const confirmation = element("home-assistant-integration-confirm").value;
  if (confirmation.length !== 64) {
    setHomeAssistantIntegrationMessage(
      "Select or paste the exact bridge-key SHA-256 confirmation first.",
      "error",
    );
    return;
  }
  if (
    !confirmHomeAssistantIntegrationAction(
      "rotate-bridge-key",
      "Rotate the private bridge key now?",
    )
  ) {
    return;
  }
  setHomeAssistantIntegrationBusy(true);
  clearHomeAssistantBridgeKey();
  setHomeAssistantIntegrationMessage("Rotating bridge key.", "working");
  try {
    const payload = await homeAssistantIntegrationRequest(
      "api/v1/home-assistant/integration/bridge-key/rotate",
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({confirm: confirmation}),
      },
    );
    if (typeof payload.bridge_key !== "string") {
      throw new Error("Bridge-key rotation response was invalid.");
    }
    retainHomeAssistantBridgeKey(payload.bridge_key);
    element("home-assistant-integration-confirm").value = "";
    homeAssistantIntegrationStatus.bridge_key_digest =
      payload.bridge_key_digest;
    setText(
      "home-assistant-integration-bridge-digest",
      payload.bridge_key_digest,
    );
    setHomeAssistantIntegrationMessage(
      "Bridge key rotated. Copy it now, restart this App immediately, then " +
        "complete integration reauthentication.",
    );
  } catch (error) {
    setHomeAssistantIntegrationMessage(
      error instanceof Error ? error.message : "Bridge-key rotation failed.",
      "error",
    );
  } finally {
    setHomeAssistantIntegrationBusy(false);
  }
}

function useHomeAssistantIntegrationConfirmation(source) {
  clearHomeAssistantIntegrationActionConfirmation();
  const artifact = record(homeAssistantIntegrationStatus.artifact);
  const publication = record(homeAssistantIntegrationStatus.publication);
  const values = {
    artifact: artifact.digest,
    current: publication.current_digest,
    rollback: publication.rollback_digest,
    bridge: homeAssistantIntegrationStatus.bridge_key_digest,
  };
  const value = values[source];
  if (typeof value === "string") {
    element("home-assistant-integration-confirm").value = value;
    setHomeAssistantIntegrationMessage(
      `Selected the exact ${source} SHA-256 identity.`,
    );
  }
}

function initializeHomeAssistantIntegrationLifecycle() {
  if (!homeAssistantIntegrationPanelAvailable()) {
    return;
  }
  element("home-assistant-integration-refresh").addEventListener("click", () => {
    void refreshHomeAssistantIntegrationStatus();
  });
  element("home-assistant-integration-recommended").addEventListener(
    "click",
    () => void performRecommendedHomeAssistantIntegrationAction(),
  );
  element("home-assistant-integration-confirm").addEventListener(
    "input",
    clearHomeAssistantIntegrationActionConfirmation,
  );
  for (const button of document.querySelectorAll(
    "[data-home-assistant-integration-action]",
  )) {
    button.addEventListener("click", () => {
      void performHomeAssistantIntegrationAction(
        button.dataset.homeAssistantIntegrationAction,
      );
    });
  }
  for (const source of ["artifact", "current", "rollback", "bridge"]) {
    element(`home-assistant-integration-use-${source}`).addEventListener(
      "click",
      () => useHomeAssistantIntegrationConfirmation(source),
    );
  }
  element("home-assistant-integration-reveal-key").addEventListener(
    "click",
    () => void revealHomeAssistantIntegrationBridgeKey(),
  );
  element("home-assistant-integration-rotate-key").addEventListener(
    "click",
    () => void rotateHomeAssistantIntegrationBridgeKey(),
  );
  element("home-assistant-integration-show-key").addEventListener("click", () => {
    const field = element("home-assistant-integration-bridge-key");
    const showing = field.type === "text";
    field.type = showing ? "password" : "text";
    element("home-assistant-integration-show-key").textContent =
      showing ? "Show" : "Hide";
  });
  element("home-assistant-integration-copy-key").addEventListener(
    "click",
    async () => {
      const value = element("home-assistant-integration-bridge-key").value;
      if (value === "") {
        return;
      }
      try {
        await navigator.clipboard.writeText(value);
        setHomeAssistantIntegrationMessage(
          "Bridge key copied. It will still be cleared from this page shortly.",
        );
      } catch {
        setHomeAssistantIntegrationMessage(
          "Clipboard access failed. Select the revealed key manually.",
          "error",
        );
      }
    },
  );
  void refreshHomeAssistantIntegrationStatus();
}

function homeAssistantAdvancedPanelAvailable() {
  return document.getElementById("home-assistant-advanced-message") !== null;
}

function setHomeAssistantAdvancedMessage(message, state = "ready") {
  const node = element("home-assistant-advanced-message");
  node.textContent = message;
  node.dataset.state = state;
}

function clearHomeAssistantAdvancedConfirmation() {
  homeAssistantAdvancedArmedAction = null;
  for (const [buttonId, label] of [
    ["home-assistant-advanced-rotate-identity", "Rotate identity"],
    ["home-assistant-advanced-rotate-password", "Create or rotate operator password"],
    ["home-assistant-advanced-rotate-display-password", "Create or rotate display password"],
    ["home-assistant-advanced-rotate-client", "Rotate selected client"],
  ]) {
    const button = element(buttonId);
    if (buttonId === "home-assistant-advanced-rotate-identity") {
      const lifecycle = record(homeAssistantAdvancedStatus.lifecycle);
      button.textContent = lifecycle.identity_present === true
        ? label
        : "Initialize identity";
    } else {
      button.textContent = label;
    }
    delete button.dataset.confirming;
  }
}

function confirmHomeAssistantAdvancedAction(action, buttonId, guidance) {
  if (homeAssistantAdvancedArmedAction === action) {
    clearHomeAssistantAdvancedConfirmation();
    return true;
  }
  clearHomeAssistantAdvancedConfirmation();
  homeAssistantAdvancedArmedAction = action;
  const button = element(buttonId);
  button.textContent = `Confirm ${button.textContent.toLowerCase()}`;
  button.dataset.confirming = "true";
  setHomeAssistantAdvancedMessage(
    `${guidance} Press “${button.textContent}” to continue.`,
    "warning",
  );
  return false;
}

function clearHomeAssistantAdvancedSecrets() {
  if (!homeAssistantAdvancedPanelAvailable()) {
    return;
  }
  if (homeAssistantAdvancedSecretTimer !== null) {
    window.clearTimeout(homeAssistantAdvancedSecretTimer);
    homeAssistantAdvancedSecretTimer = null;
  }
  homeAssistantAdvancedEnrollment = null;
  for (const id of [
    "home-assistant-advanced-password",
    "home-assistant-advanced-client-credential",
  ]) {
    const field = element(id);
    field.value = "";
    field.type = "password";
  }
  element("home-assistant-advanced-client-profile").value = "";
  element("home-assistant-advanced-show-password").disabled = true;
  element("home-assistant-advanced-show-password").textContent = "Show";
  for (const id of [
    "home-assistant-advanced-copy-password",
    "home-assistant-advanced-copy-credential",
    "home-assistant-advanced-copy-profile",
    "home-assistant-advanced-download-client",
    "home-assistant-advanced-clear-client",
  ]) {
    element(id).disabled = true;
  }
}

function retainHomeAssistantAdvancedSecretTimer() {
  if (homeAssistantAdvancedSecretTimer !== null) {
    window.clearTimeout(homeAssistantAdvancedSecretTimer);
  }
  homeAssistantAdvancedSecretTimer = window.setTimeout(
    clearHomeAssistantAdvancedSecrets,
    60000,
  );
}

function retainHomeAssistantAdvancedPassword(password) {
  clearHomeAssistantAdvancedSecrets();
  element("home-assistant-advanced-password").value = password;
  element("home-assistant-advanced-show-password").disabled = false;
  element("home-assistant-advanced-copy-password").disabled = false;
  retainHomeAssistantAdvancedSecretTimer();
}

function retainHomeAssistantAdvancedEnrollment(payload) {
  clearHomeAssistantAdvancedSecrets();
  homeAssistantAdvancedEnrollment = Object.freeze({
    clientId: payload.client_id,
    credential: payload.credential,
    certificate: payload.certificate,
    profile: payload.profile,
  });
  element("home-assistant-advanced-client-credential").value =
    payload.credential;
  element("home-assistant-advanced-client-profile").value = payload.profile;
  for (const id of [
    "home-assistant-advanced-copy-credential",
    "home-assistant-advanced-copy-profile",
    "home-assistant-advanced-download-client",
    "home-assistant-advanced-clear-client",
  ]) {
    element(id).disabled = false;
  }
  retainHomeAssistantAdvancedSecretTimer();
}

function setHomeAssistantAdvancedBusy(busy) {
  homeAssistantAdvancedBusy = busy;
  const lifecycle = record(homeAssistantAdvancedStatus.lifecycle);
  element("home-assistant-advanced-use-identity").disabled =
    busy || lifecycle.identity_present !== true;
  for (const id of [
    "home-assistant-advanced-rotate-identity",
    "home-assistant-advanced-rotate-password",
    "home-assistant-advanced-rotate-display-password",
    "home-assistant-advanced-issue-client",
    "home-assistant-advanced-rotate-client",
  ]) {
    element(id).disabled = busy;
  }
  for (const button of document.querySelectorAll(
    "[data-home-assistant-advanced-client-action]",
  )) {
    button.disabled = busy;
  }
}

function renderHomeAssistantAdvancedClients(clients) {
  const container = element("home-assistant-advanced-clients");
  container.replaceChildren();
  if (clients.length === 0) {
    container.textContent = "No clients configured.";
    return;
  }
  for (const client of clients) {
    const item = record(client);
    const clientId = typeof item.client_id === "string" ? item.client_id : "";
    if (clientId === "") {
      continue;
    }
    const row = document.createElement("div");
    row.className = "advanced-access-client-row";
    const description = document.createElement("span");
    const scopes = Array.isArray(item.scopes) ? item.scopes.join(", ") : "observe";
    description.textContent = `${clientId} · ${scopes} · ` +
      (item.revoked === true ? "revoked" : "active");
    const select = document.createElement("button");
    select.type = "button";
    select.textContent = "Select";
    select.dataset.homeAssistantAdvancedClientAction = "select";
    select.addEventListener("click", () => {
      element("home-assistant-advanced-client-id").value = clientId;
      element("home-assistant-advanced-client-scope").value =
        Array.isArray(item.scopes) && item.scopes.includes("control")
          ? "control"
          : "observe";
      clearHomeAssistantAdvancedConfirmation();
      setHomeAssistantAdvancedMessage(`Selected ${clientId}.`);
    });
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.textContent = item.revoked === true ? "Restore" : "Revoke";
    toggle.dataset.homeAssistantAdvancedClientAction = "revoke";
    toggle.addEventListener("click", () => {
      void setHomeAssistantAdvancedClientRevoked(
        clientId,
        item.revoked !== true,
      );
    });
    row.append(description, select, toggle);
    container.append(row);
  }
}

function renderHomeAssistantAdvancedStatus(payload) {
  homeAssistantAdvancedStatus = record(payload);
  const configuration = record(homeAssistantAdvancedStatus.configuration);
  const publication = record(homeAssistantAdvancedStatus.publication);
  const lifecycle = record(homeAssistantAdvancedStatus.lifecycle);
  const clients = Array.isArray(lifecycle.clients) ? lifecycle.clients : [];
  const activeClients = clients.filter(
    (client) => record(client).revoked !== true,
  ).length;
  setText(
    "home-assistant-advanced-remote",
    configuration.remote_daemon_enabled === true ? "Enabled" : "Disabled",
  );
  setText(
    "home-assistant-advanced-remote-port",
    publication.remote_daemon_host_port,
    "Disabled",
  );
  setText(
    "home-assistant-advanced-dashboard",
    configuration.native_dashboard_enabled === true ? "Enabled" : "Disabled",
  );
  setText(
    "home-assistant-advanced-dashboard-port",
    publication.native_dashboard_host_port,
    "Disabled",
  );
  setText(
    "home-assistant-advanced-identity",
    lifecycle.certificate_sha256,
    "Not initialized",
  );
  setText("home-assistant-advanced-client-count", activeClients);
  setText(
    "home-assistant-advanced-password-state",
    lifecycle.dashboard_password_present === true ? "Configured" : "Not configured",
  );
  setText(
    "home-assistant-advanced-display-password-state",
    lifecycle.display_password_present === true ? "Configured" : "Not configured",
  );
  element("home-assistant-advanced-use-identity").disabled =
    homeAssistantAdvancedBusy || lifecycle.identity_present !== true;
  element("home-assistant-advanced-download-certificate").hidden =
    lifecycle.identity_present !== true;
  renderHomeAssistantAdvancedClients(clients);
  clearHomeAssistantAdvancedConfirmation();
  setHomeAssistantAdvancedBusy(homeAssistantAdvancedBusy);
}

async function refreshHomeAssistantAdvancedStatus() {
  if (!homeAssistantAdvancedPanelAvailable() || homeAssistantAdvancedBusy) {
    return;
  }
  setHomeAssistantAdvancedBusy(true);
  setHomeAssistantAdvancedMessage("Reading redacted advanced-access status.", "working");
  try {
    const payload = await homeAssistantIntegrationRequest(
      "api/v1/home-assistant/advanced-access",
      {method: "GET"},
    );
    renderHomeAssistantAdvancedStatus(payload);
    setHomeAssistantAdvancedMessage("Advanced-access status is current.");
  } catch (error) {
    setHomeAssistantAdvancedMessage(
      error instanceof Error ? error.message : "Advanced-access status failed.",
      "error",
    );
  } finally {
    setHomeAssistantAdvancedBusy(false);
  }
}

async function rotateHomeAssistantAdvancedIdentity() {
  if (homeAssistantAdvancedBusy) {
    return;
  }
  const confirmation = element("home-assistant-advanced-confirm").value;
  if (confirmation !== "INITIALIZE" && confirmation.length !== 64) {
    setHomeAssistantAdvancedMessage(
      "Select INITIALIZE or the exact current certificate SHA-256 first.",
      "error",
    );
    return;
  }
  const configuration = record(homeAssistantAdvancedStatus.configuration);
  const identityRestartRequired =
    configuration.remote_daemon_enabled === true ||
    configuration.native_dashboard_enabled === true;
  if (!confirmHomeAssistantAdvancedAction(
    "identity",
    "home-assistant-advanced-rotate-identity",
    "Create and select a new private TLS server identity?" +
      (identityRestartRequired
        ? " Download the new certificate for every client, then restart this App."
        : ""),
  )) {
    return;
  }
  setHomeAssistantAdvancedBusy(true);
  try {
    const payload = await homeAssistantIntegrationRequest(
      "api/v1/home-assistant/advanced-access/identity/rotate",
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({confirm: confirmation}),
      },
    );
    element("home-assistant-advanced-confirm").value = "";
    renderHomeAssistantAdvancedStatus(record(payload.status));
    setHomeAssistantAdvancedMessage(
      payload.restart_required === true
        ? "Server identity rotated. Restart this App before relying on it."
        : "Server identity initialized. Continue with password and client setup.",
    );
  } catch (error) {
    setHomeAssistantAdvancedMessage(
      error instanceof Error ? error.message : "Identity rotation failed.",
      "error",
    );
  } finally {
    setHomeAssistantAdvancedBusy(false);
  }
}

async function rotateHomeAssistantAdvancedPassword(display = false) {
  const configuration = record(homeAssistantAdvancedStatus.configuration);
  if (homeAssistantAdvancedBusy || !confirmHomeAssistantAdvancedAction(
    display ? "display-password" : "password",
    display ? "home-assistant-advanced-rotate-display-password" :
      "home-assistant-advanced-rotate-password",
    (display ? "Replace the display-only password?" : "Replace the operator password?") +
      (configuration.native_dashboard_enabled === true
        ? " Save its one-time value, then restart this App."
        : ""),
  )) {
    return;
  }
  setHomeAssistantAdvancedBusy(true);
  clearHomeAssistantAdvancedSecrets();
  try {
    const payload = await homeAssistantIntegrationRequest(
      display ? "api/v1/home-assistant/advanced-access/display-password/rotate" :
        "api/v1/home-assistant/advanced-access/password/rotate",
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({confirm: display ? "ROTATE DISPLAY" : "ROTATE"}),
      },
    );
    if (typeof payload.password !== "string") {
      throw new Error("Dashboard password response was invalid.");
    }
    retainHomeAssistantAdvancedPassword(payload.password);
    renderHomeAssistantAdvancedStatus(record(payload.status));
    setHomeAssistantAdvancedMessage(
      (display ? "Display password" : "Operator password") +
        " is concealed below and clears in 60 seconds. Restart this App " +
        "if the native dashboard is enabled.",
    );
  } catch (error) {
    setHomeAssistantAdvancedMessage(
      error instanceof Error ? error.message : "Password rotation failed.",
      "error",
    );
  } finally {
    setHomeAssistantAdvancedBusy(false);
  }
}

async function issueHomeAssistantAdvancedClient(replace) {
  if (homeAssistantAdvancedBusy) {
    return;
  }
  const clientId = element("home-assistant-advanced-client-id").value;
  if (clientId === "") {
    setHomeAssistantAdvancedMessage("Enter an exact client ID first.", "error");
    return;
  }
  if (replace && !confirmHomeAssistantAdvancedAction(
    "client",
    "home-assistant-advanced-rotate-client",
    `Replace the credential for ${clientId}?`,
  )) {
    return;
  }
  setHomeAssistantAdvancedBusy(true);
  clearHomeAssistantAdvancedSecrets();
  try {
    const payload = await homeAssistantIntegrationRequest(
      "api/v1/home-assistant/advanced-access/clients",
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({
          client_id: clientId,
          control: element("home-assistant-advanced-client-scope").value === "control",
          replace,
          confirm: clientId,
        }),
      },
    );
    if (
      typeof payload.client_id !== "string" ||
      typeof payload.credential !== "string" ||
      typeof payload.certificate !== "string" ||
      typeof payload.profile !== "string"
    ) {
      throw new Error("Client enrollment response was invalid.");
    }
    retainHomeAssistantAdvancedEnrollment(payload);
    renderHomeAssistantAdvancedStatus(record(payload.status));
    setHomeAssistantAdvancedMessage(
      "Client material is available once below and clears in 60 seconds. " +
        "Copy or download it now." +
        (payload.restart_required === true
          ? " Restart this App to activate the credential change."
          : ""),
    );
  } catch (error) {
    setHomeAssistantAdvancedMessage(
      error instanceof Error ? error.message : "Client enrollment failed.",
      "error",
    );
  } finally {
    setHomeAssistantAdvancedBusy(false);
  }
}

async function setHomeAssistantAdvancedClientRevoked(clientId, revoked) {
  if (homeAssistantAdvancedBusy) {
    return;
  }
  setHomeAssistantAdvancedBusy(true);
  try {
    const payload = await homeAssistantIntegrationRequest(
      `api/v1/home-assistant/advanced-access/clients/${encodeURIComponent(clientId)}/revoked`,
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({revoked, confirm: clientId}),
      },
    );
    renderHomeAssistantAdvancedStatus(record(payload.status));
    setHomeAssistantAdvancedMessage(
      `${clientId} ${revoked ? "revoked" : "restored"}. ` +
        (payload.reload_requested === true
          ? "The remote listener reload was requested."
          : payload.restart_required === true
            ? "Restart this App to activate the remote listener."
            : "The change will apply when remote access is enabled."),
    );
  } catch (error) {
    setHomeAssistantAdvancedMessage(
      error instanceof Error ? error.message : "Client update failed.",
      "error",
    );
  } finally {
    setHomeAssistantAdvancedBusy(false);
  }
}

async function copyHomeAssistantAdvancedValue(id, label) {
  const value = element(id).value;
  if (value === "") {
    return;
  }
  try {
    await navigator.clipboard.writeText(value);
    setHomeAssistantAdvancedMessage(`${label} copied. It clears shortly.`);
  } catch {
    setHomeAssistantAdvancedMessage(
      `Clipboard access failed. Select the ${label.toLowerCase()} manually.`,
      "error",
    );
  }
}

function downloadHomeAssistantAdvancedText(filename, value) {
  const url = URL.createObjectURL(new Blob([value], {type: "text/plain"}));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 0);
}

function downloadHomeAssistantAdvancedClient() {
  const enrollment = homeAssistantAdvancedEnrollment;
  if (enrollment === null) {
    return;
  }
  downloadHomeAssistantAdvancedText("remote-client.toml", enrollment.profile);
  downloadHomeAssistantAdvancedText("server.crt", enrollment.certificate);
  downloadHomeAssistantAdvancedText("client.secret", `${enrollment.credential}\n`);
  setHomeAssistantAdvancedMessage(
    "Requested three client-file downloads. Store client.secret privately as mode 0600.",
  );
}

function initializeHomeAssistantAdvancedAccess() {
  if (!homeAssistantAdvancedPanelAvailable()) {
    return;
  }
  element("home-assistant-advanced-use-identity").addEventListener("click", () => {
    const lifecycle = record(homeAssistantAdvancedStatus.lifecycle);
    const digest = lifecycle.certificate_sha256;
    if (typeof digest === "string") {
      element("home-assistant-advanced-confirm").value = digest;
      setHomeAssistantAdvancedMessage("Selected the current certificate SHA-256.");
    }
  });
  element("home-assistant-advanced-confirm").addEventListener(
    "input",
    clearHomeAssistantAdvancedConfirmation,
  );
  element("home-assistant-advanced-rotate-identity").addEventListener(
    "click",
    () => void rotateHomeAssistantAdvancedIdentity(),
  );
  element("home-assistant-advanced-rotate-password").addEventListener(
    "click",
    () => void rotateHomeAssistantAdvancedPassword(),
  );
  element("home-assistant-advanced-rotate-display-password").addEventListener(
    "click", () => void rotateHomeAssistantAdvancedPassword(true),
  );
  element("home-assistant-advanced-issue-client").addEventListener(
    "click",
    () => void issueHomeAssistantAdvancedClient(false),
  );
  element("home-assistant-advanced-rotate-client").addEventListener(
    "click",
    () => void issueHomeAssistantAdvancedClient(true),
  );
  element("home-assistant-advanced-show-password").addEventListener(
    "click",
    () => {
      const field = element("home-assistant-advanced-password");
      const showing = field.type === "text";
      field.type = showing ? "password" : "text";
      element("home-assistant-advanced-show-password").textContent =
        showing ? "Show" : "Hide";
    },
  );
  element("home-assistant-advanced-copy-password").addEventListener(
    "click",
    () => void copyHomeAssistantAdvancedValue(
      "home-assistant-advanced-password",
      "Dashboard password",
    ),
  );
  element("home-assistant-advanced-copy-credential").addEventListener(
    "click",
    () => void copyHomeAssistantAdvancedValue(
      "home-assistant-advanced-client-credential",
      "Client credential",
    ),
  );
  element("home-assistant-advanced-copy-profile").addEventListener(
    "click",
    () => void copyHomeAssistantAdvancedValue(
      "home-assistant-advanced-client-profile",
      "Client profile",
    ),
  );
  element("home-assistant-advanced-download-client").addEventListener(
    "click",
    downloadHomeAssistantAdvancedClient,
  );
  element("home-assistant-advanced-clear-client").addEventListener(
    "click",
    clearHomeAssistantAdvancedSecrets,
  );
  element("home-assistant-advanced-confirm").value = "INITIALIZE";
  clearHomeAssistantAdvancedSecrets();
  void refreshHomeAssistantAdvancedStatus();
}

let connectedClientsRefreshInProgress = false;

function formatConnectionAge(value) {
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0) {
    return "Unavailable";
  }
  const seconds = Math.floor(value);
  if (!Number.isSafeInteger(seconds)) {
    return "Unavailable";
  }
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const clock = [hours, minutes, seconds % 60]
    .map(part => String(part).padStart(2, "0")).join(":");
  return days > 0 ? `${days}d ${clock}` : clock;
}

async function refreshConnectedClients() {
  const status = document.getElementById("connected-clients-status");
  if (!status || connectedClientsRefreshInProgress || document.hidden) {
    return;
  }
  connectedClientsRefreshInProgress = true;
  const list = element("connected-clients-list");
  try {
    const response = await dashboardFetch(webUrl("api/v1/home-assistant/connected-clients"), {
      cache: "no-store",
      headers: {Accept: "application/json"},
      signal: AbortSignal.timeout(5000),
    });
    if (!response.ok) {
      throw new Error("Connected-client status is unavailable.");
    }
    const payload = await response.json();
    if (typeof payload.active !== "boolean" || !Array.isArray(payload.clients)) {
      throw new Error("Invalid connected-client status.");
    }
    const rows = [];
    for (const client of payload.clients) {
      const row = document.createElement("section");
      row.className = "connected-client";
      const name = document.createElement("strong");
      name.textContent = client.client_id;
      const access = document.createElement("p");
      access.textContent = `Access: ${client.scopes.join(", ")} · ${client.connections} connection(s)`;
      const services = document.createElement("p");
      services.textContent = Object.entries(client.services)
        .map(([service, count]) => `${service}: ${count}`).join(" · ");
      const age = document.createElement("p");
      age.textContent = `Oldest current connection: ${formatConnectionAge(client.connected_seconds)}`;
      age.title = "Elapsed time (days and HH:MM:SS).";
      row.append(name, access, services, age);
      rows.push(row);
    }
    list.replaceChildren(...rows);
    status.textContent = !payload.active ? "Remote-daemon service is inactive."
      : payload.clients.length === 0 ? "No remote clients connected."
        : `${payload.clients.length} connected client(s) · refreshes every 5 seconds`;
  } catch {
    list.replaceChildren();
    status.textContent = "Connected-client status is unavailable. Retrying automatically.";
  } finally {
    connectedClientsRefreshInProgress = false;
  }
}

document.addEventListener("visibilitychange", () => {
  reconcileMimicDisplay();
  if (document.hidden) {
    document.documentElement.dataset.themeTelemetry = "paused";
    clearHomeAssistantBridgeKey();
    clearHomeAssistantAdvancedSecrets();
    stopEventStream();
    stopWaterfallStream({status: "Open this pane to start the waterfall stream."});
    return;
  }

  if (pendingThemeTelemetry !== null) applyThemeTelemetry(pendingThemeTelemetry);
  else updateThemeTelemetry(record(currentSnapshot.radio_state), {smooth: false});

  void refreshStatus();
  void refreshRecordingStatus();
  void refreshRecordings();
  startEventStream();
  reconcileWaterfallDemand();
});

window.addEventListener("pagehide", () => {
  mimicPageSuspended = true;
  document.documentElement.dataset.themeTelemetry = "paused";
  reconcileMimicDisplay();
  clearHomeAssistantBridgeKey();
  clearHomeAssistantAdvancedSecrets();
  stopEventStream();
  stopWaterfallStream({status: "Waterfall stream closed."});
  stopAudioPlayback();
  stopSavedRecording();
});

window.addEventListener("pageshow", () => {
  mimicPageSuspended = false;
  reconcileMimicDisplay();
});

element("audio-play").addEventListener("click", () => {
  void startAudioPlayback();
});
element("audio-stop").addEventListener("click", () => {
  stopAudioPlayback({suppressAutomatic: true});
});
element("recording-start").addEventListener("click", () => {
  void performRecordingAction("start");
});
element("recording-stop").addEventListener("click", () => {
  void performRecordingAction("stop");
});
element("recordings-refresh").addEventListener("click", () => {
  void refreshRecordings();
});
initializeRecordingPaginationControls();
function performScannerHoldState(scope) {
  const radio = record(currentSnapshot.radio_state);
  const current = radio[`${scope}_hold`];
  if (current !== "On" && current !== "Off") {
    return;
  }
  const held = current !== "On";
  const action = held ? "Hold" : "Release";
  void performScannerControl(
    `hold/${scope}`,
    `${action} ${scope}`,
    {held},
  );
}

element("scanner-hold-system").addEventListener("click", () => {
  performScannerHoldState("system");
});
element("scanner-hold-department").addEventListener("click", () => {
  performScannerHoldState("department");
});
element("scanner-hold-site").addEventListener("click", () => {
  performScannerHoldState("site");
});
element("scanner-hold-channel").addEventListener("click", () => {
  performScannerHoldState("channel");
});
for (const scope of ["system", "department", "site", "channel"]) {
  for (const direction of ["previous", "next"]) {
    element(scannerNavigationControlId(direction, scope)).addEventListener(
      "click",
      () => {
        const action = direction === "previous" ? "Previous" : "Next";
        void performScannerControl(
          `${direction}/${scope}`,
          `${action} ${scope}`,
        );
      },
    );
  }
}
element("scanner-reconnect").addEventListener("click", () => {
  void performScannerControl("reconnect", "Reconnect scanner");
});

const savedRecordingPlayer = element("saved-recording-player");
for (const event of ["play", "pause", "ended", "error", "emptied"]) {
  savedRecordingPlayer.addEventListener(event, () => {
    if (event === "pause" && savedRecordingPlayer.paused) savedPlaybackGeneration++;
    renderSavedPlaybackState();
  });
}
element("saved-playback-toggle").addEventListener("click", () => {
  if (savedRecordingPlayer.paused || savedRecordingPlayer.ended) resumeSavedRecording();
  else pauseSavedRecording();
});
element("saved-playback-stop").addEventListener("click", stopSavedRecording);
syncSavedPlaybackControls();


window.setInterval(() => {
  if (activeWorkspacePane === "diagnostics") {
    void refreshConnectedClients();
  }
}, 5000);

function initializeMimicDisplay() {
  // Server-selected internal candidate only. No storage/query/config shortcut.
  const mode = document.documentElement.dataset.sdsctlSupplemental;
  const supplemental = mode !== undefined;
  const unavailable = () => {
    const notice = document.createElement("p");
    notice.className = "notice notice-error";
    notice.setAttribute("role", "alert");
    notice.textContent = "Supplemental Mimic-SDS could not start. No supplemental reader was selected; administrator review is required.";
    element("pane-scanner").prepend(notice);
  };
  if (supplemental && (!["cached", "demand"].includes(mode) ||
      !window.sdsctlSupplemental || !window.sdsctlMimic)) { unavailable(); return; }
  if (!window.sdsctlMimic) return;
  const options = {
    host: element("pane-scanner"), standard: element("radio-activity-panel"),
    url: webUrl("api/v1/display-frame"), request: dashboardFetch,
  };
  if (supplemental) {
    options.supplementalRoot = webRootUrl.href;
    options.supplementalDemand = mode === "demand";
  }
  try { mimicDisplay = window.sdsctlMimic.create(options); }
  catch (error) { if (!supplemental) throw error; unavailable(); }
}

initializeMimicDisplay();
void initializeNativeSession();
initializeWaterfallWorkspace();
initializeWorkspace();
initializeAutomaticWaterfallSwitch();
initializeThemeEffectsControl();
initializeThemeControl();
initializeRadioViewControls();
initializeAudioPlayback();
initializeHomeAssistantIntegrationLifecycle();
initializeHomeAssistantAdvancedAccess();
renderRecording({}, false);
setScannerControls();
void refreshStatus();
void refreshRecordingStatus();
void refreshRecordings();
startEventStream();

window.setInterval(() => {
  if (!eventStreamConnected) {
    void refreshStatus();
  }
}, FALLBACK_REFRESH_INTERVAL_MS);

window.setInterval(() => {
  void refreshStatus();
  if (currentRecording.active !== true) {
    void refreshRecordingStatus();
  }
}, RECONCILE_INTERVAL_MS);

window.setInterval(() => {
  if (currentRecording.active === true) {
    void refreshRecordingStatus();
  }
}, RECORDING_REFRESH_INTERVAL_MS);
