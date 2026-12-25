"use strict";

(function () {
  const SAFE_ID_RE = /^[A-Za-z0-9][A-Za-z0-9._+:-]{0,199}$/;
  const HARNESS_OPTIONS = ["opencode", "codex", "claude", "agy"];
  const LOCALITY_OPTIONS = ["local", "cloud"];
  const ASSURANCE_OPTIONS = [0, 1, 2, 3];
  const EFFORT_OPTIONS = ["", "low", "medium", "high", "xhigh"];
  const MAX_COST_RANK = 9007199254740991;

  function normalizeModelForCompare(model, provider, harness) {
    if (!model) return "";
    const raw = String(model).trim();
    if (harness === "opencode" && provider && raw.startsWith(provider + "/")) {
      return raw.slice(provider.length + 1);
    }
    return raw;
  }

  function hasModelDeviation(member) {
    if (!member || !member.configured_model || !member.reported_model) return false;
    const cfg = normalizeModelForCompare(
      member.configured_model,
      member.provider,
      member.kind
    );
    const rep = normalizeModelForCompare(
      member.reported_model,
      member.provider,
      member.kind
    );
    return Boolean(cfg && rep && cfg !== rep);
  }

  function compareWithPreset(member, presetItem) {
    if (!presetItem || !presetItem.effective) return "insufficient";
    if (!member || !member.kind || !member.configured_model) return "insufficient";
    const eff = presetItem.effective;
    if (member.kind !== eff.harness) return "differs";
    if (member.provider && eff.provider && member.provider !== eff.provider) {
      return "differs";
    }
    const cfgModel = normalizeModelForCompare(
      member.configured_model,
      member.provider || eff.provider,
      member.kind
    );
    const presetModel = normalizeModelForCompare(
      eff.model,
      eff.provider,
      eff.harness
    );
    if (cfgModel !== presetModel) return "differs";
    if (eff.reasoning_effort != null) {
      if (!member.reasoning_effort) return "insufficient";
      if (String(member.reasoning_effort).toLowerCase() !== String(eff.reasoning_effort).toLowerCase()) {
        return "differs";
      }
    }
    return "matches";
  }

  function formatPresetSummary(preset, translate) {
    if (!preset) return translate("config.preset.unavailable");
    const effortText = preset.reasoning_effort
      ? preset.reasoning_effort
      : translate("config.preset.effortUnspecified");
    return preset.harness + " / " + preset.provider + " / " + preset.model + " (" + effortText + ")";
  }

  function renderTabsHeader(ctx) {
    const { el, translate, activeTab, onSelectTab } = ctx;
    const bar = el("div", null, "config-tabs");
    bar.setAttribute("role", "tablist");
    bar.setAttribute("aria-label", translate("config.tabs.aria"));
    const tabs = [
      { id: "members", label: translate("config.tab.members") },
      { id: "models", label: translate("config.tab.models") },
      { id: "prices", label: translate("config.tab.prices") }
    ];
    tabs.forEach(item => {
      const btn = el("button", item.label, "config-tab" + (activeTab === item.id ? " active" : ""));
      btn.type = "button";
      btn.setAttribute("role", "tab");
      btn.setAttribute("aria-selected", activeTab === item.id ? "true" : "false");
      btn.setAttribute("data-config-tab", item.id);
      btn.onclick = () => onSelectTab(item.id);
      bar.append(btn);
    });
    return bar;
  }

  function renderMembersTab(ctx) {
    const {
      el, button, card, table, status, roleBadge, effortBadge,
      latestState, translate, members, presetsState, onSelectMember, onReload
    } = ctx;

    const presetMap = new Map();
    if (presetsState.data && Array.isArray(presetsState.data.items)) {
      presetsState.data.items.forEach(item => presetMap.set(item.role, item));
    }

    const rows = (members || []).map(member => {
      const nameCell = el("div", null, "config-member-cell");
      nameCell.append(
        roleBadge(member.role_key || member.role),
        button(member.name, () => onSelectMember(member), "link")
      );

      const stateCell = el("div", null, "block");
      const memberStateRow = el("div", null, "row");
      memberStateRow.append(
        el("small", translate("config.members.memberState"), "muted"),
        el("span", latestState(member), "session-label")
      );
      const taskStateRow = el("div", null, "row");
      taskStateRow.append(
        el("small", translate("config.members.taskState"), "muted"),
        status(member.task_status)
      );
      stateCell.append(memberStateRow, taskStateRow);

      const modelCell = el("div", null, "block");
      modelCell.append(el("code", member.configured_model || translate("common.unreported")));
      if (member.configured_model_source) {
        modelCell.append(
          el("small", translate("config.members.modelSource." + member.configured_model_source), "muted")
        );
      }

      const localityCell = member.locality === "local"
        ? el("span", translate("config.locality.local"), "tag locality-local")
        : member.locality === "cloud"
          ? el("span", translate("config.locality.cloud"), "tag locality-cloud")
          : el("span", translate("common.unreported"), "muted");

      const effortCell = el("div", null, "block");
      effortCell.append(effortBadge(member.reasoning_effort));
      if (member.effort_source) {
        effortCell.append(
          el("small", translate("config.members.effortSource." + member.effort_source), "muted")
        );
      }

      const reportedCell = el("div", null, "block");
      reportedCell.append(el("code", member.reported_model || translate("common.unreported")));
      if (hasModelDeviation(member)) {
        reportedCell.append(el("span", translate("config.members.deviation"), "tag warn"));
      }

      const roleKey = member.role_key || "custom";
      const cmp = compareWithPreset(member, presetMap.get(roleKey));
      const cmpTone = cmp === "matches" ? "ok" : cmp === "differs" ? "warn" : "muted";
      const cmpTag = el("span", translate("config.members.preset." + cmp), "tag " + cmpTone);

      return [
        nameCell,
        stateCell,
        el("code", member.kind || translate("common.unreported")),
        modelCell,
        el("code", member.provider || translate("common.unreported")),
        localityCell,
        effortCell,
        reportedCell,
        cmpTag
      ];
    });

    const body = el("div", null, "block");
    body.append(
      el("p", translate("config.members.desc"), "muted"),
      table([
        translate("config.members.col.member"),
        translate("config.members.col.status"),
        translate("config.members.col.harness"),
        translate("config.members.col.configuredModel"),
        translate("config.members.col.provider"),
        translate("config.members.col.locality"),
        translate("config.members.col.effort"),
        translate("config.members.col.reportedModel"),
        translate("config.members.col.presetCompare")
      ], rows, translate("config.members.empty"))
    );
    const reloadBtn = button(translate("config.action.reload"), onReload, "ghost");
    return [card(translate("config.members.title"), body, reloadBtn)];
  }

  function renderProbeCell(el, item, translate) {
    const box = el("div", null, "block");
    const st = item.probe_status || "unprobed";
    const tone = st === "healthy" ? "ok" : st === "expired" ? "warn" : "muted";
    const label = translate("config.probe." + st);
    box.append(el("span", label, "tag " + tone));
    if (st === "healthy" && typeof item.ttl_remaining_s === "number") {
      box.append(el("small", translate("config.probe.ttl", { seconds: item.ttl_remaining_s }), "muted"));
    } else if (st === "expired") {
      box.append(el("small", translate("config.probe.ttl", { seconds: 0 }), "muted"));
    } else if (item.probe_reason) {
      box.append(el("small", translate("config.probe.reason." + item.probe_reason), "muted"));
    }
    return box;
  }

  function openCatalogDrawer(ctx, existingEntry) {
    const { el, button, modal, closeModal, translate, catalogState, actions } = ctx;
    const isEdit = Boolean(existingEntry);
    const draft = catalogState.draft && catalogState.draft.mode === (isEdit ? "edit" : "add")
      ? catalogState.draft
      : {
          mode: isEdit ? "edit" : "add",
          originalKey: isEdit ? [existingEntry.harness, existingEntry.provider, existingEntry.model] : null,
          harness: isEdit ? existingEntry.harness : "opencode",
          provider: isEdit ? existingEntry.provider : "",
          model: isEdit ? existingEntry.model : "",
          locality: isEdit ? existingEntry.locality : "local",
          assurance: isEdit ? String(existingEntry.assurance) : "1",
          cost_rank: isEdit ? String(existingEntry.cost_rank) : "1"
        };
    catalogState.draft = draft;

    const form = el("form", null, "config-drawer-form");

    const harnessSelect = el("select");
    harnessSelect.setAttribute("data-field", "harness");
    HARNESS_OPTIONS.forEach(h => harnessSelect.append(new Option(h, h)));
    harnessSelect.value = HARNESS_OPTIONS.includes(draft.harness) ? draft.harness : "opencode";

    const providerInput = el("input");
    providerInput.type = "text";
    providerInput.setAttribute("data-field", "provider");
    providerInput.required = true;
    providerInput.value = draft.provider;
    providerInput.placeholder = "omlx";

    const modelInput = el("input");
    modelInput.type = "text";
    modelInput.setAttribute("data-field", "model");
    modelInput.required = true;
    modelInput.value = draft.model;
    modelInput.placeholder = "qwen4-35b-a3b";

    const localitySelect = el("select");
    localitySelect.setAttribute("data-field", "locality");
    LOCALITY_OPTIONS.forEach(loc => {
      localitySelect.append(new Option(translate("config.locality." + loc), loc));
    });
    localitySelect.value = LOCALITY_OPTIONS.includes(draft.locality) ? draft.locality : "local";

    const assuranceSelect = el("select");
    assuranceSelect.setAttribute("data-field", "assurance");
    ASSURANCE_OPTIONS.forEach(a => {
      assuranceSelect.append(new Option(String(a), String(a)));
    });
    assuranceSelect.value = String(draft.assurance);

    const costRankInput = el("input");
    costRankInput.type = "number";
    costRankInput.min = "0";
    costRankInput.max = String(MAX_COST_RANK);
    costRankInput.step = "1";
    costRankInput.required = true;
    costRankInput.setAttribute("data-field", "cost_rank");
    costRankInput.value = draft.cost_rank;

    const syncDraft = () => {
      draft.harness = harnessSelect.value;
      draft.provider = providerInput.value;
      draft.model = modelInput.value;
      draft.locality = localitySelect.value;
      draft.assurance = assuranceSelect.value;
      draft.cost_rank = costRankInput.value;
      catalogState.draft = draft;
    };
    [harnessSelect, providerInput, modelInput, localitySelect, assuranceSelect, costRankInput].forEach(node => {
      node.oninput = syncDraft;
      node.onchange = syncDraft;
    });

    const addField = (labelText, node) => {
      const wrap = el("label", labelText);
      wrap.append(node);
      form.append(wrap);
    };
    addField(translate("config.catalog.col.harness"), harnessSelect);
    addField(translate("config.catalog.col.provider"), providerInput);
    addField(translate("config.catalog.col.model"), modelInput);
    addField(translate("config.catalog.col.locality"), localitySelect);
    addField(translate("config.catalog.col.assurance"), assuranceSelect);
    addField(translate("config.catalog.col.costRank"), costRankInput);
    form.append(el("p", translate("config.catalog.assuranceHint"), "muted"));

    const msg = el("p", catalogState.actionError || "", catalogState.actionError ? "bad" : "muted");
    const submitBtn = el("button", translate("config.action.save"));
    submitBtn.type = "submit";
    submitBtn.disabled = !catalogState.writable;
    const cancelBtn = button(translate("config.action.cancel"), () => {
      catalogState.draft = null;
      catalogState.actionError = "";
      catalogState.conflict = false;
      closeModal();
    }, "ghost");
    const controls = el("div", null, "row");
    controls.append(submitBtn, cancelBtn);
    if (catalogState.conflict) {
      controls.append(button(translate("config.action.reload"), async () => {
        catalogState.conflict = false;
        catalogState.actionError = "";
        await actions.reloadCatalog();
        openCatalogDrawer(ctx, existingEntry);
      }, "ghost"));
    }
    form.append(controls, msg);

    form.onsubmit = async ev => {
      ev.preventDefault();
      syncDraft();
      if (!catalogState.writable) {
        msg.className = "bad";
        msg.textContent = translate("config.readonlyBanner");
        return;
      }
      const provider = providerInput.value.trim();
      const model = modelInput.value.trim();
      if (!SAFE_ID_RE.test(provider) || !SAFE_ID_RE.test(model)) {
        msg.className = "bad";
        msg.textContent = translate("config.catalog.invalidIdentifier");
        return;
      }
      const assurance = Number(assuranceSelect.value);
      const costRank = Number(costRankInput.value);
      if (
        !Number.isInteger(assurance) || assurance < 0 || assurance > 3 ||
        !Number.isInteger(costRank) || costRank < 0 || costRank > MAX_COST_RANK
      ) {
        msg.className = "bad";
        msg.textContent = translate("config.catalog.invalidNumber");
        return;
      }

      const entry = {
        harness: harnessSelect.value,
        provider,
        model,
        locality: localitySelect.value,
        assurance,
        cost_rank: costRank
      };
      submitBtn.disabled = true;
      msg.className = "muted";
      msg.textContent = translate("config.action.saving");

      try {
        const keyChanged = Boolean(
          draft.originalKey && (
            draft.originalKey[0] !== entry.harness ||
            draft.originalKey[1] !== entry.provider ||
            draft.originalKey[2] !== entry.model
          )
        );
        if (keyChanged) {
          const items = (catalogState.data && catalogState.data.items) || [];
          const nextEntries = items.map(item => {
            const match = (
              item.harness === draft.originalKey[0] &&
              item.provider === draft.originalKey[1] &&
              item.model === draft.originalKey[2]
            );
            return match ? entry : {
              harness: item.harness,
              provider: item.provider,
              model: item.model,
              locality: item.locality,
              assurance: item.assurance,
              cost_rank: item.cost_rank
            };
          });
          await actions.submitCatalog({
            action: "replace_all",
            expected_revision: catalogState.revision,
            entries: nextEntries
          });
        } else {
          await actions.submitCatalog({
            action: "upsert",
            expected_revision: catalogState.revision,
            entry
          });
        }
        catalogState.draft = null;
        catalogState.actionError = "";
        catalogState.conflict = false;
        closeModal();
      } catch (err) {
        catalogState.conflict = err.status === 409;
        catalogState.actionError = catalogState.conflict
          ? translate("config.conflict.banner", { message: err.rawMessage || err.message })
          : err.message;
        msg.className = "bad";
        msg.textContent = catalogState.actionError;
        submitBtn.disabled = !catalogState.writable;
        if (catalogState.conflict) {
          await actions.reloadCatalog();
          openCatalogDrawer(ctx, existingEntry);
        }
      }
    };

    modal(
      isEdit ? translate("config.catalog.drawerEdit") : translate("config.catalog.drawerAdd"),
      form
    );
  }

  function openDeleteConfirmDrawer(ctx, item) {
    const { el, button, modal, closeModal, translate, catalogState, actions } = ctx;
    const box = el("div", null, "block");
    box.append(
      el("p", translate("config.catalog.deleteConfirm", {
        model: item.harness + " / " + item.provider + " / " + item.model
      }))
    );
    const msg = el("p", "", "muted");
    const confirmBtn = button(translate("config.action.confirmDelete"), async () => {
      if (!catalogState.writable) return;
      confirmBtn.disabled = true;
      msg.className = "muted";
      msg.textContent = translate("config.action.saving");
      try {
        await actions.submitCatalog({
          action: "delete",
          expected_revision: catalogState.revision,
          target: {
            harness: item.harness,
            provider: item.provider,
            model: item.model
          }
        });
        closeModal();
      } catch (err) {
        msg.className = "bad";
        msg.textContent = err.message;
        confirmBtn.disabled = false;
        if (err.status === 409) {
          await actions.reloadCatalog();
        }
      }
    }, "danger");
    confirmBtn.disabled = !catalogState.writable;
    const cancelBtn = button(translate("config.action.cancel"), () => closeModal(), "ghost");
    const controls = el("div", null, "row");
    controls.append(confirmBtn, cancelBtn);
    box.append(controls, msg);
    modal(translate("config.catalog.deleteTitle"), box);
  }

  function renderDiscoveredCandidatesPanel(ctx) {
    const { el, button, table, translate, catalogState, actions } = ctx;
    const data = catalogState.data;
    const discovered = (data && Array.isArray(data.discovered_local_candidates))
      ? data.discovered_local_candidates
      : [];
    if (!discovered.length) return null;

    const existingItems = (data && Array.isArray(data.items)) ? data.items : [];
    const maxRank = existingItems.reduce((acc, item) => Math.max(acc, Number(item.cost_rank) || 0), 0);
    const selected = new Set();

    const box = el("div", null, "config-discovered");
    box.append(
      el("h3", translate("config.discovered.title")),
      el("p", translate("config.discovered.desc"), "muted")
    );

    const rankInput = el("input");
    rankInput.type = "number";
    rankInput.min = "0";
    rankInput.max = String(MAX_COST_RANK);
    rankInput.step = "1";
    rankInput.value = String(maxRank + 1);
    rankInput.setAttribute("data-field", "import-cost-rank");
    const rankLabel = el("label", translate("config.discovered.startCostRank"));
    rankLabel.append(rankInput);

    const importBtn = button(translate("config.discovered.importBtn"), async () => {
      if (!catalogState.writable || !selected.size) return;
      const baseRank = Number(rankInput.value);
      if (!Number.isInteger(baseRank) || baseRank < 0 || baseRank > MAX_COST_RANK) return;
      importBtn.disabled = true;
      const baseEntries = existingItems.map(item => ({
        harness: item.harness,
        provider: item.provider,
        model: item.model,
        locality: item.locality,
        assurance: item.assurance,
        cost_rank: item.cost_rank
      }));
      let offset = 0;
      discovered.forEach(cand => {
        const key = cand.harness + "\0" + cand.provider + "\0" + cand.model;
        if (!selected.has(key)) return;
        baseEntries.push({
          harness: cand.harness,
          provider: cand.provider,
          model: cand.model,
          locality: "local",
          assurance: 1,
          cost_rank: Math.min(MAX_COST_RANK, baseRank + offset)
        });
        offset++;
      });
      try {
        await actions.submitCatalog({
          action: "replace_all",
          expected_revision: catalogState.revision,
          entries: baseEntries
        });
      } catch (err) {
        catalogState.actionError = err.message;
        if (err.status === 409) await actions.reloadCatalog();
        importBtn.disabled = !catalogState.writable || !selected.size;
      }
    }, "primary");
    importBtn.disabled = true;

    const rows = discovered.map(cand => {
      const key = cand.harness + "\0" + cand.provider + "\0" + cand.model;
      const cb = el("input");
      cb.type = "checkbox";
      cb.disabled = !catalogState.writable || !cand.importable;
      cb.setAttribute("aria-label", cand.provider + "/" + cand.model);
      cb.onchange = () => {
        if (cb.checked) selected.add(key);
        else selected.delete(key);
        importBtn.disabled = !catalogState.writable || selected.size === 0;
      };
      const statusTag = cand.importable
        ? el("span", translate("config.discovered.importable"), "tag ok")
        : el("span", translate("config.discovered.notImportable"), "tag warn");
      return [
        cb,
        el("code", cand.harness),
        el("code", cand.provider),
        el("code", cand.model),
        el("span", translate("config.probe.ttl", { seconds: cand.ttl_remaining_s ?? 0 }), "muted"),
        statusTag
      ];
    });

    const controls = el("div", null, "row");
    controls.append(rankLabel, importBtn);
    box.append(
      table([
        translate("config.discovered.col.select"),
        translate("config.catalog.col.harness"),
        translate("config.catalog.col.provider"),
        translate("config.catalog.col.model"),
        translate("config.catalog.col.probe"),
        translate("config.discovered.col.status")
      ], rows),
      controls
    );
    return box;
  }

  function renderCatalogSection(ctx) {
    const { el, button, card, table, translate, catalogState, actions } = ctx;
    const actionsRow = el("div", null, "row");
    const addBtn = button(translate("config.catalog.addBtn"), () => openCatalogDrawer(ctx, null), "primary");
    addBtn.disabled = !catalogState.writable || catalogState.status === "invalid" || catalogState.loading;
    const reloadBtn = button(translate("config.action.reload"), actions.reloadCatalog, "ghost");
    actionsRow.append(addBtn, reloadBtn);

    if (catalogState.loading && !catalogState.data) {
      return card(translate("config.catalog.title"), el("p", translate("config.loading"), "muted"), actionsRow);
    }
    if (catalogState.error && !catalogState.data) {
      const box = el("div", null, "block");
      box.append(el("p", catalogState.error, "bad"));
      return card(translate("config.catalog.title"), box, actionsRow);
    }

    const body = el("div", null, "block");
    body.append(el("p", translate("config.catalog.desc"), "muted"));
    body.append(el("p", translate("config.catalog.assuranceHint"), "muted"));

    const data = catalogState.data;
    if (!data) {
      body.append(el("p", translate("config.loading"), "muted"));
      return card(translate("config.catalog.title"), body, actionsRow);
    }

    if (data.status === "invalid") {
      body.append(el("p", translate("config.catalog.invalidBanner", {
        code: data.error_code || "CATALOG_SOURCE_INVALID"
      }), "config-banner bad"));
      return card(translate("config.catalog.title"), body, actionsRow);
    }

    if (data.probe_source_status === "unavailable") {
      body.append(el("p", translate("config.probe.sourceUnavailable"), "config-banner warn"));
    }

    const items = data.items || [];
    const isLastOnly = items.length <= 1;
    const rows = items.map(item => {
      const editBtn = button(translate("config.action.edit"), () => openCatalogDrawer(ctx, item), "ghost");
      editBtn.disabled = !catalogState.writable;

      const delBtn = button(translate("config.action.delete"), () => openDeleteConfirmDrawer(ctx, item), "ghost");
      delBtn.disabled = !catalogState.writable || isLastOnly;
      if (isLastOnly) delBtn.title = translate("config.catalog.lastEntryLocked");

      const rowActions = el("div", null, "row");
      rowActions.append(editBtn, delBtn);

      return [
        el("code", item.harness),
        el("code", item.provider),
        el("code", item.model),
        el("span", translate("config.locality." + item.locality), "tag " + (item.locality === "local" ? "locality-local" : "locality-cloud")),
        el("span", String(item.assurance), "tag muted"),
        el("span", String(item.cost_rank)),
        renderProbeCell(el, item, translate),
        rowActions
      ];
    });

    body.append(table([
      translate("config.catalog.col.harness"),
      translate("config.catalog.col.provider"),
      translate("config.catalog.col.model"),
      translate("config.catalog.col.locality"),
      translate("config.catalog.col.assurance"),
      translate("config.catalog.col.costRank"),
      translate("config.catalog.col.probe"),
      translate("config.catalog.col.actions")
    ], rows, translate("config.catalog.empty")));

    if (isLastOnly && items.length === 1) {
      body.append(el("p", translate("config.catalog.lastEntryLocked"), "muted"));
    }

    const discoveredPanel = renderDiscoveredCandidatesPanel(ctx);
    if (discoveredPanel) body.append(discoveredPanel);

    return card(translate("config.catalog.title"), body, actionsRow);
  }

  function renderPresetsSection(ctx) {
    const { el, button, card, table, roleBadge, translate, presetsState, catalogState, actions } = ctx;
    const reloadBtn = button(translate("config.action.reload"), actions.reloadPresets, "ghost");

    if (presetsState.loading && !presetsState.data) {
      return card(translate("config.presets.title"), el("p", translate("config.loading"), "muted"), reloadBtn);
    }
    if (presetsState.error && !presetsState.data) {
      return card(translate("config.presets.title"), el("p", presetsState.error, "bad"), reloadBtn);
    }

    const body = el("div", null, "block");
    body.append(el("p", translate("config.presets.desc"), "muted"));

    const data = presetsState.data;
    if (!data) {
      body.append(el("p", translate("config.loading"), "muted"));
      return card(translate("config.presets.title"), body, reloadBtn);
    }

    if (data.status === "invalid") {
      body.append(el("p", translate("config.presets.invalidBanner", {
        code: data.error_code || "PRESET_SOURCE_INVALID"
      }), "config-banner bad"));
    }
    if (presetsState.conflict) {
      const conflictBar = el("div", null, "config-banner warn row");
      conflictBar.append(
        el("span", presetsState.actionError || translate("config.conflict.generic")),
        button(translate("config.action.reload"), () => {
          presetsState.conflict = false;
          presetsState.actionError = "";
          actions.reloadPresets();
        }, "ghost")
      );
      body.append(conflictBar);
    } else if (presetsState.actionError) {
      body.append(el("p", presetsState.actionError, "bad"));
    }

    const catalogItems = (catalogState.data && Array.isArray(catalogState.data.items))
      ? catalogState.data.items
      : [];
    const catalogModelSet = new Set(catalogItems.map(item => item.model));
    const datalistId = "config-catalog-models-list";
    const datalist = el("datalist");
    datalist.id = datalistId;
    Array.from(catalogModelSet).sort().forEach(modelName => {
      const opt = el("option");
      opt.value = modelName;
      datalist.append(opt);
    });
    body.append(datalist);

    const drafts = presetsState.draft || (presetsState.draft = {});
    const isInvalid = data.status === "invalid";
    const rows = (data.items || []).map(item => {
      const role = item.role;
      const base = item.effective || item.default;
      const rowDraft = drafts[role] || {
        harness: base.harness,
        provider: base.provider,
        model: base.model,
        reasoning_effort: base.reasoning_effort == null ? "" : base.reasoning_effort
      };
      drafts[role] = rowDraft;

      const sourceTone = item.source === "override" ? "ok" : item.source === "invalid" ? "bad" : "muted";
      const sourceTag = el("span", translate("config.presets.source." + item.source), "tag " + sourceTone);

      const roleCell = el("div", null, "block");
      roleCell.append(roleBadge(role), sourceTag);

      const defaultCell = el("small", formatPresetSummary(item.default, translate), "muted");

      const harnessSel = el("select");
      harnessSel.setAttribute("data-preset-role", role);
      harnessSel.setAttribute("data-preset-field", "harness");
      harnessSel.disabled = !presetsState.writable || isInvalid;
      HARNESS_OPTIONS.forEach(h => harnessSel.append(new Option(h, h)));
      harnessSel.value = HARNESS_OPTIONS.includes(rowDraft.harness) ? rowDraft.harness : base.harness;

      const providerInp = el("input");
      providerInp.type = "text";
      providerInp.className = "config-inline-input";
      providerInp.setAttribute("data-preset-role", role);
      providerInp.setAttribute("data-preset-field", "provider");
      providerInp.disabled = !presetsState.writable || isInvalid;
      providerInp.value = rowDraft.provider;

      const modelWrap = el("div", null, "block");
      const modelInp = el("input");
      modelInp.type = "text";
      modelInp.className = "config-inline-input";
      modelInp.setAttribute("list", datalistId);
      modelInp.setAttribute("data-preset-role", role);
      modelInp.setAttribute("data-preset-field", "model");
      modelInp.disabled = !presetsState.writable || isInvalid;
      modelInp.value = rowDraft.model;
      modelWrap.append(modelInp);
      if (catalogModelSet.size > 0 && rowDraft.model && !catalogModelSet.has(rowDraft.model)) {
        modelWrap.append(el("small", translate("config.presets.notInCatalog"), "muted"));
      }

      const effortSel = el("select");
      effortSel.setAttribute("data-preset-role", role);
      effortSel.setAttribute("data-preset-field", "reasoning_effort");
      effortSel.disabled = !presetsState.writable || isInvalid;
      EFFORT_OPTIONS.forEach(eff => {
        const label = eff === "" ? translate("config.preset.effortUnspecified") : eff;
        effortSel.append(new Option(label, eff));
      });
      effortSel.value = EFFORT_OPTIONS.includes(rowDraft.reasoning_effort) ? rowDraft.reasoning_effort : "";

      const syncRow = () => {
        drafts[role] = {
          harness: harnessSel.value,
          provider: providerInp.value,
          model: modelInp.value,
          reasoning_effort: effortSel.value
        };
      };
      [harnessSel, providerInp, modelInp, effortSel].forEach(node => {
        node.oninput = syncRow;
        node.onchange = syncRow;
      });

      const saveBtn = button(translate("config.action.save"), async () => {
        syncRow();
        if (!presetsState.writable || isInvalid) return;
        const prov = providerInp.value.trim();
        const mod = modelInp.value.trim();
        if (!SAFE_ID_RE.test(prov) || !SAFE_ID_RE.test(mod)) {
          presetsState.actionError = translate("config.catalog.invalidIdentifier");
          ctx.paint();
          return;
        }
        saveBtn.disabled = true;
        try {
          await actions.submitPreset({
            action: "set_role",
            expected_revision: presetsState.revision,
            role,
            preset: {
              harness: harnessSel.value,
              provider: prov,
              model: mod,
              reasoning_effort: effortSel.value === "" ? null : effortSel.value
            }
          });
          delete drafts[role];
          presetsState.actionError = "";
          presetsState.conflict = false;
        } catch (err) {
          presetsState.conflict = err.status === 409;
          presetsState.actionError = presetsState.conflict
            ? translate("config.conflict.banner", { message: err.rawMessage || err.message })
            : err.message;
          if (presetsState.conflict) await actions.reloadPresets();
          ctx.paint();
        }
      }, "ghost");
      saveBtn.setAttribute("data-preset-save", role);
      saveBtn.disabled = !presetsState.writable || isInvalid;

      const resetBtn = button(translate("config.presets.resetBtn"), async () => {
        if (!presetsState.writable || isInvalid || item.source !== "override") return;
        resetBtn.disabled = true;
        try {
          await actions.submitPreset({
            action: "clear_role",
            expected_revision: presetsState.revision,
            role
          });
          delete drafts[role];
          presetsState.actionError = "";
          presetsState.conflict = false;
        } catch (err) {
          presetsState.conflict = err.status === 409;
          presetsState.actionError = presetsState.conflict
            ? translate("config.conflict.banner", { message: err.rawMessage || err.message })
            : err.message;
          if (presetsState.conflict) await actions.reloadPresets();
          ctx.paint();
        }
      }, "ghost");
      resetBtn.setAttribute("data-preset-reset", role);
      resetBtn.disabled = !presetsState.writable || isInvalid || item.source !== "override";

      const actionCell = el("div", null, "row");
      actionCell.append(saveBtn, resetBtn);

      return [roleCell, defaultCell, harnessSel, providerInp, modelWrap, effortSel, actionCell];
    });

    body.append(table([
      translate("config.presets.col.role"),
      translate("config.presets.col.default"),
      translate("config.catalog.col.harness"),
      translate("config.catalog.col.provider"),
      translate("config.catalog.col.model"),
      translate("config.presets.col.effort"),
      translate("config.catalog.col.actions")
    ], rows));

    return card(translate("config.presets.title"), body, reloadBtn);
  }

  function renderModelsTab(ctx) {
    const { el, translate, catalogState, presetsState } = ctx;
    const nodes = [];
    const readOnly = (
      (catalogState.data && catalogState.data.writable === false && catalogState.data.status !== "invalid") ||
      (presetsState.data && presetsState.data.writable === false && presetsState.data.status !== "invalid")
    );
    if (readOnly) {
      nodes.push(el("p", translate("config.readonlyBanner"), "config-banner warn"));
    }
    nodes.push(renderCatalogSection(ctx));
    nodes.push(renderPresetsSection(ctx));
    return nodes;
  }

  function render(ctx) {
    const nodes = [renderTabsHeader(ctx)];
    if (ctx.activeTab === "members") {
      nodes.push(...renderMembersTab(ctx));
    } else if (ctx.activeTab === "models") {
      nodes.push(...renderModelsTab(ctx));
    } else {
      nodes.push(...ctx.renderPrices());
    }
    return nodes;
  }

  window.teamConfigCenter = {
    render,
    renderTabsHeader,
    hasModelDeviation,
    compareWithPreset
  };
})();
