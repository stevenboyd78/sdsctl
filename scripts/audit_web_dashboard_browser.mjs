#!/usr/bin/env node

/**
 * Run the dashboard and Home Assistant waterfall-card acceptance in one Chrome.
 *
 * This intentionally uses only Node built-ins and Chrome DevTools Protocol.
 * It writes no screenshots; the 48-image documentation gallery remains the
 * responsibility of generate_web_dashboard_screenshots.py.
 */

import {spawn} from "node:child_process";
import {createHash} from "node:crypto";
import {constants as fsConstants} from "node:fs";
import {access, mkdir, mkdtemp, rm, writeFile} from "node:fs/promises";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import process from "node:process";
import {fileURLToPath, pathToFileURL} from "node:url";

export const THEMES = Object.freeze([
  "system",
  "lcars",
  "matrix",
  "first-responder",
  "amateur-radio",
  "pip-boy-inspired",
  "cinematic-mission-control",
  "cinematic-cyberpunk-night",
  "cinematic-synthwave",
  "cinematic-cold-war-radar",
  "cinematic-dieselpunk-command",
  "cinematic-steampunk-telegraph",
  "cinematic-retro-arcade",
  "cinematic-y2k-media",
  "cinematic-mecha-operations",
  "cinematic-comic-book",
  "cinematic-wizarding-archive",
  "cinematic-gothic-cathedral",
  "cinematic-fantasy-cartographer",
  "cinematic-desert-empire",
  "cinematic-carrier-air-wing",
  "cinematic-motorsport-pit-wall",
  "cinematic-noir-detective",
  "cinematic-art-deco-radio",
  "cinematic-solarpunk",
  "cinematic-national-parks",
  "cinematic-galactic-operations",
  "cinematic-tactical-field",
]);

export const VIEWPORTS = Object.freeze([
  Object.freeze({name: "full-hd", width: 1920, height: 1080, dpr: 1}),
  Object.freeze({name: "desktop-windowed", width: 1920, height: 900, dpr: 1}),
  Object.freeze({name: "laptop", width: 1366, height: 768, dpr: 1}),
  Object.freeze({name: "scanner-landscape", width: 800, height: 480, dpr: 1}),
  Object.freeze({name: "phone", width: 390, height: 844, dpr: 2}),
]);

const OPERATOR_DRAWER_VIEWPORTS = Object.freeze([
  ...VIEWPORTS,
  Object.freeze({name: "zoomed", width: 400, height: 240, dpr: 1}),
]);

const HERO_PANORAMA_SCENES = Object.freeze([
  Object.freeze({theme: "cinematic-carrier-air-wing", scene: "carrier-air-wing"}),
  Object.freeze({theme: "cinematic-tactical-field", scene: "tactical-field"}),
  Object.freeze({theme: "cinematic-wizarding-archive", scene: "wizarding-archive"}),
  Object.freeze({theme: "cinematic-galactic-operations", scene: "galactic-operations"}),
  Object.freeze({theme: "cinematic-mission-control", scene: "mission-control"}),
  Object.freeze({theme: "cinematic-cyberpunk-night", scene: "cyberpunk-night"}),
  Object.freeze({theme: "cinematic-synthwave", scene: "synthwave"}),
]);

const HERO_PANORAMA_BOUNDARIES = Object.freeze([
  Object.freeze({width: 1280, height: 720, panorama: true}),
  Object.freeze({width: 1440, height: 960, panorama: true}),
  Object.freeze({width: 1440, height: 961, panorama: false}),
  Object.freeze({width: 1279, height: 720, panorama: false}),
  Object.freeze({width: 1280, height: 719, panorama: false}),
]);

export const PANES = Object.freeze([
  "scanner",
  "controls",
  "waterfall",
  "recordings",
  "diagnostics",
]);

const LCARS_NAVIGATION_TRANSITION_WIDTHS = Object.freeze([703, 704, 705]);

const RADIO_FIELD_IDS = Object.freeze([
  "radio-mode",
  "radio-screen-raw",
  "radio-screen",
  "radio-favorites-list",
  "radio-system",
  "radio-department",
  "radio-site",
  "radio-system-index",
  "radio-system-hold",
  "radio-department-index",
  "radio-department-hold",
  "radio-site-index",
  "radio-site-hold",
  "radio-channel",
  "radio-channel-index",
  "radio-channel-number",
  "radio-channel-kind",
  "radio-channel-hold",
  "radio-frequency",
  "radio-modulation",
  "radio-sub-audio-detected",
  "radio-tone-out-tone-a",
  "radio-tone-out-tone-b",
  "radio-weather-mode",
  "radio-weather-same",
  "radio-service-type",
  "radio-talkgroup-id",
  "radio-unit-id",
  "radio-volume",
  "radio-squelch",
  "radio-signal",
  "radio-rssi",
  "radio-battery",
  "radio-p25-status",
  "radio-mute",
  "radio-recording",
]);

const DEFAULT_TIMEOUT_MS = 20_000;
const DEFAULT_STARTUP_TIMEOUT_MS = 90_000;
const SCREENSHOT_STATUS_MESSAGE = "Daemon and scanner status are available.";
const HELP = `\
Usage: node scripts/audit_web_dashboard_browser.mjs [options]

Run the deterministic dashboard and Home Assistant waterfall-card browser audit in one local
Chrome/Chromium session. The audit writes no PNGs. It covers all 700 built-in
theme × reference CSS viewport × workspace pane cases, 35 exact panoramic-boundary
cases for the seven hero environments, all 210 explicit System
palette responsive cases, plus media-preference, enlarged-text,
pagination-focus, trusted Tab/Shift+Tab traversal, WCAG AA contrast, complete
adaptive-presentation, DPR-transition, and prefixed-URL probes. It also covers
the LCARS navigation breakpoint immediately below, at, and above 44rem,
the universal Menu drawer in standalone and Home Assistant Ingress
contexts plus the operator and display-only authenticated variants at every reference
viewport, including 400x240 reachability, focus, backdrop, expiry, and stopped-retry probes,
phone recording controls with alternative system-font metrics, and
the Home Assistant Ingress Diagnostics layout across all themes at desktop and
phone widths, plus the authenticated waterfall card at desktop, 800x480, and
phone widths; bounded frame-count and elapsed-time history; pointer, touch, and
keyboard frequency inspection; Canvas sizing; shared authentication;
two live cards; pause; hide/show; removal; and final-stream cleanup.

Options:
  --chrome PATH       Chrome/Chromium executable (auto-detected by default)
  --python PATH       Python used for the demo server (repo .venv by default)
  --base-url URL      Audit an already-running demo server instead of starting one
  --startup-timeout-ms N
                      Chrome process readiness timeout (default: 90000)
  --timeout-ms N      CDP and dashboard operation timeout (default: 20000)
  --findings-json PATH
                      Write the complete deterministic matrix result as JSON
  --matrix-workers N  Use one (default) or two isolated browsers for the theme matrix
                      Two workers require the local demo server
  --waterfall-only    Run only the Home Assistant waterfall-card regression/lifecycle audit
  --waterfall-screenshot-dir PATH
                      Write three sanitized waterfall-card reference PNGs
  --list              List the 700 matrix cases without opening Chrome
  -h, --help          Show this help and exit

The default command requires Node.js 24 or newer, starts the existing fictional-data server from
generate_web_dashboard_screenshots.py, launches one isolated headless Chrome,
performs viewport resizes and DPR changes through Chrome DevTools Protocol, and
then removes only its temporary browser profile. No third-party Node package or
new Python runtime dependency is required.
`;

export function parseArguments(argv) {
  const options = {
    baseUrl: null,
    chrome: null,
    findingsJsonPath: null,
    help: false,
    list: false,
    matrixWorkers: 1,
    python: null,
    startupTimeoutMs: DEFAULT_STARTUP_TIMEOUT_MS,
    timeoutMs: DEFAULT_TIMEOUT_MS,
    waterfallScreenshotDirectory: null,
    waterfallOnly: false,
  };

  for (let index = 0; index < argv.length; index += 1) {
    const argument = argv[index];
    if (argument === "-h" || argument === "--help") {
      options.help = true;
    } else if (argument === "--list") {
      options.list = true;
    } else if (argument === "--waterfall-only") {
      options.waterfallOnly = true;
    } else if ([
      "--base-url",
      "--chrome",
      "--findings-json",
      "--matrix-workers",
      "--python",
      "--startup-timeout-ms",
      "--timeout-ms",
      "--waterfall-screenshot-dir",
    ].includes(argument)) {
      const value = argv[index + 1];
      if (value === undefined || value.startsWith("--")) {
        throw new Error(`${argument} requires a value`);
      }
      index += 1;
      if (argument === "--base-url") {
        options.baseUrl = value;
      } else if (argument === "--chrome") {
        options.chrome = value;
      } else if (argument === "--matrix-workers") {
        options.matrixWorkers = Number(value);
      } else if (argument === "--python") {
        options.python = value;
      } else if (argument === "--findings-json") {
        options.findingsJsonPath = path.resolve(value);
      } else if (argument === "--waterfall-screenshot-dir") {
        options.waterfallScreenshotDirectory = path.resolve(value);
      } else if (argument === "--timeout-ms") {
        options.timeoutMs = Number(value);
      } else {
        options.startupTimeoutMs = Number(value);
      }
    } else {
      throw new Error(`unknown argument: ${argument}`);
    }
  }

  if (!Number.isInteger(options.timeoutMs) || options.timeoutMs <= 0) {
    throw new Error("--timeout-ms must be a positive integer");
  }
  if (!Number.isInteger(options.startupTimeoutMs) || options.startupTimeoutMs <= 0) {
    throw new Error("--startup-timeout-ms must be a positive integer");
  }
  if (options.baseUrl !== null) {
    const parsed = new URL(options.baseUrl);
    if (!["http:", "https:"].includes(parsed.protocol)) {
      throw new Error("--base-url must use http or https");
    }
    if (parsed.username !== "" || parsed.password !== "") {
      throw new Error("--base-url must not contain credentials");
    }
    parsed.hash = "";
    parsed.search = "";
    options.baseUrl = parsed.toString().replace(/\/$/, "");
  }
  if (options.matrixWorkers !== 1 && options.matrixWorkers !== 2) {
    throw new Error("--matrix-workers must be 1 or 2");
  }
  if (options.matrixWorkers === 2 && (options.baseUrl !== null || options.waterfallOnly)) {
    throw new Error("--matrix-workers 2 requires the complete audit with isolated local demo servers");
  }
  if (options.findingsJsonPath !== null && (options.list || options.waterfallOnly)) {
    throw new Error("--findings-json requires the complete dashboard matrix audit");
  }
  return options;
}

export function serializeFindingsReport(result) {
  return `${JSON.stringify({
    audit: "web-dashboard-browser",
    matrix: {
      panes: PANES,
      themes: THEMES,
      viewports: VIEWPORTS,
    },
    result,
    schemaVersion: 1,
  }, null, 2)}\n`;
}

export async function writeFindingsReport(outputPath, result) {
  await mkdir(path.dirname(outputPath), {recursive: true});
  await writeFile(outputPath, serializeFindingsReport(result), "utf8");
}

function listCases() {
  let count = 0;
  for (const theme of THEMES) {
    for (const viewport of VIEWPORTS) {
      for (const pane of PANES) {
        count += 1;
        console.log(
          `${String(count).padStart(3, "0")} ` +
            `theme=${theme} viewport=${viewport.width}x${viewport.height}` +
            `@${viewport.dpr} pane=${pane}`,
        );
      }
    }
  }
  console.log(`Matrix cases: ${count}; screenshots written: 0`);
}

function delay(milliseconds) {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}

function requireNode24() {
  const majorVersion = Number.parseInt(process.versions.node.split(".", 1)[0], 10);
  if (majorVersion < 24 || typeof WebSocket !== "function") {
    throw new Error(
      "Node.js with the built-in WebSocket API is required (use Node.js 24 or newer)",
    );
  }
}

export async function availablePort() {
  const listener = net.createServer();
  await new Promise((resolve, reject) => {
    listener.once("error", reject);
    listener.listen(0, "127.0.0.1", resolve);
  });
  const address = listener.address();
  if (address === null || typeof address === "string") {
    listener.close();
    throw new Error("could not allocate a loopback port");
  }
  await new Promise((resolve, reject) => {
    listener.close((error) => (error === undefined ? resolve() : reject(error)));
  });
  return address.port;
}

async function isExecutable(candidate) {
  try {
    await access(candidate, fsConstants.X_OK);
    return true;
  } catch {
    return false;
  }
}

export async function findExecutable(explicit, candidates, description) {
  const requested = explicit === null ? candidates : [explicit];
  const searchDirectories = (process.env.PATH ?? "").split(path.delimiter);

  for (const candidate of requested) {
    if (candidate.includes(path.sep)) {
      const resolved = path.resolve(candidate);
      if (await isExecutable(resolved)) {
        return resolved;
      }
      continue;
    }
    for (const directory of searchDirectories) {
      if (directory === "") {
        continue;
      }
      const resolved = path.join(directory, candidate);
      if (await isExecutable(resolved)) {
        return resolved;
      }
    }
  }
  throw new Error(`${description} was not found; provide its explicit path`);
}

export function captureChildOutput(child, clock = () => performance.now()) {
  const started = clock();
  let tail = "";
  const append = (chunk) => {
    tail = (tail + `[+${Math.round(clock() - started)}ms] ${String(chunk)}`).slice(-16_000);
  };
  child.stdout?.on("data", append);
  child.stderr?.on("data", append);
  child.on("spawn", () => append("process spawned\n"));
  child.on("exit", (code, signal) => append(`process exit=${code} signal=${signal}\n`));
  child.on("error", (error) => append(`process error=${error.code ?? error.name}\n`));
  return () => tail;
}

export async function waitForHttp(url, timeoutMs, child = null, {
  now = Date.now, fetcher = fetch, sleep = delay,
} = {}) {
  const started = now();
  const deadline = started + timeoutMs;
  let lastError = null;
  let attempts = 0;
  const outcomes = new Map();
  const record = (outcome) => {
    const elapsedMs = now() - started;
    const previous = outcomes.get(outcome);
    if (previous !== undefined) {
      previous.count += 1;
      previous.lastMs = elapsedMs;
    } else if (outcomes.size < 8) {
      outcomes.set(outcome, {count: 1, firstMs: elapsedMs, lastMs: elapsedMs});
    }
  };
  const diagnostic = () => JSON.stringify({elapsedMs: now() - started, timeoutMs,
    attempts, outcomes: Object.fromEntries(outcomes),
    exitCode: child?.exitCode ?? null, signalCode: child?.signalCode ?? null});
  while (now() < deadline) {
    if (child !== null && (child.exitCode !== null || child.signalCode !== null)) {
      throw new Error(`process exited before ${url} became ready; readiness=${diagnostic()}`);
    }
    attempts += 1;
    try {
      const response = await fetcher(url, {signal: AbortSignal.timeout(750)});
      if (response.ok) {
        return response;
      }
      lastError = new Error(`HTTP ${response.status}`);
      record(`HTTP ${response.status}`);
    } catch (error) {
      lastError = error;
      const code = error?.cause?.code ?? error?.code;
      record(String(typeof code === "string" ? code : error?.name ?? "unknown").slice(0, 80));
    }
    await sleep(100);
  }
  throw new Error(`timed out waiting for ${url}: ${String(lastError)}; readiness=${diagnostic()}`);
}

const childStopOperations = new WeakMap();

function childIsTerminal(child) {
  return child.exitCode !== null || child.signalCode !== null;
}

function signalChildAndWait(child, signal, timeoutMs) {
  if (childIsTerminal(child)) {
    return Promise.resolve(true);
  }
  return new Promise((resolve, reject) => {
    let settled = false;
    let timer = null;
    const finish = (terminal, error = null) => {
      if (settled) {
        return;
      }
      settled = true;
      if (timer !== null) {
        clearTimeout(timer);
      }
      child.removeListener("exit", onExit);
      if (error !== null) {
        reject(error);
      } else {
        resolve(terminal);
      }
    };
    const onExit = () => finish(true);
    child.once("exit", onExit);
    if (childIsTerminal(child)) {
      finish(true);
      return;
    }
    try {
      child.kill(signal);
    } catch (error) {
      if (childIsTerminal(child)) {
        finish(true);
        return;
      }
      if (error?.code !== "ESRCH") {
        finish(false, error);
        return;
      }
    }
    if (childIsTerminal(child)) {
      finish(true);
      return;
    }
    timer = setTimeout(() => finish(childIsTerminal(child)), timeoutMs);
  });
}

export function stopChild(child, {termTimeoutMs = 5_000, killTimeoutMs = 5_000} = {}) {
  if (child === null || childIsTerminal(child)) {
    return Promise.resolve();
  }
  const existing = childStopOperations.get(child);
  if (existing !== undefined) {
    return existing;
  }
  const operation = (async () => {
    if (await signalChildAndWait(child, "SIGTERM", termTimeoutMs)) {
      return;
    }
    if (await signalChildAndWait(child, "SIGKILL", killTimeoutMs)) {
      return;
    }
    throw new Error(`child did not exit after SIGTERM (${termTimeoutMs}ms) and ` +
      `SIGKILL (${killTimeoutMs}ms); exitCode=${child.exitCode} signalCode=${child.signalCode}`);
  })();
  const tracked = operation.finally(() => {
    if (childStopOperations.get(child) === tracked) {
      childStopOperations.delete(child);
    }
  });
  childStopOperations.set(child, tracked);
  return tracked;
}

async function websocketText(data) {
  if (typeof data === "string") {
    return data;
  }
  if (data instanceof Blob) {
    return data.text();
  }
  if (data instanceof ArrayBuffer) {
    return Buffer.from(data).toString("utf8");
  }
  return Buffer.from(data).toString("utf8");
}

export class CdpClient {
  constructor(socket, timeoutMs) {
    this.socket = socket;
    this.timeoutMs = timeoutMs;
    this.nextId = 1;
    this.pending = new Map();
    this.eventWaiters = new Map();
    this.listeners = new Map();

    socket.addEventListener("message", (event) => {
      void this.handleMessage(event.data);
    });
    socket.addEventListener("close", () => {
      const error = new Error("Chrome DevTools Protocol connection closed");
      for (const pending of this.pending.values()) {
        clearTimeout(pending.timer);
        pending.reject(error);
      }
      this.pending.clear();
    });
  }

  static async connect(url, timeoutMs) {
    const socket = new WebSocket(url);
    await new Promise((resolve, reject) => {
      const timer = setTimeout(
        () => reject(new Error("timed out connecting to Chrome DevTools Protocol")),
        timeoutMs,
      );
      socket.addEventListener(
        "open",
        () => {
          clearTimeout(timer);
          resolve();
        },
        {once: true},
      );
      socket.addEventListener(
        "error",
        () => {
          clearTimeout(timer);
          reject(new Error("could not connect to Chrome DevTools Protocol"));
        },
        {once: true},
      );
    });
    return new CdpClient(socket, timeoutMs);
  }

  async handleMessage(raw) {
    const message = JSON.parse(await websocketText(raw));
    if (message.id !== undefined) {
      const pending = this.pending.get(message.id);
      if (pending === undefined) {
        return;
      }
      clearTimeout(pending.timer);
      this.pending.delete(message.id);
      if (message.error !== undefined) {
        pending.reject(
          new Error(
            `${pending.method}: ${message.error.message}` +
              (message.error.data === undefined ? "" : ` (${message.error.data})`),
          ),
        );
      } else {
        pending.resolve(message.result ?? {});
      }
      return;
    }

    const method = message.method;
    if (typeof method !== "string") {
      return;
    }
    const waiters = this.eventWaiters.get(method) ?? [];
    this.eventWaiters.delete(method);
    for (const waiter of waiters) {
      clearTimeout(waiter.timer);
      waiter.resolve(message.params ?? {});
    }
    for (const listener of this.listeners.get(method) ?? []) {
      listener(message.params ?? {});
    }
  }

  send(method, params = {}) {
    const id = this.nextId;
    this.nextId += 1;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`${method}: command timed out`));
      }, this.timeoutMs);
      this.pending.set(id, {method, reject, resolve, timer});
      this.socket.send(JSON.stringify({id, method, params}));
    });
  }

  waitForEvent(method) {
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        const waiters = this.eventWaiters.get(method) ?? [];
        this.eventWaiters.set(
          method,
          waiters.filter((waiter) => waiter.resolve !== resolve),
        );
        reject(new Error(`${method}: event timed out`));
      }, this.timeoutMs);
      const waiters = this.eventWaiters.get(method) ?? [];
      waiters.push({reject, resolve, timer});
      this.eventWaiters.set(method, waiters);
    });
  }

  on(method, listener) {
    const listeners = this.listeners.get(method) ?? [];
    listeners.push(listener);
    this.listeners.set(method, listeners);
  }

  close() {
    this.socket.close();
  }
}

export async function evaluate(cdp, expression, {awaitPromise = true} = {}) {
  const response = await cdp.send("Runtime.evaluate", {
    awaitPromise,
    expression,
    returnByValue: true,
    userGesture: true,
  });
  if (response.exceptionDetails !== undefined) {
    const details = response.exceptionDetails;
    const description =
      details.exception?.description ?? details.text ?? "browser evaluation failed";
    throw new Error(description);
  }
  return response.result?.value;
}

async function frames(cdp, count = 2) {
  await evaluate(
    cdp,
    `new Promise((resolve) => {
      let remaining = ${count};
      const next = () => {
        remaining -= 1;
        // Theme switching can load a bundled face after initial layout. Audit
        // its final metrics, including trusted keyboard traversal, not fallback.
        if (remaining <= 0) document.fonts.ready.then(() => requestAnimationFrame(() => resolve(true)));
        else requestAnimationFrame(next);
      };
      requestAnimationFrame(next);
    })`,
  );
}

async function waterfallCanvasFingerprint(cdp) {
  return evaluate(
    cdp,
    `(async () => {
      if (typeof renderWaterfallCanvases !== "function") {
        return {error: "waterfall renderer is unavailable"};
      }
      renderWaterfallCanvases();
      await new Promise((resolve) => {
        requestAnimationFrame(() => requestAnimationFrame(resolve));
      });

      const canvases = [];
      for (const id of ["waterfall-spectrum", "waterfall-history"]) {
        const canvas = document.getElementById(id);
        if (!(canvas instanceof HTMLCanvasElement)) {
          return {error: "missing canvas #" + id};
        }
        const context = canvas.getContext("2d");
        if (context === null || canvas.width <= 0 || canvas.height <= 0) {
          return {error: "unpainted canvas #" + id};
        }
        const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
        const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", pixels));
        canvases.push({
          digest: Array.from(digest, (value) => value.toString(16).padStart(2, "0")).join(""),
          height: canvas.height,
          id,
          width: canvas.width,
        });
      }
      return {
        canvases,
        sequence: document.querySelector("#waterfall-sequence")?.textContent?.trim() ?? null,
        state: document.querySelector("#waterfall-status")?.dataset.state ?? null,
      };
    })()`,
  );
}

async function waitForWaterfallCanvasStability(cdp, timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  let attempts = 0;
  let previous = null;
  let state = null;
  while (Date.now() < deadline) {
    state = await waterfallCanvasFingerprint(cdp);
    attempts += 1;
    if (state?.error !== undefined) {
      throw new Error(`waterfall canvas readiness failed: ${state.error}`);
    }
    const serialized = JSON.stringify(state);
    if (serialized === previous) {
      return {...state, attempts, stable: true};
    }
    previous = serialized;
  }
  throw new Error(
    `waterfall canvases did not become pixel-stable after ${attempts} attempts: ` +
      JSON.stringify(state),
  );
}

async function auditWebWaterfallHistoryAndPointer(
  cdp,
  baseUrl,
  timeoutMs,
  pageFailures,
) {
  const exceptionBaseline = pageFailures.length;
  await setViewport(cdp, {width: 800, height: 480, dpr: 1});
  await navigate(cdp, `${baseUrl}/__demo/theme/system?pane=waterfall`, timeoutMs);
  await waitForWaterfallCanvasStability(cdp, timeoutMs);
  let state = await evaluate(
    cdp,
    `(() => {
      const history = document.querySelector("#waterfall-history-policy");
      const button = document.querySelector("#waterfall-pointer");
      const canvas = document.querySelector("#waterfall-spectrum");
      history.value = "duration:15";
      history.dispatchEvent(new Event("change", {bubbles: true}));
      button.click();
      const bounds = canvas.getBoundingClientRect();
      canvas.dispatchEvent(new PointerEvent("pointermove", {
        bubbles: true,
        clientX: bounds.left + bounds.width * 0.5,
        pointerType: "touch",
      }));
      return {
        history: history.value,
        pointerPressed: button.getAttribute("aria-pressed"),
        pointerText: document.querySelector("#waterfall-pointer-frequency")
          .textContent.trim(),
        canvases: Array.from(document.querySelectorAll(".waterfall-plot canvas"))
          .map((item) => ({
            pointerEnabled: item.dataset.pointerEnabled,
            tabIndex: item.tabIndex,
            touchAction: getComputedStyle(item).touchAction,
          })),
      };
    })()`,
  );
  if (
    state.history !== "duration:15" ||
    state.pointerPressed !== "true" ||
    !state.pointerText.includes("MHz") ||
    state.canvases.length !== 2 ||
    state.canvases.some((canvas) =>
      canvas.pointerEnabled !== "true" ||
      canvas.tabIndex !== 0 ||
      canvas.touchAction !== "none"
    )
  ) {
    throw new Error(
      `web Waterfall duration/pointer activation failed: ${JSON.stringify(state)}`,
    );
  }

  state = await evaluate(
    cdp,
    `(() => {
      const canvas = document.querySelector("#waterfall-spectrum");
      canvas.focus();
      canvas.dispatchEvent(new KeyboardEvent("keydown", {
        bubbles: true,
        cancelable: true,
        key: "End",
      }));
      const endText = document.querySelector("#waterfall-pointer-frequency")
        .textContent.trim();
      canvas.dispatchEvent(new KeyboardEvent("keydown", {
        bubbles: true,
        cancelable: true,
        key: "Escape",
      }));
      const clearedText = document.querySelector("#waterfall-pointer-frequency")
        .textContent.trim();
      document.querySelector("#waterfall-pointer").click();
      return {
        clearedText,
        endText,
        hidden: document.querySelector("#waterfall-pointer-frequency").hidden,
        pointerPressed: document.querySelector("#waterfall-pointer")
          .getAttribute("aria-pressed"),
        canvases: Array.from(document.querySelectorAll(".waterfall-plot canvas"))
          .map((item) => ({
            pointerEnabled: item.dataset.pointerEnabled,
            tabIndex: item.tabIndex,
            touchAction: getComputedStyle(item).touchAction,
          })),
      };
    })()`,
  );
  if (
    !state.endText.includes("MHz") ||
    state.clearedText !== "Frequency pointer unavailable." ||
    state.hidden !== true ||
    state.pointerPressed !== "false" ||
    state.canvases.some((canvas) =>
      canvas.pointerEnabled !== "false" ||
      canvas.tabIndex !== -1 ||
      canvas.touchAction !== "pan-y"
    )
  ) {
    throw new Error(
      `web Waterfall keyboard/pointer cleanup failed: ${JSON.stringify(state)}`,
    );
  }
  if (pageFailures.length !== exceptionBaseline) {
    throw new Error("web Waterfall duration/pointer audit raised a browser exception");
  }
}

async function captureStableScreenshot(cdp) {
  let previous = null;
  for (let attempts = 1; attempts <= 5; attempts += 1) {
    await frames(cdp);
    const screenshot = await cdp.send("Page.captureScreenshot", {
      captureBeyondViewport: false,
      format: "png",
      fromSurface: true,
      optimizeForSpeed: false,
    });
    if (typeof screenshot.data !== "string" || screenshot.data.length === 0) {
      throw new Error("Page.captureScreenshot returned no PNG data");
    }
    if (screenshot.data === previous) {
      return {attempts, data: screenshot.data};
    }
    previous = screenshot.data;
  }
  throw new Error("dashboard compositor did not produce two identical consecutive PNGs");
}

async function fingerprintComputedFonts(cdp) {
  const inventory = await evaluate(
    cdp,
    `(() => {
      const computedProperties = [
        "fontFamily",
        "fontFeatureSettings",
        "fontKerning",
        "fontOpticalSizing",
        "fontSize",
        "fontStretch",
        "fontStyle",
        "fontVariant",
        "fontVariantNumeric",
        "fontVariationSettings",
        "fontWeight",
        "letterSpacing",
        "lineHeight",
        "textRendering",
        "wordSpacing",
      ];
      const rendered = [];
      for (const element of document.querySelectorAll("*")) {
        if (element.getClientRects().length === 0) continue;
        const style = getComputedStyle(element);
        if (style.visibility !== "visible") continue;
        rendered.push(computedProperties.map((property) => style[property]));
      }

      const descriptorProperties = [
        "display",
        "family",
        "featureSettings",
        "status",
        "stretch",
        "style",
        "unicodeRange",
        "variant",
        "variationSettings",
        "weight",
      ];
      const faces = [...document.fonts].map((face) =>
        descriptorProperties.map((property) => face[property]),
      );
      faces.sort((left, right) => {
        const leftKey = JSON.stringify(left);
        const rightKey = JSON.stringify(right);
        if (leftKey < rightKey) return -1;
        if (leftKey > rightKey) return 1;
        return 0;
      });
      return {
        computedProperties,
        descriptorProperties,
        faces,
        fontSetStatus: document.fonts.status,
        rendered,
      };
    })()`,
  );
  return createHash("sha256").update(JSON.stringify(inventory), "utf8").digest("hex");
}

async function waitForDashboard(cdp, timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  let state = null;
  while (Date.now() < deadline) {
    state = await evaluate(
      cdp,
      `(() => ({
        readyState: document.readyState,
        theme: document.documentElement.dataset.theme ?? null,
        controller: typeof window.sdsctlTheme?.select === "function",
        status: document.querySelector("#status-badge")?.dataset.state ?? null,
        model: document.querySelector("#scanner-model")?.textContent?.trim() ?? null,
        recordings: document.querySelectorAll("#recordings-list > li").length,
      }))()`,
    );
    if (
      state.readyState === "complete" &&
      state.controller &&
      state.status !== null &&
      state.status !== "loading" &&
      state.model === "SDS200" &&
      state.recordings > 0
    ) {
      await evaluate(cdp, "document.fonts?.ready ?? Promise.resolve(true)");
      await frames(cdp);
      return;
    }
    await delay(100);
  }
  throw new Error(`dashboard did not settle: ${JSON.stringify(state)}`);
}

async function waitForConnectedClients(cdp, timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (await evaluate(cdp, 'document.querySelectorAll(".connected-client").length === 2')) {
      return;
    }
    await delay(50);
  }
  throw new Error("Connected-client fixture did not render before the deadline");
}

async function navigate(
  cdp,
  url,
  timeoutMs,
  {installAuditLibrary = true, waitForDashboardReady = true} = {},
) {
  const loaded = cdp.waitForEvent("Page.loadEventFired");
  const result = await cdp.send("Page.navigate", {url});
  if (result.errorText !== undefined) {
    throw new Error(`navigation failed: ${result.errorText}`);
  }
  await loaded;
  if (waitForDashboardReady) {
    await waitForDashboard(cdp, timeoutMs);
  }
  if (installAuditLibrary) {
    await evaluate(
      cdp,
      `window.__sdsctlBrowserAudit = (${browserAuditLibrary.toString()})();`,
    );
  }
}

async function setViewport(cdp, viewport) {
  await cdp.send("Emulation.setDeviceMetricsOverride", {
    deviceScaleFactor: viewport.dpr,
    height: viewport.height,
    mobile: false,
    screenHeight: viewport.height,
    screenWidth: viewport.width,
    width: viewport.width,
  });
  await frames(cdp);
  const actual = await evaluate(
    cdp,
    `({width: innerWidth, height: innerHeight, dpr: devicePixelRatio})`,
  );
  if (
    actual.width !== viewport.width ||
    actual.height !== viewport.height ||
    Math.abs(actual.dpr - viewport.dpr) > 0.001
  ) {
    throw new Error(
      `viewport transition failed: expected ${viewport.width}x${viewport.height}` +
        `@${viewport.dpr}, received ${JSON.stringify(actual)}`,
    );
  }
}

async function pressKey(cdp, key, code, virtualKeyCode, {modifiers = 0} = {}) {
  const common = {
    code,
    key,
    modifiers,
    nativeVirtualKeyCode: virtualKeyCode,
    windowsVirtualKeyCode: virtualKeyCode,
  };
  await cdp.send("Input.dispatchKeyEvent", {type: "rawKeyDown", ...common});
  await cdp.send("Input.dispatchKeyEvent", {type: "keyUp", ...common});
  await frames(cdp);
}

