"use strict";

(() => {
  const STORAGE_KEY = "sdsctl.web.theme";
  const SYSTEM_PALETTE_STORAGE_KEY = "sdsctl.web.system-palette";
  const STYLESHEET_TIMEOUT_MS = 4000;
  const root = document.documentElement;
  const SYSTEM_PALETTE_DOCUMENTS = Object.freeze(
    __SDSCTL_SYSTEM_PALETTES__,
  );
  const SYSTEM_PALETTES = Object.freeze([
    "auto",
    ...SYSTEM_PALETTE_DOCUMENTS.map((palette) => palette.id),
  ]);
  const SYSTEM_PALETTES_BY_ID = new Map(
    SYSTEM_PALETTE_DOCUMENTS.map((palette) => [palette.id, palette]),
  );
  const THEME_DOCUMENTS = Object.freeze(__SDSCTL_WEB_THEME_MANIFESTS__);
  const THEMES = Object.freeze(THEME_DOCUMENTS.map((theme) => theme.id));
  const MANAGED_THEMES = new Set(__SDSCTL_MANAGED_WEB_THEME_IDS__);
  const THEMES_BY_ID = new Map(
    THEME_DOCUMENTS.map((theme) => [theme.id, theme]),
  );
  const themeStylesheets = new Map();
  for (const [themeKey, attribute] of [
    ["sdsctlBuiltInTheme", "data-sdsctl-built-in-theme"],
    ["sdsctlManagedTheme", "data-sdsctl-managed-theme"],
  ]) {
    for (const link of document.querySelectorAll(`link[${attribute}]`)) {
      themeStylesheets.set(link.dataset[themeKey], {
        link,
        href: link.dataset[`${themeKey}Href`],
        ready: false,
        loading: null,
      });
    }
  }
  const systemColorQuery =
    typeof window.matchMedia === "function"
      ? window.matchMedia("(prefers-color-scheme: dark)")
      : null;
  let activeTheme = "system";
  let manualTheme = "system";
  let pendingTheme = null;
  let activeSystemPalette = "auto";

  function normalizeTheme(value) {
    // The v2 preview became the canonical LCARS theme. Normalize before the
    // allowlist check so existing selections never fall back to System.
    // readStoredTheme repairs the saved ID without changing appearance prefs.
    if (value === "lcars-v2") {
      value = "lcars";
    }
    if (!THEMES.includes(value)) {
      return "system";
    }
    if (MANAGED_THEMES.has(value)) {
      if (!themeStylesheets.get(value)?.href) {
        return "system";
      }
    }
    return value;
  }

  function readStoredTheme() {
    try {
      const storedTheme = window.localStorage.getItem(STORAGE_KEY);
      const theme = normalizeTheme(storedTheme);
      return Object.freeze({
        theme,
        repair: storedTheme !== null && storedTheme !== theme,
      });
    } catch {
      return Object.freeze({ theme: "system", repair: false });
    }
  }

  function normalizeSystemPalette(value) {
    return SYSTEM_PALETTES.includes(value) ? value : "auto";
  }

  function readStoredSystemPalette() {
    try {
      const storedPalette = window.localStorage.getItem(
        SYSTEM_PALETTE_STORAGE_KEY,
      );
      const palette = normalizeSystemPalette(storedPalette);
      return Object.freeze({
        palette,
        repair: storedPalette !== null && storedPalette !== palette,
      });
    } catch {
      return Object.freeze({palette: "auto", repair: false});
    }
  }

  function updateMetadata(theme) {
    const colorScheme = document.querySelector('meta[name="color-scheme"]');
    const themeColor = document.querySelector('meta[name="theme-color"]');
    const documentTheme = THEMES_BY_ID.get(theme);

    if (documentTheme === undefined) {
      return;
    }

    const paletteDocument = SYSTEM_PALETTES_BY_ID.get(activeSystemPalette);
    if (colorScheme !== null) {
      colorScheme.content =
        theme === "system" && paletteDocument !== undefined
          ? paletteDocument.dark
            ? "dark"
            : "light"
          : documentTheme.colorScheme;
    }
    if (themeColor !== null) {
      const deviceUsesDark =
        systemColorQuery !== null && systemColorQuery.matches;
      const useDark =
        theme === "system"
          ? paletteDocument?.dark ?? deviceUsesDark
          : deviceUsesDark;
      themeColor.content = useDark
        ? documentTheme.themeColors.dark
        : documentTheme.themeColors.light;
    }
  }

  function updatePicker(theme) {
    const picker = document.querySelector("#theme-select");
    if (picker !== null && picker.value !== theme) {
      picker.value = theme;
    }
    const visibleValue = document.querySelector("#theme-select-value");
    if (visibleValue !== null) {
      visibleValue.textContent = THEMES_BY_ID.get(theme)?.label ?? "";
    }
  }

  function updateSystemPalettePicker() {
    const wrapper = document.querySelector("#system-palette-picker");
    const picker = document.querySelector("#system-palette-select");
    if (wrapper !== null) {
      wrapper.hidden = activeTheme !== "system";
    }
    if (picker !== null && picker.value !== activeSystemPalette) {
      picker.value = activeSystemPalette;
    }
  }

  function loadStylesheet(stylesheet, startup) {
    if (stylesheet.loading !== null) return stylesheet.loading;
    const {link, href} = stylesheet;
    stylesheet.loading = new Promise((resolve) => {
      const finish = (ready) => {
        window.clearTimeout(timeout);
        link.removeEventListener("load", loaded);
        link.removeEventListener("error", failed);
        link.removeAttribute("blocking");
        if (!ready) {
          link.removeAttribute("href");
          link.media = "not all";
          if (startup) {
            // WebKit can keep a stalled stylesheet blocking startup after its
            // href is cleared. Detach it while preserving its cascade position.
            const placeholder = link.cloneNode();
            link.replaceWith(placeholder);
            stylesheet.link = placeholder;
          }
        }
        stylesheet.ready = ready;
        resolve(ready);
      };
      const loaded = () => finish(true);
      const failed = () => finish(false);
      const timeout = window.setTimeout(failed, STYLESHEET_TIMEOUT_MS);
      link.addEventListener("load", loaded);
      link.addEventListener("error", failed);
      if (startup) {
        link.media = "all";
        if (link.blocking?.supports("render")) {
          link.setAttribute("blocking", "render");
        } else {
          root.dataset.themeInitializing = "";
        }
      }
      link.setAttribute("href", href);
    }).finally(() => {
      stylesheet.loading = null;
    });
    return stylesheet.loading;
  }

  function applyTheme(selection, ready) {
    if (selection !== pendingTheme) return activeTheme;
    pendingTheme = null;
    const {theme: requested, persist, startup} = selection;
    const theme = ready ? requested : startup ? "system" : activeTheme;
    activeTheme = theme;
    themeStylesheets.forEach(({link}, identifier) => {
      link.media = identifier === theme ? "all" : "not all";
    });
    window.sdsctlThemeArtwork?.prepare(theme);
    if (root.dataset.theme !== theme) root.dataset.theme = theme;
    delete root.dataset.themeInitializing;
    updateMetadata(theme);
    updatePicker(theme);
    updateSystemPalettePicker();

    if (startup || (persist && ready)) manualTheme = theme;
    if ((persist && ready) || (startup && !ready)) {
      try {
        window.localStorage.setItem(STORAGE_KEY, theme);
      } catch {
        // Browser-local persistence is optional; applying the theme still succeeds.
      }
    }

    window.dispatchEvent?.(new Event("sdsctl:theme-committed"));
    return theme;
  }

  function requestTheme(value, persist, startup = false) {
    if (!persist && !startup && (pendingTheme?.persist || pendingTheme?.startup)) return activeTheme;
    const theme = normalizeTheme(value);
    const selection = {theme, persist, startup};
    pendingTheme = selection;
    const stylesheet = themeStylesheets.get(theme);
    if (stylesheet === undefined || stylesheet.ready) return applyTheme(selection, true);
    void loadStylesheet(stylesheet, startup).then((ready) => applyTheme(selection, ready));
    return theme;
  }

  function applySystemPalette(value, persist) {
    const palette = normalizeSystemPalette(value);
    activeSystemPalette = palette;
    document.documentElement.dataset.systemPalette = palette;
    updateMetadata(activeTheme);
    updateSystemPalettePicker();

    if (persist) {
      try {
        window.localStorage.setItem(SYSTEM_PALETTE_STORAGE_KEY, palette);
      } catch {
        // Browser-local persistence is optional; applying the palette still succeeds.
      }
    }

    return palette;
  }

  const storedSystemPalette = readStoredSystemPalette();
  const storedSelection = readStoredTheme();
  activeSystemPalette = applySystemPalette(
    storedSystemPalette.palette,
    storedSystemPalette.repair,
  );
  requestTheme(
    storedSelection.theme,
    storedSelection.repair,
    true,
  );
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => updatePicker(activeTheme), { once: true });
  }

  if (
    systemColorQuery !== null &&
    typeof systemColorQuery.addEventListener === "function"
  ) {
    systemColorQuery.addEventListener("change", () => {
      if (activeTheme === "system") {
        updateMetadata(activeTheme);
      }
    });
  }

  window.sdsctlTheme = Object.freeze({
    choices: THEMES,
    current: () => activeTheme,
    currentSystemPalette: () => activeSystemPalette,
    preview: (value) => requestTheme(value, false),
    select: (value) => requestTheme(value, true),
    manual: () => manualTheme,
    pendingManual: () => pendingTheme?.persist || pendingTheme?.startup ? pendingTheme.theme : null,
    selectSystemPalette: (value) => applySystemPalette(value, true),
    systemPaletteChoices: SYSTEM_PALETTES,
  });
})();
