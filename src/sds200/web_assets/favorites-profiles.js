(() => {
  "use strict";

  const PROFILE_ENDPOINT = "api/v1/favorites/profiles";
  const PREVIEW_ENDPOINT = "api/v1/favorites/profile-previews";
  const DRAFT_ENDPOINT = "api/v1/favorites/profile-drafts";
  const EXPORT_ENDPOINT = "api/v1/favorites/profile-exports";
  const USB_TRANSFER_ENDPOINT = "api/v1/favorites/profile-transfer-exports";
  const IMPORT_ENDPOINT = "api/v1/favorites/profile-imports";
  const FTP_SOURCES_ENDPOINT = "api/v1/favorites/ftp-import-sources";
  const FTP_IMPORT_ENDPOINT = "api/v1/favorites/ftp-profile-imports";
  const FTP_COMPARE_ENDPOINT = "api/v1/favorites/ftp-profile-comparisons";
  const MAX_IMPORT_BYTES = 16 * 1024 * 1024;
  const MAX_IMPORT_FILES = 257;
  const PROFILE_PROTOCOL = "sdsctl.favorites-profiles";
  const PREVIEW_PROTOCOL = "sdsctl.favorites-profile-preview";
  const MAX_PROFILES = 64;
  const MAX_NODES = 100000;
  const CHANNEL_KINDS = new Set(["conventional_channel", "trunk_channel"]);
  const DEPARTMENT_KINDS = new Set(["conventional_department", "trunk_department"]);
  const SYSTEM_KINDS = new Set(["conventional_system", "trunk_system"]);
  const CHANNEL_DELAY_VALUES = new Set(["-10", "-5", "0", "1", "2", "3", "4", "5", "10", "30"]);
  const CHANNEL_MODULATION_VALUES = new Set(["AUTO", "AM", "NFM", "FM"]);
  const CHANNEL_CTCSS_TONES = [
    "67.0", "69.3", "71.9", "74.4", "77.0", "79.7", "82.5", "85.4", "88.5",
    "91.5", "94.8", "97.4", "100.0", "103.5", "107.2", "110.9", "114.8", "118.8",
    "123.0", "127.3", "131.8", "136.5", "141.3", "146.2", "151.4", "156.7", "159.8",
    "162.2", "165.5", "167.9", "171.3", "173.8", "177.3", "179.9", "183.5", "186.2",
    "189.9", "192.8", "196.6", "199.5", "203.5", "206.5", "210.7", "218.1", "225.7",
    "229.1", "233.6", "241.8", "250.3", "254.1",
  ];
  const CHANNEL_DCS_CODES = [
    "006", "007", "015", "017", "021", "023", "025", "026", "031", "032", "036",
    "043", "047", "050", "051", "053", "054", "065", "071", "072", "073", "074",
    "114", "115", "116", "122", "125", "131", "132", "134", "141", "143", "145",
    "152", "155", "156", "162", "165", "172", "174", "205", "212", "214", "223",
    "225", "226", "243", "244", "245", "246", "251", "252", "255", "261", "263",
    "265", "266", "271", "274", "306", "311", "315", "325", "331", "332", "343",
    "346", "351", "356", "364", "365", "371", "411", "412", "413", "423", "431",
    "432", "445", "446", "452", "454", "455", "462", "464", "465", "466", "503",
    "506", "516", "523", "526", "532", "546", "565", "606", "612", "624", "627",
    "631", "632", "654", "662", "664", "703", "712", "723", "731", "732", "734",
    "743", "754",
  ];
  const CHANNEL_AUDIO_OPTIONS = Object.freeze({
    all: "All",
    "tone-search": "Analog Only / Tone Search",
    ...Object.fromEntries(CHANNEL_CTCSS_TONES.map(tone => [
      `ctcss-${tone}`, `Analog Only / CTCSS ${tone} Hz`,
    ])),
    ...Object.fromEntries(CHANNEL_DCS_CODES.map(code => [
      `dcs-${code}`, `Analog Only / DCS ${code}`,
    ])),
  });
  const CHANNEL_VOLUME_OFFSET_VALUES = new Set(["-3", "-2", "-1", "0", "1", "2", "3"]);
  const CHANNEL_ALERT_TONE_VALUES = new Set(["Off", "1", "2", "3", "4", "5", "6", "7", "8", "9"]);
  const CHANNEL_ALERT_VOLUME_VALUES = new Set([
    "Auto", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15",
  ]);
  const CHANNEL_ALERT_COLOR_VALUES = new Set([
    "Off", "Blue", "Red", "Magenta", "Green", "Cyan", "Yellow", "White",
  ]);
  const CHANNEL_ALERT_PATTERN_VALUES = new Set(["On", "Slow Blink", "Fast Blink"]);
  const CHANNEL_SETTING_FIELDS = Object.freeze({
    "channel-avoid": "channel_avoid",
    "channel-attenuation": "channel_attenuation",
    "channel-delay": "channel_delay",
    "channel-priority": "channel_priority",
    "channel-modulation": "channel_modulation",
    "channel-audio-option": "channel_audio_option",
    "channel-volume-offset": "channel_volume_offset",
    "channel-alert-tone": "channel_alert_tone",
    "channel-alert-volume": "channel_alert_volume",
    "channel-alert-color": "channel_alert_color",
    "channel-alert-pattern": "channel_alert_pattern",
    "channel-service-type": "channel_service_type",
    "channel-number-tag": "channel_number_tag",
    "channel-tdma-slot": "channel_tdma_slot",
  });
  const DRAFT_OPERATIONS = Object.freeze({
    rename: {verb: "Rename", apply: "Apply rename", fields: ["Before", "After"]},
    duplicate: {verb: "Duplicate", apply: "Add copy to draft", fields: ["Original", "Copy"]},
    "copy-channel": {verb: "Copy channel", apply: "Copy to draft", fields: ["Source", "New name"]},
    "create-channel": {verb: "Add conventional channel", apply: "Add to draft"},
    "channel-value": {apply: "Apply change", fields: ["Before", "After"]},
    "channel-avoid": {verb: "Change Avoid", apply: "Apply change", fields: ["Before", "After"]},
    "channel-attenuation": {verb: "Change attenuation", apply: "Apply change", fields: ["Before", "After"]},
    "channel-delay": {verb: "Change delay", apply: "Apply change", fields: ["Before", "After"]},
    "channel-priority": {verb: "Change Priority", apply: "Apply change", fields: ["Before", "After"]},
    "channel-modulation": {verb: "Change modulation", apply: "Apply change", fields: ["Before", "After"]},
    "channel-audio-option": {verb: "Change audio option", apply: "Apply change", fields: ["Before", "After"]},
    "channel-volume-offset": {verb: "Change volume offset", apply: "Apply change", fields: ["Before", "After"]},
    "channel-alert-tone": {verb: "Change alert tone", apply: "Apply change", fields: ["Before", "After"]},
    "channel-alert-volume": {verb: "Change alert volume", apply: "Apply change", fields: ["Before", "After"]},
    "channel-alert-color": {verb: "Change alert color", apply: "Apply change", fields: ["Before", "After"]},
    "channel-alert-pattern": {verb: "Change alert pattern", apply: "Apply change", fields: ["Before", "After"]},
    "channel-service-type": {verb: "Change service type", apply: "Apply change", fields: ["Before", "After"]},
    "channel-number-tag": {verb: "Change number tag", apply: "Apply change", fields: ["Before", "After"]},
    "channel-tdma-slot": {verb: "Change TDMA slot", apply: "Apply change", fields: ["Before", "After"]},
    delete: {verb: "Remove", apply: "Remove from draft", fields: ["Removed channel"]},
  });
  const REVIEW_BLOCKER_LABELS = new Map([
    ["comparison_ambiguity", "The editor could not match Favorites files for comparison."],
    ["intended_missing_entry", "The Favorites catalog refers to a missing list file."],
    ["intended_ambiguous_entry", "A list in the Favorites catalog matches more than one file."],
    ["intended_duplicate_catalog_filename", "The Favorites catalog lists the same file more than once."],
    ["intended_duplicate_document_filename", "More than one Favorites file has the same name."],
    ["intended_schema_error", "A source file has invalid Favorites data."],
  ]);
  const REVIEW_SCHEMA_ERROR_LABELS = new Map([
    ["missing_required_metadata", "A source file is missing required Favorites metadata."],
    ["invalid_target_model", "A source file has an unsupported Favorites model identifier."],
    ["invalid_format_version", "A source file has an invalid Favorites format version."],
    ["too_few_fields", "A Favorites record is missing required fields."],
    ["invalid_name_tag", "A Favorites name exceeds 64 characters or contains unsupported characters."],
  ]);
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
  const NODE_WITH_LIST_FILE_KEYS = Object.freeze([...NODE_KEYS, "list_file"].sort());
  const DRAFT_NODE_KEYS = Object.freeze([
    "can_create_channel", "can_receive_channel_copy", "can_supply_channel_copy",
    "channel_alert_color", "channel_alert_pattern", "channel_alert_tone", "channel_alert_volume",
    "channel_attenuation", "channel_audio_option", "channel_avoid",
    "channel_delay", "channel_modulation", "channel_number_tag", "channel_priority", "channel_qualifier",
    "channel_saved_settings", "channel_service_type", "channel_tdma_slot",
    "channel_value", "channel_volume_offset",
  ]);
  const SAVED_CHANNEL_FIELDS = Object.freeze(["Service type ID", "Alert color", "Alert pattern"]);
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
  const signIn = document.querySelector("#favorites-sign-in");
  const count = document.querySelector("#favorites-profile-count");
  const sourceState = document.querySelector("#favorites-source-state");
  const selectionState = document.querySelector("#favorites-selection-state");
  const selectionMessage = document.querySelector("#favorites-selection-message");
  const selectedName = document.querySelector("#favorites-selected-name");
  const selectedRevision = document.querySelector("#favorites-selected-revision");
  const revisionHistory = document.querySelector("#favorites-revision-history");
  const historyForm = document.querySelector("#favorites-history-form");
  const historyRevision = document.querySelector("#favorites-history-revision");
  const historyRange = document.querySelector("#favorites-history-range");
  const historyCurrent = document.querySelector("#favorites-history-current");
  const savedMetric = document.querySelector("#favorites-metric-saved");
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
  let historySelection = null;
  let selectionGeneration = 0;
  let pendingSelection = null;
  let previewTask = null;
  let hierarchyPreview = null;
  const editing = document.body?.dataset.profileEditing === "true";
  const edit = editing ? Object.fromEntries([
    "edit-tools", "open-draft", "undo-draft", "reload-draft", "edit-status",
    "export-tools", "export-revision", "export-status",
    "usb-transfer-tools", "usb-transfer", "usb-transfer-pair", "usb-transfer-status",
    "import-tools", "import-form", "import-files", "import-name", "import-model",
    "import-picker-help", "import-status",
    "ftp-import-tools", "ftp-import-form", "ftp-import-source", "ftp-import-name", "ftp-import-status",
    "ftp-compare-tools", "ftp-compare-source", "ftp-compare-revision", "ftp-compare-status",
    "entry-form", "edit-entry", "entry-name", "cancel-entry", "entry-operation",
    "entry-operation-field", "entry-name-field", "entry-apply", "review-state", "review-summary",
    "channel-value", "channel-value-field", "channel-value-label", "channel-value-help",
    "channel-avoid", "channel-avoid-field", "channel-attenuation", "channel-attenuation-field",
    "channel-delay", "channel-delay-field", "channel-delay-help", "channel-priority", "channel-priority-field",
    "channel-audio-option", "channel-audio-option-field",
    "channel-modulation", "channel-modulation-field",
    "channel-volume-offset", "channel-volume-offset-field", "channel-alert-tone", "channel-alert-tone-field",
    "channel-alert-volume", "channel-alert-volume-field", "channel-alert-color", "channel-alert-color-field",
    "channel-alert-pattern", "channel-alert-pattern-field",
    "channel-service-type", "channel-service-type-field", "channel-number-tag", "channel-number-tag-field",
    "channel-tdma-slot", "channel-tdma-slot-field",
    "copy-source", "copy-source-field",
    "new-channel-service-type", "new-channel-service-type-field",
    "review-help", "review-reasons", "review-draft", "save-draft", "save-status", "discard-draft",
  ].map(id => [id, document.getElementById(`favorites-${id}`)])) : null;
  let activeProfile = null;
  let downloadBusy = false;
  let importBusy = false;
  let ftpSource = null;
  let ftpSourceRequest = null;
  let ftpComparison = null;
  let draft = null;
  let serviceTypes = Object.freeze({});
  let entryNode = null;
  let savedChannelSettings = null;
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
        || Array.from(value.name).length > 80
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

  function validChannelValue(kind, value) {
    return typeof value === "string" && (kind === "conventional_channel"
      ? /^[0-9]{1,4}(?:\.[0-9]{1,6})?$/.test(value) && Number(value) > 0
      : kind === "trunk_channel"
        && /^(?:0|[1-9][0-9]{0,9})$/.test(value) && Number(value) <= 2147483647);
  }

  function validCreatedChannelValue(kind, value) {
    return validChannelValue(kind, value)
      && (kind !== "trunk_channel" || (Number(value) >= 1 && Number(value) <= 65534));
  }

  function validChannelCopy(kind, copy) {
    return copy !== null && typeof copy === "object"
      && Array.isArray(copy.source_parents)
      && copy.source_parents.every(parent => typeof parent === "string")
      && validChannelValue(kind, copy.channel_value)
      && Array.isArray(copy.inherited)
      && copy.inherited.length === (kind === "conventional_channel" ? 13 : 12)
      && copy.inherited.every(field => field !== null
        && typeof field.name === "string" && typeof field.value === "string");
  }

  function validChannelCreation(kind, creation) {
    return creation !== null && typeof creation === "object"
      && validCreatedChannelValue(kind, creation.channel_value)
      && Array.isArray(creation.settings)
      && creation.settings.length === (kind === "conventional_channel" ? 13 : 12)
      && creation.settings.every(field => field !== null
        && typeof field.name === "string" && typeof field.value === "string")
      && creation.settings.some(field =>
        field.name === "Service type ID" && Object.hasOwn(serviceTypes, field.value));
  }

  function validSavedChannelSettings(settings) {
    return settings !== null && typeof settings === "object" && !Array.isArray(settings)
      && exactKeys(settings, [...SAVED_CHANNEL_FIELDS].sort())
      && SAVED_CHANNEL_FIELDS.every((label) => typeof settings[label] === "string"
        && settings[label].length <= 64 && !/[^ -~]/.test(settings[label]));
  }

  function validChannelSetting(kind, operation, value, choices = serviceTypes) {
    if (operation === "channel-delay") {
      return CHANNEL_DELAY_VALUES.has(value) && (kind === "conventional_channel"
        || (kind === "trunk_channel" && !value.startsWith("-")));
    }
    if (operation === "channel-modulation") {
      return kind === "conventional_channel" && CHANNEL_MODULATION_VALUES.has(value);
    }
    if (operation === "channel-audio-option") {
      return kind === "conventional_channel" && Object.hasOwn(CHANNEL_AUDIO_OPTIONS, value);
    }
    if (operation === "channel-volume-offset") {
      return CHANNEL_KINDS.has(kind) && CHANNEL_VOLUME_OFFSET_VALUES.has(value);
    }
    if (operation === "channel-alert-tone") {
      return CHANNEL_KINDS.has(kind) && CHANNEL_ALERT_TONE_VALUES.has(value);
    }
    if (operation === "channel-alert-volume") {
      return CHANNEL_KINDS.has(kind) && CHANNEL_ALERT_VOLUME_VALUES.has(value);
    }
    if (operation === "channel-alert-color") {
      return CHANNEL_KINDS.has(kind) && CHANNEL_ALERT_COLOR_VALUES.has(value);
    }
    if (operation === "channel-alert-pattern") {
      return CHANNEL_KINDS.has(kind) && CHANNEL_ALERT_PATTERN_VALUES.has(value);
    }
    if (operation === "channel-number-tag") {
      return CHANNEL_KINDS.has(kind) && typeof value === "string" && /^(?:Off|[0-9]{1,3})$/.test(value);
    }
    if (operation === "channel-tdma-slot") {
      return kind === "trunk_channel" && ["Any", "1", "2"].includes(value);
    }
    if (operation === "channel-service-type") {
      return CHANNEL_KINDS.has(kind) && typeof value === "string" && Object.hasOwn(choices, value);
    }
    const supportedKind = operation === "channel-attenuation"
      ? kind === "conventional_channel" : CHANNEL_KINDS.has(kind);
    return supportedKind && (value === "Off" || value === "On");
  }

  function resetChannelSettings(node) {
    const talkgroup = node?.kind === "trunk_channel";
    const delay = edit["channel-delay"];
    for (const option of delay.options) {
      const unavailable = talkgroup && !validChannelSetting(node.kind, "channel-delay", option.value);
      option.disabled = unavailable;
      option.hidden = unavailable;
    }
    edit["channel-delay-help"].hidden = talkgroup;
    if (talkgroup) {
      delay.removeAttribute("aria-describedby");
    } else {
      delay.setAttribute("aria-describedby", "favorites-channel-delay-help");
    }
    for (const [operation, field] of Object.entries(CHANNEL_SETTING_FIELDS)) {
      edit[operation].value = node?.[field] ?? "";
    }
  }

  function operationAllowed(node, operation) {
    if (operation === "channel-value") return node?.channel_value !== undefined;
    if (operation === "create-channel") return node?.can_create_channel === true;
    if (Object.hasOwn(CHANNEL_SETTING_FIELDS, operation)) {
      return node?.[CHANNEL_SETTING_FIELDS[operation]] !== undefined;
    }
    if (operation === "copy-channel") {
      return node?.can_receive_channel_copy === true && edit["copy-source"].options.length > 1;
    }
    return node?.operations[operation] === true;
  }

  function validFavoritesListFile(value) {
    return typeof value === "string" && value.length <= 255
      && /^[^/\\:\u0000-\u001f\u007f]+\.hpd$/iu.test(value);
  }

  function decodeNode(value, editable = false, choices = serviceTypes) {
    const draftKeys = DRAFT_NODE_KEYS.filter(key => editable && value?.[key] !== undefined);
    const nodeKeys = value?.list_file === undefined ? NODE_KEYS : NODE_WITH_LIST_FILE_KEYS;
    const keys = draftKeys.length > 0 ? [...draftKeys, ...nodeKeys] : nodeKeys;
    if (value === null
        || typeof value !== "object"
        || Array.isArray(value)
        || !exactKeys(value, keys)
        || (draftKeys.some(key => key !== "can_create_channel") && value.child_count !== 0)
        || (value.can_create_channel !== undefined
          && (value.can_create_channel !== true || !DEPARTMENT_KINDS.has(value.kind)))
        || (value.can_receive_channel_copy !== undefined
          && (value.can_receive_channel_copy !== true || !DEPARTMENT_KINDS.has(value.kind)))
        || (value.can_supply_channel_copy !== undefined
          && (value.can_supply_channel_copy !== true || !CHANNEL_KINDS.has(value.kind)
            || value.channel_value === undefined || value.channel_avoid === undefined))
        || (value.channel_saved_settings !== undefined
          && (value.can_supply_channel_copy !== true
            || !validSavedChannelSettings(value.channel_saved_settings)))
        || (value.channel_value !== undefined && !validChannelValue(value.kind, value.channel_value))
        || (value.channel_qualifier !== undefined
          && (value.parent_node_id === null || !value.name
            || !validChannelQualifier(value.kind, value.channel_qualifier)))
        || Object.entries(CHANNEL_SETTING_FIELDS).some(([operation, field]) =>
          value[field] !== undefined && !validChannelSetting(value.kind, operation, value[field], choices))
        || !opaqueIdentifier(value.node_id)
        || (value.parent_node_id !== null && !opaqueIdentifier(value.parent_node_id))
        || !NODE_KINDS.has(value.kind)
        || (value.list_file !== undefined && (value.kind !== "favorites_list"
          || value.parent_node_id !== null || !validFavoritesListFile(value.list_file)))
        || (value.name !== null
          && (typeof value.name !== "string" || value.name.length > 1024))
        || !nonnegativeInteger(value.child_count)
        || value.operations === null
        || typeof value.operations !== "object"
        || Array.isArray(value.operations)
        || Object.keys(value.operations).sort().join("\u0000")
          !== "delete\u0000duplicate\u0000rename"
        || typeof value.operations.rename !== "boolean"
        || typeof value.operations.duplicate !== "boolean"
        || typeof value.operations.delete !== "boolean"
        || (!editable && value.operations.rename)
        || ((value.operations.duplicate || value.operations.delete)
          && (!editable || value.child_count !== 0 || !CHANNEL_KINDS.has(value.kind)))) {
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

  function hierarchyPosition(node, byId) {
    let depth = 0;
    let parent = node.parent_node_id;
    let listFile = node.list_file;
    const visited = new Set([node.node_id]);
    while (parent !== null) {
      if (visited.has(parent)) throw new Error("cyclic preview hierarchy");
      visited.add(parent);
      const parentNode = byId.get(parent);
      if (parentNode === undefined) throw new Error("orphan preview hierarchy");
      if (parentNode.list_file !== undefined) listFile = parentNode.list_file;
      parent = parentNode.parent_node_id;
      depth += 1;
    }
    return {depth: Math.min(depth, 3), listFile};
  }

  function sameNameSiblingOccurrences(nodes, kinds) {
    const groups = new Map();
    const occurrences = new Map();
    for (const node of nodes) {
      if (!node.name || !kinds.has(node.kind)) continue;
      const key = JSON.stringify([node.parent_node_id, node.name]);
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(node.node_id);
    }
    for (const group of groups.values()) {
      if (group.length < 2) continue;
      group.forEach((id, index) => occurrences.set(id, [index + 1, group.length]));
    }
    return occurrences;
  }

  function occurrenceLabel(label, occurrence) {
    return occurrence === undefined ? label : `${label} (${occurrence[0]} of ${occurrence[1]} with this name)`;
  }

  function validOccurrence(value) {
    return Array.isArray(value) && value.length === 2
      && value.every(positiveInteger) && value[1] > 1 && value[0] <= value[1];
  }

  function validChannelQualifier(kind, qualifier) {
    if (!CHANNEL_KINDS.has(kind) || !Array.isArray(qualifier) || qualifier.length !== 2) {
      return false;
    }
    const [type, value] = qualifier;
    if (type === "tuning") return validChannelValue(kind, value);
    if (type === "number-tag") return validChannelSetting(kind, "channel-number-tag", value);
    return type === "occurrence" && validOccurrence(value);
  }

  function channelLabel(label, kind, qualifier) {
    if (qualifier === undefined) return label;
    const [type, value] = qualifier;
    if (type === "occurrence") return occurrenceLabel(label, value);
    const detail = type === "number-tag" ? `Number tag ${value}`
      : kind === "conventional_channel" ? `${value} MHz` : `TGID ${value}`;
    return `${label} (${detail})`;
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
    const donorsBySystem = new Map();
    for (const node of nodes) {
      if (!node.can_supply_channel_copy) continue;
      const department = byId.get(node.parent_node_id);
      const systemId = department?.parent_node_id;
      if (!systemId) continue;
      if (!donorsBySystem.has(systemId)) donorsBySystem.set(systemId, []);
      donorsBySystem.get(systemId).push(node);
    }
    const departmentOccurrences = sameNameSiblingOccurrences(nodes, DEPARTMENT_KINDS);
    const systemOccurrences = sameNameSiblingOccurrences(nodes, SYSTEM_KINDS);
    const browseChannelOccurrences = draft === null
      ? sameNameSiblingOccurrences(nodes, CHANNEL_KINDS) : new Map();
    const collapsed = new Set();
    const content = document.createDocumentFragment();
    const rows = nodes.map((node) => {
      const item = document.createElement("li");
      item.dataset.previewNode = "true";
      const {depth, listFile} = hierarchyPosition(node, byId);
      item.dataset.depth = String(depth);
      const nameLabel = occurrenceLabel(
        node.name ?? node.kind.replaceAll("_", " "),
        departmentOccurrences.get(node.node_id) ?? systemOccurrences.get(node.node_id)
          ?? browseChannelOccurrences.get(node.node_id),
      );
      const label = listFile && (node.kind === "favorites_list" || node.can_create_channel)
        ? `${nameLabel} (${listFile})` : channelLabel(nameLabel, node.kind, node.channel_qualifier);
      const name = document.createElement("span");
      appendHierarchyLabel(name, label, "•");
      item.append(name);

      let disclosure = null;
      let caret = null;
      let editButton = null;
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
        const button = document.createElement("button");
        const copySources = node.can_receive_channel_copy
          ? donorsBySystem.get(node.parent_node_id) ?? [] : [];
        const hasEntryOperations = node.operations.duplicate || node.operations.delete
          || copySources.length > 0 || node.can_create_channel;
        const action = hasEntryOperations ? "Edit" : "Rename";
        button.type = "button";
        button.className = "edit-entry";
        button.disabled = draftBusy || draftUncertain;
        button.textContent = action;
        const parent = byId.get(node.parent_node_id);
        const system = DEPARTMENT_KINDS.has(node.kind) ? parent
          : CHANNEL_KINDS.has(node.kind) ? byId.get(parent?.parent_node_id) : undefined;
        const systemOccurrence = systemOccurrences.get(system?.node_id);
        const entryLabel = systemOccurrence === undefined
          ? label : `${label} — ${occurrenceLabel(system.name, systemOccurrence)}`;
        button.setAttribute("aria-label", `${action} ${entryLabel}`);
        button.addEventListener("click", () => {
          if (draftBusy || draftUncertain) return;
          entryNode = node;
          savedChannelSettings?.remove();
          savedChannelSettings = null;
          const saved = node.channel_saved_settings;
          if (saved !== undefined) {
            savedChannelSettings = renderSettingsDisclosure("Saved channel settings",
              SAVED_CHANNEL_FIELDS.map(name => ({name, value: saved[name]})));
            savedChannelSettings.className = "saved-channel-settings";
            edit["entry-apply"].before(savedChannelSettings);
          }
          edit["edit-entry"].textContent = entryLabel;
          const copying = copySources.length > 0;
          const creating = !copying && node.can_create_channel;
          edit["entry-operation"].value = copying ? "copy-channel" : creating ? "create-channel" : "rename";
          edit["entry-name"].value = copying || creating ? "" : node.name ?? "";
          edit["new-channel-service-type"].value = "";
          const options = document.createDocumentFragment();
          options.append(new Option("Choose a source channel", ""));
          for (const source of copySources) {
            const department = byId.get(source.parent_node_id)?.name || "Unnamed department";
            const qualifier = source.channel_qualifier;
            const sourceName = channelLabel(source.name || "Unnamed channel", source.kind,
              qualifier?.[0] === "tuning" ? undefined : qualifier);
            const value = source.kind === "conventional_channel"
              ? `${source.channel_value} MHz` : source.channel_value;
            options.append(new Option(`${sourceName} · ${value} · ${department}`, source.node_id));
          }
          edit["copy-source"].replaceChildren(options);
          edit["channel-value"].value = node.channel_value ?? "";
          resetChannelSettings(node);
          syncDraftControls();
          if (copying) {
            edit["copy-source"].focus();
          } else if (hasEntryOperations) {
            edit["entry-operation"].focus();
          } else {
            edit["entry-name"].focus();
            edit["entry-name"].select();
          }
        });
        editButton = button;
        item.append(button);
      }
      content.append(item);
      return {node, item, name, disclosure, caret, editButton, searchableName: label.toLowerCase()};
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

  function configureRevisionHistory(profile, revision = null) {
    if (savedMetric !== null) savedMetric.hidden = true;
    if (revision === null) delete root.dataset.revisionView;
    else root.dataset.revisionView = "history";
    if (revisionHistory === null) return;
    revisionHistory.hidden = profile === null || profile.revision < 2;
    if (revisionHistory.hidden) return;
    historyRevision.max = String(profile.revision - 1);
    historyRevision.value = String(revision ?? profile.revision - 1);
    historyCurrent.hidden = revision === null;
    text(historyRange, profile.revision === 2
      ? "Revision 1 is available."
      : `Earlier revisions 1–${profile.revision - 1} are available.`);
  }

  function renderSelection(profile, historyRevision) {
    const historical = historyRevision !== null;
    const revision = historyRevision ?? profile.revision;
    configureRevisionHistory(profile, historyRevision);
    activeProfile = null;
    if (edit !== null) {
      if (!downloadBusy) text(edit["export-status"], "");
      text(edit["usb-transfer-status"], "");
    }
    syncDraftControls();
    root.dataset.workspaceState = "preview-loading";
    text(sourceState, "");
    status(selectionState, "foundation", "Opening preview");
    text(selectedName, profile.name);
    text(selectedRevision, `Revision ${revision}`);
    text(metrics.compatibility, profile.compatibility.toUpperCase());
    text(metrics.documents, historical ? "—" : String(profile.document_count));
    text(metrics.revision, `${revision} of ${profile.revision_count}`);
    text(metrics.storage, historical ? "—" : formatBytes(profile.snapshot_bytes));
    text(selectionMessage, historical
      ? `Opening saved revision ${revision}.`
      : "Opening the current saved revision.");
    resetHierarchy("Loading path-free hierarchy…");
  }

  function renderPreview(profile, preview, nodes, latestRevision = null) {
    const historical = latestRevision !== null;
    root.dataset.workspaceState = "preview-ready";
    status(selectionState, "clean", historical ? "Earlier revision" : "Preview ready");
    text(selectedName, profile.name);
    text(selectedRevision, `Revision ${preview.source_revision}`);
    text(metrics.compatibility, profile.compatibility.toUpperCase());
    text(metrics.documents, String(preview.document_count));
    text(metrics.revision, `${preview.source_revision} of ${latestRevision ?? profile.revision_count}`);
    text(metrics.storage, formatBytes(preview.snapshot_bytes));
    if (historical && savedMetric !== null) {
      savedMetric.hidden = false;
      text(savedMetric.querySelector("dd"), new Date(profile.updated_at_ns / 1_000_000).toLocaleString());
    }
    text(
      sourceState,
      historical
        ? `${nodes.length} hierarchy entries in this revision.`
        : `${preview.record_count} path-free records are available in this read-only preview.`,
    );
    text(
      selectionMessage,
      historical
        ? "You are viewing a saved earlier revision. Return to the current revision to edit."
        : editing
        ? "Select Edit profile to make changes and save a new profile revision."
        : "Exact revision loaded. This profile is available for preview.",
    );
    renderHierarchy(nodes);
    activeProfile = profile;
    syncDraftControls();
  }

  function renderEmpty(hasProfiles) {
    configureRevisionHistory(null);
    activeProfile = null;
    syncDraftControls();
    root.dataset.workspaceState = hasProfiles ? "profiles-no-match" : "profiles-empty";
    status(selectionState, "unavailable", hasProfiles ? "No matches" : "No profiles");
    selectionGeneration += 1;
    pendingSelection = null;
    selectedProfileId = null;
    historySelection = null;
    text(selectedName, "No saved profile selected");
    text(selectedRevision, "Revision —");
    Object.values(metrics).forEach((element) => text(element, "—"));
    text(sourceState, hasProfiles
      ? "No saved profiles match this scanner model."
      : "No saved profiles are available on this server.");
    text(selectionMessage, hasProfiles
      ? "Choose a different scanner model or show all profiles."
      : editing ? "Import Favorites to create a profile." : "No Favorites profiles to preview.");
    resetHierarchy("No hierarchy available");
  }

  function renderFailure(loginRequired = false) {
    configureRevisionHistory(null);
    activeProfile = null;
    syncDraftControls();
    root.dataset.workspaceState = loginRequired ? "profiles-login-required" : "profiles-unavailable";
    status(selectionState, "unavailable", loginRequired ? "Sign in required" : "Unavailable");
    status(count, "unavailable", "—");
    text(sourceState, loginRequired ? "Sign in to view saved profiles." : "Saved profiles are unavailable.");
    text(selectionMessage, loginRequired
      ? "After signing in, reopen this page."
      : "Select Refresh profiles to try again.");
    if (signIn !== null) signIn.hidden = !loginRequired;
    resetHierarchy("Hierarchy unavailable");
    if (picker instanceof HTMLSelectElement) {
      picker.replaceChildren();
      const option = document.createElement("option");
      option.textContent = "Profiles unavailable";
      picker.append(option);
      picker.disabled = true;
    }
  }

  function requireProfileSignIn({restoreHistoryFocus = false} = {}) {
    const focused = document.activeElement;
    const restoreFocus = restoreHistoryFocus && focused && focused !== document.body
      && revisionHistory?.contains(focused);
    ftpSourceRequest?.abort();
    ftpSourceRequest = null;
    ftpSource = null;
    edit?.["ftp-import-source"].replaceChildren();
    profiles = Object.freeze([]);
    visibleProfiles = [];
    if (compatibilityFilter instanceof HTMLSelectElement) compatibilityFilter.disabled = true;
    text(selectedName, "Profile summary");
    text(selectedRevision, "Revision —");
    Object.values(metrics).forEach((element) => text(element, "—"));
    renderFailure(true);
    if (restoreFocus && document.hasFocus()) signIn?.focus();
  }

  function renderPreviewFailure(profile, revision) {
    activeProfile = null;
    syncDraftControls();
    root.dataset.workspaceState = "preview-unavailable";
    status(selectionState, "unavailable", "Preview unavailable");
    text(selectedName, profile.name);
    text(selectedRevision, `Revision ${revision ?? profile.revision}`);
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

  async function openPreview(profile, generation, savedRevision) {
    const historical = savedRevision !== null;
    try {
      const response = await fetch(historical ? `${PREVIEW_ENDPOINT}/history` : PREVIEW_ENDPOINT, {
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
          profile_revision: savedRevision ?? profile.revision,
        }),
      });
      if (generation !== selectionGeneration) return;
      if (response.status === 401) {
        requireProfileSignIn({restoreHistoryFocus: true});
        return;
      }
      if (response.status !== 201) throw new Error("preview request failed");
      const data = await response.json();
      let displayedProfile = profile;
      let summary;
      if (historical) {
        if (data === null || typeof data !== "object"
            || !exactKeys(data, ["preview", "profile", "protocol", "version"])
            || data.protocol !== PREVIEW_PROTOCOL || data.version !== 1) {
          throw new Error("invalid history response envelope");
        }
        displayedProfile = decodeProfile(data.profile);
        if (displayedProfile.profile_id !== profile.profile_id
            || displayedProfile.revision !== savedRevision) {
          throw new Error("unexpected saved revision");
        }
        summary = data.preview;
      } else {
        summary = decodeEnvelope(data, "preview", PREVIEW_PROTOCOL);
      }
      const preview = decodePreview(summary, displayedProfile);
      if (generation !== selectionGeneration) return;
      const nodesResponse = await fetch(
        `${PREVIEW_ENDPOINT}/${preview.workspace_id}/revisions/${preview.revision}/nodes`,
        {
          cache: "no-store",
          credentials: "same-origin",
          headers: {Accept: "application/json"},
        },
      );
      if (generation !== selectionGeneration) return;
      if (nodesResponse.status === 401) {
        requireProfileSignIn({restoreHistoryFocus: true});
        return;
      }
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
      if (generation === selectionGeneration) {
        renderPreview(displayedProfile, preview, nodes, historical ? profile.revision : null);
      }
    } catch {
      if (generation === selectionGeneration) renderPreviewFailure(profile, savedRevision);
    }
  }

  async function openPendingPreviews() {
    // Each creation replaces the owner's previous preview on the server.
    try {
      while (pendingSelection !== null) {
        const {profile, generation, savedRevision} = pendingSelection;
        pendingSelection = null;
        await openPreview(profile, generation, savedRevision);
      }
    } finally {
      previewTask = null;
    }
  }

  function selectProfile(profile, savedRevision = null) {
    selectedProfileId = profile.profile_id;
    historySelection = savedRevision === null ? null : {
      profileId: profile.profile_id, revision: savedRevision,
    };
    selectionGeneration += 1;
    pendingSelection = {profile, generation: selectionGeneration, savedRevision};
    renderSelection(profile, savedRevision);
    previewTask ??= openPendingPreviews();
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
      const savedRevision = historySelection?.profileId === profile.profile_id
        && historySelection.revision < profile.revision ? historySelection.revision : null;
      selectProfile(profile, savedRevision);
    }
  }

  async function loadProfiles() {
    if (profilesLoading || draft !== null || draftBusy) return false;
    activeProfile = null;
    configureRevisionHistory(null);
    profilesLoading = true;
    syncDraftControls();
    selectionGeneration += 1;
    pendingSelection = null;
    profiles = Object.freeze([]);
    visibleProfiles = [];
    if (signIn !== null) signIn.hidden = true;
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
      if (response.status === 401) {
        requireProfileSignIn();
        return false;
      }
      if (!response.ok) throw new Error("profile request failed");
      const values = decodeEnvelope(await response.json(), "profiles", PROFILE_PROTOCOL);
      if (!Array.isArray(values) || values.length > MAX_PROFILES) {
        throw new Error("invalid profile response");
      }
      profiles = Object.freeze(values.map(decodeProfile));
      renderProfiles({refreshPreview: true});
      return true;
    } catch {
      renderFailure();
      return false;
    } finally {
      profilesLoading = false;
      refresh?.setAttribute("aria-disabled", "false");
      syncDraftControls();
    }
  }

  function appendReviewField(list, label, value) {
    const key = document.createElement("dt");
    const name = document.createElement("dd");
    key.textContent = label;
    name.textContent = value;
    list.append(key, name);
  }

  function renderSettingsDisclosure(heading, settings) {
    const details = document.createElement("details");
    const label = document.createElement("summary");
    const list = document.createElement("dl");
    label.textContent = heading;
    for (const {name, value} of settings) appendReviewField(list, name, value || "—");
    details.append(label, list);
    return details;
  }

  function renderReviewReasons() {
    const list = edit["review-reasons"];
    const reasons = new Set();
    if (review?.blocked && Array.isArray(review.blockers)) {
      const schemaErrors = Array.isArray(review.diagnostics)
        ? review.diagnostics.filter(diagnostic => diagnostic?.severity === "error")
        : [];
      for (const blocker of review.blockers) {
        const reason = REVIEW_BLOCKER_LABELS.get(blocker);
        if (reason === undefined) continue;
        if (blocker === "intended_schema_error" && schemaErrors.length > 0) {
          for (const error of schemaErrors) {
            reasons.add(REVIEW_SCHEMA_ERROR_LABELS.get(error.rule) ?? reason);
          }
        } else {
          reasons.add(reason);
        }
      }
    }
    list.hidden = reasons.size === 0;
    const current = Array.from(list.children, item => item.textContent);
    if (current.join("\n") === [...reasons].join("\n")) return;
    list.replaceChildren(...Array.from(reasons, reason => {
      const item = document.createElement("li");
      item.textContent = reason;
      return item;
    }));
  }

  function renderEditReview() {
    const summary = edit["review-summary"];
    summary.hidden = review === null;
    summary.replaceChildren(...(review?.edits ?? []).map((change) => {
      const row = document.createElement("li");
      const location = document.createElement("p");
      const tuning = change.operation === "channel-value";
      const frequency = change.kind === "conventional_channel";
      const {verb, fields} = DRAFT_OPERATIONS[change.operation];
      const copy = change.channel_copy;
      const creation = change.channel_creation;
      const action = tuning ? (frequency ? "Change frequency" : "Change talkgroup ID")
        : creation && !frequency ? "Add P25 talkgroup" : verb;
      const entry = change.entry ?? change.kind.replaceAll("_", " ");
      const hierarchy = [...change.parents];
      if (change.destination_list_file !== undefined) {
        hierarchy[0] += ` (${change.destination_list_file})`;
      }
      if (change.system_occurrence !== undefined) {
        const system = hierarchy.length - 2;
        hierarchy[system] = occurrenceLabel(hierarchy[system], change.system_occurrence);
      }
      if (change.department_occurrence !== undefined) {
        const department = hierarchy.length - 1;
        hierarchy[department] = occurrenceLabel(hierarchy[department], change.department_occurrence);
      }
      if (!copy && !creation) hierarchy.push(channelLabel(entry, change.kind, change.channel_qualifier));
      location.textContent = `${action} · ${hierarchy.join(" › ")}`;
      const names = document.createElement("dl");
      const source = change.before ?? "Unnamed";
      if (copy) {
        const sourceHierarchy = [...copy.source_parents, source];
        if (change.destination_list_file !== undefined) {
          // Copy is restricted to another department in the same source system.
          sourceHierarchy[0] += ` (${change.destination_list_file})`;
        }
        appendReviewField(names, "Source", sourceHierarchy.join(" › "));
        appendReviewField(names, "New name", change.after);
        appendReviewField(names, frequency ? "Frequency" : "Talkgroup ID",
          frequency ? `${copy.channel_value} MHz` : copy.channel_value);
        row.append(location, names, renderSettingsDisclosure("Inherited settings", copy.inherited));
      } else if (creation) {
        const serviceType = creation.settings.find(field => field.name === "Service type ID");
        const preset = creation.settings.filter(field => field !== serviceType).map(field =>
          field.name === "Audio option" && field.value === "" ? {...field, value: "All"} : field);
        appendReviewField(names, "New name", change.after);
        appendReviewField(names, frequency ? "Frequency" : "Talkgroup ID",
          frequency ? `${creation.channel_value} MHz` : creation.channel_value);
        appendReviewField(names, "Service type", `${serviceTypes[serviceType.value]} (ID ${serviceType.value})`);
        const settings = renderSettingsDisclosure("Editor preset settings", preset);
        settings.open = true;
        row.append(location, names, settings);
      } else {
        for (const [index, value] of [source, change.after].entries()) {
          if (value === null) continue;
          let display = value;
          if (change.operation === "channel-delay") {
            const duration = value === "1" ? "second" : "seconds";
            display = value.startsWith("-")
              ? `−${value.slice(1)} seconds (forced resume)` : `${value} ${duration}`;
          } else if (change.operation === "channel-audio-option") {
            display = CHANNEL_AUDIO_OPTIONS[value];
          } else if (change.operation === "channel-volume-offset" && Number(value) > 0) {
            display = `+${value}`;
          } else if (change.operation === "channel-alert-tone" && value !== "Off") {
            display = `Alert ${value}`;
          } else if (change.operation === "channel-service-type") {
            display = `${serviceTypes[value]} (ID ${value})`;
          } else if (change.operation === "channel-tdma-slot" && value !== "Any") {
            display = `Slot ${value}`;
          } else if (tuning && frequency) {
            display = `${value} MHz`;
          }
          appendReviewField(names, fields[index], display);
        }
        row.append(location, names);
      }
      return row;
    }));
  }

  function canCompareFtpRevision() {
    return ftpSource !== null && activeProfile !== null
      && ["sds200", "shared"].includes(activeProfile.compatibility)
      && draft === null && !draftBusy && !profilesLoading;
  }

  function syncFtpComparison() {
    const available = canCompareFtpRevision();
    if (ftpComparison !== null && (!available || ftpComparison.profile !== activeProfile
        || ftpComparison.source !== ftpSource)) {
      ftpComparison.controller.abort();
      ftpComparison = null;
      text(edit["ftp-compare-status"], "");
    }
    edit["ftp-compare-tools"].hidden = !available;
    edit["ftp-compare-revision"].disabled = !available || importBusy || Boolean(ftpComparison?.pending);
    text(edit["ftp-compare-source"], available
      ? `Read-only comparison of the displayed revision with ${ftpSource}.` : "");
  }

  function usbTransferAvailable() {
    return activeProfile?.compatibility === "sds100"
      && activeProfile.revision > 1
      && root.dataset.revisionView !== "history";
  }

  function syncDraftControls() {
    if (edit === null) return;
    const hasDraft = draft !== null;
    const locked = draftBusy || hasDraft;
    for (const {editButton} of hierarchyPreview?.rows ?? []) {
      if (editButton !== null) editButton.disabled = draftBusy || draftUncertain;
    }
    if (historyForm !== null) {
      historyRevision.disabled = locked;
      historyForm.querySelector("button").disabled = locked;
      historyCurrent.disabled = locked;
    }
    edit["edit-tools"].hidden = false;
    edit["open-draft"].hidden = hasDraft;
    edit["open-draft"].disabled = locked || importBusy || activeProfile === null
      || root.dataset.revisionView === "history";
    edit["export-tools"].hidden = activeProfile === null || hasDraft;
    edit["export-revision"].disabled = downloadBusy || locked || activeProfile === null;
    const transferAvailable = usbTransferAvailable();
    edit["usb-transfer-tools"].hidden = !transferAvailable;
    edit["usb-transfer"].disabled = !transferAvailable || downloadBusy || locked
      || importBusy || profilesLoading;
    text(edit["usb-transfer-pair"], transferAvailable
      ? `Revision ${activeProfile.revision - 1} to current revision ${activeProfile.revision}.`
      : "");
    edit["import-tools"].hidden = hasDraft;
    for (const element of edit["import-form"].elements) {
      element.disabled = locked || importBusy || profilesLoading;
    }
    syncFtpComparison();
    edit["ftp-import-tools"].hidden = hasDraft || ftpSource === null;
    for (const element of edit["ftp-import-form"].elements) {
      element.disabled = locked || importBusy || profilesLoading || ftpSourceRequest !== null
        || ftpSource === null || Boolean(ftpComparison?.pending);
    }
    edit["undo-draft"].hidden = !draft?.undo_count;
    edit["undo-draft"].disabled = draftBusy || draftUncertain;
    edit["reload-draft"].hidden = !hasDraft || !draftUncertain;
    edit["reload-draft"].disabled = draftBusy;
    edit["entry-form"].hidden = entryNode === null || draftUncertain;
    if (edit["entry-form"].hidden) {
      savedChannelSettings?.remove();
      savedChannelSettings = null;
    }
    for (const element of edit["entry-form"].elements) element.disabled = draftBusy;
    const operation = edit["entry-operation"];
    const entryOperations = entryNode?.operations.duplicate || entryNode?.operations.delete
      || operationAllowed(entryNode, "copy-channel") || operationAllowed(entryNode, "create-channel");
    edit["entry-operation-field"].hidden = !entryOperations;
    operation.disabled = draftBusy || !entryOperations;
    for (const option of operation.options) {
      const optional = ["channel-value", "copy-channel", "create-channel"].includes(option.value)
        || Object.hasOwn(CHANNEL_SETTING_FIELDS, option.value);
      if (optional) option.hidden = !operationAllowed(entryNode, option.value);
      option.disabled = entryNode !== null && !operationAllowed(entryNode, option.value);
      if (option.value === "channel-value") {
        const frequency = entryNode?.kind === "conventional_channel";
        option.textContent = frequency ? "Change frequency" : "Change talkgroup ID";
      }
      if (option.value === "create-channel") {
        option.textContent = entryNode?.kind === "trunk_department"
          ? "Add P25 talkgroup" : "Add conventional channel";
      }
    }
    const tuning = operation.value === "channel-value";
    const settingField = CHANNEL_SETTING_FIELDS[operation.value];
    const copying = operation.value === "copy-channel";
    const creating = operation.value === "create-channel";
    const naming = operation.value === "rename" || operation.value === "duplicate" || copying || creating;
    const frequency = entryNode?.kind === "conventional_channel"
      || entryNode?.kind === "conventional_department";
    const source = hierarchyPreview?.byId.get(edit["copy-source"].value);
    const channelValue = edit["channel-value"];
    edit["entry-name-field"].hidden = !naming;
    edit["entry-name"].disabled = draftBusy || !naming;
    edit["copy-source-field"].hidden = !copying;
    edit["copy-source"].disabled = draftBusy || !copying;
    edit["new-channel-service-type-field"].hidden = !creating;
    edit["new-channel-service-type"].disabled = draftBusy || !creating;
    edit["channel-value-field"].hidden = !tuning && !copying && !creating;
    channelValue.disabled = draftBusy || (!tuning && !copying && !creating);
    channelValue.required = tuning || creating;
    channelValue.placeholder = copying ? source?.channel_value ?? "" : "";
    for (const settingOperation of Object.keys(CHANNEL_SETTING_FIELDS)) {
      const selected = operation.value === settingOperation;
      edit[`${settingOperation}-field`].hidden = !selected;
      edit[settingOperation].disabled = draftBusy || !selected;
    }
    channelValue.inputMode = frequency ? "decimal" : "numeric";
    channelValue.pattern = frequency ? "(?=[0-9.]*[1-9])[0-9]{1,4}(\\.[0-9]{1,6})?"
      : creating ? "[1-9][0-9]{0,4}" : "(0|[1-9][0-9]{0,9})";
    text(edit["channel-value-label"], frequency ? "Frequency (MHz)" : "Talkgroup ID");
    const formatHelp = frequency ? "Enter a frequency greater than zero in MHz, with up to six decimal places."
      : creating ? "Enter a decimal P25 talkgroup ID from 1 through 65534."
        : "Enter a decimal talkgroup ID from 0 through 2147483647.";
    text(edit["channel-value-help"], copying
      ? `${formatHelp} Leave blank to keep the source value.` : formatHelp);
    edit["entry-apply"].textContent = DRAFT_OPERATIONS[operation.value].apply;
    edit["entry-apply"].disabled = draftBusy
      || (settingField !== undefined && edit[operation.value].value === entryNode?.[settingField])
      || (copying && source === undefined)
      || (creating && !Object.hasOwn(serviceTypes, edit["new-channel-service-type"].value));
    edit["review-draft"].hidden = !hasDraft || review?.confirmation_token != null;
    edit["review-draft"].disabled = draftBusy || draftUncertain || !draft?.dirty
      || entryNode !== null;
    edit["save-draft"].hidden = review?.confirmation_token == null;
    edit["save-draft"].disabled = draftBusy || draftUncertain || entryNode !== null;
    edit["discard-draft"].hidden = !hasDraft;
    edit["discard-draft"].disabled = draftBusy || draftUncertain;
    renderEditReview();
    status(edit["review-state"], review?.blocked ? "unavailable" : "foundation",
      review === null ? "Not reviewed" : review.blocked ? "Blocked" : "Ready to save");
    text(edit["review-help"], review?.blocked
      ? "These changes could not be validated. Undo the last change or discard the draft."
      : "Saving adds a new server-side revision. Earlier revisions are kept.");
    renderReviewReasons();
    if (locked) {
      picker.disabled = compatibilityFilter.disabled = true;
      refresh.setAttribute("aria-disabled", "true");
    } else if (!profilesLoading && activeProfile !== null) {
      picker.disabled = compatibilityFilter.disabled = false;
      refresh.setAttribute("aria-disabled", String(importBusy));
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
      error.draftRevisionConflict = response.status === 409
        && response.headers?.get("X-SDSCTL-Favorites-Error") === "draft-revision-conflict";
      throw error;
    }
    return response.json();
  }

  function saveArchive(blob, filename) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function downloadRevision() {
    if (activeProfile === null || downloadBusy || draft !== null || draftBusy) return;
    const profile = activeProfile;
    const downloadGeneration = selectionGeneration;
    const downloadButton = edit["export-revision"];
    const restoreFocus = document.activeElement === downloadButton;
    const {profile_id, revision, compatibility, name} = profile;
    const archiveFilename = `favorites-${compatibility}-r${revision}.zip`;
    downloadBusy = true;
    syncDraftControls();
    text(edit["export-status"], `Preparing ${name}, revision ${revision}…`);
    try {
      const response = await fetch(EXPORT_ENDPOINT, {
        method: "POST",
        cache: "no-store",
        credentials: "same-origin",
        redirect: "error",
        headers: {
          Accept: "application/zip",
          "Content-Type": "application/json",
          "X-SDSCTL-Favorites-Preview": "1",
        },
        body: JSON.stringify({profile_id, profile_revision: revision}),
      });
      if (!response.ok) {
        const error = new Error((await response.json()).detail);
        error.status = response.status;
        throw error;
      }
      if (response.headers.get("Content-Type") !== "application/zip"
          || response.headers.get("Content-Disposition") !== `attachment; filename="${archiveFilename}"`) {
        throw new Error("The Favorites download response was invalid.");
      }
      const safeLabel = name.normalize("NFC")
        .replace(/[^\p{L}\p{M}\p{N}]+/gu, "-").replace(/^-/, "");
      const label = Array.from(safeLabel).slice(0, 20).join("").replace(/-$/, "") || "profile";
      saveArchive(await response.blob(), `favorites-${label}-${compatibility}-r${revision}-${profile_id}.zip`);
      text(edit["export-status"], `Download started for ${name}, revision ${revision}.`);
    } catch (error) {
      if (error.status === 401) {
        if (selectionGeneration !== downloadGeneration) {
          text(edit["export-status"], `Could not download ${name}, revision ${revision}.`);
          return;
        }
        requireProfileSignIn();
        signIn?.focus({preventScroll: true});
      }
      text(edit["export-status"], error.message || "The Favorites download failed.");
    } finally {
      downloadBusy = false;
      syncDraftControls();
      if (restoreFocus && selectionGeneration === downloadGeneration
          && activeProfile === profile && !downloadButton.disabled
          && document.hasFocus() && document.activeElement === document.body) {
        downloadButton.focus({preventScroll: true});
      }
    }
  }

  async function downloadUsbTransfer() {
    const button = edit["usb-transfer"];
    if (button.disabled || !usbTransferAvailable()) return;
    const message = edit["usb-transfer-status"];
    const crypto = globalThis.crypto?.subtle;
    if (!crypto) {
      text(message, "Open the editor over HTTPS in a browser that can verify the transfer ZIP.");
      return;
    }
    const profile = activeProfile;
    const generation = selectionGeneration;
    const current = () => selectionGeneration === generation && activeProfile === profile
      && draft === null && !draftBusy && !importBusy && !profilesLoading;
    const restoreFocus = document.activeElement === button;
    const {profile_id, revision: intended_revision} = profile;
    const baseline_revision = intended_revision - 1;
    const archiveName = `favorites-sds100-r${baseline_revision}-to-r${intended_revision}`;
    downloadBusy = true;
    syncDraftControls();
    text(message, "Preparing the SDS100 USB transfer…");
    try {
      const response = await fetch(USB_TRANSFER_ENDPOINT, {
        method: "POST",
        cache: "no-store",
        credentials: "same-origin",
        redirect: "error",
        headers: {
          Accept: "application/zip",
          "Content-Type": "application/json",
          "X-SDSCTL-Favorites-Preview": "1",
        },
        body: JSON.stringify({profile_id, baseline_revision, intended_revision}),
      });
      if (!current()) return;
      if (response.status === 401) {
        const focused = document.activeElement;
        requireProfileSignIn();
        if (restoreFocus && document.hasFocus() && (focused === button || focused === document.body)) {
          signIn?.focus({preventScroll: true});
        }
        return;
      }
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || "The SDS100 USB transfer failed.");
      }
      const expected = response.headers.get("X-SDSCTL-Favorites-Transfer-SHA256");
      if (!/^[0-9a-f]{64}$/.test(expected ?? "")
          || response.headers.get("Content-Type") !== "application/zip"
          || response.headers.get("Content-Disposition") !== `attachment; filename="${archiveName}.zip"`) {
        throw new Error("The SDS100 transfer response was invalid.");
      }
      const archive = await response.blob();
      if (!current()) return;
      const digest = await crypto.digest("SHA-256", await archive.arrayBuffer());
      if (!current()) return;
      const actual = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
      if (!archive.size || actual !== expected) {
        throw new Error("The SDS100 transfer ZIP is incomplete or damaged. Try the download again.");
      }
      saveArchive(archive, `${archiveName}-${profile_id}.zip`);
      text(message, "Transfer download started. Preview it against the target on this computer.");
    } catch (error) {
      if (current()) text(message, error.message || "The SDS100 USB transfer failed.");
    } finally {
      downloadBusy = false;
      syncDraftControls();
      if (restoreFocus && current() && !button.disabled
          && document.hasFocus() && document.activeElement === document.body) {
        button.focus({preventScroll: true});
      }
    }
  }

  function readImportFile(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result.slice(reader.result.indexOf(",") + 1));
      reader.onerror = () => reject(new Error("A selected Favorites file could not be read."));
      reader.readAsDataURL(file);
    });
  }

  async function showImportedProfile(profile, form, notice, {selectImported = true} = {}) {
    if (selectImported) {
      selectedProfileId = profile.profile_id;
      compatibilityFilter.value = "all";
    }
    form.reset();
    const imported = `Imported ${profile.name} as revision 1.`;
    text(notice, `${imported} Refreshing profiles…`);
    const refreshed = await loadProfiles();
    if (root.dataset.workspaceState === "profiles-login-required") {
      text(notice, `${imported} Sign in again to view it.`);
      return false;
    }
    const located = refreshed && profiles.some(({profile_id}) => profile_id === profile.profile_id);
    text(notice, located ? imported : `${imported} Refresh profiles to locate it.`);
    return located;
  }

  async function importProfile(event) {
    event.preventDefault();
    if (importBusy || profilesLoading || draft !== null || draftBusy) return;
    const files = Array.from(edit["import-files"].files).filter((file) =>
      (!file.webkitRelativePath || file.webkitRelativePath.split("/").length === 2)
      && (file.name === "f_list.cfg" || file.name.endsWith(".hpd")));
    const name = edit["import-name"].value.trim();
    const compatibility = edit["import-model"].value;
    if (!name || !COMPATIBILITY.has(compatibility)
        || !files.some((file) => file.name === "f_list.cfg")
        || files.length > MAX_IMPORT_FILES
        || files.reduce((total, file) => total + file.size, 0) > MAX_IMPORT_BYTES) {
      text(edit["import-status"], "Choose a catalog and its HPD files, up to 16 MiB, plus a name and scanner model.");
      return;
    }
    const submittedWithFocus = edit["import-form"].contains(document.activeElement);
    importBusy = true;
    syncDraftControls();
    text(edit["import-status"], "Creating the saved profile…");
    let focusStatus = false;
    let filesRead = false;
    try {
      const uploads = [];
      for (const file of files) {
        uploads.push({filename: file.name, content: await readImportFile(file)});
      }
      filesRead = true;
      const response = await fetch(IMPORT_ENDPOINT, {
        method: "POST",
        cache: "no-store",
        credentials: "same-origin",
        redirect: "error",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
          "X-SDSCTL-Favorites-Preview": "1",
        },
        body: JSON.stringify({name, compatibility, files: uploads}),
      });
      if (!response.ok) {
        focusStatus = response.status === 422;
        text(edit["import-status"], (await response.json()).detail || "The Favorites copy was rejected.");
        return;
      }
      const profile = decodeProfile(await response.json());
      if (profile.compatibility !== compatibility || profile.revision !== 1) {
        throw new Error("Unexpected imported profile");
      }
      const located = await showImportedProfile(profile, edit["import-form"], edit["import-status"]);
      focusStatus = !located;
    } catch {
      focusStatus = true;
      text(edit["import-status"], filesRead
        ? "Could not confirm the import. Refresh profiles before retrying."
        : "A selected Favorites file could not be read. Choose the folder again and retry.");
    } finally {
      importBusy = false;
      syncDraftControls();
      if (focusStatus && submittedWithFocus
          && document.hasFocus() && document.activeElement === document.body) {
        const target = root.dataset.workspaceState === "profiles-login-required"
          ? signIn : edit["import-status"];
        target?.focus({preventScroll: true});
        target?.scrollIntoView({block: "center"});
      }
    }
  }

  async function loadFtpSource() {
    if (ftpSourceRequest !== null || importBusy || draft !== null || draftBusy) return;
    const controller = new AbortController();
    ftpSourceRequest = controller;
    ftpSource = null;
    const picker = edit["ftp-import-source"];
    picker.replaceChildren();
    syncDraftControls();
    try {
      const response = await fetch(FTP_SOURCES_ENDPOINT, {
        cache: "no-store",
        credentials: "same-origin",
        redirect: "error",
        signal: controller.signal,
        headers: {Accept: "application/json", "X-SDSCTL-Favorites-Preview": "1"},
      });
      if (ftpSourceRequest !== controller || !response.ok) return;
      const payload = await response.json();
      if (ftpSourceRequest !== controller) return;
      if (!payload || typeof payload !== "object" || !exactKeys(payload, ["sources"])
          || !Array.isArray(payload.sources) || payload.sources.length !== 1) return;
      const [source] = payload.sources;
      if (!source || typeof source !== "object" || !exactKeys(source, ["compatibility", "label"])
          || source.compatibility !== "sds200" || typeof source.label !== "string"
          || !/^[a-z0-9][a-z0-9._-]{0,63}$/.test(source.label)) return;
      const option = document.createElement("option");
      option.value = source.label;
      option.textContent = `${source.label} — SDS200`;
      picker.append(option);
      picker.value = source.label;
      ftpSource = source.label;
    } catch {
      // Discovery is optional. The copied-folder import stays available.
    } finally {
      if (ftpSourceRequest === controller) {
        ftpSourceRequest = null;
        syncDraftControls();
      }
    }
  }

  async function importFtpProfile(event) {
    event.preventDefault();
    if (ftpSource === null || ftpSourceRequest !== null || importBusy || profilesLoading
        || draft !== null || draftBusy || ftpComparison?.pending) return;
    const label = edit["ftp-import-source"].value;
    const name = edit["ftp-import-name"].value.trim();
    const message = edit["ftp-import-status"];
    if (label !== ftpSource || !name) {
      text(message, "Select the configured SDS200 and enter a profile name.");
      return;
    }
    const selectedAtSubmit = selectionGeneration;
    const filterAtSubmit = compatibilityFilter.value;
    importBusy = true;
    syncDraftControls();
    text(message, "Reading Favorites from the SDS200…");
    try {
      const response = await fetch(FTP_IMPORT_ENDPOINT, {
        method: "POST",
        cache: "no-store",
        credentials: "same-origin",
        redirect: "error",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
          "X-SDSCTL-Favorites-Preview": "1",
        },
        body: JSON.stringify({source_label: label, name}),
      });
      if (!response.ok) {
        const failures = {
          401: "Sign in as an operator to import from the SDS200.",
          403: "Sign in as an operator to import from the SDS200.",
          404: "The configured SDS200 is unavailable. Refresh profiles to try again.",
          409: "The server has reached its saved profile limit.",
          422: "Use a unique profile name and a complete Favorites list on the SDS200.",
          502: "Could not read Favorites from the configured SDS200.",
          503: "Scanner import is temporarily unavailable.",
          504: "Reading Favorites from the SDS200 timed out.",
        };
        text(message, failures[response.status] || "Could not confirm the import. Refresh profiles before retrying.");
        return;
      }
      const profile = decodeProfile(await response.json());
      if (response.status !== 201 || profile.compatibility !== "sds200" || profile.revision !== 1) {
        throw new Error("Unexpected imported profile");
      }
      await showImportedProfile(profile, edit["ftp-import-form"], message, {
        selectImported: selectionGeneration === selectedAtSubmit
          && compatibilityFilter.value === filterAtSubmit,
      });
    } catch {
      text(message, "Could not confirm the import. Refresh profiles before retrying.");
    } finally {
      importBusy = false;
      syncDraftControls();
    }
  }

  async function compareFtpRevision() {
    if (!canCompareFtpRevision() || importBusy || ftpComparison?.pending) return;
    const comparison = {
      profile: activeProfile, source: ftpSource, controller: new AbortController(), pending: true,
    };
    ftpComparison = comparison;
    const {profile, source, controller} = comparison;
    const button = edit["ftp-compare-revision"];
    const restoreFocus = document.activeElement === button;
    const message = edit["ftp-compare-status"];
    syncDraftControls();
    text(message, `Reading Favorites from ${source}…`);
    try {
      const response = await fetch(FTP_COMPARE_ENDPOINT, {
        method: "POST",
        cache: "no-store",
        credentials: "same-origin",
        redirect: "error",
        signal: controller.signal,
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
          "X-SDSCTL-Favorites-Preview": "1",
        },
        body: JSON.stringify({
          source_label: source, profile_id: profile.profile_id, profile_revision: profile.revision,
        }),
      });
      if (ftpComparison !== comparison) return;
      if (response.status === 401) {
        const focus = document.activeElement;
        requireProfileSignIn();
        if (restoreFocus && document.hasFocus() && (focus === document.body || focus === button)) {
          signIn?.focus();
        }
        return;
      }
      if (!response.ok) {
        const failures = {
          403: "Sign in as an operator to compare Favorites.",
          404: "The saved revision or configured SDS200 is unavailable.",
          422: "The comparison needs a complete saved revision and scanner copy.",
          502: "Could not read Favorites from the configured SDS200.",
          503: "The Favorites reader is temporarily unavailable.",
          504: "Reading Favorites from the SDS200 timed out.",
        };
        text(message, failures[response.status] || "Could not complete the comparison. Try again.");
        return;
      }
      const result = await response.json();
      if (ftpComparison !== comparison) return;
      if (!result || typeof result !== "object" || result.source_label !== source
          || result.profile_id !== profile.profile_id || result.profile_revision !== profile.revision
          || typeof result.exact_match !== "boolean" || typeof result.catalog_changed !== "boolean"
          || ![result.added_files, result.changed_files, result.scanner_only_files]
            .every(nonnegativeInteger)) {
        throw new Error("Invalid Favorites comparison");
      }
      const revision = `Revision ${profile.revision}`;
      text(message, result.exact_match
        ? `${revision} exactly matches ${source}.`
        : `${revision} differs from ${source}. Catalog: ${result.catalog_changed ? "changed" : "matches"}. `
          + `Saved-only files: ${result.added_files}. Changed files: ${result.changed_files}. `
          + `Scanner-only files: ${result.scanner_only_files}.`);
    } catch {
      if (ftpComparison === comparison) text(message, "Could not complete the comparison. Try again.");
    } finally {
      comparison.pending = false;
      if (ftpComparison === comparison) {
        syncDraftControls();
        if (restoreFocus && !button.disabled
            && document.hasFocus() && document.activeElement === document.body) {
          button.focus({preventScroll: true});
        }
      }
    }
  }

  function showDraft(payload, {keepSearch = false} = {}) {
    const next = decodePreview(payload.draft, activeProfile, false);
    const choices = payload.channel_service_types;
    if (!Array.isArray(payload.nodes) || payload.nodes.length > MAX_NODES
        || !choices || typeof choices !== "object" || Array.isArray(choices)
        || Object.keys(choices).length === 0 || Object.keys(choices).length > 64
        || !Object.entries(choices).every(([id, name]) =>
          /^[1-9][0-9]{0,2}$/.test(id) && typeof name === "string" && /^[ -~]{1,64}$/.test(name))
        || (draft !== null && next.workspace_id !== draft.workspace_id)) {
      throw new Error("The draft response was invalid.");
    }
    const nodes = payload.nodes.map(node => decodeNode(node, true, choices));
    serviceTypes = Object.freeze({...choices});
    edit["channel-service-type"].replaceChildren(...Object.entries(serviceTypes).map(([id, name]) =>
      new Option(name, id)));
    edit["new-channel-service-type"].replaceChildren(
      new Option("Choose a service type", ""),
      ...Object.entries(serviceTypes).map(([id, name]) => new Option(name, id)));
    draft = next;
    draftUncertain = false;
    entryNode = review = null;
    status(selectionState, "foundation", "Editing draft");
    text(sourceState, "The hierarchy shows the current draft.");
    text(selectionMessage, draft.dirty
      ? "Make another change or review your changes before saving."
      : "Choose Edit or Rename next to an entry in the hierarchy.");
    if (!keepSearch) hierarchySearch.value = "";
    renderHierarchy(nodes);
  }

  function finishDraft(message) {
    draft = entryNode = review = null;
    draftUncertain = false;
    text(edit["edit-status"], message);
    activeProfile = null;
    draftBusy = false;
    return loadProfiles();
  }

  async function runDraft(action, focusAfter, failureStatus) {
    if (draftBusy) return;
    let focusStatus = null;
    draftBusy = true;
    text(edit["edit-status"], "");
    text(edit["save-status"], "");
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
      if (draft === null && error.status === 401) {
        requireProfileSignIn();
        focusStatus = signIn;
      } else if (draft !== null && (error.status === 401 || error.status === 404)) {
        focusStatus = edit["edit-status"];
        await finishDraft(error.status === 401
          ? "This draft cannot be resumed after session expiry. Sign in again, reopen the saved profile, and check its current revision before making more changes."
          : "The draft is unavailable. Check the current profile revision.");
      } else {
        // Refresh stale or uncertain draft state before allowing another mutation.
        draftUncertain = draft !== null && (draftUncertain
          || error.draftRevisionConflict || error.status === undefined || error.status >= 500);
        focusStatus = draftUncertain ? edit["edit-status"] : failureStatus;
        text(focusStatus ?? edit["edit-status"], error.message || "The draft request failed.");
      }
    } finally {
      draftBusy = false;
      syncDraftControls();
      if (focusStatus?.textContent && document.activeElement === document.body) {
        focusStatus.focus({preventScroll: true});
        focusStatus.scrollIntoView({block: "start"});
      }
    }
  }

  if (edit !== null) {
    const ctcss = document.createElement("optgroup");
    ctcss.label = "Analog Only / CTCSS";
    for (const tone of CHANNEL_CTCSS_TONES) {
      ctcss.append(new Option(`${tone} Hz`, `ctcss-${tone}`));
    }
    const dcs = document.createElement("optgroup");
    dcs.label = "Analog Only / DCS";
    for (const code of CHANNEL_DCS_CODES) {
      dcs.append(new Option(code, `dcs-${code}`));
    }
    edit["channel-audio-option"].append(ctcss, dcs);
    const importFiles = edit["import-files"];
    if ("webkitdirectory" in importFiles) {
      importFiles.webkitdirectory = true;
      text(edit["import-picker-help"], "Select BCDx36HP/favorites_lists on the scanner's drive or a copied favorites_lists folder.");
    }
    edit["import-form"].addEventListener("submit", importProfile);
    edit["ftp-import-form"].addEventListener("submit", importFtpProfile);
    edit["ftp-compare-revision"].addEventListener("click", () => void compareFtpRevision());
    edit["export-revision"].addEventListener("click", () => void downloadRevision());
    edit["usb-transfer"].addEventListener("click", () => void downloadUsbTransfer());
    const listen = (id, action, focusAfter) => {
      edit[id].addEventListener("click", () => void runDraft(action, focusAfter));
    };
    edit["open-draft"].addEventListener("click", () => {
      const restoreFocus = document.activeElement === edit["open-draft"];
      void runDraft(async () => {
        const payload = await requestDraft("", {
          profile_id: activeProfile.profile_id, profile_revision: activeProfile.revision,
        });
        showDraft(payload, {keepSearch: Boolean(hierarchySearch.value.trim())});
      }, () => restoreFocus && document.hasFocus()
        && (document.activeElement === document.body || document.activeElement === edit["open-draft"])
        ? (hierarchySearch.value.trim() ? hierarchySearch : hierarchy.querySelector(".edit-entry"))
        : null);
    });
    listen("undo-draft", async () => {
      showDraft(await requestDraft("/undo", {revision: draft.revision}), {keepSearch: true});
      text(edit["edit-status"], "Change undone.");
    }, () => document.hasFocus() && document.activeElement === document.body
      ? (hierarchySearch.value.trim() ? hierarchySearch : hierarchy.querySelector(".edit-entry"))
      : null);
    listen("reload-draft", async () => showDraft(await requestDraft(""), {keepSearch: true}),
      () => document.activeElement === document.body
        ? (draft.dirty ? edit["review-draft"] : hierarchySearch) : null);
    async function reviewDraft() {
      const result = (await requestDraft("/review", {revision: draft.revision})).review;
      if (result.workspace_id !== draft.workspace_id || result.revision !== draft.revision
          || !Array.isArray(result.edits)
          || result.edits.length !== draft.undo_count
          || !result.edits.every((change) => change !== null
            && Object.hasOwn(DRAFT_OPERATIONS, change.operation)
            && NODE_KINDS.has(change.kind)
            && (change.operation === "rename" || CHANNEL_KINDS.has(change.kind))
            && Array.isArray(change.parents)
            && change.parents.every((parent) => typeof parent === "string")
            && (change.before === null || typeof change.before === "string")
            && (change.operation === "delete" ? change.after === null
              : typeof change.after === "string" && change.after.trim().length > 0)
            && (change.operation !== "channel-value"
              || (typeof change.entry === "string" && change.entry.length <= 1024
                && validChannelValue(change.kind, change.before)
                && validChannelValue(change.kind, change.after)))
            && (!Object.hasOwn(CHANNEL_SETTING_FIELDS, change.operation)
              || (typeof change.entry === "string" && change.entry.length <= 1024
                && validChannelSetting(change.kind, change.operation, change.before)
                && validChannelSetting(change.kind, change.operation, change.after)))
            && (change.operation === "copy-channel"
              ? validChannelCopy(change.kind, change.channel_copy) : change.channel_copy === undefined)
            && (change.operation === "create-channel"
              ? change.before === null && validChannelCreation(change.kind, change.channel_creation)
              : change.channel_creation === undefined)
            && (change.destination_list_file === undefined || (
              ["create-channel", "copy-channel", "channel-value"].includes(change.operation)
                && change.parents.length > 0 && validFavoritesListFile(change.destination_list_file)))
            && (change.department_occurrence === undefined || (
              (change.operation === "create-channel" || Object.hasOwn(CHANNEL_SETTING_FIELDS, change.operation))
                && change.parents.length > 0 && validOccurrence(change.department_occurrence)))
            && (change.system_occurrence === undefined || (
              (change.operation === "create-channel" || Object.hasOwn(CHANNEL_SETTING_FIELDS, change.operation))
                && change.parents.length === 3 && validOccurrence(change.system_occurrence)))
            && (change.channel_qualifier === undefined || (
              Object.hasOwn(CHANNEL_SETTING_FIELDS, change.operation)
                && change.parents.length === 3 && validChannelQualifier(change.kind, change.channel_qualifier))))
          || typeof result.blocked !== "boolean"
          || (result.blocked ? result.confirmation_token !== null
            : !opaqueIdentifier(result.confirmation_token, 43))) {
        throw new Error("The review response was invalid.");
      }
      review = result;
    }
    edit["review-draft"].addEventListener("click", () => {
      const restoreFocus = document.activeElement === edit["review-draft"];
      void runDraft(reviewDraft, () => restoreFocus && document.hasFocus()
        && (document.activeElement === document.body || document.activeElement === edit["review-draft"])
        ? (review?.blocked ? edit["undo-draft"] : edit["save-draft"]) : null);
    });
    edit["save-draft"].addEventListener("click", () => {
      const restoreFocus = document.activeElement === edit["save-draft"];
      void runDraft(async () => {
        const saved = await requestDraft("/save", {
          revision: draft.revision, confirmation_token: review.confirmation_token,
        });
        if (saved.profile_id !== activeProfile.profile_id || saved.revision !== activeProfile.revision + 1) {
          throw new Error("The save response was invalid.");
        }
        await finishDraft(`Saved revision ${saved.revision}.`);
        // The refreshed hierarchy can move the confirmation while the preview opens.
        await previewTask;
      }, () => restoreFocus && document.hasFocus() && document.activeElement === document.body
        ? edit["edit-status"] : null, edit["save-status"]);
    });
    edit["discard-draft"].addEventListener("click", () => {
      const restoreFocus = document.activeElement === edit["discard-draft"];
      void runDraft(async () => {
        await requestDraft("/discard", {revision: draft.revision});
        await finishDraft("Draft discarded.");
        await previewTask;
        if (restoreFocus && document.hasFocus() && document.activeElement === document.body) {
          const notice = edit["edit-status"];
          notice.focus({preventScroll: true});
          notice.scrollIntoView({block: "center"});
        }
      });
    });
    edit["cancel-entry"].addEventListener("click", () => {
      const row = hierarchyPreview?.rows.find(({node}) => node === entryNode);
      entryNode = null;
      syncDraftControls();
      const button = row?.item.hidden ? null : row?.item.querySelector(".edit-entry");
      (button ?? hierarchySearch).focus();
    });
    edit["entry-operation"].addEventListener("change", () => {
      const operation = edit["entry-operation"].value;
      edit["entry-name"].value = operation === "rename" ? entryNode?.name ?? "" : "";
      edit["channel-value"].value = entryNode?.channel_value ?? "";
      resetChannelSettings(entryNode);
      syncDraftControls();
    });
    for (const operation of Object.keys(CHANNEL_SETTING_FIELDS)) {
      edit[operation].addEventListener("change", syncDraftControls);
    }
    edit["channel-number-tag"].addEventListener("input", syncDraftControls);
    edit["copy-source"].addEventListener("change", syncDraftControls);
    edit["new-channel-service-type"].addEventListener("change", syncDraftControls);
    edit["entry-form"].addEventListener("submit", (event) => {
      event.preventDefault();
      const operation = edit["entry-operation"].value;
      const tuning = operation === "channel-value";
      const copying = operation === "copy-channel";
      const creating = operation === "create-channel";
      if (!Object.hasOwn(DRAFT_OPERATIONS, operation)
          || !operationAllowed(entryNode, operation)) return;
      const body = {revision: draft.revision, node_id: entryNode.node_id};
      if (tuning || copying || creating) {
        const input = edit["channel-value"];
        const source = hierarchyPreview?.byId.get(edit["copy-source"].value);
        if (tuning || creating || input.value) {
          const kind = creating
            ? (entryNode.kind === "trunk_department" ? "trunk_channel" : "conventional_channel")
            : tuning ? entryNode.kind : source?.kind;
          const validate = creating ? validCreatedChannelValue : validChannelValue;
          if (!validate(kind, input.value)) {
            text(edit["edit-status"], edit["channel-value-help"].textContent);
            input.focus();
            return;
          }
        }
        body.value = input.value || null;
        if (copying) {
          if (!source) return;
          body.source_node_id = source.node_id;
          body.name = edit["entry-name"].value;
        }
        if (creating) {
          const serviceType = edit["new-channel-service-type"].value;
          if (!Object.hasOwn(serviceTypes, serviceType)) return;
          body.service_type = serviceType;
          body.name = edit["entry-name"].value;
        }
      } else if (Object.hasOwn(CHANNEL_SETTING_FIELDS, operation)) {
        body.value = edit[operation].value;
      } else if (operation !== "delete") {
        body.name = edit["entry-name"].value;
      }
      const searchAtSubmit = hierarchySearch.value;
      const focused = document.activeElement;
      void runDraft(async () => {
        const payload = await requestDraft(`/${operation}`, body);
        showDraft(payload, {keepSearch: creating && hierarchySearch.value !== searchAtSubmit});
        text(edit["edit-status"], "Change is ready to review.");
      }, () => document.hasFocus()
        && (document.activeElement === document.body || document.activeElement === focused)
        ? (edit["review-draft"].disabled ? edit["undo-draft"] : edit["review-draft"])
        : null, creating ? edit["edit-status"] : undefined);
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
  historyForm?.addEventListener("submit", (event) => {
    event.preventDefault();
    if (draft !== null || draftBusy || profilesLoading) return;
    const profile = visibleProfiles.find(candidate => candidate.profile_id === selectedProfileId);
    const revision = Number(historyRevision.value);
    if (profile && positiveInteger(revision) && revision < profile.revision) {
      text(edit?.["edit-status"] ?? null, "");
      const focused = document.activeElement;
      selectProfile(profile, revision);
      if (focused && (focused === historyRevision || focused === event.submitter)
          && document.activeElement === focused) {
        focused.scrollIntoView({block: "nearest"});
      }
    }
  });
  historyCurrent?.addEventListener("click", async () => {
    if (draft !== null || draftBusy || profilesLoading || importBusy) return;
    const restoreFocus = document.activeElement === historyCurrent;
    historySelection = null;
    await loadProfiles();
    if (!restoreFocus || !document.hasFocus() || document.activeElement !== document.body) return;
    if (root.dataset.workspaceState === "profiles-login-required") {
      signIn?.focus();
      return;
    }
    const target = revisionHistory && !revisionHistory.hidden
      ? revisionHistory.querySelector("summary") : refresh;
    target?.focus();
  });
  hierarchySearch?.addEventListener("input", filterHierarchy);
  refresh?.addEventListener("click", () => {
    if (profilesLoading || importBusy) return;
    void loadProfiles();
    if (edit !== null) void loadFtpSource();
  });
  void loadProfiles();
  if (edit !== null) void loadFtpSource();
})();