let trustedClickSequence = 0;
const TRUSTED_CLICK_MAX_ATTEMPTS = 3;
const TRUSTED_CLICK_MAX_POINTER_MOVES = 3;
const TRUSTED_CLICK_MAX_PHYSICAL_ATTEMPTS = 2;
const TRUSTED_CLICK_SAFE_RELEASE_POINT = Object.freeze({x: -1, y: -1});
// Headless Chrome can acknowledge two trusted pointer moves under load before
// exposing the corresponding :hover chain. Keep one bounded final acquisition
// while retaining owned hit-testing and the strict computed-hover assertion.
const TRUSTED_HOVER_MAX_ATTEMPTS = 3;

function sameClickGeometry(left, right) {
  return left !== null && right !== null &&
    left.x === right.x && left.y === right.y &&
    left.rect.left === right.rect.left && left.rect.right === right.rect.right &&
    left.rect.top === right.rect.top && left.rect.bottom === right.rect.bottom;
}

function preserveTrustedClickError(primary, secondary, phase) {
  const error = secondary instanceof Error ? secondary : new Error(String(secondary));
  if (primary === null) return error;
  const suppressed = Array.isArray(primary.trustedClickSuppressed)
    ? primary.trustedClickSuppressed
    : [];
  suppressed.push({message: error.message, phase});
  primary.trustedClickSuppressed = suppressed;
  return primary;
}

async function cleanupTrustedClickWitness(cdp, witnessToken) {
  return evaluate(
    cdp,
    `(() => {
      /* trusted-click-witness cleanup before geometry reacquisition or exit;
         token-scoped so one click cannot remove another click's witness */
      const key = Symbol.for("sdsctl.browser-audit.trusted-click-witness");
      const record = globalThis[key];
      if (record?.token !== ${witnessToken}) return {clicked: null, matched: false};
      if (record.listenerTarget instanceof EventTarget && typeof record.listener === "function") {
        record.listenerTarget.removeEventListener("click", record.listener, true);
      }
      delete globalThis[key];
      return {clicked: record.clicked, matched: true};
    })()`,
  );
}

export async function clickElement(cdp, selector) {
  return clickElementWithRecovery(cdp, selector, 1);
}

async function clickElementWithRecovery(cdp, selector, physicalAttempt) {
  let point = null;
  let witnessToken = null;
  const observationHistory = [];
  for (let attempt = 1; attempt <= TRUSTED_CLICK_MAX_ATTEMPTS; attempt += 1) {
    const available = await evaluate(
      cdp,
      `(() => {
        const element = document.querySelector(${JSON.stringify(selector)});
        if (!(element instanceof HTMLElement) || element.matches(":disabled")) {
          return false;
        }
        element.scrollIntoView({block: "nearest", inline: "nearest"});
        // A sticky phone control can receive a native focus scroll
        // synchronously with mousePressed. Perform that same visibility work
        // before the first measurement so the one physical press cannot be
        // dispatched at a coordinate from the pre-focus layout.
        element.focus({preventScroll: false});
        return document.activeElement === element || element.contains(document.activeElement);
      })()`,
    );
    if (!available) {
      throw new Error(`cannot click ${selector}`);
    }

    // Scrolling or focus can move sticky controls or reflow a compact
    // workspace. Cross a rendering boundary before measuring the coordinate
    // that will receive trusted pointer movement, rather than using a
    // pre-layout position.
    await frames(cdp);
    const initial = await evaluate(
      cdp,
      `(() => {
        const element = document.querySelector(${JSON.stringify(selector)});
        if (!(element instanceof HTMLElement) || element.matches(":disabled")) {
          return null;
        }
        const rect = element.getBoundingClientRect();
        const x = rect.left + rect.width / 2;
        const y = rect.top + rect.height / 2;
        const hit = document.elementFromPoint(x, y);
        return {
          focused: document.activeElement === element || element.contains(document.activeElement),
          hit: hit instanceof Element ? {
            classes: Array.from(hit.classList).slice(0, 2),
            id: hit.id,
            tag: hit.localName,
          } : null,
          owned: hit instanceof Element && (hit === element || element.contains(hit)),
          rect: {
            bottom: rect.bottom,
            left: rect.left,
            right: rect.right,
            top: rect.top,
          },
          x,
          y,
        };
      })()`,
    );
    if (initial === null) {
      throw new Error(`cannot click ${selector}`);
    }
    observationHistory.push({attempt, pointerMove: 0, ...initial});

    // Trusted pointer movement can itself activate hover styling that changes
    // sticky phone geometry. Follow the remeasured center through at most
    // three pre-dispatch moves, crossing a rendering boundary and requiring
    // two consecutive owned, truly hovered observations with identical
    // geometry before the one click.
    let candidate = initial;
    for (
      let pointerMove = 1;
      pointerMove <= TRUSTED_CLICK_MAX_POINTER_MOVES;
      pointerMove += 1
    ) {
      if (!candidate.owned) break;
      await cdp.send("Input.dispatchMouseEvent", {
        type: "mouseMoved",
        x: candidate.x,
        y: candidate.y,
      });
      await frames(cdp);
      const confirmed = await evaluate(
        cdp,
        `(() => {
          const element = document.querySelector(${JSON.stringify(selector)});
          if (!(element instanceof HTMLElement) || element.matches(":disabled")) {
            return null;
          }
          const rect = element.getBoundingClientRect();
          const x = rect.left + rect.width / 2;
          const y = rect.top + rect.height / 2;
          const hit = document.elementFromPoint(x, y);
          return {
            focused: document.activeElement === element || element.contains(document.activeElement),
            hit: hit instanceof Element ? {
              classes: Array.from(hit.classList).slice(0, 2),
              id: hit.id,
              tag: hit.localName,
            } : null,
            hovered: element.matches(":hover"),
            owned: hit instanceof Element && (hit === element || element.contains(hit)),
            rect: {
              bottom: rect.bottom,
              left: rect.left,
              right: rect.right,
              top: rect.top,
            },
            x,
            y,
          };
        })()`,
      );
      if (confirmed === null) {
        throw new Error(`cannot click ${selector}`);
      }
      observationHistory.push({attempt, pointerMove, ...confirmed});
      if (
        candidate.focused && candidate.owned && candidate.hovered &&
        confirmed.focused && confirmed.owned && confirmed.hovered &&
        sameClickGeometry(candidate, confirmed)
      ) {
        point = confirmed;
        break;
      }
      candidate = confirmed;
    }
    if (point === null) {
      if (attempt < TRUSTED_CLICK_MAX_ATTEMPTS) await movePointerAway(cdp);
      continue;
    }

    const attemptWitnessToken = ++trustedClickSequence;
    let attemptAccepted = false;
    let attemptError = null;
    try {
      // The arm request itself is inside the cleanup scope because the page
      // can install its listener before a protocol response is lost.
      const witnessArmed = await evaluate(
        cdp,
        `(() => {
          const element = document.querySelector(${JSON.stringify(selector)});
          if (!(element instanceof HTMLElement) || element.matches(":disabled")) return false;
          const key = Symbol.for("sdsctl.browser-audit.trusted-click-witness");
          const previous = globalThis[key];
          if (
            previous?.listenerTarget instanceof EventTarget &&
            typeof previous.listener === "function"
          ) {
            previous.listenerTarget.removeEventListener("click", previous.listener, true);
          }
          const record = {
            clicked: null,
            element,
            listener: null,
            listenerTarget: document,
            token: ${attemptWitnessToken},
          };
          record.listener = event => {
            record.clicked = {
              isTrusted: event.isTrusted,
              owned: event.target instanceof Node &&
                (event.target === element || element.contains(event.target)),
              target: event.target instanceof Element ? {
                id: event.target.id,
                tag: event.target.localName,
              } : null,
            };
          };
          // Observe every click at the document capture boundary. A null
          // receipt then proves the released press caused no DOM click at all,
          // rather than merely no click on the intended target. That proof is
          // required before the single bounded post-press recovery below.
          record.listenerTarget.addEventListener(
            "click",
            record.listener,
            {capture: true, once: true},
          );
          globalThis[key] = record;
          return true;
        })()`,
      );
      if (!witnessArmed) {
        throw new Error(`cannot arm trusted click witness for ${selector}`);
      }

      // Arming the listener is another asynchronous boundary. Give pending
      // layout work a chance to finish, then prove the stabilized center and
      // the pointer's existing coordinate are still owned before dispatching.
      await frames(cdp);
      const armedPoint = await evaluate(
        cdp,
        `(() => {
          const element = document.querySelector(${JSON.stringify(selector)});
          if (!(element instanceof HTMLElement) || element.matches(":disabled")) {
            return null;
          }
          const rect = element.getBoundingClientRect();
          const x = rect.left + rect.width / 2;
          const y = rect.top + rect.height / 2;
          const hit = document.elementFromPoint(x, y);
          const stabilizedHit = document.elementFromPoint(${point.x}, ${point.y});
          const key = Symbol.for("sdsctl.browser-audit.trusted-click-witness");
          const record = globalThis[key];
          return {
            focused: document.activeElement === element || element.contains(document.activeElement),
            hit: hit instanceof Element ? {
              classes: Array.from(hit.classList).slice(0, 2),
              id: hit.id,
              tag: hit.localName,
            } : null,
            hovered: element.matches(":hover"),
            owned: hit instanceof Element && (hit === element || element.contains(hit)),
            rect: {
              bottom: rect.bottom,
              left: rect.left,
              right: rect.right,
              top: rect.top,
            },
            stabilizedPointOwned: stabilizedHit instanceof Element &&
              (stabilizedHit === element || element.contains(stabilizedHit)),
            witnessCurrent: record?.token === ${attemptWitnessToken} && record.element === element,
            x,
            y,
          };
        })()`,
      );
      observationHistory.push({attempt, postArm: true, ...armedPoint});
      if (
        armedPoint !== null && armedPoint.focused && armedPoint.owned && armedPoint.hovered &&
        armedPoint.stabilizedPointOwned && armedPoint.witnessCurrent &&
        sameClickGeometry(point, armedPoint)
      ) {
        // Close the last asynchronous gap before dispatch. Re-align the trusted
        // pointer with the accepted center, cross the frame/font boundary once
        // more, and require the still-focused witness target to own both its
        // center and the already-positioned pointer coordinate.
        await cdp.send("Input.dispatchMouseEvent", {
          type: "mouseMoved",
          x: armedPoint.x,
          y: armedPoint.y,
        });
        await frames(cdp);
        const dispatchPoint = await evaluate(
          cdp,
          `(() => {
            const element = document.querySelector(${JSON.stringify(selector)});
            if (!(element instanceof HTMLElement) || element.matches(":disabled")) {
              return null;
            }
            const rect = element.getBoundingClientRect();
            const x = rect.left + rect.width / 2;
            const y = rect.top + rect.height / 2;
            const hit = document.elementFromPoint(x, y);
            const dispatchHit = document.elementFromPoint(${armedPoint.x}, ${armedPoint.y});
            const key = Symbol.for("sdsctl.browser-audit.trusted-click-witness");
            const record = globalThis[key];
            return {
              dispatchPointOwned: dispatchHit instanceof Element &&
                (dispatchHit === element || element.contains(dispatchHit)),
              focused: document.activeElement === element || element.contains(document.activeElement),
              hit: hit instanceof Element ? {
                classes: Array.from(hit.classList).slice(0, 2),
                id: hit.id,
                tag: hit.localName,
              } : null,
              hovered: element.matches(":hover"),
              owned: hit instanceof Element && (hit === element || element.contains(hit)),
              rect: {
                bottom: rect.bottom,
                left: rect.left,
                right: rect.right,
                top: rect.top,
              },
              witnessCurrent: record?.token === ${attemptWitnessToken} && record.element === element,
              x,
              y,
            };
          })()`,
        );
        observationHistory.push({attempt, preDispatch: true, ...dispatchPoint});
        if (
          dispatchPoint !== null && dispatchPoint.dispatchPointOwned && dispatchPoint.focused &&
          dispatchPoint.hovered && dispatchPoint.owned && dispatchPoint.witnessCurrent &&
          sameClickGeometry(armedPoint, dispatchPoint)
        ) {
          point = dispatchPoint;
          witnessToken = attemptWitnessToken;
          attemptAccepted = true;
        }
      }
    } catch (error) {
      attemptError = preserveTrustedClickError(attemptError, error, "pre-dispatch");
    } finally {
      if (!attemptAccepted) {
        try {
          const cleanup = await cleanupTrustedClickWitness(cdp, attemptWitnessToken);
          if (!cleanup?.matched) {
            throw new Error(`cannot disarm current trusted click witness for ${selector}`);
          }
        } catch (error) {
          attemptError = preserveTrustedClickError(attemptError, error, "pre-dispatch-cleanup");
        }
      }
    }
    if (attemptError !== null) throw attemptError;
    if (attemptAccepted) break;
    point = null;
    if (attempt < TRUSTED_CLICK_MAX_ATTEMPTS) await movePointerAway(cdp);
  }
  if (
    point === null || witnessToken === null ||
    point.x < 0 ||
    point.y < 0 ||
    point.x > Number.MAX_SAFE_INTEGER ||
    point.y > Number.MAX_SAFE_INTEGER
  ) {
    throw new Error(
      `${selector} center remained unstable before trusted click dispatch ` +
        `after ${TRUSTED_CLICK_MAX_ATTEMPTS} settled attempts with ` +
        `${TRUSTED_CLICK_MAX_POINTER_MOVES} acquisition moves each plus final alignment and ` +
        `post-arm/final-dispatch checks: ` +
        `${JSON.stringify(observationHistory)}`,
    );
  }
  let clickWitness = null;
  let dispatchError = null;
  let pressReceipt = null;
  let pressValid = false;
  let pressSucceeded = false;
  // If pointer-down moved the compact navigation, the accepted coordinate can
  // now belong to an adjacent control. Keep the fallback release outside the
  // viewport and neutral: Chrome synthesizes a root click even for an
  // off-viewport left release with clickCount zero, while a button-none release
  // cancels the invalid sequence without a mouseup or DOM click. A valid
  // receipt replaces this with the intended target's current center and uses
  // the normal left-button release. The document witness below remains the
  // authority for whether any click occurred before bounded reacquisition.
  let releasePoint = TRUSTED_CLICK_SAFE_RELEASE_POINT;
  try {
    try {
      await cdp.send("Input.dispatchMouseEvent", {
        button: "left",
        clickCount: 1,
        type: "mousePressed",
        x: point.x,
        y: point.y,
      });
      pressSucceeded = true;
    } catch (error) {
      dispatchError = preserveTrustedClickError(dispatchError, error, "mouse-press");
    }
    if (pressSucceeded) {
      try {
        pressReceipt = await evaluate(
          cdp,
          `(() => {
            const element = document.querySelector(${JSON.stringify(selector)});
            if (!(element instanceof HTMLElement)) return null;
            const rect = element.getBoundingClientRect();
            const x = rect.left + rect.width / 2;
            const y = rect.top + rect.height / 2;
            const centerHit = document.elementFromPoint(x, y);
            const pressedHit = document.elementFromPoint(${point.x}, ${point.y});
            return {
              active: element.matches(":active"),
              centerOwned: centerHit instanceof Element &&
                (centerHit === element || element.contains(centerHit)),
              focused: document.activeElement === element || element.contains(document.activeElement),
              pressedPointOwned: pressedHit instanceof Element &&
                (pressedHit === element || element.contains(pressedHit)),
              rect: {bottom: rect.bottom, left: rect.left, right: rect.right, top: rect.top},
              x,
              y,
            };
          })()`,
        );
        pressValid = pressReceipt !== null && pressReceipt.active &&
          pressReceipt.focused && pressReceipt.centerOwned && pressReceipt.pressedPointOwned;
        if (pressValid) releasePoint = pressReceipt;
      } catch (error) {
        dispatchError = preserveTrustedClickError(dispatchError, error, "press-receipt");
      } finally {
        try {
          await cdp.send("Input.dispatchMouseEvent", {
            button: pressValid ? "left" : "none",
            clickCount: pressValid ? 1 : 0,
            type: "mouseReleased",
            x: releasePoint.x,
            y: releasePoint.y,
          });
        } catch (error) {
          dispatchError = preserveTrustedClickError(dispatchError, error, "mouse-release");
        }
      }
    }
    if (dispatchError === null) {
      try {
        await frames(cdp);
      } catch (error) {
        dispatchError = preserveTrustedClickError(dispatchError, error, "post-release-settle");
      }
    }
  } finally {
    try {
      const cleanup = await cleanupTrustedClickWitness(cdp, witnessToken);
      if (!cleanup?.matched) {
        throw new Error(`cannot clean current trusted click witness for ${selector}`);
      }
      clickWitness = cleanup.clicked;
    } catch (error) {
      dispatchError = preserveTrustedClickError(dispatchError, error, "post-dispatch-cleanup");
    }
  }
  if (dispatchError !== null) throw dispatchError;
  if (
    !pressValid && clickWitness === null &&
    physicalAttempt < TRUSTED_CLICK_MAX_PHYSICAL_ATTEMPTS
  ) {
    // A compact sticky control can move synchronously with mousePressed after
    // all pre-dispatch checks passed. The document-scoped witness proves the
    // released sequence completed no click anywhere, so one fresh acquisition
    // is safe and still preserves exactly-once click semantics.
    await movePointerAway(cdp);
    return clickElementWithRecovery(cdp, selector, physicalAttempt + 1);
  }
  if (!pressValid || !clickWitness?.isTrusted || !clickWitness?.owned) {
    throw new Error(
      `${selector} did not complete one owned trusted click: ` +
        `${JSON.stringify({clickWitness, physicalAttempt, point, pressReceipt})}`,
    );
  }
}

async function movePointerAway(cdp) {
  await cdp.send("Input.dispatchMouseEvent", {
    type: "mouseMoved",
    x: 0,
    y: 0,
  });
  await frames(cdp);
}

async function hoverElement(cdp, selector) {
  let lastObservation = null;
  const observationHistory = [];
  for (let attempt = 1; attempt <= TRUSTED_HOVER_MAX_ATTEMPTS; attempt += 1) {
    const available = await evaluate(
      cdp,
      `(() => {
        const element = document.querySelector(${JSON.stringify(selector)});
        if (!(element instanceof HTMLElement) || element.matches(":disabled")) {
          return false;
        }
        element.scrollIntoView({block: "nearest", inline: "nearest"});
        return true;
      })()`,
    );
    if (!available) {
      return {failures: [`${selector} is unavailable for trusted hover acquisition`]};
    }

    // Phone navigation is sticky and wraps onto two rows. Let scroll and
    // sticky layout settle before measuring the coordinate that will receive
    // the trusted pointer input.
    await frames(cdp);
    const point = await evaluate(
      cdp,
      `(() => {
        const element = document.querySelector(${JSON.stringify(selector)});
        if (!(element instanceof HTMLElement) || element.matches(":disabled")) {
          return null;
        }
        const rect = element.getBoundingClientRect();
        const x = rect.left + rect.width / 2;
        const y = rect.top + rect.height / 2;
        const hit = document.elementFromPoint(x, y);
        return {
          hit: hit instanceof Element ? {
            classes: Array.from(hit.classList).slice(0, 2),
            id: hit.id,
            tag: hit.localName,
          } : null,
          owned: hit instanceof Element && (hit === element || element.contains(hit)),
          rect: {
            bottom: rect.bottom,
            left: rect.left,
            right: rect.right,
            top: rect.top,
          },
          x,
          y,
        };
      })()`,
    );
    if (point === null) {
      return {failures: [`${selector} is unavailable for trusted hover acquisition`]};
    }
    if (!point.owned) {
      return {failures: [
        `${selector} center is occluded before trusted hover dispatch: ` +
          `${JSON.stringify({hit: point.hit, rect: point.rect, x: point.x, y: point.y})}`,
      ]};
    }
    await cdp.send("Input.dispatchMouseEvent", {
      type: "mouseMoved",
      x: point.x,
      y: point.y,
    });
    // CDP can acknowledge trusted pointer input before Chrome exposes the new
    // :hover match to a following Runtime.evaluate call. Cross a rendering
    // boundary, then confirm acquisition before contrast is measured.
    await frames(cdp);
    lastObservation = await evaluate(
      cdp,
      `(() => {
        const element = document.querySelector(${JSON.stringify(selector)});
        if (!(element instanceof HTMLElement)) return null;
        const rect = element.getBoundingClientRect();
        const x = rect.left + rect.width / 2;
        const y = rect.top + rect.height / 2;
        const hit = document.elementFromPoint(x, y);
        return {
          hovered: element.matches(":hover"),
          owned: hit instanceof Element && (hit === element || element.contains(hit)),
          rect: {
            bottom: rect.bottom,
            left: rect.left,
            right: rect.right,
            top: rect.top,
          },
          x,
          y,
        };
      })()`,
    );
    if (lastObservation?.hovered) return {failures: []};
    observationHistory.push({attempt, dispatch: point, observation: lastObservation});
    if (attempt < TRUSTED_HOVER_MAX_ATTEMPTS) await movePointerAway(cdp);
  }
  return {failures: [
    `${selector} did not enter its trusted hover state after ` +
      `${TRUSTED_HOVER_MAX_ATTEMPTS} settled attempts: ` +
      JSON.stringify(observationHistory),
  ]};
}

async function activatePane(cdp, pane) {
  await clickElement(cdp, `#pane-tab-${pane}`);
  await movePointerAway(cdp);
}

