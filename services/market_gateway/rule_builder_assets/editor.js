"use strict";

const byId = (id) => document.getElementById(id);
const builder = byId("builder");
const operators = {
  gt: "is above", gte: "is at or above", lt: "is below", lte: "is at or below",
  eq: "equals", crosses_above: "crosses above", crosses_below: "crosses below",
};
const sections = ["entry", "exit"];
let revision = 0;
let validated = null;

function announce(message, errors = []) {
  byId("status").textContent = message;
  byId("errors").replaceChildren(...errors.map((error) => {
    const item = document.createElement("li");
    item.textContent = error;
    return item;
  }));
}

function invalidate() {
  revision += 1;
  validated = null;
  byId("download").disabled = true;
  byId("preview").textContent = "Validate to preview the current strategy.";
  announce("");
}

function selectFrom(choices, value) {
  const select = document.createElement("select");
  for (const [key, name] of Object.entries(choices)) select.add(new Option(name, key));
  select.value = value;
  return select;
}

function labelControl(name, control) {
  const label = document.createElement("label");
  label.append(name, control);
  return label;
}

function integerInput(value, min, max) {
  const input = document.createElement("input");
  Object.assign(input, {type: "number", required: true, step: "1", min, max, value});
  return input;
}

function operandEditor(title, initial) {
  const container = document.createElement("div");
  const kind = selectFrom({close: "Close price", sma: "Moving average (SMA)", constant: "Price constant"}, initial.kind);
  const fields = document.createElement("div");
  fields.className = "operand-fields";
  const period = integerInput(initial.period ?? 10, 1, 10000);
  const value = integerInput(initial.value ?? 0, 0, Number.MAX_SAFE_INTEGER);
  const scale = integerInput(initial.scale ?? 0, 0, 9);
  function render() {
    fields.replaceChildren();
    if (kind.value === "sma") fields.append(labelControl(`${title} SMA period`, period));
    if (kind.value === "constant") {
      fields.append(labelControl(`${title} integer price`, value), labelControl(`${title} decimal places`, scale));
    }
  }
  kind.addEventListener("change", render);
  render();
  container.append(labelControl(title, kind), fields);
  return {container, read: () => {
    if (kind.value === "sma") return {kind: "sma", period: period.valueAsNumber};
    if (kind.value === "constant") return {kind: "constant", value: value.valueAsNumber, scale: scale.valueAsNumber};
    return {kind: "close"};
  }};
}

function updateRows(section) {
  const rows = [...byId(section).querySelectorAll("fieldset")];
  rows.forEach((row, index) => {
    row.querySelector("legend").textContent = `Condition ${index + 1}`;
    row.querySelector("button").setAttribute("aria-label", `Remove ${section} condition ${index + 1}`);
  });
  byId(`add-${section}`).disabled = rows.length >= 16;
}

function addCondition(section, rule = {left: {kind: "close"}, operator: "gt", right: {kind: "sma", period: 10}}) {
  const row = document.createElement("fieldset");
  const legend = document.createElement("legend");
  const left = operandEditor("Left value", rule.left);
  const right = operandEditor("Right value", rule.right);
  const operator = selectFrom(operators, rule.operator);
  const remove = document.createElement("button");
  Object.assign(remove, {type: "button", textContent: "Remove", className: "remove"});
  remove.addEventListener("click", () => {
    const neighbor = row.nextElementSibling ?? row.previousElementSibling;
    row.remove();
    updateRows(section);
    invalidate();
    (neighbor?.querySelector("button") ?? byId(`add-${section}`)).focus();
  });
  row.read = () => ({left: left.read(), operator: operator.value, right: right.read()});
  row.append(legend, left.container, labelControl("Comparison", operator), right.container, remove);
  byId(section).append(row);
  updateRows(section);
  return row;
}

function setRows(section, conditions) {
  byId(section).replaceChildren();
  conditions.forEach((condition) => addCondition(section, condition));
  updateRows(section);
}

function showRuleMode() {
  const hold = byId("template").value === "hold";
  byId("rules").hidden = hold;
  byId("hold-note").hidden = !hold;
  for (const fieldset of byId("rules").querySelectorAll("fieldset")) fieldset.disabled = hold;
}

function readSpec() {
  const hold = byId("template").value === "hold";
  return {
    schema_version: "1.0", kind: hold ? "buy_and_hold" : "rules",
    instrument_id: byId("instrument").value,
    allocation_percent: byId("allocation").valueAsNumber,
    cash_buffer_percent: byId("buffer").valueAsNumber,
    entry: hold ? [] : [...byId("entry").children].map((row) => row.read()),
    exit: hold ? [] : [...byId("exit").children].map((row) => row.read()),
  };
}

async function validate(body, onSuccess) {
  const requestRevision = ++revision;
  announce("Validating…");
  try {
    const response = await fetch("/rule-builder/validate", {method: "POST", body});
    const data = await response.json();
    if (revision !== requestRevision) return;
    if (!response.ok) {
      announce("Review the strategy and try again.", data.errors ?? ["Validation failed."]);
      return;
    }
    onSuccess(data);
    validated = JSON.stringify(data, null, 2) + "\n";
    byId("preview").textContent = validated;
    byId("download").disabled = false;
    announce("Strategy validated.");
  } catch {
    if (revision === requestRevision) announce("Could not reach the validator. Try again.");
  }
}

builder.addEventListener("input", invalidate);
builder.addEventListener("submit", (event) => {
  event.preventDefault();
  validate(JSON.stringify(readSpec()), () => {});
});

byId("template").addEventListener("change", () => {
  if (byId("template").value === "sma") {
    const left = {kind: "sma", period: 10};
    const right = {kind: "sma", period: 30};
    setRows("entry", [{left, operator: "crosses_above", right}]);
    setRows("exit", [{left, operator: "crosses_below", right}]);
  }
  showRuleMode();
  invalidate();
});

for (const section of sections) {
  byId(`add-${section}`).addEventListener("click", () => {
    addCondition(section).querySelector("select").focus();
    invalidate();
  });
}

byId("download").addEventListener("click", () => {
  if (!validated) return;
  const url = URL.createObjectURL(new Blob([validated], {type: "application/json"}));
  const link = document.createElement("a");
  link.href = url;
  link.download = "montroy-strategy.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

byId("import").addEventListener("click", () => byId("file").click());
byId("file").addEventListener("change", () => {
  const file = byId("file").files[0];
  byId("file").value = "";
  if (!file) return;
  if (file.size > 65536) {
    announce("Choose a strategy JSON file no larger than 64 KiB.");
    return;
  }
  validate(file, (spec) => {
    byId("template").value = spec.kind === "buy_and_hold" ? "hold" : "custom";
    byId("instrument").value = spec.instrument_id;
    byId("allocation").value = spec.allocation_percent;
    byId("buffer").value = spec.cash_buffer_percent;
    for (const section of sections) setRows(section, spec[section]);
    showRuleMode();
  });
});

addCondition("entry");
updateRows("exit");
