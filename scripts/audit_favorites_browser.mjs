#!/usr/bin/env node
/** Focused real-Chrome Favorites acceptance with fictional data and a fresh HTTPS fixture. */
import assert from "node:assert/strict";
import {execFileSync, spawn} from "node:child_process";
import {mkdir, mkdtemp, readFile, realpath, rm, writeFile} from "node:fs/promises";
import {get} from "node:https";
import {homedir, tmpdir} from "node:os";
import {dirname, resolve} from "node:path";
import {parseArgs} from "node:util";
import {setTimeout as delay} from "node:timers/promises";
import {fileURLToPath} from "node:url";
import * as audit from "./audit_web_dashboard_browser.mjs";

const root = dirname(dirname(fileURLToPath(import.meta.url)));
const help = `Usage: node scripts/audit_favorites_browser.mjs [--chrome PATH] [--python PATH]
       [--timeout-ms N] [--json-output PATH] [--help]

Run 12 trusted real-Chrome Favorites scenarios at desktop and phone sizes.
Use a Linux network namespace with only loopback up, Node 24+, Chrome or
Chromium, OpenSSL, NSS certutil, and the Python development dependencies.
The audit creates temporary HTTPS servers and a private Chrome certificate store.
By default it prints the scenario results without leaving any files.
`;
const menuLink = '#native-menu nav a[href$="/favorites"]';
const operation = "#favorites-entry-operation";
const colorField = "#favorites-channel-alert-color";
const editChannel = 'button[aria-label="Edit Synthetic Channel"]';
const appearance = "#favorites-appearance-select";
const colors = ["Off", "Blue", "Red", "Magenta", "Green", "Cyan", "Yellow", "White"];
const dimensions = [
  {width: 1440, height: 900, deviceScaleFactor: 1, mobile: false},
  {width: 390, height: 844, deviceScaleFactor: 2, mobile: true},
];
const find = selector => `document.querySelector(${JSON.stringify(selector)})`;
const keys = {Enter: 13, Tab: 9, End: 35, Home: 36, ArrowUp: 38, ArrowDown: 40};
const scenarioNames = [
  "operator menu and profile preview",
  "automatic and explicit appearance",
  "trusted edit, review and save",
  "reload preserves saved settings",
  "display-only access boundaries",
  "read-only preview and edit refusal",
];

function localHealth(url, fixtureAuthority) {
  return new Promise((success, failure) => {
    const request = get(url, {ca: fixtureAuthority, rejectUnauthorized: true, timeout: 800}, response => {
      response.resume();
      success({ok: response.statusCode === 200, status: response.statusCode});
    });
    request.on("error", failure);
    request.on("timeout", () => request.destroy(new Error("Fixture HTTPS timeout")));
  });
}