export function browserAuditLibrary() {
  const tolerance = 1.5;
  // WCAG 2.x AA requires 4.5:1 for ordinary text and permits 3:1 only for
  // large text (24 CSS px, or 18.66 CSS px at bold weight). These thresholds
  // are deliberately applied to browser-computed colors after opacity and
  // ancestor-background compositing; they are not theme-specific tolerances.
  const minimumTextContrast = 4.5;
  const minimumLargeTextContrast = 3;
  const semanticInteractiveSelector = [
    "a[href]",
    "button",
    'input:not([type="hidden"])',
    "select",
    "textarea",
    "audio[controls]",
    "summary",
    '[contenteditable]:not([contenteditable="false"])',
    '[role="button"]',
    '[role="link"]',
    '[role="checkbox"]',
    '[role="radio"]',
    '[role="switch"]',
    '[role="slider"]',
    '[role="spinbutton"]',
    '[role="combobox"]',
    '[role="tab"]',
    '[role="region"][tabindex="0"]',
  ].join(",");

  function label(element) {
    if (element.id !== "") return `#${element.id}`;
    const classes = Array.from(element.classList).slice(0, 2).join(".");
    const text = (element.textContent ?? "").trim().replace(/\s+/g, " ").slice(0, 42);
    return `${element.localName}${classes === "" ? "" : `.${classes}`}` +
      `${text === "" ? "" : ` (${JSON.stringify(text)})`}`;
  }

  function rendered(element) {
    if (!(element instanceof Element)) return false;
    for (let current = element; current !== null; current = current.parentElement) {
      const style = getComputedStyle(current);
      if (
        current.hidden ||
        style.display === "none" ||
        style.visibility === "hidden" ||
        style.visibility === "collapse"
      ) {
        return false;
      }
    }
    const rect = element.getBoundingClientRect();
    return rect.width > tolerance && rect.height > tolerance;
  }

  function outside(inner, outer) {
    return (
      inner.left < outer.left - tolerance ||
      inner.top < outer.top - tolerance ||
      inner.right > outer.right + tolerance ||
      inner.bottom > outer.bottom + tolerance
    );
  }

  function viewportRect() {
    return {bottom: innerHeight, left: 0, right: innerWidth, top: 0};
  }

  function directText(element) {
    return Array.from(element.childNodes).some(
      (node) => node.nodeType === Node.TEXT_NODE && (node.textContent ?? "").trim() !== "",
    );
  }

  function textRect(element) {
    const range = document.createRange();
    range.selectNodeContents(element);
    const rect = range.getBoundingClientRect();
    range.detach();
    return rect;
  }

  function clippingAncestor(element, rect) {
    for (let current = element; current !== null; current = current.parentElement) {
      const style = getComputedStyle(current);
      const currentRect = current.getBoundingClientRect();
      const clipsX = ["clip", "hidden", "scroll", "auto"].includes(style.overflowX);
      const clipsY = ["clip", "hidden", "scroll", "auto"].includes(style.overflowY);
      if (
        (clipsX && (rect.left < currentRect.left - tolerance || rect.right > currentRect.right + tolerance)) ||
        (clipsY && (rect.top < currentRect.top - tolerance || rect.bottom > currentRect.bottom + tolerance))
      ) {
        return current;
      }
    }
    return null;
  }

  function lcarsScrollableLayout() {
    const {theme, lcarsV2Layout, kioskCompact} = document.documentElement.dataset;
    return theme === "lcars" && lcarsV2Layout === "v2" && kioskCompact !== "true";
  }

  // LCARS deliberately keeps larger readouts in internal scroll panels. Test
  // each target at a reachable scroll position, not all targets simultaneously.
  // Only real vertical scrollers INSIDE the workspace qualify: hidden/clip
  // ancestors, horizontal overflow and document escape still fail unchanged.
  function withReachableLcarsTarget(element, check) {
    const positions = [];
    if (lcarsScrollableLayout() && element.closest(".workspace-pane") !== null) {
      for (let current = element.parentElement;
        current !== null && !current.matches(".workspace-pane");
        current = current.parentElement) {
        if (["auto", "scroll"].includes(getComputedStyle(current).overflowY) &&
            current.scrollHeight > current.clientHeight + tolerance) {
          positions.push([current, current.scrollTop]);
        }
      }
    }
    try {
      for (const [scroller] of positions) {
        const target = element.getBoundingClientRect();
        const bounds = scroller.getBoundingClientRect();
        scroller.scrollTo({
          top: scroller.scrollTop + (target.top + target.bottom - bounds.top - bounds.bottom) / 2,
          behavior: "instant",
        });
      }
      return check();
    } finally {
      for (const [scroller, top] of positions.reverse()) {
        scroller.scrollTo({top, behavior: "instant"});
      }
    }
  }

  function disabledOrInert(element) {
    if (element.closest("[inert]") !== null) return true;
    if (element.getAttribute("aria-disabled") === "true") return true;
    return "disabled" in element && element.disabled;
  }

  function semanticInteractiveElements() {
    return Array.from(document.querySelectorAll(semanticInteractiveSelector)).filter(
      (element) =>
        element instanceof HTMLElement &&
        rendered(element) &&
        !disabledOrInert(element) &&
        element.getAttribute("aria-hidden") !== "true",
    );
  }

  function intentionalRovingTabExclusion(element) {
    return (
      element.matches('[role="tab"][data-workspace-tab]') &&
      element.getAttribute("aria-selected") === "false"
    );
  }

  function parsedComputedColor(value) {
    const normalized = value.trim().toLocaleLowerCase("en-US");
    if (normalized === "transparent") {
      return {alpha: 0, blue: 0, green: 0, red: 0};
    }
    const tokens = normalized.match(/[+-]?(?:\d+\.?\d*|\.\d+)%?/g) ?? [];
    if (normalized.startsWith("rgb") && tokens.length >= 3) {
      const channel = (token) =>
        token.endsWith("%")
          ? (Number.parseFloat(token) * 255) / 100
          : Number.parseFloat(token);
      const alpha =
        tokens.length >= 4
          ? tokens[3].endsWith("%")
            ? Number.parseFloat(tokens[3]) / 100
            : Number.parseFloat(tokens[3])
          : 1;
      return {
        alpha: Math.min(1, Math.max(0, alpha)),
        blue: Math.min(255, Math.max(0, channel(tokens[2]))),
        green: Math.min(255, Math.max(0, channel(tokens[1]))),
        red: Math.min(255, Math.max(0, channel(tokens[0]))),
      };
    }
    if (normalized.startsWith("color(srgb") && tokens.length >= 3) {
      return {
        alpha: tokens.length >= 4 ? Number.parseFloat(tokens[3]) : 1,
        blue: Number.parseFloat(tokens[2]) * 255,
        green: Number.parseFloat(tokens[1]) * 255,
        red: Number.parseFloat(tokens[0]) * 255,
      };
    }
    return null;
  }

  function colorOver(foreground, background) {
    const alpha = foreground.alpha + background.alpha * (1 - foreground.alpha);
    if (alpha <= 0) return {alpha: 0, blue: 0, green: 0, red: 0};
    const channel = (name) =>
      (foreground[name] * foreground.alpha +
        background[name] * background.alpha * (1 - foreground.alpha)) /
      alpha;
    return {
      alpha,
      blue: channel("blue"),
      green: channel("green"),
      red: channel("red"),
    };
  }

  function effectiveBackground(element) {
    let background = {alpha: 0, blue: 0, green: 0, red: 0};
    for (let current = element; current !== null; current = current.parentElement) {
      const layer = parsedComputedColor(getComputedStyle(current).backgroundColor);
      if (layer !== null) background = colorOver(background, layer);
    }
    if (background.alpha < 0.999) {
      background = colorOver(background, {alpha: 1, blue: 255, green: 255, red: 255});
    }
    return background;
  }

  function effectiveOpacity(element) {
    let opacity = 1;
    for (let current = element; current !== null; current = current.parentElement) {
      const style = getComputedStyle(current);
      const ownOpacity = Number.parseFloat(style.opacity);
      if (Number.isFinite(ownOpacity)) opacity *= ownOpacity;
      for (const match of style.filter.matchAll(/opacity\(\s*([\d.]+)(%)?\s*\)/g)) {
        const filterOpacity = Number.parseFloat(match[1]);
        opacity *= match[2] === "%" ? filterOpacity / 100 : filterOpacity;
      }
    }
    return opacity;
  }

  function relativeLuminance(color) {
    const channel = (value) => {
      const srgb = value / 255;
      return srgb <= 0.04045 ? srgb / 12.92 : ((srgb + 0.055) / 1.055) ** 2.4;
    };
    return (
      0.2126 * channel(color.red) +
      0.7152 * channel(color.green) +
      0.0722 * channel(color.blue)
    );
  }

  function contrastRatio(first, second) {
    const firstLuminance = relativeLuminance(first);
    const secondLuminance = relativeLuminance(second);
    return (
      (Math.max(firstLuminance, secondLuminance) + 0.05) /
      (Math.min(firstLuminance, secondLuminance) + 0.05)
    );
  }

  function readabilityFailures(element, description) {
    const failures = [];
    const style = getComputedStyle(element);
    const opacity = effectiveOpacity(element);
    if (!Number.isFinite(opacity) || opacity <= 0.01) {
      failures.push(`${description} has effective opacity ${opacity}`);
      return failures;
    }
    const textFillColor = style.webkitTextFillColor;
    const foreground = parsedComputedColor(
      typeof textFillColor === "string" && textFillColor !== ""
        ? textFillColor
        : style.color,
    );
    if (foreground === null) {
      failures.push(`${description} has an unparseable computed text color ${style.color}`);
      return failures;
    }
    const background = effectiveBackground(element);
    const paintedForeground = colorOver(
      {...foreground, alpha: foreground.alpha * opacity},
      background,
    );
    const ratio = contrastRatio(paintedForeground, background);
    const fontSize = Number.parseFloat(style.fontSize);
    const parsedWeight = Number.parseInt(style.fontWeight, 10);
    const fontWeight = Number.isFinite(parsedWeight)
      ? parsedWeight
      : style.fontWeight === "bold"
        ? 700
        : 400;
    const largeText =
      fontSize >= 24 || (fontSize >= 18.66 && fontWeight >= 700);
    const threshold = largeText ? minimumLargeTextContrast : minimumTextContrast;
    if (!Number.isFinite(ratio) || ratio + 0.001 < threshold) {
      const colorSummary = (color) =>
        `rgb(${color.red.toFixed(0)} ${color.green.toFixed(0)} ${color.blue.toFixed(0)})`;
      failures.push(
        `${description} contrast is ${ratio.toFixed(2)}:1, below the WCAG AA ` +
          `${threshold.toFixed(1)}:1 threshold ` +
          `(computed foreground ${colorSummary(paintedForeground)}, ` +
          `background ${colorSummary(background)}, opacity ${opacity.toFixed(3)})`,
      );
    }
    return failures;
  }

  function interactiveReadabilityFailures() {
    const failures = [];
    for (const control of semanticInteractiveElements()) {
      if (control.matches(".skip-link:not(:focus)")) continue;
      const accessibleText =
        control.getAttribute("aria-label") ??
        control.innerText ??
        control.textContent ??
        "";
      if (accessibleText.trim() === "" && !control.matches("audio[controls]")) {
        failures.push(`${label(control)} has no readable control text`);
        continue;
      }
      failures.push(...readabilityFailures(control, `${label(control)} control text`));
    }
    return failures;
  }

  function hoverReadability(selector) {
    const element = document.querySelector(selector);
    if (!(element instanceof HTMLElement)) {
      return {failures: [`${selector} is unavailable for hover contrast`]};
    }
    const failures = [];
    if (!element.matches(":hover")) {
      failures.push(`${selector} did not enter its trusted hover state`);
    }
    failures.push(...readabilityFailures(element, `${selector} hover control text`));
    return {failures};
  }

  function radioValueFailures(field) {
    const failures = [];
    if ((field.textContent ?? "").trim() === "") {
      failures.push(`#${field.id} has no authoritative text`);
    }
    const fontSize = Number.parseFloat(getComputedStyle(field).fontSize);
    if (!Number.isFinite(fontSize) || fontSize < 10.5) {
      failures.push(`#${field.id} is unreadably small at ${fontSize}px`);
    }
    failures.push(...readabilityFailures(field, `#${field.id}`));
    withReachableLcarsTarget(field, () => {
      const rect = textRect(field);
      const clipping = clippingAncestor(field, rect);
      if (clipping !== null) {
        failures.push(`#${field.id} is clipped by ${label(clipping)}`);
      }
      if (outside(rect, viewportRect())) {
        failures.push(`#${field.id} is outside the viewport`);
      }
    });
    return failures;
  }

  function focusInventory(expectedPane) {
    const failures = paneState(expectedPane);
    for (const element of document.querySelectorAll("[data-sdsctl-audit-focus-key]")) {
      delete element.dataset.sdsctlAuditFocusKey;
    }
    const expected = [];
    for (const [index, control] of semanticInteractiveElements().entries()) {
      if (intentionalRovingTabExclusion(control)) continue;
      const key = control.id === "" ? `semantic-${index}` : `id:${control.id}`;
      control.dataset.sdsctlAuditFocusKey = key;
      if (control.tabIndex < 0) {
        failures.push(
          `${label(control)} is a rendered enabled semantic control excluded from Tab order`,
        );
        continue;
      }
      expected.push({key, label: label(control)});
    }
    if (expected.length === 0) {
      failures.push(`no sequential focus targets were found for ${expectedPane}`);
    }
    return {expected, failures};
  }

  function clearSequentialFocus() {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    scrollTo(0, 0);
    return true;
  }

  function sequentialFocusState() {
    const failures = [];
    const active = document.activeElement;
    if (!(active instanceof HTMLElement) || active === document.body) {
      return {failures, key: null, label: "document body"};
    }
    const key = active.dataset.sdsctlAuditFocusKey ?? null;
    const activeLabel = label(active);
    const rect = active.getBoundingClientRect();
    if (outside(rect, viewportRect())) {
      failures.push(`${activeLabel} is outside the viewport during trusted Tab traversal`);
    }
    const clipping = clippingAncestor(active, rect);
    if (clipping !== null) {
      failures.push(`${activeLabel} is clipped during trusted Tab traversal`);
    }
    failures.push(...readabilityFailures(active, `${activeLabel} focused control text`));
    if (scrollX !== 0 || scrollY !== 0) {
      failures.push(
        `${activeLabel} moved the fixed workspace to ${scrollX},${scrollY} during Tab traversal`,
      );
      scrollTo(0, 0);
    }
    return {failures, key, label: activeLabel};
  }

  function semanticClipping({allowVerticalDocumentScroll = false} = {}) {
    const failures = [];
    const selectors = [
      "h1",
      "h2",
      "h3",
      "p",
      "dt",
      "dd",
      "label",
      "button",
      "a",
      "strong",
      ".recording-item-meta",
      ".status-badge",
      ".scanner-hold-current-label",
      ".scanner-hold-current-value",
      ".scanner-hold-state",
    ].join(",");
    for (const element of document.querySelectorAll(selectors)) {
      if (!rendered(element) || element.matches(".skip-link:not(:focus)")) continue;
      if (!directText(element) && element.children.length > 0) continue;
      withReachableLcarsTarget(element, () => {
        const rect = textRect(element);
        if (rect.width <= 0 || rect.height <= 0) return;
        if (
          element.clientWidth > 0 &&
          element.scrollWidth > element.clientWidth + tolerance
        ) {
          failures.push(
            `${label(element)} clips or ellipsizes horizontal semantic text ` +
              `(${element.scrollWidth.toFixed(1)} > ${element.clientWidth.toFixed(1)})`,
          );
        }
        const clipping = clippingAncestor(element, rect);
        if (clipping !== null) {
          failures.push(`${label(element)} text is clipped by ${label(clipping)}`);
        }
        if (!allowVerticalDocumentScroll && outside(rect, viewportRect())) {
          failures.push(`${label(element)} text is outside the CSS viewport`);
        } else if (
          allowVerticalDocumentScroll &&
          (rect.left < -tolerance || rect.right > innerWidth + tolerance)
        ) {
          failures.push(`${label(element)} text causes horizontal document escape`);
        }
      });
    }
    return failures;
  }

  function focusFailures({allowScroll = false} = {}) {
    const failures = [];
    const selector = [
      "a[href]",
      "button",
      "input",
      "select",
      "textarea",
      "audio[controls]",
      "[tabindex]",
    ].join(",");
    const controls = Array.from(document.querySelectorAll(selector)).filter(
      (element) =>
        rendered(element) &&
        !("disabled" in element && element.disabled) &&
        element.tabIndex >= 0 &&
        element.getAttribute("aria-hidden") !== "true",
    );
    for (const control of controls) {
      withReachableLcarsTarget(control, () => {
        if (allowScroll) {
          control.scrollIntoView({block: "center", inline: "nearest"});
        }
        control.focus({preventScroll: !allowScroll});
        if (document.activeElement !== control) {
          failures.push(`${label(control)} cannot receive focus`);
          return;
        }
        const rect = control.getBoundingClientRect();
        if (outside(rect, viewportRect())) {
          failures.push(`${label(control)} cannot be brought inside the viewport`);
        }
        const clipping = clippingAncestor(control, rect);
        if (clipping !== null) {
          failures.push(`${label(control)} is clipped by ${label(clipping)}`);
        }
      });
    }
    return {count: controls.length, failures};
  }

  function paneState(expectedPane) {
    const failures = [];
    const tabs = Array.from(document.querySelectorAll("[data-workspace-tab]"));
    const panes = Array.from(
      document.querySelectorAll(".workspace-pane[data-workspace-pane]"),
    );
    const selected = tabs.filter((tab) => tab.getAttribute("aria-selected") === "true");
    const visible = panes.filter((pane) => !pane.hidden && rendered(pane));
    const expectedCount = document.querySelector("#pane-tab-home-assistant") ? 6 : 5;
    if (tabs.length !== expectedCount || panes.length !== expectedCount) {
      failures.push(
        `expected ${expectedCount} tabs and panes; found ${tabs.length} and ${panes.length}`,
      );
    }
    if (selected.length !== 1 || selected[0]?.dataset.workspaceTab !== expectedPane) {
      failures.push(`selected tab does not match ${expectedPane}`);
    }
    if (visible.length !== 1 || visible[0]?.dataset.workspacePane !== expectedPane) {
      failures.push(`visible pane does not match ${expectedPane}`);
    }
    if (document.documentElement.dataset.workspacePane !== expectedPane) {
      failures.push(`document pane state does not match ${expectedPane}`);
    }
    for (const tab of tabs) {
      const expected = tab.dataset.workspaceTab === expectedPane;
      if (tab.tabIndex !== (expected ? 0 : -1)) {
        failures.push(`${label(tab)} has an inconsistent roving tabindex`);
      }
      if ((tab.getAttribute("aria-selected") === "true") !== expected) {
        failures.push(`${label(tab)} has an inconsistent aria-selected state`);
      }
      if (tab.getAttribute("aria-controls") !== `pane-${tab.dataset.workspaceTab}`) {
        failures.push(`${label(tab)} does not control its matching pane`);
      }
    }
    for (const pane of panes) {
      const expected = pane.dataset.workspacePane === expectedPane;
      if (pane.hidden === expected) {
        failures.push(`${label(pane)} has an inconsistent hidden state`);
      }
      if (pane.getAttribute("aria-labelledby") !== `pane-tab-${pane.dataset.workspacePane}`) {
        failures.push(`${label(pane)} is not labelled by its matching tab`);
      }
    }
    return failures;
  }

  function controlContext() {
    const failures = paneState("controls");
    const expected = {
      system: ["Demo Metro Public Safety", "Not held", "released"],
      department: ["Central Dispatch", "Not held", "released"],
      site: ["Metro Simulcast", "Not held", "released"],
      channel: ["Dispatch 1 (Demo)", "Held", "held"],
    };
    for (const [scope, [currentText, stateText, dataState]] of Object.entries(expected)) {
      const current = document.querySelector(`#scanner-current-${scope}`);
      const button = document.querySelector(`#scanner-hold-${scope}`);
      const state = document.querySelector(`#scanner-hold-${scope}-state`);
      if (current?.textContent?.trim() !== currentText) {
        failures.push(`current ${scope} does not expose ${JSON.stringify(currentText)}`);
      }
      if (state?.textContent?.trim() !== stateText || state?.dataset.state !== dataState) {
        failures.push(`current ${scope} hold state does not expose ${JSON.stringify(stateText)}`);
      }
      const descriptionIds = button?.getAttribute("aria-describedby")?.split(/\s+/) ?? [];
      if (
        !descriptionIds.includes(`scanner-current-${scope}`) ||
        !descriptionIds.includes(`scanner-hold-${scope}-state`)
      ) {
        failures.push(`${scope} hold control is not described by its target and state`);
      }
      for (const direction of ["previous", "next"]) {
        const suffix = scope === "channel" ? "" : `-${scope}`;
        const navigation = document.querySelector(`#scanner-${direction}${suffix}`);
        const expectedLabel = `${direction} ${scope}`;
        if (navigation?.getAttribute("aria-label")?.toLowerCase() !== expectedLabel) {
          failures.push(`${scope} ${direction} control does not expose its scope`);
        }
      }
    }
    const frontPanelStatus = document.querySelector("#front-panel-status");
    const frontPanelDrawer = document.querySelector(".front-panel-group");
    const frontPanelKeys = Array.from(
      document.querySelectorAll("#front-panel-key-grid .front-panel-key"),
    );
    const expectedCodes = [
      "M", "F", "L", "1", "2", "3", "4", "5", "6", "7", "8", "9", "0",
      ".", "E", ">", "<", "^", "V", "Q", "Y", "A", "B", "C", "Z", "T", "R",
    ];
    if (frontPanelKeys.length !== expectedCodes.length) {
      failures.push(`front-panel inventory exposes ${frontPanelKeys.length} keys, expected 27`);
    }
    if (!frontPanelStatus?.textContent?.includes("all controls remain unavailable")) {
      failures.push("front-panel status does not state that all controls are unavailable");
    }
    for (const [index, button] of frontPanelKeys.entries()) {
      const code = button.querySelector(".front-panel-key-code")?.textContent;
      const label = button.querySelector(".front-panel-key-label")?.textContent;
      if (!(button instanceof HTMLButtonElement) || !button.disabled) {
        failures.push(`front-panel key ${index} is not a disabled button`);
      }
      if (code !== expectedCodes[index]) {
        failures.push(`front-panel key ${index} code is ${JSON.stringify(code)}`);
      }
      if (!label || !button.title || button.getAttribute("aria-describedby") !== "front-panel-status") {
        failures.push(`front-panel key ${index} lacks its safe label, reason, or description`);
      }
    }
    if (!(frontPanelDrawer instanceof HTMLDetailsElement)) {
      failures.push("front-panel drawer is not a native details element");
    } else {
      frontPanelDrawer.open = true;
      const drawer = frontPanelDrawer.getBoundingClientRect();
      const panel = document.querySelector(".scanner-controls-panel")?.getBoundingClientRect();
      if (!panel || drawer.left < panel.left - 1 || drawer.right > panel.right + 1 ||
          drawer.top < panel.top - 1 || drawer.bottom > panel.bottom + 1) {
        failures.push("open front-panel drawer is not bounded by the Controls panel");
      }
      if (!(frontPanelStatus instanceof HTMLElement) ||
          frontPanelStatus.scrollWidth > frontPanelStatus.clientWidth + 1) {
        failures.push("open front-panel status overflows horizontally");
      }
      if (frontPanelKeys.some(button => {
        const key = button.getBoundingClientRect();
        return key.left < drawer.left - 1 || key.right > drawer.right + 1;
      })) {
        failures.push("open front-panel key grid overflows horizontally");
      }
      frontPanelDrawer.open = false;
    }
    return {failures};
  }

  function phoneUnknownHoldState() {
    const failures = paneState("controls");
    const snapshots = [];
    const scopes = ["system", "department", "site", "channel"];
    try {
      for (const scope of scopes) {
        const state = document.querySelector(`#scanner-hold-${scope}-state`);
        if (!(state instanceof HTMLElement)) {
          failures.push(`unknown-state phone audit is missing the ${scope} state`);
          continue;
        }
        snapshots.push({
          dataState: state.dataset.state,
          state,
          text: state.textContent,
        });
        state.textContent = "Unknown";
        state.dataset.state = "unknown";
      }
      for (const scope of scopes) {
        const suffix = scope === "channel" ? "" : `-${scope}`;
        const controls = [
          document.querySelector(`#scanner-hold-${scope}`),
          document.querySelector(`#scanner-hold-${scope}-state`),
          document.querySelector(`#scanner-previous${suffix}`),
          document.querySelector(`#scanner-next${suffix}`),
        ];
        for (const control of controls) {
          if (!(control instanceof HTMLElement) || !rendered(control)) {
            failures.push(`${scope} unknown-state phone control is not rendered`);
            continue;
          }
          if (control.scrollWidth > control.clientWidth + tolerance) {
            failures.push(
              `${label(control)} clips unknown-state phone text ` +
                `(${control.scrollWidth.toFixed(1)} > ${control.clientWidth.toFixed(1)})`,
            );
          }
          const clipping = clippingAncestor(control, textRect(control));
          if (clipping !== null) {
            failures.push(`${label(control)} unknown-state text is clipped by ${label(clipping)}`);
          }
        }
      }
    } finally {
      for (const {dataState, state, text} of snapshots) {
        state.textContent = text;
        if (dataState === undefined) delete state.dataset.state;
        else state.dataset.state = dataState;
      }
    }
    return {failures};
  }

  function subpanelButtonGeometry(expectedPane) {
    const failures = [];
    // Prominent LCARS filters and Noir folder tabs have their own geometry.
    // Compare buttons in other panes against the utility button they match.
    const noirFolderTabs = document.documentElement.dataset.theme === "cinematic-noir-detective" &&
      matchMedia("(min-width: 1280px) and (min-height: 720px) and (min-aspect-ratio: 3/2) and (forced-colors: none)").matches;
    const referenceSelector = expectedPane !== "scanner" && (lcarsScrollableLayout() || noirFolderTabs)
      ? "#scanner-reconnect" : "#radio-view-auto";
    const reference = document.querySelector(referenceSelector);
    const pane = document.querySelector(
      `.workspace-pane[data-workspace-pane="${expectedPane}"]`,
    );
    if (!(reference instanceof HTMLButtonElement) || !(pane instanceof HTMLElement)) {
      return ["compact sub-panel button reference or active pane is unavailable"];
    }
    const referenceStyle = getComputedStyle(reference);
    const numericProperties = [
      "minHeight",
      "paddingTop",
      "paddingRight",
      "paddingBottom",
      "paddingLeft",
      "borderTopWidth",
      "borderRightWidth",
      "borderBottomWidth",
      "borderLeftWidth",
      "fontSize",
      "lineHeight",
    ];
    const exactProperties = ["borderRadius", "fontWeight"];
    const buttons = Array.from(pane.querySelectorAll("button")).filter(rendered);
    for (const button of buttons) {
      const style = getComputedStyle(button);
      for (const property of numericProperties) {
        if (
          Math.abs(
            Number.parseFloat(style[property]) -
              Number.parseFloat(referenceStyle[property]),
          ) > tolerance
        ) {
          failures.push(
            `${label(button)} ${property} ${style[property]} does not match ` +
              `the ${referenceSelector} reference control ${referenceStyle[property]}`,
          );
        }
      }
      for (const property of exactProperties) {
        if (style[property] !== referenceStyle[property]) {
          failures.push(
            `${label(button)} ${property} ${style[property]} does not match ` +
              `the ${referenceSelector} reference control ${referenceStyle[property]}`,
          );
        }
      }
    }
    return failures;
  }

  function headerStatusLayout() {
    const failures = [];
    const header = document.querySelector(".site-header");
    const actions = document.querySelector(".header-actions");
    const overview = document.querySelector(".overview");
    const message = document.querySelector("#dashboard-message");
    const status = document.querySelector("#status-badge");
    if (!(header instanceof HTMLElement) || !(actions instanceof HTMLElement) ||
        !(overview instanceof HTMLElement) || !(message instanceof HTMLElement) ||
        !(status instanceof HTMLElement)) {
      return ["universal header status contract is unavailable"];
    }
    if (rendered(overview) || !overview.hidden) {
      failures.push("obsolete overview row is visible");
    }
    if (!actions.contains(message)) {
      failures.push("live daemon status is not owned by the header action region");
    }
    if (!rendered(message)) {
      failures.push("live daemon status is not rendered in the header");
      return failures;
    }
    const headerRect = header.getBoundingClientRect();
    const messageRect = message.getBoundingClientRect();
    const messageTextRect = textRect(message);
    if (
      (message.textContent ?? "").trim() === "" ||
      messageRect.width <= tolerance ||
      messageRect.height <= tolerance ||
      messageTextRect.width <= tolerance ||
      messageTextRect.height <= tolerance
    ) {
      failures.push("live daemon status has no readable header geometry");
    }
    if (outside(messageRect, headerRect)) {
      failures.push("live daemon status is outside the header box");
    }
    if (outside(messageTextRect, messageRect)) {
      failures.push("live daemon status text is clipped by its header box");
    }
    const statusRect = status.getBoundingClientRect();
    const overlaps = !(
      messageRect.right <= statusRect.left + tolerance ||
      messageRect.left >= statusRect.right - tolerance ||
      messageRect.bottom <= statusRect.top + tolerance ||
      messageRect.top >= statusRect.bottom - tolerance
    );
    if (overlaps) {
      failures.push("live daemon status overlaps the connection badge");
    }
    return failures;
  }

  function lcarsHorizontalNavigationFailures() {
    const failures = [];
    const shell = document.querySelector(".workspace-shell");
    const tabs = document.querySelector(".workspace-tabs");
    const visibleTabs = Array.from(
      tabs?.querySelectorAll('[role="tab"]') ?? [],
    ).filter(rendered);
    if (!rendered(tabs) || getComputedStyle(tabs).display !== "grid" || visibleTabs.length === 0) {
      return failures;
    }
    const tabsRect = tabs.getBoundingClientRect();
    const tabsStyle = getComputedStyle(tabs);
    const firstRect = visibleTabs[0].getBoundingClientRect();
    const lastRect = visibleTabs.at(-1).getBoundingClientRect();
    const startInset = Number.parseFloat(tabsStyle.paddingLeft);
    const endInset = Number.parseFloat(tabsStyle.paddingRight);
    const topInset = Number.parseFloat(tabsStyle.paddingTop);
    const requiresTopInset =
      typeof matchMedia !== "function" ||
      matchMedia("(min-width: 44rem), (orientation: landscape)").matches;
    if (
      !Number.isFinite(startInset) || startInset < 8 ||
      firstRect.left < tabsRect.left + startInset - tolerance
    ) {
      failures.push("LCARS horizontal Scanner tab does not clear the fluid elbow");
    }
    if (
      !Number.isFinite(endInset) || endInset < 8 ||
      lastRect.right > tabsRect.right - endInset + tolerance
    ) {
      failures.push("LCARS horizontal tabs do not preserve the matching end inset");
    }
    if (requiresTopInset && (
      !Number.isFinite(topInset) || topInset < 8 ||
      firstRect.top < tabsRect.top + topInset - tolerance
    )) {
      failures.push("LCARS horizontal tabs do not clear the upper frame");
    }
    if (visibleTabs.length > 1) {
      const scannerStyle = getComputedStyle(visibleTabs[0]);
      const referenceStyle = getComputedStyle(visibleTabs[1]);
      for (const property of [
        "borderTopLeftRadius", "borderTopRightRadius",
        "borderBottomRightRadius", "borderBottomLeftRadius",
      ]) {
        if (scannerStyle[property] !== referenceStyle[property]) {
          failures.push("LCARS horizontal Scanner tab shape differs from its peers");
          break;
        }
      }
    }
    const decorativeElbowEnabled =
      typeof matchMedia !== "function" || matchMedia("(forced-colors: none)").matches;
    if (
      decorativeElbowEnabled &&
      document.documentElement?.dataset?.lcarsV2Bands === "segmented" &&
      rendered(shell)
    ) {
      const elbowStyle = getComputedStyle(shell, "::before");
      const elbowWidth = Number.parseFloat(elbowStyle.width);
      const elbowHeight = Number.parseFloat(elbowStyle.height);
      if (
        elbowStyle.content === "none" ||
        !elbowStyle.backgroundImage?.includes("radial-gradient") ||
        !Number.isFinite(elbowWidth) || elbowWidth < 24 ||
        !Number.isFinite(elbowHeight) || elbowHeight < 24
      ) {
        failures.push("LCARS horizontal frame does not provide one continuous rounded elbow");
      }
      const firstStyle = getComputedStyle(visibleTabs[0]);
      const elbowZIndex = Number.parseFloat(elbowStyle.zIndex);
      const firstZIndex = Number.parseFloat(firstStyle.zIndex);
      if (
        firstStyle.position === "static" ||
        !Number.isFinite(elbowZIndex) || !Number.isFinite(firstZIndex) ||
        firstZIndex <= elbowZIndex
      ) {
        failures.push("LCARS horizontal Scanner tab does not paint above the frame elbow");
      }
    }
    return failures;
  }

  function decorativeClearanceFailures(theme) {
    const failures = [];
    const header = document.querySelector(".site-header");
    const brand = header?.querySelector(".brand");
    if (
      theme === "pip-boy-inspired" &&
      matchMedia(
        "(min-width: 1280px) and (min-height: 720px) and " +
          "(min-aspect-ratio: 3/2)",
      ).matches
    ) {
      const chassis = document.querySelector(".theme-stage-b");
      if (!(chassis instanceof HTMLElement) || !rendered(chassis)) {
        failures.push("Pip-Boy signal-meter chassis is unavailable");
      } else {
        const chassisStyle = getComputedStyle(chassis);
        const meterStyle = getComputedStyle(chassis, "::before");
        const chassisRect = chassis.getBoundingClientRect();
        const borderLeft = Number.parseFloat(chassisStyle.borderLeftWidth);
        const borderRight = Number.parseFloat(chassisStyle.borderRightWidth);
        const meterWidth = Number.parseFloat(meterStyle.width);
        const meterBorderLeft = Number.parseFloat(meterStyle.borderLeftWidth);
        const meterBorderRight = Number.parseFloat(meterStyle.borderRightWidth);
        const meterLeftOffset = Number.parseFloat(meterStyle.left);
        let meterTranslateX = 0;
        try {
          if (meterStyle.transform !== "none") {
            meterTranslateX = new DOMMatrixReadOnly(meterStyle.transform).m41;
          }
        } catch (_error) {
          meterTranslateX = Number.NaN;
        }
        const values = [
          borderLeft,
          borderRight,
          meterWidth,
          meterBorderLeft,
          meterBorderRight,
          meterLeftOffset,
          meterTranslateX,
        ];
        if (meterStyle.content === "none" || values.some((value) => !Number.isFinite(value))) {
          failures.push("Pip-Boy signal meter has invalid computed geometry");
        } else {
          const meterPaintedWidth =
            meterWidth +
            (meterStyle.boxSizing === "border-box" ? 0 : meterBorderLeft + meterBorderRight);
          const meterLeft =
            chassisRect.left + borderLeft + meterLeftOffset + meterTranslateX;
          const meterRight = meterLeft + meterPaintedWidth;
          const chassisContentLeft = chassisRect.left + borderLeft;
          const chassisContentRight = chassisRect.right - borderRight;
          if (
            meterLeft < chassisContentLeft - tolerance ||
            meterRight > chassisContentRight + tolerance
          ) {
            failures.push(
              `Pip-Boy signal meter escapes its side chassis ` +
                `(${meterLeft.toFixed(1)}..${meterRight.toFixed(1)} outside ` +
                `${chassisContentLeft.toFixed(1)}..${chassisContentRight.toFixed(1)})`,
            );
          }
          if (meterLeft < -tolerance || meterRight > innerWidth + tolerance) {
            failures.push(
              `Pip-Boy signal meter is clipped by the CSS viewport ` +
                `(${meterLeft.toFixed(1)}..${meterRight.toFixed(1)} of ${innerWidth})`,
            );
          }
        }
      }
    }
    if (theme === "lcars" && rendered(header) && rendered(brand)) {
      const railWidth = Number.parseFloat(getComputedStyle(header).borderLeftWidth);
      if (brand.getBoundingClientRect().left < header.getBoundingClientRect().left + railWidth + 4) {
        failures.push("LCARS brand intrudes into the decorative left rail");
      }
      failures.push(...lcarsHorizontalNavigationFailures());
      for (const panelHeader of document.querySelectorAll(".panel-header")) {
        if (!rendered(panelHeader)) continue;
        const rect = panelHeader.getBoundingClientRect();
        const style = getComputedStyle(panelHeader);
        const radius = Math.min(Number.parseFloat(style.borderBottomRightRadius), rect.height, rect.width);
        for (const child of panelHeader.children) {
          if (rendered(child) && child.getBoundingClientRect().right > rect.right - radius + tolerance) {
            failures.push(`${label(child)} intrudes into the LCARS header curve`);
          }
        }
      }
    }
    if (["first-responder", "amateur-radio"].includes(theme) && rendered(header)) {
      const eyebrow = document.querySelector(".overview .eyebrow");
      if (rendered(eyebrow)) {
        const decoration = getComputedStyle(header, "::after");
        const outsideEdge = header.getBoundingClientRect().bottom + Math.max(0, -Number.parseFloat(decoration.bottom));
        if (textRect(eyebrow).top < outsideEdge + 4) {
          failures.push(`${theme} overview label crowds the header divider`);
        }
      }
    }
    return failures;
  }

  function shellGeometryFailures() {
    const failures = [];
    const rootFontSize = Number.parseFloat(
      getComputedStyle(document.documentElement).fontSize,
    );
    if (!Number.isFinite(rootFontSize) || rootFontSize <= 0) {
      return ["dashboard shell has an invalid root font size"];
    }
    const responsiveGutter = Math.min(
      Math.max(0.75 * rootFontSize, innerWidth * 0.024),
      2 * rootFontSize,
    );
    const edgeInset = responsiveGutter / 2;
    const usesPipBoyChassis =
      document.documentElement.dataset.theme === "pip-boy-inspired" &&
      matchMedia(
        "(min-width: 1280px) and (min-height: 720px) and " +
          "(min-aspect-ratio: 3/2)",
      ).matches;
    const expectedWidth = usesPipBoyChassis
      ? Math.min(innerWidth * 0.84, 100 * rootFontSize)
      : Math.min(innerWidth - responsiveGutter, 120 * rootFontSize);
    const regions = [".site-header", ".dashboard"];
    for (const selector of regions) {
      const region = document.querySelector(selector);
      if (!(region instanceof HTMLElement) || !rendered(region)) {
        failures.push(`${selector} is unavailable for shell geometry`);
        continue;
      }
      const rect = region.getBoundingClientRect();
      if (Math.abs(rect.width - expectedWidth) > tolerance) {
        failures.push(
          `${selector} width ${rect.width.toFixed(1)} does not fill the ` +
            `responsive shell target ${expectedWidth.toFixed(1)}`,
        );
      }
      if (Math.abs(rect.left - (innerWidth - rect.width) / 2) > tolerance) {
        failures.push(`${selector} is not centered in the CSS viewport`);
      }
    }
    const header = document.querySelector(".site-header");
    const bodyPaddingTop = Number.parseFloat(getComputedStyle(document.body).paddingTop);
    if (!Number.isFinite(bodyPaddingTop) || Math.abs(bodyPaddingTop - edgeInset) > tolerance) {
      failures.push(
        `body top inset ${bodyPaddingTop.toFixed(1)} does not match the ` +
          `responsive shell edge ${edgeInset.toFixed(1)}`,
      );
    }
    if (header instanceof HTMLElement && rendered(header)) {
      const headerTop = header.getBoundingClientRect().top;
      if (Math.abs(headerTop - edgeInset) > tolerance) {
        failures.push(
          `.site-header top ${headerTop.toFixed(1)} does not preserve the ` +
            `responsive shell edge ${edgeInset.toFixed(1)}`,
        );
      }
    }
    return failures;
  }

  function normal(expectedPane, expectedTheme) {
    const failures = paneState(expectedPane);
    failures.push(...decorativeClearanceFailures(expectedTheme));
    failures.push(...shellGeometryFailures());
    failures.push(...subpanelButtonGeometry(expectedPane));
    failures.push(...headerStatusLayout());
    const html = document.documentElement;
    const body = document.body;
    const activePane = document.querySelector(
      `.workspace-pane[data-workspace-pane="${expectedPane}"]`,
    );
    if (html.dataset.theme !== expectedTheme) {
      failures.push(`document theme is ${html.dataset.theme}, expected ${expectedTheme}`);
    }
    if (window.sdsctlTheme?.current() !== expectedTheme) {
      failures.push(`theme controller does not report ${expectedTheme}`);
    }
    if (document.querySelector("#theme-select")?.value !== expectedTheme) {
      failures.push(`theme selector does not report ${expectedTheme}`);
    }
    const palettePicker = document.querySelector("#system-palette-picker");
    const paletteSelect = document.querySelector("#system-palette-select");
    const palette = html.dataset.systemPalette;
    const paletteChoices = window.sdsctlTheme?.systemPaletteChoices ?? [];
    if (!paletteChoices.includes(palette)) {
      failures.push(`document System palette is invalid: ${palette}`);
    }
    if (
      window.sdsctlTheme?.currentSystemPalette() !== palette ||
      paletteSelect?.value !== palette
    ) {
      failures.push("System palette controller, document, and selector disagree");
    }
    if (palettePicker instanceof HTMLElement) {
      if (expectedTheme === "system" && palettePicker.hidden) {
        failures.push("System palette selector is hidden for the System theme");
      }
      if (expectedTheme !== "system" && !palettePicker.hidden) {
        failures.push(`System palette selector is exposed for ${expectedTheme}`);
      }
    }

    if (html.scrollWidth > html.clientWidth + tolerance) {
      failures.push(`document scrolls horizontally (${html.scrollWidth} > ${html.clientWidth})`);
    }
    if (html.scrollHeight > html.clientHeight + tolerance) {
      failures.push(`document scrolls vertically (${html.scrollHeight} > ${html.clientHeight})`);
    }
    if (body.scrollWidth > body.clientWidth + tolerance) {
      failures.push(`body scrolls horizontally (${body.scrollWidth} > ${body.clientWidth})`);
    }
    if (body.scrollHeight > body.clientHeight + tolerance) {
      failures.push(`body scrolls vertically (${body.scrollHeight} > ${body.clientHeight})`);
    }
    if (activePane instanceof Element) {
      if (activePane.scrollWidth > activePane.clientWidth + tolerance) {
        failures.push(`${label(activePane)} scrolls horizontally`);
      }
      if (activePane.scrollHeight > activePane.clientHeight + tolerance) {
        failures.push(`${label(activePane)} scrolls vertically`);
      }
      if (outside(activePane.getBoundingClientRect(), viewportRect())) {
        failures.push(`${label(activePane)} is outside the viewport`);
      }
    }
    failures.push(...semanticClipping());
    failures.push(...interactiveReadabilityFailures());
    const focus = focusFailures();
    failures.push(...focus.failures);
    const selectedTab = document.querySelector(`#pane-tab-${expectedPane}`);
    selectedTab?.focus({preventScroll: true});
    if (scrollX !== 0 || scrollY !== 0) {
      failures.push(`focus traversal moved the fixed workspace to ${scrollX},${scrollY}`);
      scrollTo(0, 0);
    }
    return {failures, focusableCount: focus.count};
  }

  function ingressDiagnosticsLayout() {
    const failures = paneState("diagnostics");
    const layout = document.querySelector(".diagnostics-layout");
    const scanner = layout?.querySelector(":scope > .scanner-panel");
    const runtime = layout?.querySelector(":scope > .daemon-runtime-section");
    const audio = layout?.querySelector(":scope > .browser-audio-diagnostics");
    if (!(layout instanceof HTMLElement)) {
      return {failures: [...failures, "Diagnostics layout is unavailable"]};
    }
    if (!(scanner instanceof HTMLElement)) {
      failures.push("Diagnostics scanner panel is unavailable");
    }
    if (!(runtime instanceof HTMLElement)) {
      failures.push("Diagnostics daemon runtime panel is unavailable");
    }
    if (!(audio instanceof HTMLElement)) {
      failures.push("Diagnostics live audio panel is unavailable");
    }
    if (layout.querySelector(":scope > .home-assistant-integration-panel") !== null) {
      failures.push("Diagnostics still contains the Home Assistant integration panel");
    }
    if (!(scanner instanceof HTMLElement)) {
      return {failures};
    }

    const layoutStyle = getComputedStyle(layout);
    const tracks = layoutStyle.gridTemplateColumns.trim().split(/\s+/);
    const scannerStyle = getComputedStyle(scanner);
    const layoutRect = layout.getBoundingClientRect();
    const scannerRect = scanner.getBoundingClientRect();
    const clients = layout.querySelector("#connected-clients-panel");
    const connectionList = scanner.querySelector(":scope > .status-list");
    const connectionRow = connectionList?.firstElementChild;
    const serviceRow = runtime?.querySelector(".status-list > div");
    if (!(connectionList instanceof HTMLElement) ||
        getComputedStyle(connectionList).alignSelf !== "start" ||
        getComputedStyle(connectionList).alignContent !== "start") {
      failures.push("Connection status rows are not compact and top-aligned");
    }
    if (connectionRow && serviceRow &&
        connectionRow.getBoundingClientRect().height >
          serviceRow.getBoundingClientRect().height + tolerance * 2) {
      failures.push("Connection status row is taller than the matching Services row");
    }
    if (layoutStyle.display !== "grid") {
      failures.push(`Diagnostics layout display is ${layoutStyle.display}, expected grid`);
    }
    const expectedColumns = window.innerWidth >= 704 ? 3 : 1;
    if (tracks.length !== expectedColumns) {
      failures.push(
        `Diagnostics layout exposes ${tracks.length} columns instead of ${expectedColumns}: ` +
          layoutStyle.gridTemplateColumns,
      );
    }
    if (tracks.some((track) => Number.parseFloat(track) <= tolerance)) {
      failures.push(`Diagnostics layout contains a collapsed column: ${tracks.join(" ")}`);
    }
    if (scannerStyle.gridArea !== "auto") {
      failures.push(`scanner panel retains named grid placement ${scannerStyle.gridArea}`);
    }
    const peerModules = [scanner, runtime, audio].filter(
      candidate => candidate instanceof HTMLElement,
    );
    if (peerModules.some(candidate => candidate.parentElement !== layout)) {
      failures.push("Diagnostics modules are not direct layout peers");
    }
    if (peerModules.some(candidate => {
      const style = getComputedStyle(candidate);
      return style.borderTopStyle === "none" ||
        Number.parseFloat(style.borderTopWidth) <= 0;
    })) {
      failures.push("Diagnostics module boundary is missing");
    }
    if (expectedColumns === 1 && scannerRect.width < layoutRect.width - tolerance * 2) {
      failures.push("Scanner panel does not fill the Diagnostics workspace");
    }
    if (!(clients instanceof HTMLElement)) {
      failures.push("Connected remote clients panel is unavailable");
    } else if (clients.scrollWidth > clients.clientWidth + tolerance) {
      failures.push("Connected client content overflows horizontally");
    }
    if (document.querySelectorAll(".connected-client").length !== 2) {
      failures.push("The two fictional remote clients did not render");
    }
    const ages = Array.from(document.querySelectorAll(".connected-client"))
      .map(row => row.lastElementChild?.textContent);
    if (ages.join("|") !== [
      "Oldest current connection: 2d 03:04:05",
      "Oldest current connection: 00:00:30",
    ].join("|")) {
      failures.push("Connected-client ages must render as days and HH:MM:SS");
    }
    return {failures, tracks};
  }

  function ingressHomeAssistantLayout() {
    const failures = paneState("home-assistant");
    failures.push(...subpanelButtonGeometry("home-assistant"));
    if (document.documentElement.dataset.theme === "lcars") {
      failures.push(...lcarsHorizontalNavigationFailures());
    }
    const pane = document.querySelector("#pane-home-assistant");
    const workspace = pane?.querySelector(":scope > .home-assistant-workspace");
    const panels = Array.from(
      workspace?.querySelectorAll(":scope > .home-assistant-integration-panel") ?? [],
    );
    const lifecyclePanel = panels.find(
      (candidate) => !candidate.classList.contains("advanced-access-panel"),
    );
    const advancedPanel = panels.find((candidate) =>
      candidate.classList.contains("advanced-access-panel"),
    );
    const guidance = advancedPanel?.querySelector(".home-assistant-integration-guidance");
    if (
      !(pane instanceof HTMLElement) ||
      !(workspace instanceof HTMLElement) ||
      !(lifecyclePanel instanceof HTMLElement) ||
      !(advancedPanel instanceof HTMLElement)
    ) {
      return {failures: [...failures, "Home Assistant workspace is unavailable"]};
    }
    if (panels.length !== 2) {
      failures.push(`Home Assistant workspace exposes ${panels.length} panels instead of two`);
    }
    if (!(guidance instanceof HTMLElement)) {
      return {failures: [...failures, "Advanced Home Assistant guidance is unavailable"]};
    }
    const workspaceRect = workspace.getBoundingClientRect();
    const lifecycleRect = lifecyclePanel.getBoundingClientRect();
    const advancedRect = advancedPanel.getBoundingClientRect();
    if (lifecycleRect.width < workspace.clientWidth - tolerance * 2) {
      failures.push("Home Assistant integration panel does not fill its workspace");
    }
    if (advancedRect.width < workspace.clientWidth - tolerance * 2) {
      failures.push("Advanced Home Assistant panel does not fill its workspace");
    }
    if (document.querySelector("#pane-diagnostics .home-assistant-integration-panel")) {
      failures.push("Home Assistant integration panel remains inside Diagnostics");
    }
    const workspaceStyle = getComputedStyle(workspace);
    const requiresScroll = workspace.scrollHeight > workspace.clientHeight + tolerance;
    if (requiresScroll && !["auto", "scroll"].includes(workspaceStyle.overflowY)) {
      failures.push(
        `Home Assistant integration content overflows with overflow-y ${workspaceStyle.overflowY}`,
      );
    }
    const originalScrollTop = workspace.scrollTop;
    workspace.scrollTop = workspace.scrollHeight;
    const guidanceRect = guidance.getBoundingClientRect();
    const visibleTop = workspaceRect.top + workspace.clientTop;
    const visibleBottom = visibleTop + workspace.clientHeight;
    if (
      guidanceRect.top < visibleTop - tolerance ||
      guidanceRect.bottom > visibleBottom + tolerance
    ) {
      failures.push("Advanced Home Assistant guidance is unreachable at the end of the workspace");
    }
    workspace.scrollTop = originalScrollTop;
    return {failures};
  }

  async function waitForTheme(theme) {
    const deadline = performance.now() + 5000;
    while (document.documentElement.dataset.theme !== theme && performance.now() < deadline) {
      await new Promise(resolve => setTimeout(resolve, 20));
    }
  }

  async function switchTheme(theme) {
    const failures = [];
    const diagnosticsTab = document.querySelector("#pane-tab-diagnostics");
    diagnosticsTab?.click();
    const sentinel = diagnosticsTab;
    sentinel?.focus({preventScroll: true});
    const select = document.querySelector("#theme-select");
    if (!(select instanceof HTMLSelectElement)) {
      return {failures: ["theme select is unavailable"]};
    }
    select.value = theme;
    select.dispatchEvent(new Event("change", {bubbles: true}));
    await waitForTheme(theme);
    if (document.documentElement.dataset.theme !== theme) {
      failures.push(`theme switch did not apply ${theme}`);
    }
    if (window.sdsctlTheme?.current() !== theme || select.value !== theme) {
      failures.push(`theme controller and selector disagree for ${theme}`);
    }
    if (document.documentElement.dataset.workspacePane !== "diagnostics") {
      failures.push(`theme switch changed the active workspace pane`);
    }
    if (document.activeElement !== sentinel) {
      failures.push(`theme switch displaced focus from the active pane`);
    }
    const themeLink = Array.from(document.querySelectorAll('link[rel="stylesheet"][href]')).find(
      (link) => new URL(link.href).pathname.endsWith(`/themes/${theme}/theme.css`),
    );
    if (!(themeLink instanceof HTMLLinkElement) || themeLink.sheet === null) {
      failures.push(`theme stylesheet for ${theme} is not loaded`);
    }
    return {failures};
  }

  function switchSystemPalette(palette) {
    const failures = [];
    const currentPane = document.documentElement.dataset.workspacePane;
    const sentinel = document.querySelector(`#pane-tab-${currentPane}`);
    if (!(sentinel instanceof HTMLElement)) {
      return {failures: ["System palette focus probe has no active pane tab"]};
    }
    sentinel.focus({preventScroll: true});
    if (document.activeElement !== sentinel) {
      return {failures: ["System palette focus probe could not focus its visible pane button"]};
    }
    const select = document.querySelector("#system-palette-select");
    if (!(select instanceof HTMLSelectElement)) {
      return {failures: ["System palette select is unavailable"]};
    }
    select.value = palette;
    select.dispatchEvent(new Event("change", {bubbles: true}));
    if (document.documentElement.dataset.systemPalette !== palette) {
      failures.push(`System palette switch did not apply ${palette}`);
    }
    if (
      window.sdsctlTheme?.currentSystemPalette() !== palette ||
      select.value !== palette
    ) {
      failures.push(`System palette controller and selector disagree for ${palette}`);
    }
    if (document.documentElement.dataset.workspacePane !== currentPane) {
      failures.push("System palette switch changed the active workspace pane");
    }
    if (document.activeElement !== sentinel) {
      failures.push("System palette switch displaced focus from the active pane");
    }
    return {failures};
  }

  function presentationGeometryFailures(fieldIds, scenario) {
    const failures = paneState("scanner");
    const html = document.documentElement;
    const body = document.body;
    const pane = document.querySelector(
      '.workspace-pane[data-workspace-pane="scanner"]',
    );
    if (html.scrollWidth > html.clientWidth + tolerance) {
      failures.push("document scrolls horizontally");
    }
    if (html.scrollHeight > html.clientHeight + tolerance) {
      failures.push("document scrolls vertically");
    }
    if (body.scrollWidth > body.clientWidth + tolerance) {
      failures.push("body scrolls horizontally");
    }
    if (body.scrollHeight > body.clientHeight + tolerance) {
      failures.push("body scrolls vertically");
    }
    if (pane instanceof Element) {
      if (pane.scrollWidth > pane.clientWidth + tolerance) {
        failures.push(`${label(pane)} scrolls horizontally`);
      }
      if (pane.scrollHeight > pane.clientHeight + tolerance) {
        failures.push(`${label(pane)} scrolls vertically`);
      }
      if (outside(pane.getBoundingClientRect(), viewportRect())) {
        failures.push(`${label(pane)} is outside the viewport`);
      }
    }
    failures.push(...semanticClipping());
    failures.push(...interactiveReadabilityFailures());
    failures.push(...hierarchyFieldAlignmentFailures());
    failures.push(...holdFieldStateFailures());
    const visibleFields = fieldIds
      .map((id) => document.getElementById(id))
      .filter((field) => field instanceof HTMLElement && rendered(field));
    if (visibleFields.length === 0) {
      failures.push("automatic presentation exposes no authoritative radio values");
    }
    for (const field of visibleFields) {
      failures.push(...radioValueFailures(field));
    }
    return failures.map((message) => `${scenario}: ${message}`);
  }

  function hierarchyFieldAlignmentFailures() {
    const failures = [];
    const hierarchySelector =
      ".scanner-display-hierarchy:not(.scanner-display-favorites)";
    for (const field of document.querySelectorAll(
      `${hierarchySelector} .secondary-value`,
    )) {
      const minHeight = Number.parseFloat(getComputedStyle(field).minHeight);
      if (!Number.isFinite(minHeight) || minHeight > tolerance) {
        failures.push(
          `${label(field)} retains ${getComputedStyle(field).minHeight} of ` +
            "minimum height and cannot center with the System field",
        );
      }
    }
    const hierarchy = document.querySelector(hierarchySelector);
    const channel = document.querySelector(
      `${hierarchySelector} > [data-hold-scope="channel"]`,
    );
    if (
      hierarchy instanceof HTMLElement &&
      channel instanceof HTMLElement &&
      rendered(hierarchy) &&
      getComputedStyle(hierarchy).gridTemplateColumns.split(" ").length === 1
    ) {
      const dividerWidth = Number.parseFloat(
        getComputedStyle(channel).borderBottomWidth,
      );
      const rowGap = Number.parseFloat(getComputedStyle(hierarchy).rowGap);
      const hasDivider = Number.isFinite(dividerWidth) && dividerWidth > 0;
      const hasThemeSpacing = Number.isFinite(rowGap) && rowGap > 0;
      if (!hasDivider && !hasThemeSpacing) {
        failures.push("compact Channel field has no separation before Site");
      }
    }
    return failures;
  }

  function holdFieldStateFailures() {
    const failures = [];
    const expected = {
      system: "released",
      department: "released",
      site: "released",
      channel: "held",
    };
    const fields = Array.from(
      document.querySelectorAll("#radio-activity-panel [data-hold-scope]"),
    );
    if (fields.length !== Object.keys(expected).length) {
      failures.push(
        `scanner hierarchy exposes ${fields.length} hold-aware fields, expected 4`,
      );
    }
    for (const [scope, state] of Object.entries(expected)) {
      const field = document.querySelector(
        `#radio-activity-panel [data-hold-scope="${scope}"]`,
      );
      if (!(field instanceof HTMLElement)) {
        failures.push(`scanner hierarchy is missing the ${scope} hold-aware field`);
        continue;
      }
      if (field.dataset.holdState !== state) {
        failures.push(
          `${scope} field hold state is ${JSON.stringify(field.dataset.holdState)}, ` +
            `expected ${JSON.stringify(state)}`,
        );
      }
      if (state === "held") {
        const style = getComputedStyle(field);
        if (style.backgroundColor === "rgba(0, 0, 0, 0)") {
          failures.push(`${scope} held field has no theme background`);
        }
        if (style.boxShadow === "none") {
          failures.push(`${scope} held field has no inset boundary treatment`);
        }
      }
    }
    return failures;
  }

  function radioFieldCardIntersectionFailures(container) {
    if (!(container instanceof HTMLElement) || !rendered(container)) return [];
    const failures = [];
    const cards = Array.from(container.children).filter(
      (card) => card instanceof HTMLElement && rendered(card),
    );
    for (let leftIndex = 0; leftIndex < cards.length; leftIndex++) {
      const leftCard = cards[leftIndex];
      const leftRect = leftCard.getBoundingClientRect();
      for (let rightIndex = leftIndex + 1; rightIndex < cards.length; rightIndex++) {
        const rightCard = cards[rightIndex];
        const rightRect = rightCard.getBoundingClientRect();
        const overlapWidth = Math.min(leftRect.right, rightRect.right) -
          Math.max(leftRect.left, rightRect.left);
        const overlapHeight = Math.min(leftRect.bottom, rightRect.bottom) -
          Math.max(leftRect.top, rightRect.top);
        if (overlapWidth <= tolerance || overlapHeight <= tolerance) continue;
        const leftName = leftCard.querySelector("dt")?.textContent?.trim() ?? label(leftCard);
        const rightName = rightCard.querySelector("dt")?.textContent?.trim() ?? label(rightCard);
        failures.push(
          `${label(container)} cards ${JSON.stringify(leftName)} and ` +
            `${JSON.stringify(rightName)} overlap by ` +
            `${overlapWidth.toFixed(1)}x${overlapHeight.toFixed(1)}px`,
        );
      }
    }
    return failures;
  }

  function radioFields(fieldIds) {
    const failures = [];
    const seen = new Set();
    const views = ["hierarchy", "rf", "identity", "special"];
    if (fieldIds.length !== 36 || new Set(fieldIds).size !== 36) {
      failures.push(`audit field inventory is not exactly 36 unique targets`);
    }
    for (const id of fieldIds) {
      if (!(document.getElementById(id) instanceof HTMLElement)) {
        failures.push(`#${id} is missing`);
      }
    }

    for (const view of views) {
      const button = document.querySelector(`#radio-view-${view}`);
      button?.focus({preventScroll: true});
      button?.click();
      const pressed = Array.from(document.querySelectorAll("[data-radio-view][aria-pressed]"))
        .filter((candidate) => candidate.getAttribute("aria-pressed") === "true");
      if (pressed.length !== 1 || pressed[0]?.dataset.radioView !== view) {
        failures.push(`radio inspection button state does not match ${view}`);
      }
      const groups = Array.from(document.querySelectorAll("[data-radio-group]"));
      const visibleGroups = groups.filter((group) => !group.hidden && rendered(group));
      if (visibleGroups.length !== 1 || visibleGroups[0]?.dataset.radioGroup !== view) {
        failures.push(`radio field group state does not match ${view}`);
      }
      failures.push(
        ...radioFieldCardIntersectionFailures(
          visibleGroups[0]?.querySelector(".radio-field-list"),
        ),
      );

      for (const id of fieldIds) {
        const field = document.getElementById(id);
        if (!(field instanceof HTMLElement) || !rendered(field)) continue;
        seen.add(id);
        failures.push(...radioValueFailures(field));
      }
    }
    const missing = fieldIds.filter((id) => !seen.has(id));
    if (missing.length > 0) {
      failures.push(`radio view controls cannot reveal: ${missing.join(", ")}`);
    }

    const profiles = [
      ["simple", "scanning", "scanning", "Now scanning", "simple", "none"],
      ["detail", "scanning", "scanning", "Now scanning", "detail", "hierarchy"],
      [null, "search", "search", "Quick Search", "search", "rf"],
      [null, "close_call", "close_call", "Close Call", "search", "rf"],
      [null, "weather", "weather", "Weather", "weather", "special"],
      [null, "tone_out", "tone_out", "Tone-Out", "tone_out", "special"],
      [null, "toString", "unknown", "Scanner activity", "detail", "hierarchy"],
    ];
    document.querySelector("#radio-view-auto")?.click();
    for (const [fallback, input, kind, title, layout, group] of profiles) {
      if (fallback !== null) {
        const fallbackSelect = document.querySelector("#radio-scan-fallback-select");
        if (!(fallbackSelect instanceof HTMLSelectElement)) {
          failures.push("scan fallback selector is unavailable");
        } else {
          fallbackSelect.value = fallback;
          fallbackSelect.dispatchEvent(new Event("change", {bubbles: true}));
          if (fallbackSelect.value !== fallback) {
            failures.push(`scan fallback did not select ${fallback}`);
          }
        }
      }
      renderRadioProfile(input);
      const panel = document.querySelector("#radio-activity-panel");
      const actualTitle = document.querySelector("#activity-title")?.textContent?.trim();
      if (
        panel?.dataset.screenKind !== kind ||
        actualTitle !== title ||
        panel?.dataset.displayLayout !== layout ||
        panel?.dataset.activeRadioGroup !== group
      ) {
        failures.push(
          `adaptive screen mapping failed for ${input}: ` +
            JSON.stringify({
              group: panel?.dataset.activeRadioGroup,
              kind: panel?.dataset.screenKind,
              layout: panel?.dataset.displayLayout,
              title: actualTitle,
            }),
        );
      }
      failures.push(
        ...presentationGeometryFailures(
          fieldIds,
          `${fallback ?? "detail"}/${input}`,
        ),
      );
    }
    const fallbackSelect = document.querySelector("#radio-scan-fallback-select");
    if (fallbackSelect instanceof HTMLSelectElement) {
      fallbackSelect.value = "detail";
      fallbackSelect.dispatchEvent(new Event("change", {bubbles: true}));
    }
    renderRadioProfile("scanning");
    document.querySelector("#radio-view-auto")?.click();
    return {failures, revealedFieldCount: seen.size};
  }

  function paginationState(expected) {
    const previous = document.querySelector("#recordings-previous-page");
    const next = document.querySelector("#recordings-next-page");
    const state = {
      active: document.activeElement?.id ?? null,
      items: document.querySelectorAll("#recordings-list > li").length,
      nextDisabled: next?.disabled ?? null,
      previousDisabled: previous?.disabled ?? null,
      status: document.querySelector("#recordings-page-status")?.textContent?.trim() ?? null,
    };
    const failures = [];
    for (const [key, value] of Object.entries(expected)) {
      if (state[key] !== value) {
        failures.push(`pagination ${key} is ${JSON.stringify(state[key])}, expected ${JSON.stringify(value)}`);
      }
    }
    return {failures, state};
  }

  function keyboardTabState(expectedPane) {
    const failures = paneState(expectedPane);
    const expectedTab = document.querySelector(`#pane-tab-${expectedPane}`);
    if (document.activeElement !== expectedTab) {
      failures.push(`keyboard navigation did not focus the ${expectedPane} tab`);
    }
    return {failures};
  }

  function resetPagination() {
    const previous = document.querySelector("#recordings-previous-page");
    let guard = 10;
    while (previous instanceof HTMLButtonElement && !previous.disabled && guard > 0) {
      previous.click();
      guard -= 1;
    }
    return paginationState({
      items: 3,
      nextDisabled: false,
      previousDisabled: true,
      status: "Page 1 of 3",
    });
  }

  function reducedMotion() {
    const failures = [];
    if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
      failures.push("prefers-reduced-motion did not become active");
    }
    function seconds(value) {
      return value.split(",").reduce((maximum, token) => {
        const trimmed = token.trim();
        const numeric = Number.parseFloat(trimmed);
        if (!Number.isFinite(numeric)) return maximum;
        const converted = trimmed.endsWith("ms") ? numeric / 1000 : numeric;
        return Math.max(maximum, converted);
      }, 0);
    }
    for (const element of document.querySelectorAll("*")) {
      if (!rendered(element)) continue;
      const style = getComputedStyle(element);
      if (
        style.animationName !== "none" &&
        (seconds(style.animationDuration) > 0.0001 ||
          Number.parseFloat(style.animationIterationCount) > 1)
      ) {
        failures.push(`${label(element)} retains motion animation`);
      }
      if (seconds(style.transitionDuration) > 0.0001) {
        failures.push(`${label(element)} retains a visible transition`);
      }
    }
    return {failures};
  }

  function forcedColors(fieldIds) {
    const failures = [];
    if (!matchMedia("(forced-colors: active)").matches) {
      failures.push("forced-colors did not become active");
    }
    if (!matchMedia("(prefers-contrast: more)").matches) {
      failures.push("prefers-contrast: more did not become active");
    }
    const stage = document.querySelector(".theme-stage");
    if (!(stage instanceof Element) || getComputedStyle(stage).display !== "none") {
      failures.push("decorative theme stage remains visible in forced colors");
    }
    const selected = document.querySelector('[role="tab"][aria-selected="true"]');
    if (selected instanceof Element) {
      const style = getComputedStyle(selected);
      if (style.color === style.backgroundColor) {
        failures.push("selected tab has identical forced foreground and background colors");
      }
    }
    failures.push(...interactiveReadabilityFailures());
    for (const id of fieldIds) {
      const field = document.getElementById(id);
      if (field instanceof HTMLElement && rendered(field)) {
        failures.push(...radioValueFailures(field));
      }
    }
    return {failures};
  }

  function enlargedText(expectedPane) {
    const failures = paneState(expectedPane);
    const html = document.documentElement;
    const body = document.body;
    if (innerWidth > 320 || devicePixelRatio < 2) {
      failures.push("the 200%-zoom CSS viewport proxy is not active");
    }
    if (html.scrollWidth > html.clientWidth + tolerance) {
      failures.push(`enlarged text creates horizontal document scroll`);
    }
    if (html.scrollHeight <= html.clientHeight + tolerance) {
      failures.push(`enlarged text did not activate vertical scrolling escape`);
    }
    if (!["auto", "scroll", "visible"].includes(getComputedStyle(html).overflowY)) {
      failures.push(`document scrolling escape remains ${getComputedStyle(html).overflowY}`);
    }
    if (getComputedStyle(body).overflowY === "hidden") {
      failures.push("body still hides overflow during enlarged-text escape");
    }
    failures.push(...semanticClipping({allowVerticalDocumentScroll: true}));
    const focus = focusFailures({allowScroll: true});
    failures.push(...focus.failures);
    return {failures, focusableCount: focus.count};
  }

  function prefixedUrls(expectedPrefix) {
    const failures = [];
    const sameOriginResources = performance
      .getEntriesByType("resource")
      .map((entry) => new URL(entry.name))
      .filter((url) => url.origin === location.origin);
    const relevant = sameOriginResources.filter((url) =>
      ["/assets/", "/api/v1/"].some((marker) => url.pathname.includes(marker)),
    );
    for (const resource of relevant) {
      if (!resource.pathname.startsWith(expectedPrefix)) {
        failures.push(`resource escaped URL prefix: ${resource.pathname}`);
      }
    }
    for (const suffix of [
      "assets/dashboard.css",
      "assets/dashboard.js",
      "api/v1/status",
      "api/v1/recording",
      "api/v1/recordings",
    ]) {
      if (!relevant.some((url) => url.pathname === `${expectedPrefix}${suffix}`)) {
        failures.push(`prefixed resource was not requested: ${suffix}`);
      }
    }
    const recordingLink = document.querySelector("#recordings-list a[href]");
    if (
      !(recordingLink instanceof HTMLAnchorElement) ||
      !new URL(recordingLink.href).pathname.startsWith(`${expectedPrefix}api/v1/`)
    ) {
      failures.push("recording action URL does not preserve the prefix");
    }
    if (document.querySelector("#scanner-model")?.textContent?.trim() !== "SDS200") {
      failures.push("prefixed API requests did not populate scanner state");
    }
    return {failures, resourceCount: relevant.length};
  }

  return Object.freeze({
    clearSequentialFocus,
    controlContext,
    decorativeClearanceFailures,
    enlargedText,
    focusInventory,
    focusFailures,
    forcedColors,
    ingressDiagnosticsLayout,
    ingressHomeAssistantLayout,
    hoverReadability,
    keyboardTabState,
    normal,
    paginationState,
    phoneUnknownHoldState,
    prefixedUrls,
    radioFields,
    radioValueFailures,
    readabilityFailures,
    reducedMotion,
    resetPagination,
    sequentialFocusState,
    semanticClipping,
    subpanelButtonGeometry,
    switchSystemPalette,
    switchTheme,
    waitForTheme,
  });
}

