(() => {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const config = window.EVIDRAVA_CONFIG || {apiBase: "http://127.0.0.1:8001"};
  const apiBase = String(config.apiBase || "").replace(/\/$/, "");

  const elements = {
    connection: document.getElementById("connection"),
    statusCards: document.getElementById("status-cards"),
    refreshStatus: document.getElementById("refresh-status"),
    workbookFile: document.getElementById("workbook-file"),
    sessionsCsv: document.getElementById("sessions-csv"),
    selectionManifestJson: document.getElementById("selection-manifest-json"),
    checkWorkbook: document.getElementById("check-workbook"),
    loadTemplates: document.getElementById("load-templates"),
    frameCsv: document.getElementById("frame-csv"),
    protocolJson: document.getElementById("protocol-json"),
    checkFrame: document.getElementById("check-frame"),
    drawSample: document.getElementById("draw-sample"),
    downloadManifest: document.getElementById("download-manifest"),
    resultStatus: document.getElementById("result-status"),
    resultSummary: document.getElementById("result-summary"),
    resultJson: document.getElementById("result-json"),
    overviewKpis: document.getElementById("overview-kpis"),
    casesGrid: document.getElementById("cases-grid"),
    splitVerdict: document.getElementById("split-verdict"),
    splitOverlapPill: document.getElementById("split-overlap-pill"),
    chartAuc: document.getElementById("chart-auc"),
    chartR10: document.getElementById("chart-r10"),
    metricsTbody: document.getElementById("metrics-tbody"),
    shapBars: document.getElementById("shap-bars"),
    shapShareBadge: document.getElementById("shap-share-badge"),
    chinaIndiaTable: document.getElementById("china-india-table"),
    ciSummaryTbody: document.getElementById("ci-summary-tbody"),
    vtypeTbody: document.getElementById("vtype-tbody"),
    twoClockAvailTbody: document.getElementById("two-clock-avail-tbody"),
    twoClockDiscTbody: document.getElementById("two-clock-disc-tbody"),
    ablationTbody: document.getElementById("ablation-tbody"),
    explorerStats: document.getElementById("explorer-stats"),
    explorerSearch: document.getElementById("explorer-search"),
    explorerCount: document.getElementById("explorer-count"),
    explorerList: document.getElementById("explorer-list")
  };

  let lastManifest = null;
  let resultsData = null;
  let currentSplit = "grouped";
  let currentCaseFilter = "all";
  let currentExpFilter = "all";

  const MODEL_META = {
    Logit: {label: "Logit (Simple Formula)", note: "Easy to explain, hardest to overfit", barClass: "svg-bar-logit"},
    CatBoost: {label: "CatBoost (Decision Trees)", note: "Learns complex patterns from numbers", barClass: "svg-bar-cb"},
    "BERT+MIL": {label: "FinBERT + MIL (Text Only)", note: "Reads announcement summaries only", barClass: "svg-bar-bert"},
    "BERT+MIL+MLP": {label: "FinBERT + Data (Fusion)", note: "Combines text + trading numbers", barClass: "svg-bar-fusion"}
  };

  const CAT_META = {
    governance: {label: "Real Warning Sign", chip: "chip-green", tip: "Governance / auditor / MD exit disclosure — useful signal."},
    expost_alert: {label: "Exchange Alert (After Spike)", chip: "chip-amber", tip: "Posted after abnormal price/volume move — not early warning."},
    boilerplate: {label: "Routine Boilerplate", chip: "chip-red", tip: "Quarterly calendar filing that drowned out real announcements."},
    corporate_update: {label: "Other Update", chip: "chip-slate", tip: "General exchange update or press release."}
  };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function svgEl(tag, attrs = {}) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
    return node;
  }

  function switchTab(tabName) {
    document.querySelectorAll(".nav-tab").forEach(btn => {
      const active = btn.dataset.tab === tabName;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".tab-panel").forEach(panel => {
      panel.classList.toggle("active", panel.id === `tab-${tabName}`);
    });
    window.scrollTo({top: 0, behavior: "smooth"});
  }

  function kpiCard(label, value, sub, accent = "") {
    const card = el("article", `kpi-card ${accent}`);
    card.append(el("span", "", label), el("strong", "", value), el("small", "", sub));
    return card;
  }

  function renderOverview() {
    if (!resultsData) return;
    const d = resultsData.dataset;
    elements.overviewKpis.replaceChildren(
      kpiCard("Firm–Months Analyzed", d.firm_months.toLocaleString("en-IN"), `${d.positive_months} flagged · ${d.control_months.toLocaleString("en-IN")} look-alike peers`, "accent-blue"),
      kpiCard("Verified SEBI Companies", String(d.positive_companies), `Across ${d.window} · size gap ${d.size_balance_smd}`, "accent-green"),
      kpiCard("Announcements Read", d.announcements_total.toLocaleString("en-IN"), `${d.boilerplate_removed.toLocaleString("en-IN")} routine noise filings stripped in Phase 5`, "accent-amber"),
      kpiCard("Exact Share-Count Data", `${d.xbrl_pct}%`, `${(d.daily_bars / 1e6).toFixed(2)}M daily NSE price rows`, "")
    );
    renderCases();
  }

  function renderCases() {
    if (!resultsData) return;
    const attnSyms = new Set(resultsData.attention.map(a => a.symbol));
    const filtered = resultsData.cases.filter(c => currentCaseFilter === "all" || c.type_key === currentCaseFilter);
    elements.casesGrid.replaceChildren(...filtered.map(c => {
      const btn = el("button", "case-card");
      btn.type = "button";
      const top = el("div", "case-top");
      top.append(
        el("span", "case-sym", c.symbol),
        el("span", `chip ${c.type_key === "trade" ? "chip-red" : "chip-blue"}`, c.type_key === "trade" ? "Trading" : "Disclosure")
      );
      const meta = el("div", "case-meta", `${c.sector} · ${c.window}`);
      const foot = el("div", "case-foot");
      foot.append(
        el("span", "case-months", `${c.months} flagged months`),
        el("span", "", attnSyms.has(c.symbol) ? "View AI alerts →" : "2015–2020 train window")
      );
      btn.append(top, meta, foot);
      btn.addEventListener("click", () => {
        switchTab("explorer");
        elements.explorerSearch.value = c.symbol;
        currentExpFilter = "all";
        document.querySelectorAll("[data-exp-filter]").forEach(b => b.classList.toggle("active", b.dataset.expFilter === "all"));
        renderExplorer();
      });
      return btn;
    }));
  }

  function renderSvgBarChart(container, rows, maxVal, baselineVal, baselineLabel) {
    const W = 520, H = 225, padL = 42, padR = 16, padT = 22, padB = 46;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const svg = svgEl("svg", {viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Model comparison bar chart"});
    const yPos = v => padT + plotH * (1 - Math.max(0, Math.min(maxVal, v)) / maxVal);

    const ticks = maxVal <= 0.5 ? [0, 0.1, 0.2, 0.3, 0.4, 0.5] : [0, 0.25, 0.5, 0.75, 1.0];
    for (const t of ticks) {
      const y = yPos(t);
      svg.append(svgEl("line", {x1: padL, y1: y, x2: W - padR, y2: y, class: "svg-grid-line"}));
      const lbl = svgEl("text", {x: padL - 8, y: y + 4, "text-anchor": "end", class: "svg-axis-label"});
      lbl.textContent = maxVal <= 0.5 ? `${Math.round(t * 100)}%` : t.toFixed(2);
      svg.append(lbl);
    }

    if (baselineVal !== null) {
      const by = yPos(baselineVal);
      svg.append(svgEl("line", {x1: padL, y1: by, x2: W - padR, y2: by, class: "svg-base-line"}));
    }

    const slotW = plotW / rows.length;
    const barW = Math.min(58, slotW * 0.56);
    rows.forEach((row, idx) => {
      const cx = padL + slotW * idx + slotW / 2;
      const x = cx - barW / 2;
      const y = yPos(row.value);
      const h = Math.max(2, padT + plotH - y);
      svg.append(svgEl("rect", {x, y, width: barW, height: h, rx: 10, class: row.barClass}));
      const vt = svgEl("text", {x: cx, y: y - 6, "text-anchor": "middle", class: "svg-val-label"});
      vt.textContent = maxVal <= 0.5 ? `${(row.value * 100).toFixed(1)}%` : row.value.toFixed(3);
      svg.append(vt);
      const ct = svgEl("text", {x: cx, y: H - 22, "text-anchor": "middle", class: "svg-cat-label"});
      ct.textContent = row.shortName;
      svg.append(ct);
    });
    const nodes = [svg];
    if (baselineVal !== null && baselineLabel) {
      const leg = el("div", "svg-legend");
      leg.append(el("span", "svg-legend-line"), el("span", "", baselineLabel));
      nodes.push(leg);
    }
    container.replaceChildren(...nodes);
  }

  function renderSplitResults() {
    if (!resultsData) return;
    const block = resultsData.splits[currentSplit];
    const order = ["Logit", "CatBoost", "BERT+MIL", "BERT+MIL+MLP"];
    const shortNames = {Logit: "Logit", CatBoost: "CatBoost", "BERT+MIL": "FinBERT", "BERT+MIL+MLP": "Fusion"};

    let bestModel = order[0];
    for (const m of order) {
      if (block.models[m].auc > block.models[bestModel].auc) bestModel = m;
    }

    if (currentSplit === "grouped") {
      elements.splitVerdict.className = "verdict-banner";
      elements.splitVerdict.replaceChildren(
        el("strong", "", "Fair Unseen-Company Test (0% overlap, 5-seed Colab snapshot): "),
        document.createTextNode("CatBoost and FinBERT lose their random-split advantage. Note the wide ±0.17 spread across 5 seeds with 17 companies; see the 50-split Nadeau–Bengio CIs below (China ties 0.664 vs. 0.651; India 0.543 vs. 0.640).")
      );
      elements.splitOverlapPill.className = "chip chip-green";
      elements.splitOverlapPill.textContent = "0% issuer overlap · Honest test";
    } else if (currentSplit === "random") {
      elements.splitVerdict.className = "verdict-banner warn";
      elements.splitVerdict.replaceChildren(
        el("strong", "", "Warning — Random Test inflates scores (100% overlap): "),
        document.createTextNode("Every single violated company in this test also appeared in training. CatBoost looks best (0.809 AUC), but much of that gain comes from recognizing familiar companies rather than new fraud.")
      );
      elements.splitOverlapPill.className = "chip chip-red";
      elements.splitOverlapPill.textContent = "100% issuer overlap · Over-optimistic";
    } else {
      elements.splitVerdict.className = "verdict-banner";
      elements.splitVerdict.replaceChildren(
        el("strong", "", "Forward Time Test (2021–2023): "),
        document.createTextNode("Trained on 2015–2020 and tested on 2021–2023. Combining FinBERT + Trading Data (Fusion) wins overall (0.655 AUC, 17.4% caught in top 10% — over 5× Logit's 3.3% before our Phase 5 CAR_6m fix!).")
      );
      elements.splitOverlapPill.className = "chip chip-amber";
      elements.splitOverlapPill.textContent = `${block.overlap_pct}% ongoing issuers`;
    }

    renderSvgBarChart(
      elements.chartAuc,
      order.map(m => ({shortName: shortNames[m], value: block.models[m].auc, barClass: MODEL_META[m].barClass})),
      1.0,
      0.5,
      "Random coin flip (0.50)"
    );
    renderSvgBarChart(
      elements.chartR10,
      order.map(m => ({shortName: shortNames[m], value: block.models[m].r10, barClass: MODEL_META[m].barClass})),
      0.45,
      0.10,
      "Random top 10% (10%)"
    );

    elements.metricsTbody.replaceChildren(...order.map(m => {
      const vals = block.models[m];
      const tr = el("tr", m === bestModel ? "row-best" : "");
      const tdName = el("td");
      tdName.append(el("div", "", MODEL_META[m].label), el("span", "cell-note", MODEL_META[m].note));
      const fmtSd = (v, sd) => currentSplit === "chrono" ? v.toFixed(4) : `${v.toFixed(4)} ± ${sd.toFixed(3)}`;
      tr.append(
        tdName,
        el("td", "num", fmtSd(vals.auc, vals.auc_std)),
        el("td", "num", fmtSd(vals.pr_auc, vals.pr_auc_std)),
        el("td", "num", `${(vals.r10 * 100).toFixed(1)}%`),
        el("td", "num", `${(vals.r20 * 100).toFixed(1)}%`)
      );
      return tr;
    }));
  }

  function renderShapAndChina() {
    if (!resultsData) return;
    const gs = resultsData.shap_group_shares;
    elements.shapShareBadge.textContent = `Trading ${gs["Market trading"]}% · Text ${gs["Announcement"]}%`;

    elements.shapBars.replaceChildren(...resultsData.shap.map(item => {
      const row = el("div", "bar-row");
      const lbl = el("div", "bar-row-label");
      lbl.append(el("strong", "", item.label), el("span", "", item.group));
      const track = el("div", "bar-track");
      const svg = svgEl("svg", {viewBox: "0 0 100 10", preserveAspectRatio: "none"});
      svg.append(svgEl("rect", {x: 0, y: 0, width: Math.max(2, item.pct_of_top), height: 10, rx: 5, class: item.group === "Trading" ? "bar-fill-trading" : "bar-fill-ann"}));
      track.append(svg);
      row.append(lbl, track, el("span", "bar-val", item.value.toFixed(2)));
      return row;
    }));

    const tbl = el("table", "data-table");
    const thead = el("thead");
    const hr = el("tr");
    ["Model", "China Random", "China Unseen", "India Random", "India Unseen"].forEach((h, i) => hr.append(el("th", i ? "num" : "", h)));
    thead.append(hr);
    const tbody = el("tbody");
    const rg = resultsData.rigor;
    ["Logit", "CatBoost", "BERT+MIL", "BERT+MIL+MLP"].forEach(m => {
      const tr = el("tr", m === "Logit" ? "row-best" : "");
      let chRnd, chGrp, inRnd, inGrp;
      if ((m === "Logit" || m === "CatBoost") && rg) {
        chRnd = `${rg.china_random[m].AUC.mean.toFixed(3)} (50sp)`;
        chGrp = `${rg.china_grouped[m].AUC.mean.toFixed(3)} (50sp)`;
        inRnd = `${rg.india_random[m].AUC.mean.toFixed(3)} (50sp)`;
        inGrp = `${rg.india_grouped[m].AUC.mean.toFixed(3)} (50sp)`;
      } else {
        chRnd = `${resultsData.china.random_auc[m].toFixed(3)} (paper)`;
        chGrp = "—";
        inRnd = `${resultsData.splits.random.models[m].auc.toFixed(3)} (5sp)`;
        inGrp = `${resultsData.splits.grouped.models[m].auc.toFixed(3)} (5sp)`;
      }
      tr.append(
        el("td", "", m),
        el("td", "num", chRnd),
        el("td", "num", chGrp),
        el("td", "num", inRnd),
        el("td", "num", inGrp)
      );
      tbody.append(tr);
    });
    tbl.append(thead, tbody);
    elements.chinaIndiaTable.replaceChildren(tbl);

    // 50-split CI summary & violation-type breakdown
    if (rg && elements.ciSummaryTbody) {
      const ciRows = [
        ["China S1 · Random (94.1% overlap)", rg.china_random],
        ["China S1 · Grouped (0% overlap)", rg.china_grouped],
        ["India v2 · Random (99.9% overlap)", rg.india_random],
        ["India v2 · Grouped (0% overlap)", rg.india_grouped],
      ];
      elements.ciSummaryTbody.replaceChildren(...ciRows.map(([name, blk]) => {
        const d = blk.paired_AUC_cb_minus_logit;
        const tr = el("tr", name.includes("Grouped") ? "row-best" : "");
        tr.append(
          el("td", "", name),
          el("td", "num", `${blk.Logit.AUC.mean.toFixed(3)} [${blk.Logit.AUC.p025.toFixed(2)}–${blk.Logit.AUC.p975.toFixed(2)}]`),
          el("td", "num", `${blk.CatBoost.AUC.mean.toFixed(3)} [${blk.CatBoost.AUC.p025.toFixed(2)}–${blk.CatBoost.AUC.p975.toFixed(2)}]`),
          el("td", "num", `${d.mean_diff_cb_minus_logit >= 0 ? "+" : ""}${d.mean_diff_cb_minus_logit.toFixed(3)} [${d.nadeau_bengio_ci95[0].toFixed(3)}, ${d.nadeau_bengio_ci95[1].toFixed(3)}]`),
          el("td", "num", `${d.nadeau_bengio_p.toFixed(4)} (${Math.round(d.cb_win_rate * 100)}%)`)
        );
        return tr;
      }));
    }

    if (rg && elements.vtypeTbody) {
      const vtRows = [
        ["All expanded-v2", `${rg.lopo_all17.n_pos_isins} / ${rg.lopo_all17.n_pos}`, rg.lopo_all17],
        ["Excl. INDUSINDBK (disposed of)", `16 / ${rg.lopo_excl_indusindbk.n_pos}`, rg.lopo_excl_indusindbk],
        ["Trade-based manipulation (PFUTP)", `${rg.lopo_by_type.trade_based_pfutp.n_pos_isins} / ${rg.lopo_by_type.trade_based_pfutp.n_pos_rows}`, rg.lopo_by_type.trade_based_pfutp.vs_peer_controls],
        ["Financial / disclosure violations", `${rg.lopo_by_type.info_financial_pfutp.n_pos_isins} / ${rg.lopo_by_type.info_financial_pfutp.n_pos_rows}`, rg.lopo_by_type.info_financial_pfutp.vs_peer_controls],
      ];
      elements.vtypeTbody.replaceChildren(...vtRows.map(([name, cnt, m]) => {
        const tr = el("tr", name.startsWith("Trade") ? "row-best" : "");
        tr.append(
          el("td", "", name),
          el("td", "num", cnt),
          el("td", "num", `${m.Logit.AUC.toFixed(3)} (${m.Logit["PR-AUC"].toFixed(3)})`),
          el("td", "num", `${(m.Logit["Recall@20%"] * 100).toFixed(1)}%`),
          el("td", "num", `${m.CatBoost.AUC.toFixed(3)} (${m.CatBoost["PR-AUC"].toFixed(3)})`),
          el("td", "num", `${(m.CatBoost["Recall@20%"] * 100).toFixed(1)}%`)
        );
        return tr;
      }));
    }

    // Two-Clock point-in-time label availability & PU contamination
    const tc = resultsData.two_clock;
    if (tc && elements.twoClockAvailTbody) {
      elements.twoClockAvailTbody.replaceChildren(...tc.availability.map(a => {
        const tr = el("tr", a.cutoff === "2020-12-31" ? "row-best" : "");
        tr.append(
          el("td", "", a.cutoff),
          el("td", "num", `${a.public_pos_isins_by_cutoff} / ${a.total_pos_isins_in_panel} (${a.public_trade_based_isins}T / ${a.public_info_fin_isins}I)`),
          el("td", "num", `${a.pre_cutoff_pos_months_public} / ${a.pre_cutoff_pos_months_eventual}`),
          el("td", "num", `${a.pct_pre_cutoff_labels_public.toFixed(1)}%`)
        );
        return tr;
      }));
    }
    if (tc && elements.twoClockDiscTbody) {
      elements.twoClockDiscTbody.replaceChildren(...tc.order_discovery.filter(e => e.cutoff >= "2022-06-30").map(e => {
        const b = e.feature_sets.base_9;
        const tr = el("tr", e.cutoff === "2024-12-31" ? "row-best" : "");
        tr.append(
          el("td", "", `${e.cutoff} (${e.n_public_pos_isins} → ${e.n_future_pos_isins} cos)`),
          el("td", "num", b.two_clock_censored.Logit.AUC.toFixed(3)),
          el("td", "num", b.two_clock_realtime_neg_future_as_0.Logit.AUC.toFixed(3)),
          el("td", "num", b.two_clock_censored.CatBoost.AUC.toFixed(3)),
          el("td", "num", b.two_clock_realtime_neg_future_as_0.CatBoost.AUC.toFixed(3))
        );
        return tr;
      }));
    }

    // Phase 5 ablations
    const baseR10L = resultsData.ablations[0].chrono_logit_r10;
    elements.ablationTbody.replaceChildren(...resultsData.ablations.map(a => {
      const tr = el("tr", a.key === "H1_car_12m" || a.key === "H2_exante_text_car6m" ? "row-best" : "");
      const tdName = el("td");
      tdName.append(el("div", "", a.label), el("span", "cell-note", a.note));
      const r10Cls = a.chrono_logit_r10 > baseR10L + 0.05 ? "num delta-up" : "num";
      tr.append(
        tdName,
        el("td", "num", a.grp_logit_pr.toFixed(4)),
        el("td", "num", `${(a.grp_logit_r10 * 100).toFixed(1)}%`),
        el("td", r10Cls, `${(a.chrono_logit_r10 * 100).toFixed(1)}%`),
        el("td", "num", `${(a.chrono_cb_r10 * 100).toFixed(1)}%`)
      );
      return tr;
    }));
  }

  function renderExplorerStats() {
    if (!resultsData) return;
    const counts = {governance: 0, expost_alert: 0, boilerplate: 0, corporate_update: 0};
    for (const r of resultsData.attention) counts[r.category] = (counts[r.category] || 0) + 1;
    elements.explorerStats.replaceChildren(
      kpiCard("Test-Positive Months", String(resultsData.attention.length), "Active in 2021–2023 forward test", "accent-blue"),
      kpiCard("Real Warning Signs", String(counts.governance), "MD/auditor exits & governance events", "accent-green"),
      kpiCard("Exchange Alerts", String(counts.expost_alert), "Posted after a sudden price/volume spike", "accent-amber"),
      kpiCard("Routine Boilerplate", String(counts.boilerplate), "Trading Window, Reg 74(5) & calendar noise", "accent-red")
    );
  }

  function renderExplorer() {
    if (!resultsData) return;
    const q = (elements.explorerSearch.value || "").trim().toLowerCase();
    const filtered = resultsData.attention.filter(item => {
      if (currentExpFilter !== "all" && item.category !== currentExpFilter) return false;
      if (!q) return true;
      return `${item.symbol} ${item.month} ${item.desc} ${item.text}`.toLowerCase().includes(q);
    });
    elements.explorerCount.textContent = `Showing ${filtered.length} of ${resultsData.attention.length} flagged test months (sorted highest AI risk score first).`;
    if (!filtered.length) {
      elements.explorerList.replaceChildren(el("p", "guide", "No matching announcements found. Try clearing your search or selecting 'All'."));
      return;
    }
    elements.explorerList.replaceChildren(...filtered.map(item => {
      const card = el("article", "alert-card");
      const meta = CAT_META[item.category] || CAT_META.corporate_update;

      const head = el("div", "alert-head");
      const title = el("div", "alert-title");
      title.append(
        el("span", "alert-sym", item.symbol),
        el("span", "alert-date", `${item.month} · filed ${item.date}`),
        el("span", `chip ${meta.chip}`, meta.label)
      );

      const meter = el("div", "risk-meter");
      const svg = svgEl("svg", {viewBox: "0 0 100 8", preserveAspectRatio: "none"});
      const barCls = item.prob >= 0.6 ? "risk-high" : (item.prob >= 0.35 ? "risk-mid" : "risk-low");
      svg.append(
        svgEl("rect", {x: 0, y: 0, width: 100, height: 8, rx: 4, class: "risk-bg"}),
        svgEl("rect", {x: 0, y: 0, width: Math.max(3, Math.round(item.prob * 100)), height: 8, rx: 4, class: barCls})
      );
      meter.append(el("span", "", `Risk ${(item.prob * 100).toFixed(0)}%`), svg);
      head.append(title, meter);

      const foot = el("div", "alert-foot");
      foot.append(
        el("span", "", `AI attention weight: ${(item.weight * 100).toFixed(0)}% (chosen from ${item.bag_size} announcement${item.bag_size === 1 ? "" : "s"} that month)`),
        el("span", "", meta.tip)
      );
      card.append(head, el("div", "alert-desc", item.desc), el("p", "alert-text", item.text), foot);
      return card;
    }));
  }

  async function loadResultsData() {
    try {
      const resp = await fetch("/results-data.json");
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      resultsData = await resp.json();
      renderOverview();
      renderSplitResults();
      renderShapAndChina();
      renderExplorerStats();
      renderExplorer();
    } catch (error) {
      elements.overviewKpis.replaceChildren(kpiCard("Results Snapshot", "Unavailable", error.message, "accent-red"));
    }
  }

  /* ==================== EXISTING EVIDRAVA CONSOLE (PRESERVED) ==================== */
  function setConnection(state, text) {
    elements.connection.className = `connection ${state}`;
    elements.connection.textContent = text;
  }

  function renderJson(value, error = false) {
    elements.resultJson.textContent = JSON.stringify(value, null, 2);
    elements.resultJson.className = error ? "result-error" : "";
  }

  function setResult(label, summary, value, error = false) {
    elements.resultStatus.textContent = label;
    elements.resultSummary.textContent = summary;
    renderJson(value, error);
  }

  async function request(path, options = {}) {
    const headers = {...(options.headers || {})};
    if (options.body !== undefined && !headers["Content-Type"]) headers["Content-Type"] = "application/json";
    const response = await fetch(`${apiBase}${path}`, {...options, headers});
    let body;
    try { body = await response.json(); } catch { body = {error: {code: "INVALID_RESPONSE", message: "Local service did not return JSON."}}; }
    if (!response.ok) {
      const message = body?.error?.message || `Request failed with ${response.status}`;
      throw Object.assign(new Error(message), {body, status: response.status});
    }
    return body;
  }

  function statusCard(label, value, state = "pending") {
    const node = el("article", `status-card ${state}`);
    node.append(el("span", "", label), el("strong", "", value));
    return node;
  }

  async function loadStatus() {
    try {
      const data = await request("/api/v1/project-status", {headers: {}});
      const research = data.research_status || {};
      const screening = data.screening || {};
      const sourcePreparation = data.source_preparation || {};
      const screeningQueue = data.screening_queue || {};
      const screeningState = screening.input_integrity === "VALID"
        ? (screening.status === "READY_FOR_SCOPE_REVIEW" ? "good" : "pending")
        : "error";
      const screeningLabel = `${screening.completed_attempts || 0} / ${screening.expected_records || 30} completed · ${screening.status || "Unknown"}`;
      elements.statusCards.replaceChildren(
        statusCard("Protocol", research.protocol || "Unknown", research.protocol === "FROZEN" ? "good" : "pending"),
        statusCard("Research decision", research.research_decision || "NOT_EVALUATED", "pending"),
        statusCard("Reviewer", research.reviewer_confirmed ? "Confirmed" : "Unconfirmed", research.reviewer_confirmed ? "good" : "pending"),
        statusCard("Source material", `${sourcePreparation.records_acquired || 0} / ${sourcePreparation.expected_records || 30} prepared`, sourcePreparation.status === "COMPLETE" ? "good" : "pending"),
        statusCard("Screening queue", screeningQueue.status === "SOURCE_QUEUE_READY" ? `${screeningQueue.records_ready || 0} ready` : "Not built", screeningQueue.status === "SOURCE_QUEUE_READY" ? "good" : "pending"),
        statusCard("Screening", screeningLabel, screeningState)
      );
      setConnection("ok", "Local stack connected");
    } catch (error) {
      elements.statusCards.replaceChildren(statusCard("Local stack", "Unavailable", "pending"));
      setConnection("error", "Offline view");
      setResult("Connection error", error.message, error.body || {error: error.message}, true);
    }
  }

  async function loadTemplates() {
    try {
      const data = await request("/api/v1/templates", {headers: {}});
      elements.frameCsv.value = data.candidate_frame_csv || "";
      elements.protocolJson.value = data.frozen_protocol_json || "";
      lastManifest = null;
      elements.downloadManifest.disabled = true;
      setResult("DRAFT templates loaded", "The protocol remains DRAFT and cannot produce a selection manifest.", data);
    } catch (error) {
      setResult("Template error", error.message, error.body || {error: error.message}, true);
    }
  }

  async function validateFrame() {
    try {
      const data = await request("/api/v1/frame/check", {method: "POST", body: JSON.stringify({frame_csv: elements.frameCsv.value})});
      const report = data.report || {};
      setResult(report.status || "Frame checked", "This result is structural only; research remains NOT_EVALUATED.", data, report.status === "INVALID");
    } catch (error) {
      setResult("Frame rejected", error.message, error.body || {error: error.message}, true);
    }
  }

  async function fileAsBase64(file) {
    const buffer = await file.arrayBuffer();
    const bytes = new Uint8Array(buffer);
    const chunkSize = 0x8000;
    let binary = "";
    for (let offset = 0; offset < bytes.length; offset += chunkSize) {
      binary += String.fromCharCode(...bytes.subarray(offset, offset + chunkSize));
    }
    return btoa(binary);
  }

  async function validateWorkbook() {
    const file = elements.workbookFile.files && elements.workbookFile.files[0];
    if (!file) {
      setResult("Workbook required", "Choose a v3.3 .xlsx copy before running a preparation check.", {error: {code: "WORKBOOK_REQUIRED", message: "No workbook file was selected."}}, true);
      return;
    }
    if (file.size > 20_000_000) {
      setResult("Workbook too large", "The local pilot checker accepts a workbook of up to 20 MB.", {error: {code: "WORKBOOK_TOO_LARGE", message: "Selected file exceeds 20 MB."}}, true);
      return;
    }
    const originalLabel = elements.checkWorkbook.textContent;
    elements.checkWorkbook.disabled = true;
    elements.checkWorkbook.textContent = "Checking temporary copy…";
    try {
      const workbookBase64 = await fileAsBase64(file);
      const payload = {workbook_base64: workbookBase64};
      if (elements.sessionsCsv.value.trim()) payload.sessions_csv = elements.sessionsCsv.value;
      if (elements.selectionManifestJson.value.trim()) payload.selection_manifest_json = elements.selectionManifestJson.value;
      const data = await request("/api/v1/workbook/check", {method: "POST", body: JSON.stringify(payload)});
      const report = data.report || {};
      const errorCount = (report.diagnostics || []).filter(item => item.severity === "error").length;
      setResult(report.validation_status || "Workbook checked", `${errorCount} structural error(s) reported. Formula results were not recalculated; research remains NOT_EVALUATED.`, data, report.validation_status === "INVALID");
    } catch (error) {
      setResult("Workbook rejected", error.message, error.body || {error: error.message}, true);
    } finally {
      elements.checkWorkbook.disabled = false;
      elements.checkWorkbook.textContent = originalLabel;
    }
  }

  async function drawSample() {
    try {
      const data = await request("/api/v1/sample/draw", {method: "POST", body: JSON.stringify({frame_csv: elements.frameCsv.value, protocol_json: elements.protocolJson.value})});
      lastManifest = data.selection_manifest || null;
      elements.downloadManifest.disabled = !lastManifest;
      const report = data.report || {};
      setResult(report.status || "Selection created", "The manifest is a configuration artifact; research remains NOT_EVALUATED.", data);
    } catch (error) {
      lastManifest = null;
      elements.downloadManifest.disabled = true;
      setResult("Draw rejected", error.message, error.body || {error: error.message}, true);
    }
  }

  function downloadManifest() {
    if (!lastManifest) return;
    const blob = new Blob([JSON.stringify(lastManifest, null, 2) + "\n"], {type: "application/json"});
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "selection-manifest.json";
    link.click();
    URL.revokeObjectURL(url);
  }

  // Event bindings
  document.querySelectorAll(".nav-tab").forEach(btn => btn.addEventListener("click", () => switchTab(btn.dataset.tab)));
  document.querySelectorAll("[data-goto]").forEach(btn => btn.addEventListener("click", () => switchTab(btn.dataset.goto)));
  document.querySelectorAll("[data-case-filter]").forEach(btn => btn.addEventListener("click", () => {
    currentCaseFilter = btn.dataset.caseFilter;
    document.querySelectorAll("[data-case-filter]").forEach(b => b.classList.toggle("active", b === btn));
    renderCases();
  }));
  document.querySelectorAll("[data-split]").forEach(btn => btn.addEventListener("click", () => {
    currentSplit = btn.dataset.split;
    document.querySelectorAll("[data-split]").forEach(b => b.classList.toggle("active", b === btn));
    renderSplitResults();
  }));
  document.querySelectorAll("[data-exp-filter]").forEach(btn => btn.addEventListener("click", () => {
    currentExpFilter = btn.dataset.expFilter;
    document.querySelectorAll("[data-exp-filter]").forEach(b => b.classList.toggle("active", b === btn));
    renderExplorer();
  }));
  elements.explorerSearch.addEventListener("input", renderExplorer);

  elements.refreshStatus.addEventListener("click", loadStatus);
  elements.checkWorkbook.addEventListener("click", validateWorkbook);
  elements.loadTemplates.addEventListener("click", loadTemplates);
  elements.checkFrame.addEventListener("click", validateFrame);
  elements.drawSample.addEventListener("click", drawSample);
  elements.downloadManifest.addEventListener("click", downloadManifest);

  loadResultsData();
  loadStatus();
  loadTemplates();
})();