async function createFixtureCertificates(scratch, timeout) {
  const authority = resolve(scratch, "fixture-ca.pem");
  const authorityKey = resolve(scratch, "fixture-ca-key.pem");
  const request = resolve(scratch, "fixture.csr");
  const extensions = resolve(scratch, "fixture.ext");
  const options = {stdio: ["ignore", "ignore", "pipe"], timeout};
  const requestOptions = ["-config", "/dev/null", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes"];
  execFileSync("openssl", ["req", ...requestOptions, "-x509", "-days", "1",
    "-subj", "/CN=SDSctl Favorites Audit",
    "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
    "-addext", "keyUsage=critical,keyCertSign,cRLSign",
    "-keyout", authorityKey, "-out", authority], options);
  execFileSync("openssl", ["req", ...requestOptions, "-new", "-subj", "/CN=127.0.0.1",
    "-keyout", resolve(scratch, "key.pem"), "-out", request], options);
  await writeFile(extensions, [
    "basicConstraints=critical,CA:FALSE",
    "keyUsage=critical,digitalSignature",
    "extendedKeyUsage=serverAuth",
    "subjectAltName=IP:127.0.0.1",
    "",
  ].join("\n"));
  execFileSync("openssl", ["x509", "-req", "-days", "1", "-in", request,
    "-CA", authority, "-CAkey", authorityKey, "-CAcreateserial", "-extfile", extensions,
    "-out", resolve(scratch, "cert.pem")], options);
  return authority;
}

async function auditViewport({python, chrome, timeoutMs, fixtureAuthority, launchPrefix}, metrics, scratch) {
  const started = performance.now();
  const cases = [];
  const measure = async (name, work) => {
    const start = performance.now();
    try {
      const result = await work();
      cases.push({name, elapsed_ms: Math.round(performance.now() - start), ...result});
    } catch (error) {
      throw new Error(`${metrics.width} × ${metrics.height}: ${name}`, {cause: error});
    }
  };
  const viewportRoot = resolve(scratch, String(metrics.width));
  await mkdir(viewportRoot);
  const servers = [];
  const outside = [];
  const exceptions = [];
  const responses = new Map();
  let browser = null;
  let cdp = null;
  try {
    async function start(mode) {
      const port = await audit.availablePort();
      const origin = `https://127.0.0.1:${port}`;
      const storage = resolve(viewportRoot, mode);
      await mkdir(storage);
      const child = spawn(python, ["-m", "scripts.favorites_browser_audit_fixture",
        String(port), storage, mode, scratch], {
        cwd: root,
        env: {...process.env, PYTHONPATH: resolve(root, "src")},
        stdio: ["ignore", "pipe", "pipe"],
      });
      servers.push({child, origin});
      const output = audit.captureChildOutput(child);
      try {
        await audit.waitForHttp(origin + "/auth/login", timeoutMs, child, {
          fetcher: url => localHealth(url, fixtureAuthority),
        });
      } catch (error) {
        throw new Error(`Could not start Favorites ${mode} fixture.\n${output()}`, {cause: error});
      }
      return origin;
    }

    const operatorOrigin = await start("edit");
    const readOnlyOrigin = await start("read-only");
    const debugPort = await audit.availablePort();
    const chromeProcess = await audit.openChrome(
      chrome, resolve(viewportRoot, "chrome-profile"), debugPort, launchPrefix,
    );
    browser = chromeProcess.child;
    try {
      const socket = await audit.pageWebSocketUrl(debugPort, timeoutMs, browser);
      cdp = await audit.CdpClient.connect(socket, timeoutMs);
    } catch (error) {
      throw new Error(`Could not start Chrome.\n${chromeProcess.output()}`, {cause: error});
    }
    await cdp.send("Page.enable");
    await cdp.send("Runtime.enable");
    await cdp.send("Network.enable");
    await cdp.send("Emulation.setDeviceMetricsOverride", metrics);
    cdp.on("Network.requestWillBeSent", ({request}) => {
      const url = new URL(request.url);
      if (url.protocol.startsWith("http") && !servers.some(server => server.origin === url.origin)) {
        outside.push(url.origin);
      }
    });
    cdp.on("Network.responseReceived", ({response}) => {
      const url = new URL(response.url);
      responses.set(url.origin + url.pathname, response.status);
    });
    cdp.on("Runtime.exceptionThrown", ({exceptionDetails}) => exceptions.push(exceptionDetails.text));

    const evaluate = expression => audit.evaluate(cdp, expression);
    const click = selector => audit.clickElement(cdp, selector);
    const value = selector => evaluate(`${find(selector)}?.value`);
    async function until(label, expression) {
      const deadline = performance.now() + timeoutMs;
      while (performance.now() < deadline) {
        if (await evaluate(expression)) return;
        await delay(40);
      }
      const state = await evaluate(`({
        path: location.pathname, title: document.title,
        workspace: document.documentElement?.dataset.workspaceState,
      })`);
      throw new Error(`Timed out waiting for ${label} (${JSON.stringify(state)})`);
    }
    async function press(key) {
      const data = {key, code: key, windowsVirtualKeyCode: keys[key]};
      await cdp.send("Input.dispatchKeyEvent", key === "Enter"
        ? {type: "keyDown", text: "\r", ...data}
        : {type: "rawKeyDown", ...data});
      await cdp.send("Input.dispatchKeyEvent", {type: "keyUp", ...data});
    }
    async function focus(selector) {
      await until(selector, `${find(selector)}?.getClientRects().length && !${find(selector)}.disabled`);
      await evaluate(`${find(selector)}.focus()`);
      assert.equal(await evaluate(`document.activeElement === ${find(selector)}`), true, selector);
    }
    async function activate(selector) {
      await focus(selector);
      await press("Enter");
    }
    async function chooseWithKeyboard(selector, option) {
      await focus(selector);
      const size = await evaluate(`${find(selector)}.options.length`);
      await press("Home");
      for (let index = 0; index < size && await value(selector) !== option; index += 1) {
        await press("ArrowDown");
      }
      assert.equal(await value(selector), option, selector);
    }
    async function navigate(url) {
      await cdp.send("Page.navigate", {url});
    }
    async function login(origin, display = false) {
      const loginPath = display ? "/auth/display/login" : "/auth/login";
      await navigate(origin + loginPath);
      await until("login form", `location.pathname === "${loginPath}" && Boolean(${find("#password")})`);
      await focus("#password");
      await cdp.send("Input.insertText", {
        text: display ? "synthetic favorites display" : "synthetic favorites operator",
      });
      await press("Enter");
      await until("Dashboard menu", `location.pathname === "/" && Boolean(${find("#native-menu-toggle")})`);
      await activate("#native-menu-toggle");
      await until("open Dashboard menu", `${find("#native-menu")}?.open`);
    }
    async function waitPreview() {
      await until("ready profile", `location.pathname === "/favorites" &&
        document.documentElement?.dataset.workspaceState === "preview-ready"`);
    }
    async function draftStatus() {
      return evaluate(`(async () => (await fetch("/api/v1/favorites/profile-drafts", {
        method: "POST", headers: {"X-SDSCTL-Favorites-Preview": "1", "Content-Type": "application/json"},
        body: JSON.stringify({profile_id: "profile_identifier_000001", profile_revision: 1}),
      })).status)()`);
    }

    await measure("operator menu and profile preview", async () => {
      await login(operatorOrigin);
      assert.equal(await evaluate(`${find(menuLink)}?.textContent`), "Favorites editor");
      assert.equal(await evaluate(`${find(menuLink)}?.href`), operatorOrigin + "/favorites");
      await activate(menuLink);
      await waitPreview();
      assert.equal(await evaluate(`${find("#favorites-selected-revision")}?.textContent`), "Revision 1");
      assert.deepEqual(await evaluate("[innerWidth, document.documentElement.scrollWidth]"),
        [metrics.width, metrics.width]);
      return {revision: 1, menu_link: "Favorites editor"};
    });

    const setScheme = value => cdp.send("Emulation.setEmulatedMedia", {
      features: [{name: "prefers-color-scheme", value}],
    });
    async function verifyAppearance(label, mode, palette) {
      await until(label, `document.documentElement.dataset.favoritesAppearance === "${mode}" &&
        document.documentElement.dataset.favoritesPalette === "${palette}"`);
      assert.equal(await value(appearance), mode);
      return evaluate("getComputedStyle(document.body).backgroundColor");
    }
    await measure("automatic and explicit appearance", async () => {
      await setScheme("light");
      const light = await verifyAppearance("initial Auto light", "auto", "light");
      await setScheme("dark");
      const dark = await verifyAppearance("Auto follows dark", "auto", "dark");
      assert.notEqual(light, dark);
      await focus(appearance);
      await press("End");
      await setScheme("light");
      assert.equal(await verifyAppearance("Dark overrides light", "dark", "dark"), dark);
      await press("ArrowUp");
      await setScheme("dark");
      assert.equal(await verifyAppearance("Light overrides dark", "light", "light"), light);
      await press("Home");
      assert.equal(await verifyAppearance("Auto restores system dark", "auto", "dark"), dark);
      await press("End");
      await verifyAppearance("persist explicit Dark", "dark", "dark");
      return {palettes: ["auto/light", "auto/dark", "dark", "light"], css_colors_differ: true};
    });

    const settings = () => evaluate(
      "Array.from(document.querySelectorAll('.saved-channel-settings dd'), cell => cell.textContent)",
    );
    await measure("trusted edit, review and save", async () => {
      await activate("#favorites-open-draft");
      await until("entry edit", `Boolean(${find(editChannel)})`);
      await click(editChannel);
      assert.equal(await evaluate("document.activeElement.id"), operation.slice(1));
      await chooseWithKeyboard(operation, "channel-alert-color");
      await press("Tab");
      assert.equal(await evaluate("document.activeElement.id"), colorField.slice(1));
      assert.equal(await value(colorField), "Cyan");
      assert.deepEqual(await evaluate(
        `Array.from(${find(colorField)}.options, option => option.value)`,
      ), colors);
      await evaluate(`window.colorEvents = [];
        ${find(colorField)}.addEventListener("change", event => window.colorEvents.push(event.isTrusted));`);
      for (let step = 0; step < 3; step += 1) await press("ArrowUp");
      assert.equal(await value(colorField), "Red");
      assert.deepEqual(await evaluate("window.colorEvents"), [true, true, true]);
      await activate("#favorites-entry-apply");
      await until("reviewable draft", `${find("#favorites-edit-status")}.textContent.includes("ready to review")`);
      await activate("#favorites-review-draft");
      await until("save button", `!${find("#favorites-save-draft")}.hidden`);
      assert.deepEqual(await evaluate(
        "Array.from(document.querySelectorAll('#favorites-review-summary dd'), cell => cell.textContent)",
      ), ["Cyan", "Red"]);
      await activate("#favorites-save-draft");
      await until("saved revision", `${find("#favorites-selected-revision")}.textContent === "Revision 2"`);
      return {before: "Cyan", after: "Red", saved_revision: 2, trusted_color_events: 3};
    });

    await measure("reload preserves saved settings", async () => {
      await setScheme("light");
      const documentStarted = await evaluate("performance.timeOrigin");
      await cdp.send("Page.reload", {ignoreCache: true});
      await until("new document", `performance.timeOrigin !== ${documentStarted}`);
      await waitPreview();
      assert.equal(await evaluate(`${find("#favorites-selected-revision")}?.textContent`), "Revision 2");
      await verifyAppearance("reloaded Dark", "dark", "dark");
      await activate("#favorites-open-draft");
      await until("saved entry", `Boolean(${find(editChannel)})`);
      await click(editChannel);
      assert.deepEqual(await settings(), ["2", "Red", "Fast Blink"]);
      return {revision: 2, color: "Red", unchanged_pattern: "Fast Blink", appearance: "dark"};
    });

    await measure("display-only access boundaries", async () => {
      await cdp.send("Network.clearBrowserCookies");
      await login(operatorOrigin, true);
      assert.equal(await evaluate(`Boolean(${find(menuLink)})`), false);
      assert.equal(await draftStatus(), 403);
      await navigate(operatorOrigin + "/favorites");
      await until("display route refusal", `location.pathname === "/favorites" &&
        document.body.textContent.includes("Display-only access")`);
      assert.equal(responses.get(operatorOrigin + "/favorites"), 403);
      return {menu_link: false, workspace_status: 403, draft_creation_status: 403};
    });

    await measure("read-only preview and edit refusal", async () => {
      await login(readOnlyOrigin);
      assert.equal(await evaluate(`Boolean(${find(menuLink)})`), false);
      await navigate(readOnlyOrigin + "/favorites");
      await waitPreview();
      assert.equal(await evaluate("document.body.dataset.profileEditing"), undefined);
      assert.equal(await evaluate(`${find("#favorites-open-draft")}.getClientRects().length`), 0);
      assert.equal(await draftStatus(), 404);
      assert.equal(responses.get(readOnlyOrigin + "/favorites"), 200);
      return {workspace_status: 200, menu_link: false, draft_creation_status: 404};
    });

    assert.deepEqual(outside, []);
    assert.deepEqual(exceptions, []);
    assert.deepEqual(cases.map(({name}) => name), scenarioNames);
    return {metrics, elapsed_ms: Math.round(performance.now() - started), cases, outside, exceptions};
  } finally {
    cdp?.close();
    await Promise.all([audit.stopChild(browser), ...servers.map(({child}) => audit.stopChild(child))]);
  }
}
async function main() {
  const {values} = parseArgs({
    options: {
      chrome: {type: "string"}, python: {type: "string"},
      "timeout-ms": {type: "string", default: "30000"},
      "json-output": {type: "string"}, help: {type: "boolean", short: "h"},
    },
  });
  if (values.help) {
    process.stdout.write(help);
    return;
  }
  const timeoutMs = Number(values["timeout-ms"]);
  assert.ok(Number.isInteger(timeoutMs) && timeoutMs > 0 && timeoutMs <= 120000,
    "Timeout must be an integer between 1 and 120000 milliseconds.");
  assert.ok(Number.parseInt(process.versions.node, 10) >= 24 && typeof WebSocket === "function",
    "Use Node.js 24 or newer with the built-in WebSocket API.");
  const devices = await readFile("/proc/net/dev", "utf8");
  const interfaces = [...devices.matchAll(/^\s*([^:\s]+):/gm)].map(([, name]) => name);
  assert.deepEqual(interfaces, ["lo"], "Run this audit in a Linux network namespace with only loopback.");
  const chrome = await realpath(await audit.findExecutable(values.chrome ?? null,
    ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"], "Chrome or Chromium"));
  const certutil = await audit.findExecutable(null, ["certutil"], "NSS certutil");
  const python = await audit.findExecutable(values.python ?? null,
    [resolve(root, ".venv", "bin", "python"), "python3", "python"], "Python");
  const scratch = await mkdtemp(resolve(tmpdir(), "sdsctl-favorites-audit-"));
  const started = performance.now();
  let viewports;
  try {
    const fixtureHome = resolve(scratch, "browser-home");
    const browserHome = await realpath(homedir());
    assert.notEqual(browserHome, "/", "Chrome must have a non-root home directory");
    const nssDirectory = resolve(fixtureHome, ".pki", "nssdb");
    await mkdir(nssDirectory, {recursive: true});
    // Keep an explicitly selected Chrome installation available inside the private home.
    let chromeMount = "";
    const chromeMountPoint = resolve(scratch, "chrome-installation");
    if (chrome.startsWith(browserHome + "/")) {
      const installation = dirname(chrome);
      if (installation === browserHome) {
        chromeMount = chrome;
        await writeFile(chromeMountPoint, "");
      } else {
        assert.notEqual(installation, resolve(browserHome, ".pki"), "Keep Chrome outside the NSS store");
        assert.ok(!chrome.startsWith(resolve(browserHome, ".pki", "nssdb") + "/"),
          "Keep Chrome outside the NSS store");
        chromeMount = installation;
        await mkdir(chromeMountPoint);
      }
    }
    const launchPrefix = [
      "unshare", "--mount", "--propagation", "private", "--user", "--map-current-user", "--keep-caps",
      "bash", "-ec", `
        if [ -n "$3" ]; then
          mount --bind "$3" "$4"
          mount -o remount,bind,ro "$4"
        fi
        mount --bind "$1" "$2"
        if [ -n "$3" ]; then
          if [ -d "$4" ]; then
            mkdir -p "$3"
          else
            touch "$3"
          fi
          mount --bind "$4" "$3"
          mount -o remount,bind,ro "$3"
        fi
        shift 4
        cd /tmp
        unset XDG_CONFIG_HOME XDG_DATA_HOME XDG_CACHE_HOME XDG_RUNTIME_DIR
        unset DBUS_SESSION_BUS_ADDRESS DBUS_SYSTEM_BUS_ADDRESS DISPLAY WAYLAND_DISPLAY
        exec setpriv --ambient-caps=-all --inh-caps=-all "$@"
      `, "sdsctl-favorites-chrome", fixtureHome, browserHome, chromeMount, chromeMountPoint,
    ];
    const commandOptions = {stdio: ["ignore", "ignore", "pipe"], timeout: timeoutMs};
    const authorityPath = await createFixtureCertificates(scratch, timeoutMs);
    execFileSync(certutil, ["-N", "-d", `sql:${nssDirectory}`, "--empty-password"], commandOptions);
    execFileSync(certutil, [
      "-A", "-d", `sql:${nssDirectory}`, "-n", "sdsctl-favorites-fixture",
      "-t", "C,,", "-i", authorityPath,
    ], commandOptions);
    const fixtureAuthority = await readFile(authorityPath);
    viewports = [];
    for (const metrics of dimensions) {
      viewports.push(await auditViewport({python, chrome, timeoutMs, fixtureAuthority, launchPrefix}, metrics, scratch));
    }
  } finally {
    await rm(scratch, {recursive: true, force: true});
  }
  const scenarioCount = viewports.reduce((count, viewport) => count + viewport.cases.length, 0);
  assert.equal(scenarioCount, 12);
  const report = {scenario_count: scenarioCount, elapsed_ms: Math.round(performance.now() - started), viewports};
  if (values["json-output"] !== undefined) {
    await writeFile(resolve(values["json-output"]), JSON.stringify(report, null, 2) + "\n", {flag: "wx"});
  }
  for (const {metrics, cases} of viewports) {
    for (const {name, elapsed_ms} of cases) {
      console.log(`PASS ${metrics.width} × ${metrics.height} @${metrics.deviceScaleFactor}: ${name} (${elapsed_ms} ms)`);
    }
  }
  console.log(`Browser acceptance passed: ${scenarioCount} Favorites scenarios in ${report.elapsed_ms} ms`);
}

try {
  await main();
} catch (error) {
  console.error(error);
  process.exitCode = 1;
}