class FailureCollector {
  constructor() {
    this.failures = [];
    this.seen = new Set();
  }

  add(context, result) {
    for (const message of result?.failures ?? []) {
      const key = `${context}\u0000${message}`;
      if (this.seen.has(key)) continue;
      this.seen.add(key);
      this.failures.push({context, message});
    }
  }
}

async function auditAccessibility(cdp, collector, context, expectedPane) {
  const {nodes = []} = await cdp.send("Accessibility.getFullAXTree");
  const exposed = nodes.filter((node) => node.ignored !== true);
  const role = (node) => node.role?.value ?? null;
  const name = (node) => node.name?.value ?? "";
  const normalizedName = (node) => name(node).trim().toLocaleLowerCase("en-US");
  const property = (node, propertyName) =>
    node.properties?.find((candidate) => candidate.name === propertyName)?.value?.value;
  const failures = [];
  const tabs = exposed.filter((node) => role(node) === "tab");
  const expectedTabNames = ["scanner", "controls", "waterfall", "recordings", "diagnostics"];
  if (tabs.length !== 5) {
    failures.push(`accessibility tree exposes ${tabs.length} tabs instead of five`);
  }
  if (
    JSON.stringify(tabs.map(normalizedName).sort()) !==
    JSON.stringify(expectedTabNames.sort())
  ) {
    failures.push(`accessibility tab names are incomplete: ${JSON.stringify(tabs.map(name))}`);
  }
  const selectedTabs = tabs.filter((tab) => property(tab, "selected") === true);
  const expectedName = expectedPane[0].toUpperCase() + expectedPane.slice(1);
  if (selectedTabs.length !== 1 || normalizedName(selectedTabs[0]) !== expectedPane) {
    failures.push(`accessibility selected tab does not match ${expectedName}`);
  }
  if (property(selectedTabs[0] ?? {}, "focused") !== true) {
    failures.push(`accessibility selected tab is not the restored focus target`);
  }
  const tabPanels = exposed.filter((node) => role(node) === "tabpanel");
  if (tabPanels.length !== 1 || normalizedName(tabPanels[0]) !== expectedPane) {
    failures.push(
      `accessibility tree does not expose exactly the active ${expectedName} tabpanel`,
    );
  }
  const themeSelect = exposed.find(
    (node) => role(node) === "combobox" && normalizedName(node) === "theme",
  );
  if (themeSelect !== undefined) {
    failures.push("closed Menu drawer exposes the Theme selector");
  }
  const menuButton = exposed.find(
    (node) => role(node) === "button" &&
      normalizedName(node) === "open dashboard menu",
  );
  if (menuButton === undefined) {
    failures.push("accessibility tree does not expose the Menu trigger");
  }
  const unnamedButtons = exposed.filter(
    (node) => role(node) === "button" && name(node).trim() === "",
  );
  if (unnamedButtons.length > 0) {
    failures.push(`accessibility tree exposes ${unnamedButtons.length} unnamed buttons`);
  }
  collector.add(context, {failures});
}

async function auditKeyboardTabs(cdp, collector, theme) {
  await activatePane(cdp, "scanner");
  await evaluate(cdp, 'document.querySelector("#pane-tab-scanner").focus()');
  await pressKey(cdp, "ArrowRight", "ArrowRight", 39);
  collector.add(
    `${theme}/keyboard-tabs`,
    await evaluate(
      cdp,
      'window.__sdsctlBrowserAudit.keyboardTabState("controls")',
    ),
  );
  await pressKey(cdp, "End", "End", 35);
  collector.add(
    `${theme}/keyboard-tabs`,
    await evaluate(
      cdp,
      'window.__sdsctlBrowserAudit.keyboardTabState("diagnostics")',
    ),
  );
  await pressKey(cdp, "Home", "Home", 36);
  collector.add(
    `${theme}/keyboard-tabs`,
    await evaluate(cdp, 'window.__sdsctlBrowserAudit.keyboardTabState("scanner")'),
  );
}

async function auditTrustedTabDirection(
  cdp,
  collector,
  context,
  expected,
  {reverse = false} = {},
) {
  await evaluate(cdp, "window.__sdsctlBrowserAudit.clearSequentialFocus()");
  const expectedByKey = new Map(expected.map((item) => [item.key, item.label]));
  const seen = new Set();
  const failures = [];
  const direction = reverse ? "Shift+Tab" : "Tab";
  const maximumSteps = Math.max(24, expected.length * 5 + 12);

  for (let step = 0; step < maximumSteps && seen.size < expected.length; step += 1) {
    await pressKey(cdp, "Tab", "Tab", 9, {modifiers: reverse ? 8 : 0});
    const state = await evaluate(
      cdp,
      "window.__sdsctlBrowserAudit.sequentialFocusState()",
    );
    for (const message of state.failures ?? []) {
      failures.push(`${direction}: ${message}`);
    }
    if (state.key === null) {
      if (state.label !== "document body") {
        failures.push(`${direction}: reached an untracked focus target ${state.label}`);
      }
      continue;
    }
    if (!expectedByKey.has(state.key)) {
      failures.push(`${direction}: reached unexpected focus target ${state.label}`);
      continue;
    }
    seen.add(state.key);
  }

  const missing = expected
    .filter((item) => !seen.has(item.key))
    .map((item) => item.label);
  if (missing.length > 0) {
    failures.push(
      `${direction} traversal skipped or trapped before: ${missing.join(", ")}`,
    );
  }
  collector.add(context, {failures});
}

async function auditSequentialFocus(cdp, collector, theme) {
  await setViewport(cdp, {width: 800, height: 480, dpr: 1});
  for (const pane of PANES) {
    await activatePane(cdp, pane);
    const context = `${theme}/800x480@1/trusted-focus/${pane}`;
    const inventory = await evaluate(
      cdp,
      `window.__sdsctlBrowserAudit.focusInventory(${JSON.stringify(pane)})`,
    );
    collector.add(context, inventory);
    if ((inventory.expected ?? []).length === 0) continue;
    await auditTrustedTabDirection(cdp, collector, context, inventory.expected);
    await auditTrustedTabDirection(cdp, collector, context, inventory.expected, {
      reverse: true,
    });
  }
}

async function auditWorkspaceTabHoverContrast(cdp, collector, theme, viewport) {
  let cases = 0;
  const auditHover = async (pane) => {
    const selector = `#pane-tab-${pane}`;
    const acquisition = await hoverElement(cdp, selector);
    const context =
      `${theme}/${viewport.width}x${viewport.height}@${viewport.dpr}/hover/${pane}`;
    collector.add(
      context,
      acquisition.failures.length > 0
        ? acquisition
        : await evaluate(
          cdp,
          `window.__sdsctlBrowserAudit.hoverReadability(${JSON.stringify(selector)})`,
        ),
    );
    cases += 1;
  };

  await activatePane(cdp, "scanner");
  for (const pane of PANES.slice(1)) await auditHover(pane);
  await activatePane(cdp, "controls");
  await auditHover("scanner");
  await movePointerAway(cdp);
  return cases;
}

