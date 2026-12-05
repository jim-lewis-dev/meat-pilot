/* Offline analysis screens. The Python engine grades observations and all scenarios. */
(() => {
  "use strict";

  let mp;
  let activeDialog = null;
  let range = {preset: "last", start: "", end: ""};
  let scenario = null;
  let modelEvent = null;

  const currentModel = () => mp.state.models.find(v => v.id === mp.state.selected_model);
  const metric = id => mp.state.catalog.find(m => m.id === Number(id));
  const percent = n => (n * 100).toFixed(2) + "%";
  const errorText = err => err.message || String(err);

  function node(tag, cls = "", text = null) {
    const result = document.createElement(tag);
    if (cls) result.className = cls;
    if (text !== null) result.textContent = String(text);
    return result;
  }
  function box(cls, ...children) {
    const result = node("div", cls);
    result.append(...children);
    return result;
  }
  function button(text, run, cls = "") {
    const result = node("button", cls, text);
    result.type = "button";
    result.addEventListener("click", run);
    return result;
  }
  function input(type, value) {
    const control = node("input");
    control.type = type;
    control.value = value ?? "";
    if (type === "number") control.step = "any";
    return control;
  }
  function select(items, value, change) {
    const control = node("select");
    for (const [id, caption] of items) {
      const option = node("option", "", caption);
      option.value = id;
      control.append(option);
    }
    control.value = value;
    if (change) control.addEventListener("change", () => change(control.value));
    return control;
  }
  function field(title, child) {
    const label = node("label", "field ax-field");
    child.setAttribute("aria-label", title);
    label.append(node("span", "", title), child);
    return label;
  }
  function ledger(text, value, cls = "") {
    return box("ax-line " + cls, node("span", "", text), node("strong", "", value));
  }
  const pts = number => number == null ? "—" : mp.pts(number);
  const signed = number => number == null ? "—" : mp.delta(number);
  const tone = number => number == null || number === 0 ? "" : number > 0 ? "ax-up" : "ax-down";
  function page(title, ...children) {
    const area = node("section", "ax-view");
    area.append(node("h1", "page-title", title), ...children);
    mp.root.replaceChildren(area);
    return area;
  }
  function call(action, target = null) {
    try {
      return action();
    } catch (err) {
      if (target) target.textContent = errorText(err);
      else mp.toast(errorText(err), true);
    }
  }
  function dialog(title, ...content) {
    if (activeDialog) closeDialog();
    const dlg = node("dialog", "ax-dialog");
    const head = box("ax-dialog-head", node("h2", "", title), button("Close", closeDialog, "quiet"));
    dlg.setAttribute("aria-label", title);
    dlg.append(head, ...content);
    document.body.append(dlg);
    const previousFocus = document.activeElement;
    dlg.addEventListener("close", () => {
      if (activeDialog === dlg) activeDialog = null;
      dlg.remove();
      if (previousFocus && previousFocus.isConnected) previousFocus.focus({preventScroll: true});
    }, {once: true});
    activeDialog = dlg;
    dlg.showModal();
    return dlg;
  }
  function closeDialog() {
    if (!activeDialog) return false;
    const old = activeDialog;
    activeDialog = null;
    old.close();
    return true;
  }
  function status() {
    const result = node("p", "ax-error");
    result.setAttribute("role", "alert");
    return result;
  }

  function comparisonRange() {
    if (range.preset === "custom") return [range.start, range.end];
    const cutoff = mp.state.cutoff || mp.state.snapshot.as_of;
    const stamps = [...new Set(mp.state.observations.map(r => r.timestamp)
      .filter(t => !cutoff || t <= cutoff))].sort();
    if (!stamps.length) return ["", ""];
    const first = stamps[0];
    // Treat local timestamps as civil time, including across daylight-saving boundaries.
    const prior = new Date(Date.parse(first.replace(" ", "T") + "Z") - 1000)
      .toISOString().slice(0, 19).replace("T", " ");
    const start = range.preset === "all" || stamps.length === 1 ? prior : stamps[stamps.length - 2];
    return [start, stamps[stamps.length - 1]];
  }
  function changesPage() {
    const [start, end] = comparisonRange();
    const actions = box("ax-buttons",
      button("Last update", () => { range.preset = "last"; changesPage(); },
        range.preset === "last" ? "ax-selected" : "quiet"),
      button("All history", () => { range.preset = "all"; changesPage(); },
        range.preset === "all" ? "ax-selected" : "quiet"));
    const from = input("datetime-local", start.replace(" ", "T"));
    const through = input("datetime-local", end.replace(" ", "T"));
    from.step = through.step = "1";
    const error = status();
    const compare = () => {
      if (!from.value || !through.value) {
        error.textContent = "Choose both dates and times.";
        return;
      }
      range = {preset: "custom", start: from.value.replace("T", " "), end: through.value.replace("T", " ")};
      changesPage();
    };
    const limits = node("details", "ax-disclosure card");
    limits.open = range.preset === "custom";
    limits.append(node("summary", "", "Comparison dates"),
      box("ax-stack", field("From", from), field("Through", through), button("Compare", compare, "primary")));
    const content = page("Changes", actions, limits, error);
    if (!start || !end) {
      content.append(node("p", "ax-muted", "Record a test to see its effect on your body score."));
      return;
    }
    const report = call(() => mp.api("changes", {start, end}), error);
    if (!report) return;
    const hero = box("ax-hero",
      node("span", "", "Body score change"),
      node("strong", "", signed(report.delta)),
      node("span", "", pts(report.before) + " → " + pts(report.after)));
    content.append(hero, node("p", "ax-muted ax-range", start + "  →  " + end));
    const rows = box("ax-list");
    for (const r of report.rows) {
      const details = node("details", "ax-item");
      const summary = node("summary", "ax-summary");
      summary.append(box("ax-labels", node("strong", "", r.name), node("small", "", r.kind)),
        node("strong", "ax-points " + tone(r.credit), signed(r.credit)));
      details.append(summary, box("ax-detail",
        ledger("Category", r.group),
        ledger("Test grade", pts(r.before) + " → " + pts(r.after))));
      rows.append(details);
    }
    if (report.rows.length) content.append(rows);
    else content.append(node("p", "ax-muted", "No scored tests changed in this interval."));
    if (report.delta == null) {
      content.append(node("p", "ax-muted", "This version requires full coverage at both endpoints to assign body points."));
    } else if (report.rows.length) {
      content.append(node("p", "ax-muted", "First measurements add coverage. Results at the same time share interaction points. The displayed contributions sum to the change."));
    }
  }

  function clearScenario() {
    scenario = null;
  }
  function whatIfPage() {
    const key = [mp.state.file_name, mp.state.selected_model, mp.state.cutoff].join("\u001f");
    if (!scenario || scenario.key !== key) {
      const recorded = Object.values(mp.state.snapshot.metrics)
        .some(m => m.active && m.current && m.current.value !== "U");
      scenario = {key, targets: {}, assistance: {}, filter: recorded ? "measured" : "first", selected: null};
    }
    const group = select([["measured","Measured tests"],["first","First results"],["all","All tests"]],
      scenario.filter, v => { scenario.filter = v; scenario.selected = null; whatIfPage(); });
    const rowsView = box("ax-list");
    const content = page("What if?", box("ax-heading-row", field("Show", group),
      box("ax-baseline", node("small", "", "Current body score"), node("strong", "", pts(mp.state.snapshot.overall)))),
      node("p", "ax-muted", "Each row changes one result. Tap a test to try your own target."), rowsView);
    const projection = () => mp.api("sensitivity", {targets: scenario.targets, assist_targets: scenario.assistance});
    function refreshRows() {
      const all = projection();
      const rows = all.filter(r => {
        const measured = r.current !== null && r.current !== "U";
        return scenario.filter === "all" || (scenario.filter === "measured") === measured;
      });
      const fragment = document.createDocumentFragment();
      for (const r of rows) {
        const m = metric(r.id);
        const raw = r.current == null ? "Unmeasured" : mp.fmt(m, r.current);
        const target = r.target == null ? "—" : mp.fmt(m, r.target);
        const assistance = r.kind === "Assistance target";
        const rawChange = assistance ? r.assistance_before + " → " + r.assistance_after + " lb assist" : raw + " → " + target;
        const item = node("details", "ax-item");
        item.dataset.metricId = r.id;
        const summary = node("summary", "ax-summary");
        summary.append(box("ax-labels", node("strong", "", r.name), node("small", "", rawChange)),
          box("ax-impact", node("strong", "ax-points " + tone(r.body_delta), signed(r.body_delta)), node("small", "", "body pts")));
        item.append(summary);
        function updateDetail() {
          if (!item.open) return;
          for (const other of rowsView.querySelectorAll("details[open]")) if (other !== item) other.open = false;
          scenario.selected = r.id;
          if (item.children.length === 1) item.append(scenarioDetail(r, m, refreshRows));
        }
        item.addEventListener("toggle", () => {
          if (item.open) updateDetail();
          else if (scenario.selected === r.id) scenario.selected = null;
        });
        if (scenario.selected === r.id) {
          item.open = true;
          item.append(scenarioDetail(r, m, refreshRows));
        }
        fragment.append(item);
      }
      if (!rows.length) fragment.append(node("p", "ax-muted", "No matching tests. Choose another filter to see more targets."));
      rowsView.replaceChildren(fragment);
    }
    call(refreshRows);
    return content;
  }
  function scenarioDetail(r, m, refreshRows) {
    const e = currentModel().events.find(event => event.ids.includes(r.id));
    const detail = box("ax-detail");
    const values = (before, after, gain) => pts(before) + " → " + pts(after) + " (" + signed(gain) + ")";
    detail.append(node("small", "ax-eyebrow", r.kind), ledger("Test grade", values(r.before, r.after, r.test_delta)));
    if (e.ids.length === 2) detail.append(ledger("Paired grade", values(r.paired_before, r.paired_after, r.paired_delta)));
    detail.append(ledger(r.group, values(r.category_before, r.category_after, r.category_delta)),
      ledger("Body", values(r.body_before, r.body_after, r.body_delta)));
    const entry = input("text", r.target == null ? "" : mp.fmt(m, r.target, false));
    entry.inputMode = m.kind === "duration" || m.kind === "signed" ? "text" : "decimal";
    const error = status();
    function tryTarget(raw, assist) {
      const old = [scenario.targets, scenario.assistance];
      scenario.targets = {...old[0]};
      scenario.assistance = {...old[1]};
      delete scenario.targets[r.id]; delete scenario.assistance[r.id];
      if (raw !== null) scenario.targets[r.id] = raw;
      if (assist !== null) scenario.assistance[r.id] = assist;
      try {
        refreshRows();
        const updated = mp.root.querySelector('details[data-metric-id="' + r.id + '"]');
        if (updated) updated.scrollIntoView({block:"nearest"});
      } catch (err) {
        [scenario.targets, scenario.assistance] = old;
        error.textContent = errorText(err);
      }
    }
    detail.append(field("Custom target (" + m.unit + ")", entry), box("ax-buttons",
      button("Try target", () => tryTarget(entry.value, null), "primary"),
      button("Use default", () => tryTarget(null, null), "quiet")));
    if (e.assist && r.current === 0 && r.body_weight > 0 && r.assistance_before > 0) {
      const assistance = input("number", scenario.assistance[r.id] ?? r.assistance_before);
      const plate = button("15 lb less", () => tryTarget(null, r.assistance_before - 15), "quiet");
      plate.disabled = r.assistance_before <= 15;
      detail.append(field("Six-rep assistance at " + r.body_weight + " lb body weight (lb)", assistance),
        box("ax-buttons", button("Try assistance", () => tryTarget(null, assistance.value), "primary"), plate));
    }
    detail.append(error);
    return detail;
  }

  function chart(points, event, m) {
    if (points.length < 2) return null;
    const width = 330, height = 128;
    const left = 41, right = 8, top = 11, bottom = 25;
    const min = points[0][0], max = points[points.length - 1][0];
    const maxGrade = Math.max(...points.map(point => point[1]));
    if (max <= min || maxGrade <= 0) return null;
    const x = raw => left + (raw - min) / (max - min) * (width - left - right);
    const y = grade => height - bottom - grade / maxGrade * (height - top - bottom);
    const svgNS = "http://www.w3.org/2000/svg";
    function shape(type, attrs, text) {
      const result = document.createElementNS(svgNS, type);
      Object.entries(attrs).forEach(([k, v]) => result.setAttribute(k, String(v)));
      if (text !== undefined) result.textContent = text;
      return result;
    }
    const svg = shape("svg", {viewBox: "0 0 330 128", class:"ax-curve", role:"img",
      "aria-label":event.name + " grade by raw measurement"});
    for (const g of [0, maxGrade/2, maxGrade]) {
      svg.append(shape("line", {x1:left, x2:width-right, y1:y(g), y2:y(g), stroke:"#dbe4dd"}),
        shape("text", {x:left-5, y:y(g)+3, "text-anchor":"end"}, String(Math.round(g))));
    }
    svg.append(shape("polyline", {points:points.map(([r,g]) => x(r) + "," + y(g)).join(" "),
      fill:"none", stroke:"#226a4a", "stroke-width":2}));
    for (const [r,g] of event.knots) {
      if (r !== null && r >= min && r <= max) svg.append(shape("circle", {cx:x(r), cy:y(g), r:2.8, fill:"#226a4a"}));
    }
    svg.append(shape("text", {x:left, y:height-6}, mp.fmt(m, min)),
      shape("text", {x:width-right, y:height-6, "text-anchor":"end"}, mp.fmt(m, max)));
    return svg;
  }
  function modelsPage() {
    const version = currentModel();
    const first = version.events.find(e => e.name === modelEvent) || version.events[0];
    const versionPick = select(mp.state.models.map(v => [v.id, v.name + " [" + v.id + "]"]), version.id,
      value => call(() => { mp.api("select_model", {id:value}); modelEvent = null; mp.refresh(); }));
    const clone = button("Create version", () => modelEditor(version), "primary");
    clone.disabled = version.id === "1.1";
    const list = node("section", "ax-stack");
    const content = page("Models", field("Scoring version", versionPick), node("p", "ax-muted", version.description),
      box("ax-buttons", clone, button("Import", () => mp.pick("modelImport"), "quiet"),
        button("Export", () => mp.pick("modelExport:" + version.id), "quiet")),
      box("ax-heading-row", node("h2", "", "Weights and benchmarks"), button("Add test", () => addTest(mp), "quiet")), list);
    const total = version.groups.reduce((sum,g) => sum + g.weight, 0);
    for (const g of version.groups) {
      const group = node("details", "ax-group");
      const events = version.events.filter(e => e.group === g.name);
      const weight = events.reduce((sum,e) => sum + e.weight, 0);
      const heading = node("summary", "ax-summary");
      heading.append(node("strong", "", g.name), node("strong", "ax-points", percent(g.weight/total)));
      group.append(heading);
      group.open = !!first && first.group === g.name;
      const detail = box("ax-detail", ledger("Category exponent", g.power), ledger("Body exponent", version.body_power));
      for (const event of events) {
        const item = node("details", "ax-event");
        const line = node("summary", "ax-summary");
        line.append(node("span", "", event.name), node("strong", "ax-points", percent(event.weight/weight)));
        item.append(line);
        const load = () => {
          if (item.children.length !== 1) return;
          const m = metric(event.ids[0]);
          const body = box("ax-detail", node("p", "", event.rationale || m.protocol));
          const curve = call(() => mp.api("curve", {id:m.id,version:version.id}));
          const svg = curve && chart(curve,event,m);
          if (svg) body.append(svg);
          const table = node("table", "ax-bench");
          const head = table.createTHead().insertRow();
          head.append(node("th", "", "Measurement"), node("th", "", "Grade"));
          const tb = table.createTBody();
          event.knots.forEach(([raw, grade]) => {
            const row = tb.insertRow();
            row.insertCell().textContent = raw === null ? "Zero speed" : mp.fmt(m,raw);
            row.insertCell().textContent = pts(grade);
          });
          body.append(table, node("small", "ax-muted", event.tail === "cap"
            ? "Grade plateaus at the final benchmark." : "Beyond the last benchmark, additional points grow logarithmically."));
          if (event.ids.length === 2) body.append(node("small", "ax-muted",
            "Weaker side contributes " + percent(version.side_low_weight) + " of the paired grade."));
          item.append(body);
        };
        item.addEventListener("toggle", () => {
          if (item.open) {
            modelEvent = event.name;
            load();
          }
        });
        if (first && first.name === event.name) {
          item.open = true;
          load();
        }
        detail.append(item);
      }
      group.append(detail);
      list.append(group);
    }
    return content;
  }

  function modelEditor(version) {
    const draft = JSON.parse(JSON.stringify(version));
    const base = version.id + ".custom";
    draft.id = base;
    for (let n = 2; mp.state.models.some(v => v.id === draft.id); n++) draft.id = base + n;
    draft.name += " custom";
    const id = input("text", draft.id);
    const name = input("text", draft.name);
    const body = box("ax-stack");
    const error = status();
    const advanced = button("Edit full JSON", switchMode, "quiet");
    const submit = button("Publish version", publish, "primary");
    let json = null;
    let setControls = () => {};
    function readHeader() {
      draft.id = id.value.trim(); draft.name = name.value.trim();
      if (!draft.id || !draft.name) throw new Error("Enter a version ID and a name.");
      if (mp.state.models.some(v => v.id === draft.id)) throw new Error("A model with that ID already exists.");
    }
    function num(value, name) {
      if (value.trim() === "" || !Number.isFinite(Number(value))) throw new Error("Enter a number for " + name + ".");
      return Number(value);
    }
    function graphical(initial) {
      const options = [];
      for (const [idx,g] of draft.groups.entries()) {
        options.push(["g"+idx,"Category · " + g.name]);
        draft.events.forEach((e,i) => {
          if (e.group === g.name) options.push(["e"+i,"Test · " + e.name]);
        });
      }
      if (!options.length) throw new Error("Define at least one category and one event.");
      let selected = options.some(([v]) => v === initial) ? initial : options[0][0];
      const details = box("ax-stack");
      const picker = select(options,selected,value => {
        try {
          setControls();
          selected = value;
          error.textContent = "";
          fill();
        } catch (err) {
          picker.value = selected;
          error.textContent = errorText(err);
        }
      });
      function fill() {
        const isEvent = selected[0] === "e";
        const item = (isEvent ? draft.events : draft.groups)[Number(selected.slice(1))];
        const w = input("number",item.weight);
        const en = input("number",item.power);
        details.replaceChildren(field("Relative weight",w));
        if (!isEvent) details.append(field("Category power-mean exponent",en));
        const pairs = [];
        if (isEvent) {
          const unit = metric(item.ids[0]).unit;
          const list = box("ax-knot-list");
          const add = (raw,grade) => {
            const rawInput = input("number",raw), pointsInput = input("number",grade);
            rawInput.setAttribute("aria-label","Raw benchmark ("+unit+")");
            pointsInput.setAttribute("aria-label","Benchmark grade");
            const pair = {raw:rawInput, points:pointsInput};
            const remove = button("×",() => {
              pairs.splice(pairs.indexOf(pair),1);
              row.remove();
            },"quiet ax-remove");
            remove.setAttribute("aria-label","Remove benchmark");
            const row = box("ax-knot",rawInput,pointsInput,remove);
            list.append(row);
            pairs.push(pair);
          };
          item.knots.forEach(([r,g]) => add(r,g));
          details.append(node("h3","","Benchmarks"),box("ax-knot ax-knot-label",
            node("span","","Raw ("+unit+")"),node("span","","Grade")),
            list,button("Add benchmark",() => add("",""),"quiet"));
          if (item.transform === "speed") {
            details.append(node("p","ax-muted","Enter elapsed seconds. A blank first measurement represents zero speed."));
          }
        }
        setControls = () => {
          const weight = num(w.value,"weight");
          if (weight <= 0) throw new Error("Weights must be positive.");
          if (isEvent) {
            const next = pairs.map(({raw,points}) => [
              raw.value === "" ? null : num(raw.value,"measurement"), num(points.value,"grade")
            ]);
            if (next.length < 2) throw new Error("Keep at least two benchmarks.");
            item.knots = next;
          } else {
            const power = num(en.value,"exponent");
            if (power <= 0) throw new Error("The exponent must be positive.");
            item.power = power;
          }
          item.weight = weight;
        };
      }
      body.replaceChildren(field("Edit weights or benchmarks",picker),details);
      fill();
    }
    function readJson() {
      const raw = JSON.parse(json.value);
      if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Enter a JSON model object.");
      raw.id = draft.id;
      raw.name = draft.name;
      mp.api("validate_model",{model:raw});
      Object.keys(draft).forEach(key => delete draft[key]);
      Object.assign(draft,raw);
    }
    function switchMode() {
      call(() => {
        error.textContent = "";
        readHeader();
        if (json) {
          readJson();
          json = null;
          advanced.textContent = "Edit full JSON";
          graphical();
        } else {
          setControls();
          const {id:ignoredId,name:ignoredName,...definition} = draft;
          json = node("textarea","ax-json");
          json.spellcheck = false;
          json.value = JSON.stringify(definition,null,2);
          body.replaceChildren(field("Model definition",json));
          advanced.textContent = "Edit weights and benchmarks";
        }
      },error);
    }
    function publish() {
      call(() => {
        error.textContent = "";
        readHeader();
        if (json) readJson();
        else setControls();
        mp.api("import_model", {bundle:draft});
        closeDialog();
        modelEvent = null;
        mp.refresh();
        mp.toast("Published "+draft.name+".");
      },error);
    }
    dialog("Create scoring version",field("Version ID",id),field("Name",name),advanced,
      body,error,box("ax-buttons",submit));
    graphical();
  }

  function addTest(ctx) {
    mp = ctx;
    const name = input("text",""), unit = input("text","");
    const kind = select([["number","Nonnegative number"],["count","Whole-number count"],
      ["signed","Signed number"],["positive","Positive number"],["duration","Elapsed time"]],"number");
    const direction = select([["higher","Higher is better"],["lower","Lower is better"]],"higher");
    const pairs = input("checkbox","");
    const protocol = node("textarea");
    const error = status();
    function save() {
      call(() => {
        const event = name.value.trim();
        const next = Math.max(0,...mp.state.catalog.map(m => m.id)) + 1;
        const sides = pairs.checked ? ["Left","Right"] : [""];
        const tests = sides.map((side,i) => ({id:next+i, name:side ? event+" / "+side : event, event, side,
          unit:unit.value.trim(), kind:kind.value, direction:direction.value, protocol:protocol.value.trim()}));
        mp.api("add_tests",{tests});
        closeDialog();
        mp.refresh();
        if (mp.showTest) mp.showTest(next);
        mp.toast("Added "+event+".");
      },error);
    }
    const paired = node("label","ax-checkbox");
    paired.append(pairs,document.createTextNode("Record left and right separately"));
    dialog("Add a test",field("Test name",name),field("Unit",unit),field("Measurement type",kind),
      field("Better performance",direction),paired,field("Repeatable test instructions",protocol),
      node("p","ax-muted","Use seconds for durations. A model can score this test once its definition includes the new ID."),
      error,button("Add to workbook",save,"primary"));
  }

  window.MPAnalysis = {
    render(section,ctx) {
      mp = ctx;
      if (section === "changes") changesPage();
      else if (section === "whatif") whatIfPage();
      else if (section === "models") modelsPage();
    },
    addTest,
    back:closeDialog,
    reset() {
      closeDialog();
      clearScenario();
      range = {preset:"last", start:"", end:""};
      modelEvent = null;
    }
  };
})();
