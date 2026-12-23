/* Browser-local choices for themes with photographic and vector artwork. */
(() => {
  "use strict";

  const root = document.documentElement;
  const themes = [
    "cinematic-art-deco-radio",
    "cinematic-cold-war-radar",
    "cinematic-comic-book",
    "cinematic-desert-empire",
    "cinematic-dieselpunk-command",
    "cinematic-fantasy-cartographer",
    "cinematic-gothic-cathedral",
    "cinematic-mecha-operations",
    "cinematic-motorsport-pit-wall",
    "cinematic-national-parks",
    "cinematic-noir-detective",
    "cinematic-retro-arcade",
    "cinematic-solarpunk",
    "cinematic-steampunk-telegraph",
    "cinematic-y2k-media",
  ];
  const key = (theme) => `sdsctl.web.theme-artwork.${theme}`;
  const normalize = (value) => value === "vector" ? "vector" : "photo";
  const choices = new Map(themes.map((theme) => {
    try {
      return [theme, normalize(window.localStorage.getItem(key(theme)))];
    } catch {
      return [theme, "photo"];
    }
  }));

  function apply(theme = root.dataset.theme) {
    const choice = choices.get(theme);
    if (choice === undefined) delete root.dataset.themeArtwork;
    else root.dataset.themeArtwork = choice;
    return choice;
  }

  function connect() {
    const wrapper = document.getElementById("theme-artwork-picker");
    const picker = document.getElementById("theme-artwork-select");
    if (!wrapper || !picker) return;

    function sync() {
      const choice = apply();
      wrapper.hidden = choice === undefined;
      picker.value = choice ?? "photo";
    }

    picker.addEventListener("change", () => {
      const theme = root.dataset.theme;
      if (!choices.has(theme)) return;
      const choice = normalize(picker.value);
      choices.set(theme, choice);
      sync();
      try {
        window.localStorage.setItem(key(theme), choice);
      } catch {
        // The setting still works when browser storage is unavailable.
      }
    });
    new MutationObserver(sync).observe(root, {attributes: true, attributeFilter: ["data-theme"]});
    window.addEventListener("storage", (event) => {
      if (event.key === null) {
        for (const theme of themes) choices.set(theme, "photo");
      } else {
        const theme = themes.find((item) => key(item) === event.key);
        if (theme === undefined) return;
        choices.set(theme, normalize(event.newValue));
      }
      sync();
    });
    sync();
  }

  window.sdsctlThemeArtwork = Object.freeze({prepare: apply});
  apply();
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", connect, {once: true});
  } else {
    connect();
  }
})();