async function auditPagination(cdp, collector, context) {
  collector.add(
    context,
    await evaluate(cdp, "window.__sdsctlBrowserAudit.resetPagination()"),
  );
  await clickElement(cdp, "#recordings-next-page");
  collector.add(
    context,
    await evaluate(
      cdp,
      `window.__sdsctlBrowserAudit.paginationState(${JSON.stringify({
        active: "recordings-next-page",
        items: 3,
        nextDisabled: false,
        previousDisabled: false,
        status: "Page 2 of 3",
      })})`,
    ),
  );
  await clickElement(cdp, "#recordings-next-page");
  collector.add(
    context,
    await evaluate(
      cdp,
      `window.__sdsctlBrowserAudit.paginationState(${JSON.stringify({
        active: "recordings-previous-page",
        items: 1,
        nextDisabled: true,
        previousDisabled: false,
        status: "Page 3 of 3",
      })})`,
    ),
  );
  await clickElement(cdp, "#recordings-previous-page");
  collector.add(
    context,
    await evaluate(
      cdp,
      `window.__sdsctlBrowserAudit.paginationState(${JSON.stringify({
        active: "recordings-previous-page",
        items: 3,
        nextDisabled: false,
        previousDisabled: false,
        status: "Page 2 of 3",
      })})`,
    ),
  );
  await clickElement(cdp, "#recordings-previous-page");
  collector.add(
    context,
    await evaluate(
      cdp,
      `window.__sdsctlBrowserAudit.paginationState(${JSON.stringify({
        active: "recordings-next-page",
        items: 3,
        nextDisabled: false,
        previousDisabled: true,
        status: "Page 1 of 3",
      })})`,
    ),
  );

  // Exercise the terminal focus fallback after a real paging interaction.
  // A fresh one-page inventory disables both sibling paging buttons, so the
  // production renderer must move focus to the stable Refresh control.
  await clickElement(cdp, "#recordings-next-page");
  const inventory = await evaluate(
    cdp,
    `fetch(new URL("api/v1/recordings", document.baseURI))
      .then((response) => response.json())`,
  );
  await evaluate(
    cdp,
    `renderRecordings(${JSON.stringify({
      entries: inventory.recordings.entries.slice(0, 1),
      total_entries: 1,
    })}); true`,
  );
  collector.add(
    context,
    await evaluate(
      cdp,
      `window.__sdsctlBrowserAudit.paginationState(${JSON.stringify({
        active: "recordings-refresh",
        items: 1,
        nextDisabled: true,
        previousDisabled: true,
        status: "Page 1 of 1",
      })})`,
    ),
  );
  await evaluate(
    cdp,
    `renderRecordings(${JSON.stringify(inventory.recordings)}); true`,
  );
}

async function auditMediaPreferences(cdp, collector, theme) {
  const hero = HERO_PANORAMA_SCENES.find((candidate) => candidate.theme === theme);
  const compactViewport = {width: 800, height: 480, dpr: 1};
  const reducedMotionViewport = hero
    ? {width: 1920, height: 1080, dpr: 1}
    : compactViewport;
  await setViewport(cdp, reducedMotionViewport);
  await activatePane(cdp, "scanner");

  await cdp.send("Emulation.setEmulatedMedia", {
    features: [{name: "prefers-reduced-motion", value: "reduce"}],
    media: "screen",
  });
  await frames(cdp);
  if (hero) {
    collector.add(
      `${theme}/reduced-motion/panorama-scene`,
      await evaluate(
        cdp,
        `(() => {
          const failures = [];
          const scene = document.querySelector(
            ${JSON.stringify(`[data-cinematic-scene="${hero.scene}"]`)},
          );
          const rendered = scene instanceof Element &&
            getComputedStyle(scene).display !== "none" &&
            getComputedStyle(scene).visibility !== "hidden" &&
            scene.getClientRects().length > 0;
          if (!rendered) {
            failures.push("headline panoramic scene is not rendered under reduced motion");
          }
          return {failures};
        })()`,
      ),
    );
  }
  collector.add(
    `${theme}/reduced-motion`,
    await evaluate(cdp, "window.__sdsctlBrowserAudit.reducedMotion()"),
  );

  await setViewport(cdp, compactViewport);
  await activatePane(cdp, "scanner");
  await cdp.send("Emulation.setEmulatedMedia", {
    features: [
      {name: "forced-colors", value: "active"},
      {name: "prefers-contrast", value: "more"},
    ],
    media: "screen",
  });
  await frames(cdp);
  for (const pane of PANES) {
    await activatePane(cdp, pane);
    const context = `${theme}/forced-colors/${pane}`;
    collector.add(
      context,
      await evaluate(
        cdp,
        `window.__sdsctlBrowserAudit.forcedColors(${JSON.stringify(RADIO_FIELD_IDS)})`,
      ),
    );
    collector.add(
      context,
      await evaluate(
        cdp,
        `window.__sdsctlBrowserAudit.normal(${JSON.stringify(pane)}, ${JSON.stringify(theme)})`,
      ),
    );
  }

  await cdp.send("Emulation.setEmulatedMedia", {features: [], media: "screen"});
  await frames(cdp);
}

async function auditEnlargedText(cdp, collector, theme) {
  await setViewport(cdp, {width: 320, height: 420, dpr: 2});
  await frames(cdp);
  for (const pane of PANES) {
    await evaluate(cdp, "scrollTo(0, 0); true");
    await activatePane(cdp, pane);
    collector.add(
      `${theme}/320x420@2/enlarged/${pane}`,
      await evaluate(
        cdp,
        `window.__sdsctlBrowserAudit.enlargedText(${JSON.stringify(pane)})`,
      ),
    );
  }
  await evaluate(cdp, "scrollTo(0, 0); true");
  await frames(cdp);
}

async function auditHeroPanoramaBoundaries(cdp, collector) {
  let caseCount = 0;
  for (const {theme, scene} of HERO_PANORAMA_SCENES) {
    collector.add(
      `${theme}/panorama-boundary/theme-switch`,
      await evaluate(
        cdp,
        `window.__sdsctlBrowserAudit.switchTheme(${JSON.stringify(theme)})`,
      ),
    );
    for (const viewport of HERO_PANORAMA_BOUNDARIES) {
      caseCount += 1;
      await setViewport(cdp, {...viewport, dpr: 1});
      await activatePane(cdp, "scanner");
      await frames(cdp);
      const context =
        `${theme}/${viewport.width}x${viewport.height}@1/` +
        `${viewport.panorama ? "panorama" : "compact"}-boundary/scanner`;
      const sceneSelector = `[data-cinematic-scene="${scene}"]`;
      collector.add(
        context,
        await evaluate(
          cdp,
          `(() => {
            const failures = [];
            const production = matchMedia(
              "(min-width: 1280px) and (min-height: 720px) and (min-aspect-ratio: 3/2)",
            ).matches;
            const compact = matchMedia(
              "(width < 1280px), (height < 720px), (aspect-ratio < 3/2)",
            ).matches;
            const expected = ${JSON.stringify(viewport.panorama)};
            const scene = document.querySelector(
              ${JSON.stringify(sceneSelector)},
            );
            const visible = scene !== null && getComputedStyle(scene).display !== "none";
            if (production !== expected) {
              failures.push("production query is " + production + " instead of " + expected);
            }
            if (compact === production) {
              failures.push("production and compact queries overlap or leave a gap");
            }
            if (visible !== expected) {
              failures.push("scene visibility is " + visible + " instead of " + expected);
            }
            return {failures};
          })()`,
        ),
      );
      collector.add(
        context,
        await evaluate(
          cdp,
          `window.__sdsctlBrowserAudit.normal("scanner", ${JSON.stringify(theme)})`,
        ),
      );
      await auditAccessibility(cdp, collector, context, "scanner");
    }
  }
  return caseCount;
}

async function auditUniversalDrawer(cdp, context) {
  await frames(cdp);
  const contract = await evaluate(cdp, `(() => {
    const failures = [];
    const menu = document.querySelector('#native-menu');
    const trigger = document.querySelector('#native-menu-toggle');
    const appearance = document.querySelector('.native-menu-appearance');
    const presentation = document.querySelector('.native-menu-presentation');
    const audio = document.querySelector('.native-menu-audio');
    const page = document.querySelector('.native-menu-page');
    const details = document.querySelector('.native-menu-status-details');
    const toolbar = document.querySelector('.mimic-toolbar');
    const identity = document.querySelector('#dashboard-page-identity');
    const footer = document.querySelector('#dashboard-status-details');
    const message = document.querySelector('#dashboard-message');
    const overview = document.querySelector('.overview');
    const controls = [
      '.theme-picker',
      '#theme-rotation-settings',
      '#system-palette-picker',
      '#lcars-v2-appearance-pickers',
      '#theme-typography-pickers',
      '#matrix-rain-controls',
    ];
    if (!(menu instanceof HTMLDialogElement) || !(trigger instanceof HTMLButtonElement)) {
      failures.push('drawer and trigger must exist');
    }
    if (!appearance || controls.some(selector => !appearance.contains(document.querySelector(selector)))) {
      failures.push('appearance controls must have one canonical drawer owner');
    }
    if (!presentation || (toolbar !== null && !presentation.contains(toolbar)) ||
        presentation?.hidden !== (toolbar === null || toolbar.hidden)) {
      failures.push('scanner presentation visibility or ownership is inconsistent');
    }
    if (!audio?.contains(document.querySelector('#audio-playback-controls')) ||
        !document.querySelector('.browser-audio-diagnostics')?.contains(
          document.querySelector('#audio-source'))) {
      failures.push('audio playback and diagnostics ownership is inconsistent');
    }
    if (!page?.contains(identity) || !details?.contains(footer) ||
        !footer?.contains(document.querySelector('#last-update')) ||
        !footer?.querySelector('.technical-value')) {
      failures.push('page identity and status details must be drawer-owned');
    }
    if (!document.querySelector('.header-actions')?.contains(message) || menu?.contains(message)) {
      failures.push('live status must remain visible outside the drawer');
    }
    if (!overview?.hidden) failures.push('obsolete overview row must be hidden');
    if (!document.querySelector('.native-menu-views')?.hidden) {
      failures.push('non-kiosk drawer must not expose display-only view navigation');
    }
    if (document.querySelector('#native-session-summary') !== null ||
        document.querySelector('#native-menu form[action$="auth/logout"]') !== null ||
        document.querySelector('.native-menu-session') !== null) {
      failures.push('non-native drawer must not expose authenticated session actions');
    }
    const unique = ['native-menu', 'native-menu-toggle', 'dashboard-page-identity',
      'dashboard-status-details', 'theme-select', 'system-palette-select',
      'theme-font-select', 'theme-typography-select', 'matrix-rain-speed',
      'matrix-rain-density', 'matrix-rain-transparency', 'matrix-rain-trail',
      'matrix-rain-reset', 'theme-rotation-settings', 'theme-rotation-enabled',
      'theme-rotation-interval', 'theme-rotation-mode', 'theme-rotation-themes',
      'theme-rotation-theme-list', 'theme-rotation-status'];
    if (!unique.every(id => document.querySelectorAll('#' + id).length === 1)) {
      failures.push('drawer controls and moved metadata must remain unique');
    }
    return {failures};
  })()`);
  if (contract.failures.length) {
    throw new Error(`${context} universal drawer contract: ${contract.failures.join('; ')}`);
  }

  await clickElement(cdp, '#native-menu-toggle');
  const opened = await evaluate(cdp, `(() => {
    const menu = document.querySelector('#native-menu');
    const bounds = menu.getBoundingClientRect();
    const visibleControls = [...menu.querySelectorAll('button, select, input, textarea, a[href], [tabindex]')]
      .filter(node => !node.disabled && node.getClientRects().length > 0 &&
        node.closest('[hidden], [inert], [aria-hidden="true"]') === null);
    document.querySelector('#dashboard-status-details').scrollIntoView({block: 'nearest'});
    const details = document.querySelector('#dashboard-status-details').getBoundingClientRect();
    return {
      open: menu.open,
      expanded: document.querySelector('#native-menu-toggle').getAttribute('aria-expanded'),
      ownsFocus: menu.contains(document.activeElement),
      contained: bounds.left >= -1 && bounds.top >= -1 && bounds.right <= innerWidth + 1 &&
        bounds.bottom <= innerHeight + 1 && menu.scrollWidth <= menu.clientWidth + 1,
      touchSized: visibleControls.length > 0 && visibleControls.every(node => {
        const rect = node.getBoundingClientRect();
        return rect.width >= 44 && rect.height >= 44;
      }),
      detailsReachable: details.top >= -1 && details.bottom <= innerHeight + 1,
    };
  })()`);
  if (!opened.open || opened.expanded !== 'true' || !opened.ownsFocus ||
      !opened.contained || !opened.touchSized || !opened.detailsReachable) {
    throw new Error(`${context} universal drawer interaction: ${JSON.stringify(opened)}`);
  }
  const {nodes = []} = await cdp.send('Accessibility.getFullAXTree');
  const exposed = nodes.filter(node => node.ignored !== true);
  const accessible = (role, name) => exposed.some(node =>
    node.role?.value === role &&
      (node.name?.value ?? '').trim().toLocaleLowerCase('en-US') === name);
  if (!accessible('dialog', 'menu') ||
      !accessible('combobox', 'theme') ||
      exposed.some(node => node.role?.value === 'button' &&
        (node.name?.value ?? '').trim() === '')) {
    throw new Error(`${context} open drawer accessibility contract failed`);
  }
  await pressKey(cdp, 'Escape', 'Escape', 27);
  if (!await evaluate(cdp, `!document.querySelector('#native-menu').open &&
      document.activeElement.id === 'native-menu-toggle'`)) {
    throw new Error(`${context} universal drawer did not restore focus after Escape`);
  }
}

async function auditMatrixRainControls(cdp, baseUrl, timeoutMs) {
  await clickElement(cdp, '#native-menu-toggle');
  const configured = await evaluate(cdp, `(() => {
    const theme = document.querySelector('#theme-select');
    theme.value = 'matrix';
    theme.dispatchEvent(new Event('change', {bubbles: true}));
    const values = {
      'matrix-rain-speed': 135,
      'matrix-rain-density': 75,
      'matrix-rain-transparency': 84,
      'matrix-rain-trail': 40,
    };
    for (const [id, value] of Object.entries(values)) {
      const input = document.getElementById(id);
      input.value = String(value);
      input.dispatchEvent(new Event('input', {bubbles: true}));
      input.dispatchEvent(new Event('change', {bubbles: true}));
    }
    const canvas = document.querySelector('.matrix-rain-canvas');
    const controls = document.querySelector('#matrix-rain-controls');
    return {
      visible: controls.hidden === false && controls.getClientRects().length === 1,
      values: Object.fromEntries(Object.keys(values).map(id => [id, document.getElementById(id).value])),
      outputs: Object.fromEntries(Object.keys(values).map(id => [
        id, document.querySelector('output[for="' + id + '"]')?.value,
      ])),
      datasets: {
        speed: canvas.dataset.matrixRainSpeed,
        density: canvas.dataset.matrixRainDensity,
        transparency: canvas.dataset.matrixRainTransparency,
        trail: canvas.dataset.matrixRainTrail,
      },
      stored: Object.fromEntries(['speed', 'density', 'transparency', 'trail'].map(name => [
        name, localStorage.getItem('sdsctl.web.matrix-rain.' + name),
      ])),
    };
  })()`);
  const expected = {
    visible: true,
    values: {
      'matrix-rain-speed': '135',
      'matrix-rain-density': '75',
      'matrix-rain-transparency': '84',
      'matrix-rain-trail': '40',
    },
    outputs: {
      'matrix-rain-speed': '135%',
      'matrix-rain-density': '75%',
      'matrix-rain-transparency': '84%',
      'matrix-rain-trail': '40%',
    },
    datasets: {speed: '135', density: '75', transparency: '84', trail: '40'},
    stored: {speed: '135', density: '75', transparency: '84', trail: '40'},
  };
  if (JSON.stringify(configured) !== JSON.stringify(expected)) {
    throw new Error(`Matrix rain controls did not apply and persist: ${JSON.stringify(configured)}`);
  }

  const changedPacketCounts = await evaluate(cdp, `(async () => {
    const canvas = document.querySelector('.matrix-rain-canvas');
    const field = document.querySelector('#radio-channel');
    const before = Number(canvas.dataset.matrixRainPacketCount);
    field.textContent = 'Audit telemetry update';
    await new Promise(resolve => setTimeout(resolve, 0));
    return {
      before,
      after: Number(canvas.dataset.matrixRainPacketCount),
    };
  })()`);
  const changedPackets = changedPacketCounts.after;
  if (!Number.isFinite(changedPacketCounts.before) ||
      changedPackets !== changedPacketCounts.before + 1) {
    throw new Error(
      `Matrix telemetry update did not preserve the old packet and add one new packet: `
      + `${JSON.stringify(changedPacketCounts)}`,
    );
  }
  const repeatedPacketCounts = await evaluate(cdp, `(async () => {
    const canvas = document.querySelector('.matrix-rain-canvas');
    const field = document.querySelector('#radio-channel');
    const before = Number(canvas.dataset.matrixRainPacketCount);
    field.textContent = field.textContent;
    await new Promise(resolve => setTimeout(resolve, 0));
    return {
      before,
      after: Number(canvas.dataset.matrixRainPacketCount),
    };
  })()`);
  // The demo's live scanner refresh may legitimately restore the field between
  // these two CDP evaluations and enqueue its own packet. Judge only the
  // identical redraw's atomic before/after snapshot so that real duplicate
  // packets still fail without racing unrelated live data.
  if (repeatedPacketCounts.after !== repeatedPacketCounts.before) {
    throw new Error(
      `Identical Matrix telemetry redraw spawned a duplicate packet: `
      + `${JSON.stringify(repeatedPacketCounts)}`,
    );
  }

  await navigate(cdp, `${baseUrl}/`, timeoutMs);
  const restored = await evaluate(cdp, `(() => {
    const canvas = document.querySelector('.matrix-rain-canvas');
    return {
      theme: document.documentElement.dataset.theme,
      values: ['speed', 'density', 'transparency', 'trail'].map(name =>
        document.getElementById('matrix-rain-' + name).value),
      datasets: ['Speed', 'Density', 'Transparency', 'Trail'].map(name =>
        canvas.dataset['matrixRain' + name]),
      opacity: getComputedStyle(document.documentElement).getPropertyValue('--matrix-rain-opacity').trim(),
    };
  })()`);
  if (restored.theme !== 'matrix' ||
      JSON.stringify(restored.values) !== JSON.stringify(['135', '75', '84', '40']) ||
      JSON.stringify(restored.datasets) !== JSON.stringify(['135', '75', '84', '40']) ||
      restored.opacity !== '0.84') {
    throw new Error(`Matrix rain settings did not restore: ${JSON.stringify(restored)}`);
  }

  await clickElement(cdp, '#native-menu-toggle');
  await clickElement(cdp, '#matrix-rain-reset');
  const reset = await evaluate(cdp, `(() => ({
    values: ['speed', 'density', 'transparency', 'trail'].map(name =>
      document.getElementById('matrix-rain-' + name).value),
    stored: ['speed', 'density', 'transparency', 'trail'].map(name =>
      localStorage.getItem('sdsctl.web.matrix-rain.' + name)),
  }))()`);
  if (JSON.stringify(reset.values) !== JSON.stringify(['100', '100', '72', '60']) ||
      reset.stored.some(value => value !== null)) {
    throw new Error(`Matrix rain settings did not reset: ${JSON.stringify(reset)}`);
  }
  await pressKey(cdp, 'Escape', 'Escape', 27);
}

async function auditThemeRotation(cdp) {
  const behavior = await evaluate(cdp, `(async () => {
    const failures = [];
    const themeKey = 'sdsctl.web.theme';
    const rotationKey = 'sdsctl.web.theme-rotation.v1';
    const controller = window.sdsctlTheme;
    const rotation = window.sdsctlThemeRotation;
    const picker = document.querySelector('#theme-select');
    const settings = document.querySelector('#theme-rotation-settings');
    const originalTheme = controller?.current();
    const originalStoredTheme = localStorage.getItem(themeKey);
    const originalStoredRotation = localStorage.getItem(rotationKey);
    const sequence = ['system', 'lcars', 'matrix'];

    const expectedNext = current => {
      const index = sequence.indexOf(current);
      return sequence[index < 0 ? 0 : (index + 1) % sequence.length];
    };
    const waitForTheme = window.__sdsctlBrowserAudit.waitForTheme;
    const verifyApplied = async (expected, description) => {
      await waitForTheme(expected);
      if (controller.current() !== expected ||
          document.documentElement.dataset.theme !== expected ||
          picker?.value !== expected) {
        failures.push(description + ' did not synchronize the theme controller, document and picker');
      }
    };

    try {
      if (controller === undefined || rotation === undefined ||
          !(picker instanceof HTMLSelectElement) ||
          !(settings instanceof HTMLDetailsElement)) {
        return {failures: ['theme rotation controls are unavailable']};
      }
      if (!sequence.every(theme => controller.choices.includes(theme))) {
        return {failures: ['theme rotation audit themes are unavailable']};
      }

      const focusTarget = document.querySelector('#pane-tab-scanner');
      focusTarget?.focus({preventScroll: true});
      const storedThemeBeforeRotation = localStorage.getItem(themeKey);
      const policy = rotation.setPolicy({
        enabled: true,
        intervalMinutes: 5,
        mode: 'sequential',
        themes: sequence,
      });
      if (!policy.enabled || policy.intervalMinutes !== 5 ||
          rotation.manualTheme() !== originalTheme) {
        failures.push('valid sequential rotation policy did not preserve its manual theme');
      }

      let expected = expectedNext(controller.current());
      rotation.advance();
      await verifyApplied(expected, 'first sequential advance');
      if (localStorage.getItem(themeKey) !== storedThemeBeforeRotation) {
        failures.push('rotation preview overwrote the saved manual theme');
      }
      if (focusTarget !== null && document.activeElement !== focusTarget) {
        failures.push('rotation preview moved keyboard focus');
      }

      expected = expectedNext(expected);
      rotation.advance();
      await verifyApplied(expected, 'second sequential advance');

      rotation.setPolicy({
        enabled: true,
        intervalMinutes: 5,
        mode: 'shuffle',
        themes: sequence,
      });
      for (let index = 0; index < 12; index += 1) {
        const previous = controller.current();
        const current = rotation.advance();
        if (current === previous || !sequence.includes(current)) {
          failures.push('shuffle repeated immediately or escaped its allowlist');
          break;
        }
        await verifyApplied(current, 'shuffle advance');
      }

      settings.open = true;
      const pausedTheme = controller.current();
      rotation.advance();
      if (controller.current() !== pausedTheme) {
        failures.push('rotation advanced while its settings were open');
      }
      settings.open = false;

      picker.value = 'lcars';
      picker.dispatchEvent(new Event('change', {bubbles: true}));
      await verifyApplied('lcars', 'manual selection');
      if (rotation.manualTheme() !== 'lcars') {
        failures.push('manual theme change did not update the restoration theme');
      }
      rotation.advance();
      rotation.setPolicy({
        enabled: false,
        intervalMinutes: 5,
        mode: 'sequential',
        themes: sequence,
      });
      await verifyApplied('lcars', 'rotation disable restoration');

      const rejected = rotation.setPolicy({
        enabled: true,
        intervalMinutes: 1,
        mode: 'sequential',
        themes: ['system'],
      });
      if (rejected.enabled || rejected.intervalMinutes !== 30) {
        failures.push('invalid one-theme policy did not fail closed with the default interval');
      }
    } catch (error) {
      failures.push('theme rotation audit threw: ' +
        (error instanceof Error ? error.message : String(error)));
    } finally {
      if (settings instanceof HTMLDetailsElement) settings.open = false;
      rotation?.setPolicy({
        enabled: false,
        intervalMinutes: 30,
        mode: 'sequential',
        themes: sequence,
      });
      if (typeof originalTheme === 'string') {
        controller?.select(originalTheme);
        await waitForTheme(originalTheme);
      }
      if (originalStoredTheme === null) localStorage.removeItem(themeKey);
      else localStorage.setItem(themeKey, originalStoredTheme);
      if (originalStoredRotation === null) localStorage.removeItem(rotationKey);
      else localStorage.setItem(rotationKey, originalStoredRotation);
    }
    return {failures};
  })()`);
  if (behavior.failures.length) {
    throw new Error(`Theme rotation behavior: ${behavior.failures.join('; ')}`);
  }
  await frames(cdp);

  for (const viewport of [
    {width: 1920, height: 1080, dpr: 1},
    {width: 800, height: 480, dpr: 1},
    {width: 390, height: 844, dpr: 2},
  ]) {
    await setViewport(cdp, viewport);
    await clickElement(cdp, '#native-menu-toggle');
    const geometry = await evaluate(cdp, `(() => {
      const menu = document.querySelector('#native-menu');
      const settings = document.querySelector('#theme-rotation-settings');
      const panel = document.querySelector('.theme-rotation-controls');
      if (!(menu instanceof HTMLDialogElement) ||
          !(settings instanceof HTMLDetailsElement) ||
          !(panel instanceof HTMLElement)) {
        return {failures: ['theme rotation panel is unavailable']};
      }
      settings.open = true;
      settings.scrollIntoView({block: 'nearest'});
      const failures = [];
      const themeChoices = panel.querySelectorAll(
        '#theme-rotation-theme-list input[type="checkbox"]',
      );
      if (themeChoices.length !== window.sdsctlTheme.choices.length) {
        failures.push('theme allowlist does not expose every available theme');
      }
      const controls = [...panel.querySelectorAll('input, select')];
      for (const control of controls) {
        control.scrollIntoView({block: 'nearest'});
        control.focus({preventScroll: true});
        const rect = control.getBoundingClientRect();
        const bounds = menu.getBoundingClientRect();
        if (document.activeElement !== control || rect.width < 44 || rect.height < 44 ||
            rect.left < bounds.left - 1 || rect.right > bounds.right + 1 ||
            rect.top < bounds.top - 1 || rect.bottom > bounds.bottom + 1) {
          failures.push('rotation control is not focusable, touch-sized and contained: ' + control.id);
        }
        if ((control.labels?.[0]?.textContent ?? '').trim() === '') {
          failures.push('rotation control is missing a readable label: ' + control.id);
        }
      }
      const menuRect = menu.getBoundingClientRect();
      if (menuRect.left < -1 || menuRect.top < -1 ||
          menuRect.right > innerWidth + 1 || menuRect.bottom > innerHeight + 1 ||
          menu.scrollWidth > menu.clientWidth + 1) {
        failures.push('open Menu or theme rotation panel escapes the CSS viewport');
      }
      return {controlCount: controls.length, failures};
    })()`);
    if (geometry.failures.length || geometry.controlCount < 6) {
      throw new Error(
        `Theme rotation panel ${viewport.width}x${viewport.height}@${viewport.dpr}: ` +
        `${JSON.stringify(geometry)}`,
      );
    }
    await pressKey(cdp, 'Escape', 'Escape', 27);
  }
  await setViewport(cdp, VIEWPORTS[0]);
}

export async function runMatrix(cdp, baseUrl, timeoutMs, pageFailures, runSecondGroup = null) {
  const collector = new FailureCollector();
  await setViewport(cdp, VIEWPORTS[0]);
  await navigate(cdp, `${baseUrl}/`, timeoutMs);
  await auditUniversalDrawer(cdp, "standalone dashboard");
  await auditThemeRotation(cdp);
  await auditMatrixRainControls(cdp, baseUrl, timeoutMs);

  let systemPaletteCases = 0;
  const systemPalettes = await evaluate(
    cdp,
    "window.sdsctlTheme.systemPaletteChoices.slice(1)",
  );
  collector.add(
    "system/theme-switch",
    await evaluate(cdp, 'window.__sdsctlBrowserAudit.switchTheme("system")'),
  );
  for (const palette of systemPalettes) {
    collector.add(
      `system-palette/${palette}/switch`,
      await evaluate(
        cdp,
        `window.__sdsctlBrowserAudit.switchSystemPalette(${JSON.stringify(palette)})`,
      ),
    );
    await frames(cdp);
    for (const [viewportIndex, viewport] of VIEWPORTS.entries()) {
      await setViewport(cdp, viewport);
      const panes = viewportIndex === 0 ? PANES : ["scanner"];
      for (const pane of panes) {
        systemPaletteCases += 1;
        await activatePane(cdp, pane);
        const context =
          `system-palette/${palette}/` +
          `${viewport.width}x${viewport.height}@${viewport.dpr}/${pane}`;
        collector.add(
          context,
          await evaluate(
            cdp,
            `window.__sdsctlBrowserAudit.normal(${JSON.stringify(pane)}, "system")`,
          ),
        );
        await auditAccessibility(cdp, collector, context, pane);
      }
    }
    console.log(`Audited System palette ${palette}`);
  }
  collector.add(
    "system-palette/auto/restore",
    await evaluate(
      cdp,
      'window.__sdsctlBrowserAudit.switchSystemPalette("auto")',
    ),
  );

  const themeResults = await runThemeMatrixGroups(
    (themes, log) => auditThemeGroup(cdp, collector, themes, log),
    runSecondGroup,
  );
  for (const {context, message} of themeResults.failures) {
    collector.add(context, {failures: [message]});
  }
  for (const failure of themeResults.pageFailures) {
    pageFailures.push(failure);
  }
  if (runSecondGroup !== null) await primeThemeBoundary(cdp, THEMES.at(-1));

  const panoramaBoundaryCases = await auditHeroPanoramaBoundaries(cdp, collector);
  console.log(`Audited ${panoramaBoundaryCases} hero panoramic-boundary cases`);

  await cdp.send("Emulation.setEmulatedMedia", {features: [], media: "screen"});
  await setViewport(cdp, {width: 800, height: 480, dpr: 1});
  await navigate(cdp, `${baseUrl}/__demo/prefix/`, timeoutMs);
  collector.add(
    "prefixed-url/theme-switch",
    await evaluate(
      cdp,
      `window.__sdsctlBrowserAudit.switchTheme("pip-boy-inspired")`,
    ),
  );
  await activatePane(cdp, "recordings");
  collector.add(
    "prefixed-url/recordings",
    await evaluate(
      cdp,
      `window.__sdsctlBrowserAudit.prefixedUrls("/__demo/prefix/")`,
    ),
  );
  collector.add(
    "prefixed-url/recordings",
    await evaluate(
      cdp,
      `window.__sdsctlBrowserAudit.normal("recordings", "pip-boy-inspired")`,
    ),
  );

  let ingressDiagnosticsCases = 0;
  let ingressHomeAssistantCases = 0;
  await setViewport(cdp, {width: 800, height: 480, dpr: 1});
  await navigate(
    cdp,
    `${baseUrl}/api/hassio_ingress/demo_ingress_token/`,
    timeoutMs,
  );
  await auditUniversalDrawer(cdp, "Home Assistant Ingress dashboard");
  for (const theme of THEMES) {
    collector.add(
      `${theme}/ingress-diagnostics/theme-switch`,
      await evaluate(
        cdp,
        `window.__sdsctlBrowserAudit.switchTheme(${JSON.stringify(theme)})`,
      ),
    );
    for (const viewport of [
      {width: 1366, height: 768, dpr: 1},
      {width: 800, height: 480, dpr: 1},
      {width: 390, height: 844, dpr: 2},
    ]) {
      ingressHomeAssistantCases += 1;
      await setViewport(cdp, viewport);
      await activatePane(cdp, "home-assistant");
      collector.add(
        `${theme}/${viewport.width}x${viewport.height}@${viewport.dpr}/ingress-home-assistant`,
        await evaluate(
          cdp,
          "window.__sdsctlBrowserAudit.ingressHomeAssistantLayout()",
        ),
      );
      ingressDiagnosticsCases += 1;
      await activatePane(cdp, "diagnostics");
      await waitForConnectedClients(cdp, timeoutMs);
      collector.add(
        `${theme}/${viewport.width}x${viewport.height}@${viewport.dpr}/ingress-diagnostics`,
        await evaluate(
          cdp,
          "window.__sdsctlBrowserAudit.ingressDiagnosticsLayout()",
        ),
      );
    }
  }

  await setViewport(cdp, {width: 390, height: 844, dpr: 2});
  await activatePane(cdp, "diagnostics");
  collector.add("390x844@2/ingress-connection-history", await evaluate(cdp, `(() => {
    const failures = [];
    const history = document.querySelector('#scanner-connection-history');
    const list = document.querySelector('#scanner-connection-events');
    for (let index = 0; index < 8; index++) {
      recordScannerConnection({scanner_connected: index % 2 === 0});
    }
    history.open = true;
    const last = list.lastElementChild;
    last.scrollIntoView({block: 'nearest'});
    const bounds = last.getBoundingClientRect();
    const pane = document.querySelector('#pane-diagnostics').getBoundingClientRect();
    const card = history.closest('.scanner-panel').getBoundingClientRect();
    if (list.children.length !== 6 || bounds.height <= 0 ||
        bounds.top < Math.max(0, pane.top, card.top) - 1 ||
        bounds.bottom > Math.min(innerHeight, pane.bottom, card.bottom) + 1) {
      failures.push('The latest connection history row is not reachable in compact Ingress');
    }
    return {failures};
  })()`));

  for (const failure of pageFailures) {
    collector.add("browser-runtime", {failures: [failure]});
  }
  return {
    caseCount: themeResults.caseCount,
    failures: collector.failures,
    hoverContrastCases: themeResults.hoverContrastCases,
    ingressDiagnosticsCases,
    ingressHomeAssistantCases,
    lcarsNavigationTransitionCases: themeResults.lcarsNavigationTransitionCases,
    panoramaBoundaryCases,
    phoneUnknownHoldCases: themeResults.phoneUnknownHoldCases,
    systemPaletteCases,
  };
}

// A group is always a contiguous span of complete themes. Keep the trusted
// pane, font, pointer and viewport probes in their original per-theme order.
async function auditThemeGroup(cdp, collector, themes, log) {
  const caseKeys = [];
  let hoverContrastCases = 0;
  let lcarsNavigationTransitionCases = 0;
  let phoneUnknownHoldCases = 0;

  for (const theme of themes) {
    collector.add(
      `${theme}/theme-switch`,
      await evaluate(
        cdp,
        `window.__sdsctlBrowserAudit.switchTheme(${JSON.stringify(theme)})`,
      ),
    );
    await frames(cdp);
    await auditKeyboardTabs(cdp, collector, theme);
    await auditSequentialFocus(cdp, collector, theme);

    for (const viewport of VIEWPORTS) {
      await setViewport(cdp, viewport);
      for (const pane of PANES) {
        await activatePane(cdp, pane);
        const context =
          `${theme}/${viewport.width}x${viewport.height}@${viewport.dpr}/${pane}`;
        caseKeys.push(context);
        if (pane === "scanner") {
          collector.add(
            context,
            await evaluate(
              cdp,
              `window.__sdsctlBrowserAudit.radioFields(${JSON.stringify(RADIO_FIELD_IDS)})`,
            ),
          );
        } else if (pane === "controls") {
          collector.add(
            context,
            await evaluate(cdp, "window.__sdsctlBrowserAudit.controlContext()"),
          );
          if (viewport.name === "phone") {
            // Audit the unknown hold presentation while Controls is already
            // active. Diagnostics refreshes its client inventory
            // asynchronously and can move the sticky phone tabs, so a second
            // Controls activation after the pane loop is both redundant and
            // vulnerable to dispatching against changing geometry.
            phoneUnknownHoldCases += 1;
            collector.add(
              `${context}/unknown-hold-state`,
              await evaluate(cdp, "window.__sdsctlBrowserAudit.phoneUnknownHoldState()"),
            );
          }
        } else if (pane === "recordings") {
          await auditPagination(cdp, collector, context);
        }
        collector.add(
          context,
          await evaluate(
            cdp,
            `window.__sdsctlBrowserAudit.normal(${JSON.stringify(pane)}, ${JSON.stringify(theme)})`,
          ),
        );
        await auditAccessibility(cdp, collector, context, pane);
      }
      hoverContrastCases += await auditWorkspaceTabHoverContrast(
        cdp,
        collector,
        theme,
        viewport,
      );
      log(
        `Audited ${theme.padEnd(16)} ${viewport.width}x${viewport.height}` +
          ` DPR ${viewport.dpr}: ${PANES.length} panes`,
      );
    }

    if (theme === "lcars") {
      for (const width of LCARS_NAVIGATION_TRANSITION_WIDTHS) {
        const viewport = {width, height: 480, dpr: 1};
        await setViewport(cdp, viewport);
        await activatePane(cdp, "scanner");
        lcarsNavigationTransitionCases += 1;
        const context = `lcars/${width}x480@1/navigation-transition/scanner`;
        collector.add(
          context,
          await evaluate(cdp, 'window.__sdsctlBrowserAudit.normal("scanner", "lcars")'),
        );
        await auditAccessibility(cdp, collector, context, "scanner");
      }
      log(
        `Audited LCARS navigation transition widths: ` +
          LCARS_NAVIGATION_TRANSITION_WIDTHS.join(", "),
      );
    }

    await auditPhoneRecordingFonts(cdp, collector, theme);
    await auditMediaPreferences(cdp, collector, theme);
    await auditEnlargedText(cdp, collector, theme);
  }

  return {caseKeys, hoverContrastCases, lcarsNavigationTransitionCases, phoneUnknownHoldCases};
}

// The prior theme ends in compact Diagnostics with the normal media and
// restored font. Re-create that transition boundary in the isolated session.
async function primeThemeBoundary(cdp, theme) {
  await setViewport(cdp, {width: 320, height: 420, dpr: 2});
  const switched = await evaluate(
    cdp,
    `window.__sdsctlBrowserAudit.switchTheme(${JSON.stringify(theme)})`,
  );
  if (switched.failures.length > 0) {
    throw new Error(`Could not prepare the ${theme} theme boundary: ${switched.failures.join("; ")}`);
  }
  await frames(cdp);
  await activatePane(cdp, "diagnostics");
  await evaluate(cdp, "scrollTo(0, 0); true");
  await frames(cdp);
}

function expectedGroupCases(themes) {
  return themes.flatMap((theme) => VIEWPORTS.flatMap((viewport) => PANES.map((pane) =>
    `${theme}/${viewport.width}x${viewport.height}@${viewport.dpr}/${pane}`,
  )));
}

export async function runThemeMatrixGroups(primary, secondary = null, log = console.log) {
  const split = Math.ceil(THEMES.length / 2);
  const groups = secondary === null ? [THEMES] : [THEMES.slice(0, split), THEMES.slice(split)];
  let results;
  if (secondary === null) {
    results = [await primary(groups[0], log)];
  } else {
    // The coordinator keeps original log ordering even if the second browser
    // finishes first. Wait for both so both sessions can close on failure.
    const buffered = [];
    const [first, second] = await Promise.allSettled([
      Promise.resolve().then(() => primary(groups[0], log)),
      Promise.resolve().then(() => secondary(groups[1], groups[0].at(-1), (line) => buffered.push(line))),
    ]);
    if (first.status === "rejected") throw first.reason;
    for (const line of buffered) log(line);
    if (second.status === "rejected") throw second.reason;
    results = [first.value, second.value];
  }
  for (const [index, result] of results.entries()) {
    const expected = expectedGroupCases(groups[index]);
    if (result.caseKeys.length !== expected.length ||
        result.caseKeys.some((key, position) => key !== expected[position])) {
      throw new Error(`Theme matrix worker ${index + 1} did not complete its exact ordered case inventory`);
    }
    if (result.hoverContrastCases !== expected.length) {
      throw new Error(`Theme matrix worker ${index + 1} did not complete all hover contrast cases`);
    }
  }
  return {
    caseCount: results.reduce((sum, group) => sum + group.caseKeys.length, 0),
    hoverContrastCases: results.reduce((sum, group) => sum + group.hoverContrastCases, 0),
    lcarsNavigationTransitionCases: results.reduce((sum, group) => sum + group.lcarsNavigationTransitionCases, 0),
    phoneUnknownHoldCases: results.reduce((sum, group) => sum + group.phoneUnknownHoldCases, 0),
    failures: results.flatMap((group) => group.failures ?? []),
    pageFailures: results.flatMap((group) => group.pageFailures ?? []),
  };
}

async function auditPhoneRecordingFonts(cdp, collector, theme) {
  // Linux runners and desktop hosts resolve system-ui differently. Reuse the
  // full geometry/focus check with common wider/narrower system fonts instead
  // of assuming the developer's default font represents the CI host. Missing
  // named fonts fall back normally; no fonts are downloaded or installed.
  await setViewport(cdp, {width: 390, height: 844, dpr: 2});
  await activatePane(cdp, "recordings");
  const original = await evaluate(cdp, `({
    value: document.documentElement.style.getPropertyValue("font-family"),
    priority: document.documentElement.style.getPropertyPriority("font-family"),
  })`);
  try {
    for (const family of ['"DejaVu Sans", sans-serif', '"Liberation Sans", sans-serif']) {
      await evaluate(cdp,
        `document.documentElement.style.setProperty("font-family", ${JSON.stringify(family)})`);
      await frames(cdp);
      await activatePane(cdp, "recordings");
      collector.add(`${theme}/phone-recording-font/${family}`,
        await evaluate(cdp,
          `window.__sdsctlBrowserAudit.normal("recordings", ${JSON.stringify(theme)})`));
    }
  } finally {
    await evaluate(cdp,
      `document.documentElement.style.setProperty("font-family", ${JSON.stringify(original.value)}, ${JSON.stringify(original.priority)})`);
    await frames(cdp);
  }
}

async function homeAssistantWaterfallState(cdp) {
  return evaluate(
    cdp,
    `(() => {
      const cards = Array.from(document.querySelectorAll("sds200-waterfall-card"));
      return {
        readyState: document.readyState,
        fixture: {...(window.__waterfallFixture ?? {})},
        cards: cards.map((card) => {
          const root = card.shadowRoot;
          const surface = root?.querySelector(".surface");
          const canvases = Array.from(root?.querySelectorAll("canvas") ?? []);
          const rect = card.getBoundingClientRect();
          return {
            connected: card.isConnected,
            historyMode: card._historyPolicy?.mode ?? null,
            historySeconds: card._historyPolicy?.seconds ?? null,
            display: getComputedStyle(card).display,
            height: rect.height,
            history: card._history?.length ?? null,
            overflow: card.scrollWidth > card.clientWidth + 1,
            paused: root?.querySelector("button.pause")?.getAttribute("aria-pressed") ?? null,
            pointerEnabled: card._config?.show_pointer ?? null,
            pointerHidden: root?.querySelector(".pointer-readout")?.hidden ?? null,
            pointerText: root?.querySelector(".pointer-readout")?.textContent?.trim() ?? null,
            sequence: root?.querySelector(".telemetry-item:last-child dd")?.textContent?.trim() ?? null,
            status: root?.querySelector(".status")?.dataset.state ?? null,
            statusText: root?.querySelector(".status")?.textContent?.trim() ?? null,
            surfaceWidth: surface?.getBoundingClientRect().width ?? 0,
            width: rect.width,
            canvases: canvases.map((canvas) => ({
              clientHeight: canvas.clientHeight,
              clientWidth: canvas.clientWidth,
              height: canvas.height,
              pointerEnabled: canvas.dataset.pointerEnabled ?? null,
              tabIndex: canvas.tabIndex,
              touchAction: getComputedStyle(canvas).touchAction,
              width: canvas.width,
            })),
          };
        }),
        documentOverflow: document.documentElement.scrollWidth > innerWidth + 1,
        viewport: {dpr: devicePixelRatio, height: innerHeight, width: innerWidth},
      };
    })()`,
  );
}

async function waitForHomeAssistantWaterfall(
  cdp,
  timeoutMs,
  {active, cards, statuses},
) {
  const deadline = Date.now() + timeoutMs;
  let state = null;
  while (Date.now() < deadline) {
    state = await homeAssistantWaterfallState(cdp);
    const actualStatuses = state.cards.map((card) => card.status);
    const liveCardsHaveHistory = state.cards.every(
      (card) => card.status !== "live" || card.history > 0,
    );
    if (
      state.readyState === "complete" &&
      state.cards.length === cards &&
      state.fixture.streamsActive === active &&
      liveCardsHaveHistory &&
      JSON.stringify(actualStatuses) === JSON.stringify(statuses)
    ) {
      await frames(cdp);
      return state;
    }
    await delay(100);
  }
  throw new Error(
    "Home Assistant waterfall fixture did not settle: " + JSON.stringify(state),
  );
}

async function waitForHomeAssistantWaterfallSequence(cdp, timeoutMs, sequence) {
  const deadline = Date.now() + timeoutMs;
  let state = null;
  while (Date.now() < deadline) {
    state = await homeAssistantWaterfallState(cdp);
    if (
      state.cards.length === 1 &&
      state.cards[0].status === "live" &&
      state.cards[0].sequence === String(sequence)
    ) {
      await frames(cdp);
      return state;
    }
    await delay(100);
  }
  throw new Error(
    `Home Assistant waterfall did not reach sequence ${sequence}: ` +
      JSON.stringify(state),
  );
}

async function writeHomeAssistantWaterfallScreenshot(
  cdp,
  directory,
  viewport,
  timeoutMs,
) {
  await waitForHomeAssistantWaterfallSequence(cdp, timeoutMs, 33);
  const screenshot = await captureStableScreenshot(cdp);
  const filename =
    `home-assistant-waterfall-${viewport.width}x${viewport.height}` +
    `${viewport.dpr === 1 ? "" : `-dpr${viewport.dpr}`}.png`;
  const destination = path.join(directory, filename);
  await writeFile(destination, Buffer.from(screenshot.data, "base64"));
  return destination;
}

function assertHomeAssistantWaterfallGeometry(state, context) {
  if (state.documentOverflow) {
    throw new Error(`${context}: waterfall fixture has horizontal document overflow`);
  }
  for (const [index, card] of state.cards.entries()) {
    if (card.display === "none") continue;
    if (card.overflow || card.width <= 0 || card.surfaceWidth <= 0 || card.height <= 0) {
      throw new Error(`${context}: card ${index + 1} has invalid responsive geometry`);
    }
    if (card.canvases.length !== 2) {
      throw new Error(`${context}: card ${index + 1} does not expose two canvases`);
    }
    for (const canvas of card.canvases) {
      if (
        canvas.clientWidth <= 0 ||
        canvas.clientHeight <= 0 ||
        canvas.width <= 0 ||
        canvas.height <= 0 ||
        canvas.width > 2048 ||
        canvas.height > 1024
      ) {
        throw new Error(
          `${context}: card ${index + 1} exceeded bounded Canvas geometry ` +
            JSON.stringify(canvas),
        );
      }
    }
  }
}

async function auditHomeAssistantWaterfallSizing(cdp, baseUrl, timeoutMs) {
  await navigate(cdp, `${baseUrl}/__demo/home-assistant-waterfall/`, timeoutMs, {
    installAuditLibrary: false,
    waitForDashboardReady: false,
  });
  await waitForHomeAssistantWaterfall(cdp, timeoutMs, {
    active: 1, cards: 1, statuses: ["live"],
  });
  await evaluate(cdp, `(() => {
    const card = document.querySelector('sds200-waterfall-card');
    const slot = document.createElement('div');
    const wrapper = document.createElement('hui-card');
    card.before(slot);
    slot.append(wrapper);
    wrapper.append(card);
    slot.id = 'sizing-slot';
    // Match HA Sections: a definite-height slot, an inline hui-card wrapper,
    // and the custom element. Auto rows have no assigned slot height.
    slot.style.cssText = 'width: min(500px, 100%); min-width: 0';
    document.documentElement.style.fontSize = '14px';
    const theme = document.createElement('style');
    theme.id = 'external-sizing-theme';
    theme.textContent = ':host, :host > ha-card { &:not(.type-undefined,.type-custom-grid-layout) { height:100%; } }';
    card.shadowRoot.append(theme);
    card.className = 'type-custom-sds200-waterfall-card';
    return true;
  })()`);
  let cases = 0;
  for (const viewport of [
    {width: 1280, height: 720, dpr: 1},
    {width: 800, height: 480, dpr: 1},
    {width: 390, height: 844, dpr: 2},
    {width: 1920, height: 1080, dpr: 1},
  ]) {
    await setViewport(cdp, viewport);
    for (const density of ['standard', 'compact', 'tall']) {
      for (const themed of [true, false]) {
        for (const sizing of ['auto', 4, 10, 'default', 'masonry']) {
          const context = `${viewport.width}x${viewport.height}@${viewport.dpr}/${density}/${themed ? 'theme' : 'plain'}/${sizing}`;
          const options = {density, themed, sizing};
          const result = await evaluate(cdp, `((options) => {
            const card = document.querySelector('sds200-waterfall-card');
            const slot = document.querySelector('#sizing-slot');
            const defaults = {compact: 5, standard: 7, tall: 9};
            const fixed = typeof options.sizing === 'number' || options.sizing === 'default';
            const rows = typeof options.sizing === 'number' ? options.sizing : defaults[options.density];
            // Include a non-default grid geometry to ensure we fill the
            // assigned slot, rather than duplicating HA's pixel calculation.
            const assignedHeight = rows * (60 + 6) - 6;
            slot.style.height = fixed ? assignedHeight + 'px' : '';
            card.shadowRoot.querySelector('#external-sizing-theme').sheet.disabled = !options.themed;
            card.layout = options.sizing === 'masonry' ? 'masonry' : 'grid';
            const config = {
              type: 'custom:sds200-waterfall-card', density: options.density,
              palette: 'theme', history: 120, history_mode: 'duration',
              history_seconds: 30, show_scale: options.sizing !== 4,
              show_telemetry: options.sizing !== 4,
              show_pointer: typeof options.sizing === 'number', start_paused: false,
            };
            if (!['default', 'masonry'].includes(options.sizing)) {
              config.grid_options = {rows: options.sizing, columns: 'full'};
            }
            card.setConfig(config);
            const natural = Math.min({compact: 22, standard: 31, tall: 42}[options.density] * 14, innerHeight - 70);
            const expected = fixed ? assignedHeight : natural;
            return new Promise(resolve => {
              const samples = [];
              const sample = () => {
                const root = card.shadowRoot;
                const box = root.querySelector('ha-card');
                const surface = root.querySelector('.surface');
                const br = box.getBoundingClientRect();
                const sr = surface.getBoundingClientRect();
                samples.push({
                  height: card.getBoundingClientRect().height,
                  boxHeight: br.height,
                  overflow: box.scrollHeight > box.clientHeight + 1,
                  surfaceOutside: sr.top < br.top || sr.bottom > br.bottom + 1,
                  canvases: [...root.querySelectorAll('canvas')].map(canvas => ({
                    bottom: canvas.getBoundingClientRect().bottom,
                    cssHeight: canvas.getBoundingClientRect().height,
                    width: canvas.width, height: canvas.height,
                  })),
                  surfaceBottom: sr.bottom,
                });
                card._schedulePaint();
                if (samples.length < 32) requestAnimationFrame(sample);
                else resolve({expected, first: samples[0], last: samples.at(-1),
                  minimum: Math.min(...samples.map(s => s.height)),
                  maximum: Math.max(...samples.map(s => s.height)),
                  invalid: samples.find(s => Math.abs(s.height - expected) > 1 ||
                    Math.abs(s.boxHeight - expected) > 1 || s.overflow || s.surfaceOutside ||
                    s.canvases.some(c => c.cssHeight <= 0 || c.width <= 0 || c.height <= 0 ||
                      c.width > 2048 || c.height > 1024 || c.bottom > s.surfaceBottom + 1)) ?? null});
              };
              // Allow configuration/ResizeObserver work to settle before
              // checking every subsequent redraw, not just one screenshot.
              requestAnimationFrame(() => requestAnimationFrame(sample));
            });
          })(${JSON.stringify(options)})`);
          if (result.invalid !== null || result.maximum - result.minimum > 1) {
            throw new Error(`Waterfall height regression ${context}: ${JSON.stringify(result)}`);
          }
          cases += 1;
        }
      }
    }
  }
  console.log(`PASS: ${cases} waterfall height cases with 32 redraw samples each`);
  return cases;
}

async function auditHomeAssistantWaterfallTheme(cdp, baseUrl, timeoutMs) {
  await setViewport(cdp, {width: 1280, height: 720, dpr: 1});
  await navigate(cdp, `${baseUrl}/__demo/home-assistant-waterfall/`, timeoutMs, {
    installAuditLibrary: false,
    waitForDashboardReady: false,
  });
  const card = `document.querySelector('sds200-waterfall-card')`;
  const setShellTokens = (tokens) => evaluate(cdp, `((tokens) => {
    const shell = ${card}.shadowRoot.querySelector('ha-card');
    for (const [name, value] of Object.entries(tokens)) shell.style.setProperty(name, value);
  })(${JSON.stringify(tokens)})`);
  const readPixels = () => evaluate(cdp, `(() => {
    const canvases = ${card}.shadowRoot.querySelectorAll('canvas');
    return [...canvases].map(canvas => Array.from(canvas.getContext('2d').getImageData(0, 0, 1, 1).data));
  })()`);
  const readHeading = () => evaluate(cdp, `(() => {
    const css = getComputedStyle(${card}.shadowRoot.querySelector('h2'));
    return {color: css.color, family: css.fontFamily, size: css.fontSize};
  })()`);
  async function expectColor(label, expected) {
    const deadline = Date.now() + Math.min(timeoutMs, 3500);
    let pixels;
    while (Date.now() < deadline) {
      pixels = await readPixels();
      if (pixels.length === 2 && pixels.every(pixel => pixel.every((channel, index) =>
        Math.abs(channel - expected[index]) <= 1))) return;
      await delay(100);
    }
    throw new Error(`Waterfall ${label} expected Canvas color ${expected}, got ${JSON.stringify(pixels)}`);
  }

  const live = await waitForHomeAssistantWaterfall(cdp, timeoutMs, {
    active: 1, cards: 1, statuses: ["live"],
  });
  await expectColor("initial inherited theme", [16, 25, 35, 255]);
  await setShellTokens({
    "--ha-card-background": "#281a38",
    "--divider-color": "#574769",
    "--primary-color": "#bfa5e5",
    "--accent-color": "#ffd999",
    "--primary-text-color": "#fff4ec",
    "--ha-card-header-color": "#c5e9b7",
    "--ha-card-header-font-family": "Georgia, serif",
    "--ha-card-header-font-size": "23px",
  });
  await expectColor("live shell theme", [40, 26, 56, 255]);
  const heading = await readHeading();
  if (heading.color !== "rgb(197, 233, 183)" ||
      heading.family !== "Georgia, serif" || heading.size !== "23px") {
    throw new Error(`Waterfall did not inherit its shell-local heading: ${JSON.stringify(heading)}`);
  }
  const narrowHeading = await evaluate(cdp, `(() => {
    const card = ${card};
    const previous = card.style.width;
    card.style.width = '260px';
    const title = card.shadowRoot.querySelector('h2');
    const lineHeight = parseFloat(getComputedStyle(title).lineHeight);
    const result = {
      visibleLines: title.getBoundingClientRect().height / lineHeight,
      clipped: title.scrollWidth > title.clientWidth + 1 || title.scrollHeight > title.clientHeight + 1,
    };
    card.style.width = previous;
    return result;
  })()`);
  if (Math.abs(narrowHeading.visibleLines - 2) > .05 || narrowHeading.clipped) {
    throw new Error(`Waterfall clipped its wrapped heading in a narrow slot: ${JSON.stringify(narrowHeading)}`);
  }
  const roles = await evaluate(cdp, `${card}._palette()`);
  if (roles.grid !== "#574769" || roles.marker !== "#ffd999" ||
      roles.spectrum !== "#bfa5e5" || roles.history !== "#bfa5e5" ||
      roles.pointer !== "#fff4ec") {
    throw new Error(`Waterfall did not inherit all shell-local Canvas roles: ${JSON.stringify(roles)}`);
  }

  await evaluate(cdp, `${card}.shadowRoot.querySelector('button.pause').click()`);
  const paused = await waitForHomeAssistantWaterfall(cdp, timeoutMs, {
    active: 1, cards: 1, statuses: ["paused"],
  });
  await setShellTokens({"--ha-card-background": "#123634"});
  await expectColor("paused shell theme", [18, 54, 52, 255]);
  const recolored = await homeAssistantWaterfallState(cdp);
  if (recolored.fixture.streamsActive !== 1 ||
      recolored.fixture.streamsStarted !== live.fixture.streamsStarted ||
      recolored.fixture.sessionCreates !== live.fixture.sessionCreates ||
      recolored.cards[0].height !== paused.cards[0].height ||
      recolored.cards[0].history !== paused.cards[0].history) {
    throw new Error(`Waterfall theme change disturbed paused state: ${JSON.stringify(recolored)}`);
  }

  for (const [palette, expected] of [["amber", [22, 14, 2, 255]], ["nord", [46, 52, 64, 255]]]) {
    await evaluate(cdp, `${card}.setConfig({palette: ${JSON.stringify(palette)}, start_paused: true})`);
    await expectColor(`explicit ${palette} palette with local theme tokens`, expected);
    const expectedHeading = palette === "nord" ? "rgb(216, 222, 233)" : heading.color;
    if ((await readHeading()).color !== expectedHeading) {
      throw new Error(`Waterfall heading lost the expected foreground for the ${palette} palette.`);
    }
  }

  await evaluate(cdp, `(() => {
    const parent = ${card}.parentElement;
    ${card}.remove();
    const idle = document.createElement('sds200-waterfall-card');
    idle.addEventListener('context-request', event => event.stopPropagation());
    idle.setConfig({palette: 'theme'});
    parent.append(idle);
  })()`);
  await waitForHomeAssistantWaterfall(cdp, timeoutMs, {
    active: 0, cards: 1, statuses: ["idle"],
  });
  await expectColor("initial idle theme", [16, 25, 35, 255]);
  await setShellTokens({
    "--ha-card-background": "linear-gradient(#401020, #103040)",
    "--card-background-color": "#36281a",
  });
  await expectColor("idle gradient fallback", [54, 40, 26, 255]);
  await setShellTokens({"--ha-card-background": "rgba(100, 120, 140, .5)"});
  await expectColor("idle translucent theme", [100, 120, 140, 128]);
  await setShellTokens({"--ha-card-background": "rgba(120, 100, 140, .5)"});
  await expectColor("idle translucent theme replacement", [120, 100, 140, 128]);
  console.log("PASS: Waterfall heading theme and Canvas colors live, paused, and idle, with explicit palette isolation");
}

async function auditHomeAssistantWaterfallCard(
  cdp,
  baseUrl,
  timeoutMs,
  pageFailures,
  screenshotDirectory,
) {
  const exceptionBaseline = pageFailures.length;
  await auditHomeAssistantWaterfallTheme(cdp, baseUrl, timeoutMs);
  const sizingCases = await auditHomeAssistantWaterfallSizing(cdp, baseUrl, timeoutMs);
  const screenshotPaths = [];
  const desktopViewport = {width: 1920, height: 1080, dpr: 1};
  await setViewport(cdp, desktopViewport);
  await navigate(cdp, `${baseUrl}/__demo/home-assistant-waterfall/`, timeoutMs, {
    installAuditLibrary: false,
    waitForDashboardReady: false,
  });
  let state = await waitForHomeAssistantWaterfall(cdp, timeoutMs, {
    active: 1,
    cards: 1,
    statuses: ["live"],
  });
  assertHomeAssistantWaterfallGeometry(state, "1920x1080@1");
  if (
    state.fixture.sessionCreates !== 1 ||
    state.fixture.infoCalls !== 1 ||
    state.cards[0].history <= 0 ||
    state.cards[0].sequence === "Unavailable" ||
    state.cards[0].historyMode !== "frames" ||
    state.cards[0].pointerEnabled !== false ||
    state.cards[0].pointerHidden !== true ||
    state.cards[0].canvases.some((canvas) =>
      canvas.pointerEnabled !== "false" ||
      canvas.tabIndex !== -1 ||
      canvas.touchAction !== "pan-y"
    )
  ) {
    throw new Error(`initial waterfall lifecycle is invalid: ${JSON.stringify(state)}`);
  }
  if (screenshotDirectory !== null) {
    screenshotPaths.push(
      await writeHomeAssistantWaterfallScreenshot(
        cdp,
        screenshotDirectory,
        desktopViewport,
        timeoutMs,
      ),
    );
  }

  for (const viewport of [
    {width: 800, height: 480, dpr: 1},
    {width: 390, height: 844, dpr: 2},
  ]) {
    await setViewport(cdp, viewport);
    state = await waitForHomeAssistantWaterfall(cdp, timeoutMs, {
      active: 1,
      cards: 1,
      statuses: ["live"],
    });
    assertHomeAssistantWaterfallGeometry(
      state,
      `${viewport.width}x${viewport.height}@${viewport.dpr}`,
    );
    if (screenshotDirectory !== null) {
      screenshotPaths.push(
        await writeHomeAssistantWaterfallScreenshot(
          cdp,
          screenshotDirectory,
          viewport,
          timeoutMs,
        ),
      );
    }
  }

  await evaluate(
    cdp,
    `window.__waterfallFixture.addCard({
      title: "Second Waterfall",
      density: "compact",
      palette: "amber",
      history: 60,
      history_mode: "duration",
      history_seconds: 15,
      show_scale: false,
      show_telemetry: true,
      show_pointer: true,
      start_paused: false,
    }); true`,
  );
  state = await waitForHomeAssistantWaterfall(cdp, timeoutMs, {
    active: 2,
    cards: 2,
    statuses: ["live", "live"],
  });
  if (state.fixture.sessionCreates !== 1 || state.fixture.streamsStarted !== 2) {
    throw new Error(`multiple cards did not share authentication: ${JSON.stringify(state)}`);
  }
  if (
    state.cards[1].historyMode !== "duration" ||
    state.cards[1].historySeconds !== 15 ||
    state.cards[1].pointerEnabled !== true ||
    state.cards[1].pointerHidden !== false ||
    state.cards[1].canvases.some((canvas) =>
      canvas.pointerEnabled !== "true" ||
      canvas.tabIndex !== 0 ||
      canvas.touchAction !== "none"
    )
  ) {
    throw new Error(`elapsed-history card geometry is invalid: ${JSON.stringify(state)}`);
  }

  await evaluate(
    cdp,
    `(() => {
      const card = document.querySelectorAll("sds200-waterfall-card")[1];
      const canvas = card.shadowRoot.querySelector("canvas.spectrum");
      const bounds = canvas.getBoundingClientRect();
      canvas.dispatchEvent(new PointerEvent("pointermove", {
        bubbles: true,
        clientX: bounds.left + bounds.width * 0.5,
        pointerType: "touch",
      }));
      return true;
    })()`,
  );
  state = await homeAssistantWaterfallState(cdp);
  if (!state.cards[1].pointerText.includes("MHz")) {
    throw new Error(`Home Assistant pointer input failed: ${JSON.stringify(state)}`);
  }
  await evaluate(
    cdp,
    `(() => {
      const canvas = document.querySelectorAll("sds200-waterfall-card")[1]
        .shadowRoot.querySelector("canvas.spectrum");
      canvas.focus();
      canvas.dispatchEvent(new KeyboardEvent("keydown", {
        bubbles: true,
        cancelable: true,
        key: "End",
      }));
      canvas.dispatchEvent(new KeyboardEvent("keydown", {
        bubbles: true,
        cancelable: true,
        key: "Escape",
      }));
      return true;
    })()`,
  );
  state = await homeAssistantWaterfallState(cdp);
  if (state.cards[1].pointerText !== "Frequency pointer unavailable.") {
    throw new Error(`Home Assistant pointer cleanup failed: ${JSON.stringify(state)}`);
  }

  await evaluate(
    cdp,
    `document.querySelector("sds200-waterfall-card")
      .shadowRoot.querySelector("button.pause").click(); true`,
  );
  state = await waitForHomeAssistantWaterfall(cdp, timeoutMs, {
    active: 2,
    cards: 2,
    statuses: ["paused", "live"],
  });
  if (state.cards[0].paused !== "true") {
    throw new Error(`pause did not retain the live lease: ${JSON.stringify(state)}`);
  }

  await evaluate(
    cdp,
    `document.querySelectorAll("sds200-waterfall-card")[1].style.display = "none"; true`,
  );
  await waitForHomeAssistantWaterfall(cdp, timeoutMs, {
    active: 1,
    cards: 2,
    statuses: ["paused", "idle"],
  });
  await evaluate(
    cdp,
    `document.querySelectorAll("sds200-waterfall-card")[1].style.display = "block"; true`,
  );
  await waitForHomeAssistantWaterfall(cdp, timeoutMs, {
    active: 2,
    cards: 2,
    statuses: ["paused", "live"],
  });

  await evaluate(
    cdp,
    `document.querySelector("sds200-waterfall-card").remove(); true`,
  );
  await waitForHomeAssistantWaterfall(cdp, timeoutMs, {
    active: 1,
    cards: 1,
    statuses: ["live"],
  });
  await evaluate(
    cdp,
    `document.querySelector("sds200-waterfall-card").remove(); true`,
  );
  state = await waitForHomeAssistantWaterfall(cdp, timeoutMs, {
    active: 0,
    cards: 0,
    statuses: [],
  });
  if (
    state.fixture.streamsAborted !== state.fixture.streamsStarted ||
    state.fixture.uiUnsubscribes !== 2 ||
    pageFailures.length !== exceptionBaseline
  ) {
    throw new Error(`final waterfall cleanup is invalid: ${JSON.stringify(state)}`);
  }
  return {screenshotPaths, viewportCases: 3, sizingCases};
}

async function auditNativeLogin(cdp, baseUrl, timeoutMs, pageFailures) {
  const baseline = pageFailures.length;
  for (const viewport of VIEWPORTS) {
    await setViewport(cdp, viewport);
    for (const mode of ['operator', 'display']) {
      await navigate(cdp, `${baseUrl}/__demo/login/${mode}`, timeoutMs, {
        installAuditLibrary: false, waitForDashboardReady: false,
      });
      const initial = await evaluate(cdp, `(() => {
        const input = document.querySelector('#password');
        const button = document.querySelector('#password-visibility');
        input.value = 'fictional long password for typing checks';
        return {hidden: input.type === 'password', enabled: !button.hidden,
          pressed: button.getAttribute('aria-pressed'),
          fits: document.documentElement.scrollWidth <= innerWidth,
          touchSize: button.getBoundingClientRect().height >= 44};
      })()`);
      await clickElement(cdp, '#password-visibility');
      const shown = await evaluate(cdp, `document.querySelector('#password').type === 'text' &&
        document.querySelector('#password-visibility').textContent === 'Hide password' &&
        document.querySelector('#password-visibility').getAttribute('aria-pressed') === 'true'`);
      await pressKey(cdp, ' ', 'Space', 32);
      const hidden = await evaluate(cdp, `document.querySelector('#password').type === 'password' &&
        document.querySelector('#password-visibility').textContent === 'Show password'`);
      const lifecycle = await evaluate(cdp, `(() => {
        const input = document.querySelector('#password');
        const button = document.querySelector('#password-visibility');
        button.click();
        window.dispatchEvent(new PageTransitionEvent('pagehide'));
        const hiddenAfterLeaving = input.type === 'password';
        button.click();
        let submittedHidden = false;
        input.form.addEventListener('submit', event => {
          event.preventDefault();
          submittedHidden = input.type === 'password';
        });
        input.form.requestSubmit();
        return {hiddenAfterLeaving, submittedHidden,
          valuePreserved: input.value === 'fictional long password for typing checks'};
      })()`);
      if (!initial.hidden || !initial.enabled || initial.pressed !== 'false' ||
          !initial.fits || !initial.touchSize || !shown || !hidden ||
          !lifecycle.hiddenAfterLeaving || !lifecycle.submittedHidden || !lifecycle.valuePreserved) {
        throw new Error(`native login ${mode}/${viewport.name} failed: ${JSON.stringify({initial, shown, hidden, lifecycle})}`);
      }
      await navigate(cdp, `${baseUrl}/__demo/login/${mode}?failed`, timeoutMs, {
        installAuditLibrary: false, waitForDashboardReady: false,
      });
      if (!await evaluate(cdp, `document.querySelector('#password').type === 'password' &&
          document.querySelector('#password').value === '' &&
          document.querySelector('[role=alert]').textContent.includes('Authentication failed') &&
          !document.querySelector('#password-visibility').hidden`)) {
        throw new Error('Failed login must reset to an empty, masked field with a working toggle');
      }
    }
  }
  await cdp.send('Emulation.setScriptExecutionDisabled', {value: true});
  try {
    await navigate(cdp, `${baseUrl}/__demo/login/display`, timeoutMs, {
      installAuditLibrary: false, waitForDashboardReady: false,
    });
    if (!await evaluate(cdp, `getComputedStyle(document.querySelector('#password-visibility')).display === 'none' &&
        document.querySelector('form').method === 'post' &&
        document.querySelector('button[type=submit]').textContent === 'Sign in'`)) {
      throw new Error('Login must retain a usable native form with JavaScript disabled');
    }
  } finally {
    await cdp.send('Emulation.setScriptExecutionDisabled', {value: false});
  }
  if (pageFailures.length !== baseline) throw new Error('Native login raised a browser exception');
  console.log('PASS: native login Show/Hide, keyboard, masking lifecycle, failed login and no-JS form');
}

async function auditNativeDrawer(cdp, {role, exerciseInteractions = false}) {
  await evaluate(cdp, `window.__sdsctlBrowserAudit = (${browserAuditLibrary.toString()})();`);
  await evaluate(cdp, `(async () => {
    for (let attempt=0; attempt<500 && (refreshInProgress || document.querySelector('#status-badge').dataset.state !== 'online'); attempt++) {
      await new Promise(resolve=>setTimeout(resolve,10));
    }
    stopEventStream();
    if (refreshInProgress) throw new Error('Native drawer status did not settle');
    await refreshStatus();
  })()`);
  await frames(cdp);
  const assertState = async (expression, label) => {
    if (!await evaluate(cdp, expression)) {
      const focus = await evaluate(cdp, `({tag: document.activeElement.tagName, id: document.activeElement.id, open: document.querySelector('#native-menu').open, controls: [...document.querySelectorAll('#native-menu button, #native-menu select, #native-menu input')].map(e=>[e.tagName,e.id,e.type,e.getClientRects().length,e.tabIndex])})`);
      throw new Error(`${role} native drawer: ${label} ${JSON.stringify(focus)}`);
    }
  };
  await assertState(`(() => {
    const unique = ['native-menu', 'native-menu-toggle', 'theme-select',
      'system-palette-select', 'theme-font-select', 'theme-typography-select',
      'lcars-v2-palette-select', 'lcars-v2-type-select'];
    return unique.every(id => document.querySelectorAll('#' + id).length === 1) &&
      document.querySelectorAll('#native-menu form[action$="auth/logout"]').length === 1 &&
      document.querySelector('#native-menu .theme-picker') !== null &&
      document.querySelector('#native-menu #system-palette-picker') !== null &&
      document.querySelector('#native-menu #lcars-v2-appearance-pickers') !== null &&
      document.querySelector('#native-menu #theme-typography-pickers') !== null &&
      (${role === 'display'} ?
        document.querySelector('#audio-playback-controls').hidden &&
          document.querySelector('#audio-play').disabled &&
          document.querySelector('#audio-stop').disabled :
        document.querySelector('#native-menu .native-menu-audio')?.contains(
          document.querySelector('#audio-playback-controls'))) &&
      document.querySelector('#native-session-summary').textContent.includes(
        ${JSON.stringify(role === 'display' ? 'Display-only session' : 'Operator session')}) &&
      (${role === 'display'} || document.querySelector('.native-menu-views').hidden);
  })()`, 'one canonical drawer/control set and role summary');
  const workspaceBefore = await evaluate(cdp, `JSON.stringify(document.querySelector('.workspace-shell').getBoundingClientRect().toJSON())`);
  await clickElement(cdp, '#native-menu-toggle');
  await assertState(`JSON.stringify(document.querySelector('.workspace-shell').getBoundingClientRect().toJSON()) === ${JSON.stringify(workspaceBefore)}`, 'overlay must not reflow workspace');
  await assertState(`document.querySelector('#native-menu').open &&
    document.querySelector('#native-menu-toggle').getAttribute('aria-expanded') === 'true' &&
    document.querySelector('#native-menu').contains(document.activeElement)`, 'opening/focus');
  await assertState(`(() => {
    const menu = document.querySelector('#native-menu');
    const bounds = menu.getBoundingClientRect();
    const controls = [...menu.querySelectorAll('button, select, input, textarea, a[href], [tabindex]')]
      .filter(node => !node.disabled && node.getClientRects().length > 0);
    return bounds.left >= -1 && bounds.top >= -1 && bounds.right <= innerWidth + 1 &&
      bounds.bottom <= innerHeight + 1 && menu.scrollWidth <= menu.clientWidth + 1 &&
      document.documentElement.scrollWidth <= innerWidth && controls.length > 0 &&
      controls.every(node => {
        const rect = node.getBoundingClientRect();
        return rect.width >= 44 && rect.height >= 44;
      });
  })()`, 'viewport containment, internal scrolling and 44px controls');
  await evaluate(cdp, `document.querySelector('#native-menu form button').scrollIntoView({block: 'nearest'})`);
  await assertState(`(() => {const r=document.querySelector('#native-menu form button').getBoundingClientRect();
    return r.top >= 0 && r.bottom <= innerHeight;})()`, 'Sign out reachability');
  if (!exerciseInteractions) {
    await pressKey(cdp, 'Escape', 'Escape', 27);
    await assertState(`!document.querySelector('#native-menu').open &&
      document.activeElement.id === 'native-menu-toggle'`, 'Escape/focus restoration');
    return;
  }
  for (let index = 0; index < 14; index++) {
    await pressKey(cdp, 'Tab', 'Tab', 9);
    await assertState(`document.querySelector('#native-menu').contains(document.activeElement)`, 'modal Tab containment');
  }
  for (let index = 0; index < 14; index++) {
    await pressKey(cdp, 'Tab', 'Tab', 9, {modifiers: 8});
    await assertState(`document.querySelector('#native-menu').contains(document.activeElement)`, 'modal Shift+Tab containment');
  }
  await pressKey(cdp, 'Escape', 'Escape', 27);
  await assertState(`!document.querySelector('#native-menu').open &&
    document.activeElement.id === 'native-menu-toggle'`, 'Escape/focus restoration');
  await cdp.send('Input.dispatchKeyEvent', {type: 'keyDown', key: 'Enter', code: 'Enter',
    windowsVirtualKeyCode: 13, text: '\r'});
  await cdp.send('Input.dispatchKeyEvent', {type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13});
  await frames(cdp);
  await assertState(`document.querySelector('#native-menu').open`, 'keyboard opening');
  const backdrop = await evaluate(cdp, `(() => {
    const menu = document.querySelector('#native-menu').getBoundingClientRect();
    const inside = {x: Math.min(menu.right - 8, menu.left + 24), y: Math.min(menu.bottom - 8, menu.top + 24)};
    const candidates = [{x: innerWidth - 2, y: 2}, {x: innerWidth - 2, y: innerHeight - 2}, {x: 2, y: innerHeight - 2}];
    const outside = candidates.find(p => p.x < menu.left || p.x > menu.right || p.y < menu.top || p.y > menu.bottom);
    if (!outside) throw new Error('Native drawer has no backdrop point');
    return {inside, outside};
  })()`);
  await cdp.send('Input.dispatchMouseEvent', {type: 'mouseMoved', ...backdrop.inside});
  await cdp.send('Input.dispatchMouseEvent', {type: 'mousePressed', ...backdrop.inside, button: 'left', clickCount: 1});
  await cdp.send('Input.dispatchMouseEvent', {type: 'mouseMoved', ...backdrop.outside, button: 'left'});
  await cdp.send('Input.dispatchMouseEvent', {type: 'mouseReleased', ...backdrop.outside, button: 'left', clickCount: 1});
  await frames(cdp);
  await assertState(`document.querySelector('#native-menu').open`, 'inside-to-outside drag must not dismiss');
  await cdp.send('Input.dispatchMouseEvent', {type: 'mousePressed', ...backdrop.outside, button: 'left', clickCount: 1});
  await cdp.send('Input.dispatchMouseEvent', {type: 'mouseReleased', ...backdrop.outside, button: 'left', clickCount: 1});
  await frames(cdp);
  await assertState(`!document.querySelector('#native-menu').open`, 'outside dismissal');
  const touch = await evaluate(cdp, `(() => {const r=document.querySelector('#native-menu-toggle').getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()`);
  await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: [touch]});
  await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
  await frames(cdp);
  await assertState(`document.querySelector('#native-menu').open`, 'touch opening');
  const originalTheme = await evaluate(cdp, `document.querySelector('#theme-select').value`);
  const appearanceScenarios = [
    {theme: 'system', controls: [
      {id: 'system-palette-select', dataset: 'systemPalette'},
    ]},
    {theme: 'lcars', controls: [
      {id: 'lcars-v2-palette-select', dataset: 'lcarsV2Palette'},
      {id: 'lcars-v2-type-select', dataset: 'lcarsV2Type'},
    ]},
    {theme: 'matrix', controls: [
      {id: 'theme-font-select', dataset: 'themeFont'},
      {id: 'theme-typography-select', dataset: 'themeTypography'},
    ]},
  ];
  for (const scenario of appearanceScenarios) {
    const selections = await evaluate(cdp, `(async () => {
      const menu = document.querySelector('#native-menu');
      const theme = document.querySelector('#theme-select');
      theme.value = ${JSON.stringify(scenario.theme)};
      theme.dispatchEvent(new Event('change', {bubbles: true}));
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      await document.fonts.ready;
      return ${JSON.stringify(scenario.controls)}.map(({id, dataset}) => {
        const matches = document.querySelectorAll('#' + id);
        const control = matches[0];
        if (matches.length !== 1 || !menu.contains(control) || control.getClientRects().length === 0) {
          throw new Error(${JSON.stringify(role)} + ' appearance control unavailable: ' + id);
        }
        const original = control.value;
        const selected = [...control.options].map(option => option.value)
          .find(value => value !== original);
        if (!selected) throw new Error('Appearance control has no alternate value: ' + id);
        control.value = selected;
        control.dispatchEvent(new Event('change', {bubbles: true}));
        return {id, dataset, original, selected};
      });
    })()`);
    await frames(cdp);
    await clickElement(cdp, '.native-menu-header button');
    await clickElement(cdp, '#native-menu-toggle');
    await assertState(`(() => {
      const menu = document.querySelector('#native-menu');
      return document.documentElement.dataset.theme === ${JSON.stringify(scenario.theme)} &&
        document.querySelector('#theme-select').value === ${JSON.stringify(scenario.theme)} &&
        ${JSON.stringify(selections)}.every(({id, dataset, selected}) => {
          const matches = document.querySelectorAll('#' + id);
          return matches.length === 1 && menu.contains(matches[0]) &&
            matches[0].value === selected && document.documentElement.dataset[dataset] === selected;
        });
    })()`, `${scenario.theme} appearance persistence across close/reopen`);
    await clickElement(cdp, '.native-menu-header button');
    await setViewport(cdp, {width: 1366, height: 768, dpr: 1});
    await clickElement(cdp, '#native-menu-toggle');
    await assertState(`(() => {
      const menu = document.querySelector('#native-menu');
      return document.documentElement.dataset.theme === ${JSON.stringify(scenario.theme)} &&
        document.querySelector('#theme-select').value === ${JSON.stringify(scenario.theme)} &&
        ${JSON.stringify(selections)}.every(({id, dataset, selected}) => {
          const matches = document.querySelectorAll('#' + id);
          return matches.length === 1 && menu.contains(matches[0]) &&
            matches[0].value === selected && document.documentElement.dataset[dataset] === selected;
        });
    })()`, `${scenario.theme} appearance persistence across viewport resize`);
    await evaluate(cdp, `(() => {
      for (const {id, original} of ${JSON.stringify(selections)}) {
        const control = document.querySelector('#' + id);
        control.value = original;
        control.dispatchEvent(new Event('change', {bubbles: true}));
      }
    })()`);
    await frames(cdp);
    await clickElement(cdp, '.native-menu-header button');
    await setViewport(cdp, {width: 800, height: 480, dpr: 1});
    await clickElement(cdp, '#native-menu-toggle');
  }
  await cdp.send('Emulation.setEmulatedMedia', {features: [
    {name: 'prefers-color-scheme', value: 'dark'},
    {name: 'forced-colors', value: 'active'},
    {name: 'prefers-reduced-motion', value: 'reduce'},
  ]});
  await frames(cdp);
  const forcedFailures = await evaluate(cdp, `window.__sdsctlBrowserAudit.readabilityFailures(
    document.querySelector('#native-menu'), ${JSON.stringify(role + ' drawer forced colors')})`);
  if (forcedFailures.length) throw new Error(`${role} drawer forced colors: ${forcedFailures.join('; ')}`);
  await cdp.send('Emulation.setEmulatedMedia', {features: [
    {name: 'prefers-color-scheme', value: 'light'},
    {name: 'forced-colors', value: 'none'},
    {name: 'prefers-reduced-motion', value: 'no-preference'},
  ]});
  await evaluate(cdp, `(() => {
    const picker = document.querySelector('#theme-select');
    picker.value = ${JSON.stringify(originalTheme)};
    picker.dispatchEvent(new Event('change', {bubbles: true}));
  })()`);
  await frames(cdp);
  await clickElement(cdp, '.native-menu-header button');
}

async function auditDisplayNavigation(cdp) {
  await auditNativeDrawer(cdp, {role: 'display', exerciseInteractions: true});
  const assertState = async (expression, label) => {
    if (!await evaluate(cdp, expression)) {
      throw new Error(`Display navigation: ${label}`);
    }
  };
  for (const theme of THEMES) {
    await clickElement(cdp, '#native-menu-toggle');
    await evaluate(cdp, `(() => {
      const picker = document.querySelector('#theme-select');
      picker.value = ${JSON.stringify(theme)}; picker.dispatchEvent(new Event('change'));
    })()`);
    await frames(cdp);
    await assertState(`document.querySelector('#native-menu').open &&
      document.querySelector('#native-menu .theme-picker') !== null`, 'appearance retains menu');
    for (const appearance of ['light', 'dark', 'forced']) {
      await cdp.send('Emulation.setEmulatedMedia', {features: [
        {name: 'prefers-color-scheme', value: appearance === 'dark' ? 'dark' : 'light'},
        {name: 'forced-colors', value: appearance === 'forced' ? 'active' : 'none'},
      ]});
      await frames(cdp);
      const drawerFailures = await evaluate(cdp, `window.__sdsctlBrowserAudit.readabilityFailures(
        document.querySelector('#native-menu'), 'Compact Menu drawer')`);
      if (drawerFailures.length) {
        throw new Error(`${theme}/${appearance} drawer: ${drawerFailures.join('; ')}`);
      }
    }
    await cdp.send('Emulation.setEmulatedMedia', {features: [
      {name: 'prefers-color-scheme', value: 'light'}, {name: 'forced-colors', value: 'none'},
    ]});
    await frames(cdp);
    await clickElement(cdp, '[data-kiosk-pane="waterfall"]');
    await assertState(`!document.querySelector('#native-menu').open && activeWorkspacePane === 'waterfall' &&
      document.querySelector('[data-kiosk-pane="waterfall"]').getAttribute('aria-current') === 'page' &&
      document.activeElement.id === 'native-view-title'`, 'view switching and focus');
    for (const appearance of ['light', 'dark', 'forced']) {
      await cdp.send('Emulation.setEmulatedMedia', {features: [
        {name: 'prefers-color-scheme', value: appearance === 'dark' ? 'dark' : 'light'},
        {name: 'forced-colors', value: appearance === 'forced' ? 'active' : 'none'},
      ]});
      await frames(cdp);
      const failures = await evaluate(cdp, `window.__sdsctlBrowserAudit.readabilityFailures(
        document.querySelector('#native-view-title'), 'Compact pane heading')`);
      if (failures.length) throw new Error(`${theme}/${appearance}: ${failures.join('; ')}`);
    }
    await cdp.send('Emulation.setEmulatedMedia', {features: [
      {name: 'prefers-color-scheme', value: 'light'}, {name: 'forced-colors', value: 'none'},
    ]});
    await frames(cdp);
    const geometry = await evaluate(cdp, `(() => {
      const panel = document.querySelector('#waterfall-panel');
      const selectors = ['.waterfall-header', '#waterfall-status', '.waterfall-visuals', '#native-waterfall-summary', '#native-waterfall-details'];
      const rects = selectors.map(s => panel.querySelector(s).getBoundingClientRect());
      const bounds = panel.getBoundingClientRect();
      const plots = [...panel.querySelectorAll('canvas')].map(e => e.getBoundingClientRect());
      return {rects: rects.map(r=>r.toJSON()), bounds: bounds.toJSON(), overlaps: rects.some((r,i) => i && r.top < rects[i-1].bottom - 1),
        contained: rects.every(r => r.left >= bounds.left && r.right <= bounds.right + 1 && r.bottom <= bounds.bottom + 1),
        plotWidths: plots.map(r => r.width), plotHeights: plots.map(r => r.height),
        minimumControl: Math.min(...[...panel.querySelectorAll('.waterfall-controls button')].map(e => e.getBoundingClientRect().height))};
    })()`);
    if (geometry.overlaps || !geometry.contained || geometry.plotWidths.some(w => w < 700) ||
        geometry.plotHeights.some(h => h < 40) || geometry.minimumControl < 44) {
      throw new Error(`Display navigation ${theme} inner geometry: ${JSON.stringify(geometry)}`);
    }
    await clickElement(cdp, '#native-waterfall-details > summary');
    await assertState(`document.querySelector('#native-waterfall-details').open &&
      document.querySelector('#native-waterfall-details .waterfall-telemetry') !== null &&
      document.querySelector('#native-waterfall-details .waterfall-raw') !== null &&
      document.querySelector('#native-waterfall-details .waterfall-telemetry').getBoundingClientRect().width > 700 &&
      document.querySelector('#native-waterfall-details .waterfall-telemetry').getBoundingClientRect().top <
        document.querySelector('#native-waterfall-details .waterfall-disclaimer').getBoundingClientRect().top`, 'expandable full-width telemetry/raw data');
    await clickElement(cdp, '#native-waterfall-details > summary');
    await evaluate(cdp, `document.querySelector('#waterfall-panel').scrollTop = 0`);
  }
  await clickElement(cdp, '#native-menu-toggle');
  await clickElement(cdp, '[data-kiosk-pane="scanner"]');
  await clickElement(cdp, '#native-scanner-details > summary');
  await assertState(`document.querySelector('#native-scanner-details').open &&
    document.querySelector('#native-scanner-details .radio-field-groups') !== null`, 'scanner Details');
  await clickElement(cdp, '#native-scanner-details > summary');
  await evaluate(cdp, `document.querySelector('#radio-activity-panel').scrollTop = 0`);
  await setViewport(cdp, {width: 1920, height: 1080, dpr: 1});
  await assertState(`document.documentElement.dataset.kioskCompact === 'false' &&
    document.querySelector('#native-menu .theme-picker') !== null &&
    document.querySelector('#native-menu #system-palette-picker') !== null &&
    document.querySelector('#waterfall-panel > .waterfall-telemetry') !== null &&
    document.querySelector('.workspace-tabs').getBoundingClientRect().height > 0`, 'desktop drawer and display-detail restoration');
  await setViewport(cdp, {width: 400, height: 240, dpr: 1});
  await clickElement(cdp, '#native-menu-toggle');
  await evaluate(cdp, `document.querySelector('#native-menu form button').scrollIntoView({block: 'nearest'})`);
  await assertState(`(() => {const r=document.querySelector('#native-menu form button').getBoundingClientRect();
    return r.top >= 0 && r.bottom <= innerHeight;})()`, 'zoomed menu Sign out reachability');
  await pressKey(cdp, 'Escape', 'Escape', 27);
  await setViewport(cdp, {width: 800, height: 480, dpr: 1});
  await assertState(`document.querySelector('#native-menu .theme-picker') !== null &&
    document.querySelectorAll('#theme-select').length === 1 && document.querySelectorAll('#system-palette-select').length === 1`, 'compact restoration without duplicate controls');
}

async function auditDisplayKiosk(cdp, baseUrl, timeoutMs, pageFailures) {
  const baseline = pageFailures.length;
  const installed = await cdp.send("Page.addScriptToEvaluateOnNewDocument", {source: `
    (() => {
      const originalFetch = window.fetch;
      window.__kioskAudit = {requests: [], expired: false, offline: false, boundedReads: true};
      window.fetch = async (url, options) => {
        const path = new URL(url, location.href).pathname;
        window.__kioskAudit.requests.push(path);
        if (path === '/auth/session' || path === '/api/v1/status') {
          window.__kioskAudit.boundedReads &&= options?.signal instanceof AbortSignal;
        }
        if (path === "/auth/session") {
          const seconds = new URL(location.href).hash === '#short-session' ? 0.25 : 28800;
          return new Response(JSON.stringify({display_only: true, remaining_seconds: seconds}),
            {headers: {"Content-Type": "application/json"}});
        }
        if (window.__kioskAudit.expired) return new Response('{}', {status: 401});
        if (window.__kioskAudit.offline) throw new TypeError('Fictional network outage');
        return originalFetch(url, options);
      };
    })();
  `});
  try {
    for (const viewport of VIEWPORTS) {
      await setViewport(cdp, viewport);
      await navigate(cdp, baseUrl + "/?kiosk=display", timeoutMs, {
        installAuditLibrary: false, waitForDashboardReady: false,
      });
      if (viewport.width === 800) await auditDisplayNavigation(cdp);
      else await auditNativeDrawer(cdp, {role: 'display'});
      const state = await evaluate(cdp, `(async () => {
        const refreshWhenIdle = async () => {
          for (let attempt = 0; refreshInProgress && attempt < 500; attempt += 1) {
            await new Promise(resolve => setTimeout(resolve, 10));
          }
          if (refreshInProgress) throw new Error('Kiosk status did not settle');
          await refreshStatus();
        };
        stopEventStream();
        await refreshWhenIdle();
        const geometry = [];
        for (const theme of ${JSON.stringify(THEMES)}) {
          const picker = document.querySelector('#theme-select');
          picker.value = theme;
          picker.dispatchEvent(new Event('change'));
          await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
          await document.fonts.ready;
          const typography = document.querySelector('#theme-typography-pickers');
          const fontPicker = document.querySelector('#theme-font-picker');
          const lcarsAppearance = document.querySelector('#lcars-v2-appearance-pickers');
          for (const node of [typography, fontPicker, lcarsAppearance]) {
            if (node.hidden && getComputedStyle(node).display !== 'none') {
              throw new Error('Hidden typography control is rendered: ' + node.id);
            }
          }
          const menu = document.querySelector('#native-menu');
          if (![typography, lcarsAppearance, document.querySelector('.theme-picker'),
              document.querySelector('#system-palette-picker')].every(node => menu.contains(node))) {
            throw new Error('Canonical appearance controls left the native drawer');
          }
          const overview = document.querySelector('.overview').getBoundingClientRect();
          const workspace = document.querySelector('.workspace-shell').getBoundingClientRect();
          const header = document.querySelector('.site-header').getBoundingClientRect();
          geometry.push({theme, overviewHeight: overview.height,
            gap: workspace.top - overview.bottom,
            compact: document.documentElement.dataset.kioskCompact === 'true',
            headerGap: workspace.top - header.bottom, workspaceHeight: workspace.height});
        }
        const visibleTabs = [...document.querySelectorAll('[data-workspace-tab]')]
          .filter(tab => tab.getBoundingClientRect().height > 0).map(tab => tab.dataset.workspaceTab);
        activateWorkspacePane('controls');
        const rejectedPane = activeWorkspacePane;
        await performScannerControl('reconnect', 'Reconnect');
        await performRecordingAction('start');
        await startAudioPlayback();
        await refreshRecordings();
        activateWorkspacePane('waterfall');
        await new Promise(resolve => setTimeout(resolve, 150));
        const liveCanvas = document.querySelector('#waterfall-spectrum').width > 0;
        stopEventStream();
        window.__kioskAudit.offline = true;
        await refreshWhenIdle();
        const outageMarkedStale = document.querySelector('#dashboard-message').textContent.includes('stale');
        const outageVisible = document.querySelector('#dashboard-message').getBoundingClientRect().height > 0;
        const outageState = document.querySelector('#dashboard-message').dataset.state;
        window.__kioskAudit.offline = false;
        await refreshWhenIdle();
        const recovered = !authenticationRequired && document.querySelector('#status-badge').dataset.state !== 'offline';
        const recoveredState = document.querySelector('#dashboard-message').dataset.state;
        activateWorkspacePane('diagnostics');
        const history = document.querySelector('#scanner-connection-history');
        const summary = history.querySelector('summary');
        const eventList = document.querySelector('#scanner-connection-events');
        const historyInitiallyCollapsed = !history.hidden && !history.open;
        summary.click();
        const historyOpened = history.open && summary.getBoundingClientRect().height > 0;
        const historyRows = Array.from(eventList.children, row => row.textContent);
        const historyTimesValid = Array.from(eventList.querySelectorAll('time'))
          .every(time => Number.isFinite(Date.parse(time.dateTime)));
        summary.click();
        startEventStream();
        if (!document.querySelector('#native-menu').open) document.querySelector('#native-menu-toggle').click();
        window.__kioskAudit.expired = true;
        await refreshWhenIdle();
        const requestsAtExpiry = window.__kioskAudit.requests.length;
        await new Promise(resolve => setTimeout(resolve, 2200));
        await refreshStatus();
        await refreshRecordings();
        startEventStream();
        reconcileWaterfallDemand();
        return {geometry, visibleTabs, rejectedPane, liveCanvas, outageMarkedStale, outageVisible,
          outageState, recovered, recoveredState,
          historyInitiallyCollapsed, historyOpened, historyRows, historyTimesValid,
          historyCleared: history.hidden && !history.open && eventList.children.length === 0,
          loginVisible: document.querySelector('#native-session-status').getBoundingClientRect().height > 0,
          menuClosed: !document.querySelector('#native-menu').open,
          alertContract: document.querySelector('#native-session-status').getAttribute('role') === 'alert' &&
            document.querySelector('#native-session-status').getAttribute('aria-live') === 'assertive',
          staleLogoutDisabled: document.querySelector('#native-menu form').hidden ||
            document.querySelector('#native-menu form button').disabled,
          boundedReads: window.__kioskAudit.boundedReads,
          message: document.querySelector('#native-session-status').textContent,
          login: document.querySelector('#native-session-status a')?.getAttribute('href'),
          expired: authenticationRequired, eventsClosed: eventSource === null,
          loginState: document.querySelector('#dashboard-message').dataset.state,
          waterfallClosed: waterfallAbortController === null,
          requestsAtExpiry, requestsAfter: window.__kioskAudit.requests.length,
          paths: window.__kioskAudit.requests,
          horizontalOverflow: document.documentElement.scrollWidth > innerWidth};
      })()`);
      const compact = viewport.width <= 960 && viewport.height <= 640;
      if (state.visibleTabs.join(',') !== (compact ? '' : 'scanner,waterfall,diagnostics') ||
          state.geometry.some(g => g.compact !== compact || (compact
            ? g.headerGap > 12 || g.headerGap < -1 || g.workspaceHeight < 330
            : g.overviewHeight > 120 || g.gap > 24 ||
              g.gap < -1 || g.workspaceHeight < 150)) ||
          state.rejectedPane !== 'scanner' || !state.liveCanvas || !state.expired ||
          !state.outageMarkedStale || !state.outageVisible || state.outageState !== 'offline' ||
          !state.loginVisible || !state.menuClosed || !state.alertContract || !state.staleLogoutDisabled ||
          !state.recovered || state.recoveredState !== 'online' || !state.boundedReads ||
          !state.historyInitiallyCollapsed || !state.historyOpened || !state.historyCleared ||
          !state.historyTimesValid || !state.historyRows.at(-2)?.endsWith(' · Status unavailable') ||
          !state.historyRows.at(-1)?.endsWith(' · Scanner connected') ||
          state.historyRows.some(row => row.includes('Fictional network outage')) ||
          !state.eventsClosed || !state.waterfallClosed || state.requestsAtExpiry !== state.requestsAfter ||
          !state.message.includes('stale') || state.loginState !== 'offline' || !state.login?.endsWith('/auth/display/login') ||
          state.paths.some(path => /\/(scanner\/|recording|audio)/.test(path)) || state.horizontalOverflow) {
        throw new Error(`display kiosk ${viewport.name} failed: ${JSON.stringify(state)}`);
      }
    }
    // A fragment-only navigation would reuse the last page and never fire a
    // load event. Start a fresh document so the short-session fixture is read.
    await navigate(cdp, "about:blank", timeoutMs, {
      installAuditLibrary: false, waitForDashboardReady: false,
    });
    await navigate(cdp, baseUrl + "/?kiosk=display#short-session", timeoutMs, {
      installAuditLibrary: false, waitForDashboardReady: false,
    });
    const timedExpiry = await evaluate(cdp, `(async () => {
      await new Promise(resolve => setTimeout(resolve, 500));
      return {expired: authenticationRequired, eventsClosed: eventSource === null,
        forced401: window.__kioskAudit.expired,
        message: document.querySelector('#native-session-status').textContent};
    })()`);
    if (!timedExpiry.expired || !timedExpiry.eventsClosed || timedExpiry.forced401 ||
        !timedExpiry.message.includes('stale')) {
      throw new Error(`display kiosk absolute expiry timer failed: ${JSON.stringify(timedExpiry)}`);
    }
    if (pageFailures.length !== baseline) throw new Error("Display kiosk raised browser exceptions.");
    console.log('PASS: display-only kiosk geometry, restricted UI, Waterfall, network recovery, expiry and stopped retries');
  } finally {
    await cdp.send("Page.removeScriptToEvaluateOnNewDocument", {identifier: installed.identifier});
  }
}

async function auditDisplayAudioOptIn(cdp, baseUrl, timeoutMs, pageFailures) {
  const baseline = pageFailures.length;
  const installed = await cdp.send("Page.addScriptToEvaluateOnNewDocument", {source: `
    (() => {
      window.__displayAudioAudit = {requests: [], streamCancelled: false};
      class AuditAudioContext {
        constructor() {
          this.audioWorklet = {addModule: async () => {}};
          this.destination = {};
        }
        async resume() {}
        async close() {}
      }
      class AuditAudioWorkletNode {
        constructor() {
          this.port = {postMessage() {}};
        }
        connect() {}
        disconnect() {}
      }
      Object.defineProperty(window, 'AudioContext', {
        configurable: true,
        value: AuditAudioContext,
      });
      Object.defineProperty(window, 'AudioWorkletNode', {
        configurable: true,
        value: AuditAudioWorkletNode,
      });
      const originalFetch = window.fetch;
      window.fetch = async (url, options) => {
        const path = new URL(url, location.href).pathname;
        window.__displayAudioAudit.requests.push(path);
        if (path === '/auth/session') {
          return new Response(JSON.stringify({display_only: true, remaining_seconds: 28800}),
            {headers: {'Content-Type': 'application/json'}});
        }
        if (path === '/api/v1/audio') {
          return new Response(new ReadableStream({
            cancel() {
              window.__displayAudioAudit.streamCancelled = true;
            },
          }), {headers: {'Content-Type': 'application/octet-stream'}});
        }
        return originalFetch(url, options);
      };
    })();
  `});
  try {
    await setViewport(cdp, {width: 800, height: 480, dpr: 1});
    await navigate(cdp, baseUrl + "/?kiosk=display-audio", timeoutMs, {
      installAuditLibrary: false, waitForDashboardReady: false,
    });
    await evaluate(cdp, `(async () => {
      for (let attempt = 0; attempt < 500 &&
          document.querySelector('#status-badge').dataset.state !== 'online'; attempt += 1) {
        await new Promise(resolve => setTimeout(resolve, 10));
      }
      stopEventStream();
    })()`);
    await clickElement(cdp, '#native-menu-toggle');
    const initial = await evaluate(cdp, `({
      optedIn: document.documentElement.dataset.displayAudio === 'enabled',
      controlsVisible: !document.querySelector('#audio-playback-controls').hidden,
      playEnabled: !document.querySelector('#audio-play').disabled,
      stopDisabled: document.querySelector('#audio-stop').disabled,
      status: document.querySelector('#audio-playback-status').textContent,
      summary: document.querySelector('#native-session-summary').textContent,
      automaticVisible: document.querySelector('#display-audio-auto-start')?.getClientRects().length > 0,
      automaticChecked: document.querySelector('#display-audio-auto-start')?.checked,
      audioRequests: window.__displayAudioAudit.requests.filter(
        path => path === '/api/v1/audio').length,
    })`);
    if (!initial.optedIn || !initial.controlsVisible || !initial.playEnabled ||
        !initial.stopDisabled || initial.status !== 'Stopped' ||
        !initial.summary.includes('browser audio playback is enabled') ||
        !initial.automaticVisible || initial.automaticChecked || initial.audioRequests !== 0) {
      throw new Error(`display audio opt-in initial state failed: ${JSON.stringify(initial)}`);
    }
    await clickElement(cdp, '#audio-play');
    const started = await evaluate(cdp, `(async () => {
      for (let attempt = 0; attempt < 100 &&
          !window.__displayAudioAudit.requests.includes('/api/v1/audio'); attempt += 1) {
        await new Promise(resolve => setTimeout(resolve, 10));
      }
      return {
        requested: window.__displayAudioAudit.requests.filter(
          path => path === '/api/v1/audio').length,
        active: audioPlaybackActive,
        playDisabled: document.querySelector('#audio-play').disabled,
        stopEnabled: !document.querySelector('#audio-stop').disabled,
        status: document.querySelector('#audio-playback-status').textContent,
      };
    })()`);
    if (started.requested !== 1 || !started.active || !started.playDisabled ||
        !started.stopEnabled || started.status !== 'Buffering…') {
      throw new Error(`display audio Play request failed: ${JSON.stringify(started)}`);
    }
    await clickElement(cdp, '#audio-stop');
    const stopped = await evaluate(cdp, `({
      active: audioPlaybackActive,
      cancelled: window.__displayAudioAudit.streamCancelled,
      playEnabled: !document.querySelector('#audio-play').disabled,
      stopDisabled: document.querySelector('#audio-stop').disabled,
      status: document.querySelector('#audio-playback-status').textContent,
      requests: window.__displayAudioAudit.requests.filter(
        path => path === '/api/v1/audio').length,
    })`);
    if (stopped.active || !stopped.cancelled || !stopped.playEnabled ||
        !stopped.stopDisabled || stopped.status !== 'Stopped' || stopped.requests !== 1) {
      throw new Error(`display audio Stop lifecycle failed: ${JSON.stringify(stopped)}`);
    }
    await clickElement(cdp, '#display-audio-auto-start');
    const enabled = await evaluate(cdp, `(async () => {
      for (let attempt = 0; attempt < 100 &&
          window.__displayAudioAudit.requests.filter(
            path => path === '/api/v1/audio').length < 2; attempt += 1) {
        await new Promise(resolve => setTimeout(resolve, 10));
      }
      return {
        checked: document.querySelector('#display-audio-auto-start').checked,
        preference: localStorage.getItem('sdsctl.web.display-audio-auto-start.v1'),
        suppression: sessionStorage.getItem('sdsctl.web.display-audio-auto-suppressed.v1'),
        requests: window.__displayAudioAudit.requests.filter(
          path => path === '/api/v1/audio').length,
      };
    })()`);
    if (!enabled.checked || enabled.preference !== 'enabled' ||
        enabled.suppression !== null || enabled.requests !== 2) {
      throw new Error(`display automatic-audio enable failed: ${JSON.stringify(enabled)}`);
    }

    await navigate(cdp, baseUrl + "/?kiosk=display-audio", timeoutMs, {
      installAuditLibrary: false, waitForDashboardReady: false,
    });
    const automatic = await evaluate(cdp, `(async () => {
      for (let attempt = 0; attempt < 100 &&
          !window.__displayAudioAudit.requests.includes('/api/v1/audio'); attempt += 1) {
        await new Promise(resolve => setTimeout(resolve, 10));
      }
      stopEventStream();
      return {
        checked: document.querySelector('#display-audio-auto-start').checked,
        requests: window.__displayAudioAudit.requests.filter(
          path => path === '/api/v1/audio').length,
        active: audioPlaybackActive,
        status: document.querySelector('#audio-playback-status').textContent,
      };
    })()`);
    if (!automatic.checked || automatic.requests !== 1 || !automatic.active ||
        automatic.status !== 'Buffering…') {
      throw new Error(`display automatic-audio reload failed: ${JSON.stringify(automatic)}`);
    }

    await clickElement(cdp, '#native-menu-toggle');
    await clickElement(cdp, '#audio-stop');
    await navigate(cdp, baseUrl + "/?kiosk=display-audio", timeoutMs, {
      installAuditLibrary: false, waitForDashboardReady: false,
    });
    const suppressed = await evaluate(cdp, `(async () => {
      await new Promise(resolve => setTimeout(resolve, 250));
      stopEventStream();
      return {
        checked: document.querySelector('#display-audio-auto-start').checked,
        suppression: sessionStorage.getItem('sdsctl.web.display-audio-auto-suppressed.v1'),
        requests: window.__displayAudioAudit.requests.filter(
          path => path === '/api/v1/audio').length,
        active: audioPlaybackActive,
        status: document.querySelector('#audio-playback-status').textContent,
      };
    })()`);
    if (!suppressed.checked || suppressed.suppression !== 'suppressed' ||
        suppressed.requests !== 0 || suppressed.active || suppressed.status !== 'Stopped') {
      throw new Error(`display automatic-audio Stop suppression failed: ${JSON.stringify(suppressed)}`);
    }
    if (pageFailures.length !== baseline) {
      throw new Error('Display audio opt-in raised browser exceptions.');
    }
    console.log('PASS: display-only audio manual lifecycle, default-off automatic preference and session Stop suppression');
  } finally {
    await cdp.send("Page.removeScriptToEvaluateOnNewDocument", {identifier: installed.identifier});
  }
}

async function auditOperatorDrawer(cdp, baseUrl, timeoutMs, pageFailures) {
  const baseline = pageFailures.length;
  const installed = await cdp.send("Page.addScriptToEvaluateOnNewDocument", {source: `
    (() => {
      const originalFetch = window.fetch;
      window.__operatorDrawerAudit = {requests: [], expired: false, boundedReads: true};
      window.fetch = async (url, options) => {
        const path = new URL(url, location.href).pathname;
        window.__operatorDrawerAudit.requests.push(path);
        if (path === '/auth/session' || path === '/api/v1/status') {
          window.__operatorDrawerAudit.boundedReads &&= options?.signal instanceof AbortSignal;
        }
        if (path === '/auth/session') {
          return new Response(JSON.stringify({display_only: false, remaining_seconds: 28800}),
            {headers: {'Content-Type': 'application/json'}});
        }
        if (window.__operatorDrawerAudit.expired) return new Response('{}', {status: 401});
        return originalFetch(url, options);
      };
    })();
  `});
  try {
    for (const viewport of OPERATOR_DRAWER_VIEWPORTS) {
      await setViewport(cdp, viewport);
      await navigate(cdp, baseUrl + '/?kiosk=operator', timeoutMs, {
        installAuditLibrary: false, waitForDashboardReady: false,
      });
      await auditNativeDrawer(cdp, {
        role: 'operator', exerciseInteractions: viewport.width === 800,
      });
      const state = await evaluate(cdp, `(async () => {
        const menu = document.querySelector('#native-menu');
        if (!menu.open) document.querySelector('#native-menu-toggle').click();
        // auditNativeDrawer() settles status before returning, but the
        // dashboard's fallback timer may start another read in the CDP gap
        // before this evaluation begins.  Drain that pre-expiry read here so
        // the 401 below, the expiry transition and the no-retry observation
        // share one ordered browser task boundary.
        for (let attempt = 0; refreshInProgress && attempt < 500; attempt += 1) {
          await new Promise(resolve => setTimeout(resolve, 10));
        }
        if (refreshInProgress) throw new Error('Operator expiry status did not settle');
        window.__operatorDrawerAudit.expired = true;
        await refreshStatus();
        const requestsAtExpiry = window.__operatorDrawerAudit.requests.length;
        await refreshStatus();
        await refreshRecordings();
        startEventStream();
        reconcileWaterfallDemand();
        if (${viewport.width === 800}) await new Promise(resolve => setTimeout(resolve, 2200));
        const banner = document.querySelector('#native-session-status');
        const logout = document.querySelector('#native-menu form');
        return {
          expired: authenticationRequired,
          menuClosed: !menu.open,
          expanded: document.querySelector('#native-menu-toggle').getAttribute('aria-expanded'),
          loginVisible: banner.getBoundingClientRect().height > 0,
          alertContract: banner.getAttribute('role') === 'alert' && banner.getAttribute('aria-live') === 'assertive',
          message: banner.textContent,
          login: banner.querySelector('a')?.getAttribute('href'),
          staleLogoutDisabled: logout.hidden || logout.querySelector('button').disabled,
          eventsClosed: eventSource === null,
          waterfallClosed: waterfallAbortController === null,
          boundedReads: window.__operatorDrawerAudit.boundedReads,
          requestsAtExpiry,
          requestsAfter: window.__operatorDrawerAudit.requests.length,
          requestsAfterExpiry: window.__operatorDrawerAudit.requests.slice(requestsAtExpiry),
          displayViewsHidden: document.querySelector('.native-menu-views').hidden,
          displayTitleAbsent: document.querySelector('#native-view-title') === null,
          controlsVisible: document.querySelector('#pane-tab-controls').getBoundingClientRect().height > 0,
          horizontalOverflow: document.documentElement.scrollWidth > innerWidth,
        };
      })()`);
      if (!state.expired || !state.menuClosed || state.expanded !== 'false' || !state.loginVisible ||
          !state.alertContract || !state.message.includes('stale') || !state.login?.endsWith('/auth/login') ||
          !state.staleLogoutDisabled || !state.eventsClosed || !state.waterfallClosed ||
          !state.boundedReads || state.requestsAtExpiry !== state.requestsAfter ||
          !state.displayViewsHidden || !state.displayTitleAbsent ||
          !state.controlsVisible || state.horizontalOverflow) {
        throw new Error(`operator drawer ${viewport.name} failed: ${JSON.stringify(state)}`);
      }
    }
    if (pageFailures.length !== baseline) throw new Error('Operator drawer raised browser exceptions.');
    console.log('PASS: operator Menu drawer geometry, focus, expiry and stopped retries');
  } finally {
    await cdp.send('Page.removeScriptToEvaluateOnNewDocument', {identifier: installed.identifier});
  }
}

export async function openChrome(chrome, profileDirectory, remotePort, launchPrefix = []) {
  const [executable, ...launcherArgs] = [...launchPrefix, chrome];
  const child = spawn(
    executable,
    [
      ...launcherArgs,
      "--headless=new",
      "--disable-dev-shm-usage",
      "--disable-gpu",
      "--no-first-run",
      "--no-default-browser-check",
      "--remote-allow-origins=*",
      `--remote-debugging-port=${remotePort}`,
      `--user-data-dir=${profileDirectory}`,
      "--hide-scrollbars",
      "about:blank",
    ],
    {stdio: ["ignore", "pipe", "pipe"]},
  );
  return {child, output: captureChildOutput(child)};
}

export async function pageWebSocketUrl(remotePort, timeoutMs, chrome) {
  await waitForHttp(`http://127.0.0.1:${remotePort}/json/version`, timeoutMs, chrome);
  const response = await fetch(`http://127.0.0.1:${remotePort}/json/list`);
  const targets = await response.json();
  const page = targets.find(
    (target) => target.type === "page" && typeof target.webSocketDebuggerUrl === "string",
  );
  if (page === undefined) {
    throw new Error("Chrome did not expose a page DevTools target");
  }
  return page.webSocketDebuggerUrl;
}

export async function captureDashboardScreenshot({
  baseUrl,
  chrome,
  deviceScaleFactor,
  height,
  outputPath,
  pane,
  profileDirectory,
  settleMs = 0,
  theme,
  timeoutMs = DEFAULT_TIMEOUT_MS,
  width,
}) {
  requireNode24();
  if (!PANES.includes(pane)) {
    throw new Error(`capture pane must name one workspace pane: ${PANES.join(", ")}`);
  }
  const viewport = {
    dpr: deviceScaleFactor,
    height,
    width,
  };
  const remotePort = await availablePort();
  const opened = await openChrome(chrome, profileDirectory, remotePort);
  const chromeProcess = opened.child;
  let cdp = null;

  try {
    let websocketUrl;
    try {
      websocketUrl = await pageWebSocketUrl(remotePort, timeoutMs, chromeProcess);
    } catch (error) {
      throw new Error(`${error.message}\nChrome output:\n${opened.output()}`);
    }
    cdp = await CdpClient.connect(websocketUrl, timeoutMs);
    await Promise.all([
      cdp.send("Page.enable"),
      cdp.send("Runtime.enable"),
      cdp.send("Network.enable"),
    ]);

    // The screenshot demo intentionally has no daemon event client. Letting the
    // production EventSource reach that 503 would race its two-second restart
    // against fallback status polling and give the visual capture two valid
    // status messages. This capture-only inert source opens asynchronously,
    // performs no network I/O, and leaves the initial REST status as the sole
    // writer of the deterministic screenshot state. The full browser audit and
    // dashboard behavior tests continue to use the real EventSource lifecycle.
    await cdp.send("Page.addScriptToEvaluateOnNewDocument", {
      source: `(() => {
        const state = {closes: 0, instances: 0, opens: 0, urls: []};
        Object.defineProperty(globalThis, "__sdsctlScreenshotEventSource", {
          configurable: false,
          enumerable: false,
          value: state,
          writable: false,
        });

        class ScreenshotEventSource {
          constructor(url) {
            this.onerror = null;
            this.onmessage = null;
            this.onopen = null;
            this.readyState = 0;
            this.url = String(url);
            this.withCredentials = false;
            state.instances += 1;
            state.urls.push(this.url);
            queueMicrotask(() => {
              if (this.readyState !== 0) return;
              this.readyState = 1;
              state.opens += 1;
              if (typeof this.onopen === "function") {
                this.onopen(new Event("open"));
              }
            });
          }

          close() {
            if (this.readyState === 2) return;
            this.readyState = 2;
            state.closes += 1;
          }
        }

        Object.defineProperty(globalThis, "EventSource", {
          configurable: true,
          value: ScreenshotEventSource,
          writable: true,
        });
      })();`,
    });
    const pageFailures = [];
    cdp.on("Runtime.exceptionThrown", (event) => {
      const description =
        event.exceptionDetails?.exception?.description ??
        event.exceptionDetails?.text ??
        "uncaught page exception";
      pageFailures.push(description);
    });

    await setViewport(cdp, viewport);
    await cdp.send("Emulation.setEmulatedMedia", {
      features: [
        {name: "forced-colors", value: "none"},
        {name: "prefers-color-scheme", value: "light"},
        {name: "prefers-contrast", value: "no-preference"},
        {name: "prefers-reduced-motion", value: "reduce"},
      ],
      media: "screen",
    });
    const captureUrl = `${baseUrl}/__demo/theme/${encodeURIComponent(theme)}` +
      `?pane=${encodeURIComponent(pane)}`;
    await navigate(cdp, captureUrl, timeoutMs, {installAuditLibrary: false});
    await setViewport(cdp, viewport);
    const initialMessage = await evaluate(
      cdp,
      `(() => {
        const target = document.querySelector("#dashboard-message");
        if (target === null) return null;
        const state = {
          initialMessage: target.textContent.trim(),
          mutations: 0,
        };
        const observer = new MutationObserver((records) => {
          state.mutations += records.length;
        });
        observer.observe(target, {characterData: true, childList: true, subtree: true});
        Object.defineProperty(globalThis, "__sdsctlScreenshotMessageStability", {
          configurable: false,
          enumerable: false,
          value: {observer, state},
          writable: false,
        });
        return state.initialMessage;
      })()`,
    );
    if (initialMessage !== SCREENSHOT_STATUS_MESSAGE) {
      throw new Error(
        `capture reached an unexpected initial dashboard message: ${initialMessage}`,
      );
    }
    if (settleMs > 0) {
      await delay(settleMs);
      await waitForDashboard(cdp, timeoutMs);
    }
    const paneState = await evaluate(
      cdp,
      `(() => ({
        pane: document.documentElement.dataset.workspacePane ?? null,
        waterfallSequence: document.querySelector("#waterfall-sequence")?.textContent?.trim() ?? null,
        waterfallState: document.querySelector("#waterfall-status")?.dataset.state ?? null,
      }))()`,
    );
    if (
      paneState.pane !== pane ||
      (pane === "waterfall" &&
        (paneState.waterfallSequence !== "33" || paneState.waterfallState !== "live"))
    ) {
      throw new Error(
        `capture pane did not reach deterministic readiness: ${JSON.stringify(paneState)}`,
      );
    }
    await evaluate(cdp, "document.fonts?.ready ?? Promise.resolve(true)");
    await frames(cdp);

    // The demo emits its fixed 32 waterfall frames at a real 50 ms cadence,
    // so scheduler jitter can vary the measured rate by one tenth between
    // otherwise identical captures. Freeze only that derived demo label after
    // the final frame; production rendering and browser acceptance remain
    // untouched, while the checked-in PNG becomes byte-repeatable.
    let waterfallCanvas = null;
    if (pane === "waterfall") {
      await evaluate(
        cdp,
        `(() => {
          document.querySelector("#waterfall-frame-rate").textContent = "20.0 fps";
          // Fresh headless profiles can alternate LCD and grayscale
          // antialiasing for a native select's closed label despite identical
          // DOM, font, viewport, and canvas fingerprints. Freeze only this
          // capture control to deterministic grayscale text; production
          // rendering and browser acceptance remain untouched.
          document.querySelector("#waterfall-history-policy")
            .style.setProperty("-webkit-font-smoothing", "antialiased");
        })()`,
      );
      waterfallCanvas = await waitForWaterfallCanvasStability(cdp, timeoutMs);
    }

    const geometry = await evaluate(
      cdp,
      `(() => ({
        width: innerWidth,
        height: innerHeight,
        dpr: devicePixelRatio,
        visualWidth: visualViewport?.width ?? null,
        visualHeight: visualViewport?.height ?? null,
        visualScale: visualViewport?.scale ?? null,
        colorScheme: matchMedia("(prefers-color-scheme: light)").matches ? "light" : "other",
        forcedColors: matchMedia("(forced-colors: none)").matches ? "none" : "active",
        contrast: matchMedia("(prefers-contrast: no-preference)").matches
          ? "no-preference"
          : "other",
        reducedMotion: matchMedia("(prefers-reduced-motion: reduce)").matches,
      }))()`,
    );
    if (
      geometry.width !== width ||
      geometry.height !== height ||
      Math.abs(geometry.dpr - deviceScaleFactor) > 0.001 ||
      Math.abs(geometry.visualWidth - width) > 0.01 ||
      Math.abs(geometry.visualHeight - height) > 0.01 ||
      Math.abs(geometry.visualScale - 1) > 0.001 ||
      geometry.colorScheme !== "light" ||
      geometry.forcedColors !== "none" ||
      geometry.contrast !== "no-preference" ||
      geometry.reducedMotion !== true
    ) {
      throw new Error(
        `capture viewport/media mismatch: expected ${width}x${height}` +
          `@${deviceScaleFactor} reduced motion, received ${JSON.stringify(geometry)}`,
      );
    }

    const captureState = await evaluate(
      cdp,
      `(() => {
        const eventSource = globalThis.__sdsctlScreenshotEventSource;
        const message = globalThis.__sdsctlScreenshotMessageStability?.state;
        return {
          eventSource: eventSource === undefined ? null : {
            closes: eventSource.closes,
            instances: eventSource.instances,
            opens: eventSource.opens,
            urls: [...eventSource.urls],
          },
          message: message === undefined ? null : {
            current: document.querySelector("#dashboard-message")?.textContent?.trim() ?? null,
            initial: message.initialMessage,
            mutations: message.mutations,
            state: document.querySelector("#dashboard-message")?.dataset?.state ?? null,
          },
        };
      })()`,
    );
    const expectedEventUrl = `${baseUrl.replace(/\/+$/, "")}/api/v1/events`;
    if (
      captureState.eventSource?.instances !== 1 ||
      captureState.eventSource?.opens !== 1 ||
      captureState.eventSource?.closes !== 0 ||
      captureState.eventSource?.urls?.length !== 1 ||
      captureState.eventSource.urls[0] !== expectedEventUrl
    ) {
      throw new Error(
        `capture EventSource shim lifecycle mismatch: ${JSON.stringify(captureState.eventSource)}`,
      );
    }
    if (
      captureState.message?.initial !== SCREENSHOT_STATUS_MESSAGE ||
      captureState.message?.current !== SCREENSHOT_STATUS_MESSAGE ||
      captureState.message?.state !== "online" ||
      captureState.message?.mutations !== 0
    ) {
      throw new Error(
        `capture dashboard message was not stable: ${JSON.stringify(captureState.message)}`,
      );
    }

    // Give the two rounded top-level capture surfaces stable local paint
    // origins. Without these visually inert, capture-only compositor layers,
    // Chrome can tile the same antialiased corner from different origins
    // across fresh profiles even when the DOM and computed fonts are equal.
    // Keep this out of production CSS: it exists solely to make the visual
    // evidence deterministic and must not alter the dashboard's layout.
    await evaluate(
      cdp,
      `(() => {
        for (const selector of [".site-header", ".workspace-shell"]) {
          const surface = document.querySelector(selector);
          if (!(surface instanceof HTMLElement)) {
            throw new Error(\`capture paint surface is unavailable: \${selector}\`);
          }
          surface.style.transform = "translateZ(0)";
        }
      })()`,
    );
    await frames(cdp);

    const outerHTML = await evaluate(cdp, "document.documentElement.outerHTML");
    const screenshot = await captureStableScreenshot(cdp);
    const finalOuterHTML = await evaluate(cdp, "document.documentElement.outerHTML");
    if (outerHTML !== finalOuterHTML) {
      throw new Error("dashboard DOM changed while its screenshot frame was captured");
    }
    if (pageFailures.length > 0) {
      throw new Error(`dashboard raised browser exceptions: ${pageFailures.join(" | ")}`);
    }
    const computedFontSha256 = await fingerprintComputedFonts(cdp);
    const png = Buffer.from(screenshot.data, "base64");
    await writeFile(outputPath, png);
    return {
      computedFontSha256,
      outerHTML: finalOuterHTML,
      pngBytes: png.length,
      screenshotAttempts: screenshot.attempts,
      viewport: geometry,
      waterfallCanvas,
    };
  } finally {
    cdp?.close();
    await stopChild(chromeProcess);
  }
}

async function withAuditSession(options, useSession) {
  requireNode24();
  const scriptPath = fileURLToPath(import.meta.url);
  const repositoryRoot = path.dirname(path.dirname(scriptPath));
  const chrome = await findExecutable(
    options.chrome,
    ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"],
    "Chrome/Chromium",
  );
  let demoServer = null;
  let demoOutput = () => "";
  let baseUrl = options.baseUrl;
  let temporaryRoot = null;
  let chromeProcess = null;
  let chromeOutput = () => "";
  let cdp = null;

  try {
    if (baseUrl === null) {
      const python = await findExecutable(
        options.python,
        [path.join(repositoryRoot, ".venv", "bin", "python"), "python3", "python"],
        "Python",
      );
      const serverPort = await availablePort();
      baseUrl = `http://127.0.0.1:${serverPort}`;
      const environment = {...process.env};
      delete environment.PYTHONPATH;
      demoServer = spawn(
        python,
        [
          path.join(repositoryRoot, "scripts", "generate_web_dashboard_screenshots.py"),
          "--serve",
          "--port",
          String(serverPort),
        ],
        {cwd: repositoryRoot, env: environment, stdio: ["ignore", "pipe", "pipe"]},
      );
      demoOutput = captureChildOutput(demoServer);
      try {
        await waitForHttp(`${baseUrl}/healthz`, options.timeoutMs, demoServer);
      } catch (error) {
        throw new Error(`${error.message}\nDemo server output:\n${demoOutput()}`);
      }
    } else {
      await waitForHttp(`${baseUrl}/healthz`, options.timeoutMs);
    }

    temporaryRoot = await mkdtemp(path.join(os.tmpdir(), "sdsctl-browser-audit-"));
    const remotePort = await availablePort();
    const opened = await openChrome(chrome, path.join(temporaryRoot, "profile"), remotePort);
    chromeProcess = opened.child;
    chromeOutput = opened.output;
    let websocketUrl;
    try {
      websocketUrl = await pageWebSocketUrl(
        remotePort,
        options.startupTimeoutMs,
        chromeProcess,
      );
    } catch (error) {
      throw new Error(`${error.message}\nChrome output:\n${chromeOutput()}`);
    }

    cdp = await CdpClient.connect(websocketUrl, options.timeoutMs);
    await Promise.all([
      cdp.send("Page.enable"),
      cdp.send("Runtime.enable"),
      cdp.send("Network.enable"),
      cdp.send("Accessibility.enable"),
    ]);
    const pageFailures = [];
    cdp.on("Runtime.exceptionThrown", (event) => {
      const description =
        event.exceptionDetails?.exception?.description ??
        event.exceptionDetails?.text ??
        "uncaught page exception";
      pageFailures.push(description);
    });

    return await useSession({cdp, baseUrl, pageFailures, chrome});
  } finally {
    cdp?.close();
    await stopChild(chromeProcess);
    await stopChild(demoServer);
    if (temporaryRoot !== null) {
      // Chrome helpers can finish a profile write just after the parent exits.
      // Retry only this audit-owned mkdtemp directory, with a bounded delay.
      await rm(temporaryRoot, {
        force: true, recursive: true, maxRetries: 3, retryDelay: 100,
      });
    }
  }
}

async function run(options) {
  await withAuditSession(options, async ({cdp, baseUrl, pageFailures, chrome}) => {
    console.log(`Chrome: ${chrome}`);
    console.log(`Demo server: ${baseUrl}`);
    if (options.waterfallScreenshotDirectory === null) {
      console.log("Screenshots: disabled (the 48-image gallery is unchanged)");
    } else {
      await mkdir(options.waterfallScreenshotDirectory, {recursive: true});
      console.log(`Waterfall card screenshots: ${options.waterfallScreenshotDirectory}`);
    }
    if (options.waterfallOnly) {
      const result = await auditHomeAssistantWaterfallCard(
        cdp, baseUrl, options.timeoutMs, pageFailures,
        options.waterfallScreenshotDirectory,
      );
      console.log(`PASS: ${result.sizingCases} height cases, ${result.viewportCases} responsive viewports and complete waterfall lifecycle`);
      return;
    }
    await auditNativeLogin(cdp, baseUrl, options.timeoutMs, pageFailures);
    await auditOperatorDrawer(cdp, baseUrl, options.timeoutMs, pageFailures);
    await auditDisplayKiosk(cdp, baseUrl, options.timeoutMs, pageFailures);
    await auditDisplayAudioOptIn(cdp, baseUrl, options.timeoutMs, pageFailures);
    const runSecondGroup = options.matrixWorkers === 2
      ? (themes, previousTheme, log) => withAuditSession(options, async (worker) => {
        await setViewport(worker.cdp, VIEWPORTS[0]);
        await navigate(worker.cdp, `${worker.baseUrl}/`, options.timeoutMs);
        await primeThemeBoundary(worker.cdp, previousTheme);
        const collector = new FailureCollector();
        const group = await auditThemeGroup(worker.cdp, collector, themes, log);
        return {...group, failures: collector.failures, pageFailures: worker.pageFailures};
      })
      : null;
    const result = await runMatrix(cdp, baseUrl, options.timeoutMs, pageFailures, runSecondGroup);
    if (result.caseCount !== THEMES.length * VIEWPORTS.length * PANES.length) {
      throw new Error(`internal matrix count mismatch: ${result.caseCount}`);
    }
    if (result.ingressDiagnosticsCases !== THEMES.length * 3) {
      throw new Error(
        `internal Ingress Diagnostics count mismatch: ${result.ingressDiagnosticsCases}`,
      );
    }
    if (result.hoverContrastCases !== THEMES.length * VIEWPORTS.length * PANES.length) {
      throw new Error(
        `internal hover contrast count mismatch: ${result.hoverContrastCases}`,
      );
    }
    if (result.ingressHomeAssistantCases !== THEMES.length * 3) {
      throw new Error(
        `internal Ingress Home Assistant count mismatch: ${result.ingressHomeAssistantCases}`,
      );
    }
    if (result.lcarsNavigationTransitionCases !== LCARS_NAVIGATION_TRANSITION_WIDTHS.length) {
      throw new Error(
        `internal LCARS navigation-transition count mismatch: ` +
          `${result.lcarsNavigationTransitionCases}`,
      );
    }
    if (result.phoneUnknownHoldCases !== THEMES.length) {
      throw new Error(
        `internal phone unknown hold-state count mismatch: ${result.phoneUnknownHoldCases}`,
      );
    }
    if (
      result.panoramaBoundaryCases !==
      HERO_PANORAMA_SCENES.length * HERO_PANORAMA_BOUNDARIES.length
    ) {
      throw new Error(
        `internal panoramic-boundary count mismatch: ${result.panoramaBoundaryCases}`,
      );
    }
    if (options.findingsJsonPath !== null) {
      await writeFindingsReport(options.findingsJsonPath, result);
      console.log(`Wrote complete browser findings to ${options.findingsJsonPath}`);
    }
    if (result.failures.length > 0) {
      console.error(`\nBrowser acceptance failed with ${result.failures.length} finding(s):`);
      const reported = result.failures.slice(0, 200);
      for (const [index, failure] of reported.entries()) {
        console.error(
          `${String(index + 1).padStart(3, " ")}. [${failure.context}] ${failure.message}`,
        );
      }
      if (reported.length < result.failures.length) {
        console.error(`... ${result.failures.length - reported.length} additional findings omitted`);
      }
      process.exitCode = 1;
      return;
    }
    await auditWebWaterfallHistoryAndPointer(
      cdp,
      baseUrl,
      options.timeoutMs,
      pageFailures,
    );
    const waterfallCard = await auditHomeAssistantWaterfallCard(
      cdp,
      baseUrl,
      options.timeoutMs,
      pageFailures,
      options.waterfallScreenshotDirectory,
    );
    for (const screenshotPath of waterfallCard.screenshotPaths) {
      console.log(`Wrote ${screenshotPath}`);
    }
    console.log(
      `PASS: ${result.caseCount} matrix cases plus ${result.panoramaBoundaryCases} ` +
        `hero panoramic-boundary cases, theme switching, all 36 radio ` +
        "fields, Simple/Detail and adaptive screens, trusted Tab/Shift+Tab and " +
        `pagination focus, ${result.hoverContrastCases} explicit workspace-tab hover states, ` +
        "WCAG AA normal/hover/forced-color contrast, reduced motion, " +
        "enlarged-text scrolling escape, DPR changes, 12 phone recording font " +
        `variants, ${result.phoneUnknownHoldCases} phone unknown hold-state cases, ` +
        `${result.lcarsNavigationTransitionCases} LCARS navigation-breakpoint ` +
        `cases, prefixed URLs, all ${result.ingressHomeAssistantCases} ` +
        `Ingress-only Home Assistant workspaces, ${result.systemPaletteCases} ` +
        `responsive System-palette cases, all ${result.ingressDiagnosticsCases} read-only Ingress ` +
        "Diagnostics layouts, browser Waterfall duration/pointer controls, and " +
        `${waterfallCard.viewportCases} responsive Home Assistant waterfall-card ` +
        "viewports with elapsed history, display-only pointer input, shared " +
        "authentication, and complete lease cleanup.",
    );
  });
}

async function main() {
  let options;
  try {
    options = parseArguments(process.argv.slice(2));
  } catch (error) {
    console.error(`ERROR: ${error.message}`);
    console.error("Use --help for usage.");
    process.exitCode = 2;
    return;
  }
  if (options.help) {
    process.stdout.write(HELP);
    return;
  }
  if (options.list) {
    listCases();
    return;
  }
  try {
    await run(options);
  } catch (error) {
    console.error(`ERROR: ${error.stack ?? error.message}`);
    process.exitCode = 1;
  }
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  await main();
}
