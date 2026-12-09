const element = id => document.getElementById(id);
const filters = element("filters");
const dialog = element("measurement-dialog");
const formatted = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1 });
const time = new Intl.DateTimeFormat("ru-RU", { hour: "2-digit", minute: "2-digit" });
const dateTime = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit",
});
const percent = (part, total) => total ? `${formatted.format(100 * part / total)}%` : "—";
let revision = 0;

async function api(url, method = "GET", body) {
  const response = await fetch(url, {
    method, headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body), cache: "no-store",
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(typeof error.detail === "string" ? error.detail : `Ошибка сервиса (${response.status})`);
  }
  return response.json();
}

function notice(message, error = false) {
  const node = element("notice");
  node.textContent = message;
  node.hidden = false;
  node.classList.toggle("error", error);
}

function showChart(series, seconds) {
  const chart = element("chart");
  chart.replaceChildren();
  if (!series.length) {
    const empty = document.createElement("span");
    empty.className = "empty";
    empty.textContent = "Нет данных";
    chart.append(empty);
    element("axis-start").textContent = "—";
    element("axis-end").textContent = "—";
    return;
  }
  const interval = seconds * 1000;
  const last = Math.floor(Date.now() / interval) * interval;
  const first = last - 29 * interval;
  const buckets = new Map(series.map(row => [Date.parse(row.at), row]));
  const scale = Math.max(1, ...series.map(row => row.received));
  for (let at = first; at <= last; at += interval) {
    const { received, alerts } = buckets.get(at) ?? { received: 0, alerts: 0 };
    const block = document.createElement("div");
    block.className = "bar";
    block.style.height = `${100 * received / scale}%`;
    block.title = `${time.format(at)}, замеров ${received}, предупреждений ${alerts}`;
    const portion = document.createElement("i");
    portion.style.height = `${received ? 100 * alerts / received : 0}%`;
    block.append(portion);
    chart.append(block);
  }
  element("axis-start").textContent = time.format(first);
  element("axis-end").textContent = time.format(last);
}

function showRows(history) {
  const table = element("rows");
  if (table.contains(document.activeElement)) return;
  table.replaceChildren();
  if (!history.length) {
    const cell = table.insertRow().insertCell();
    cell.colSpan = 6;
    cell.className = "empty";
    cell.textContent = "Нет замеров";
    return;
  }
  for (const data of history) {
    const row = table.insertRow();
    row.insertCell().textContent = dateTime.format(new Date(data.created_at));
    row.insertCell().textContent = data.machine;
    row.insertCell().textContent = data.source === "replay" ? "Демо" : "Ручной ввод";
    const badge = document.createElement("span");
    badge.className = `pill ${data.alert === null ? "pending" : data.alert ? "alert" : ""}`;
    badge.textContent = data.alert === null ? "Ожидает" : data.alert ? "Риск сбоя" : "Норма";
    row.insertCell().append(badge);
    row.insertCell().textContent = data.score === null ? "—" : percent(data.score, 1);
    const actual = row.insertCell();
    if (data.source === "manual" && data.status === "scored") {
      const selector = document.createElement("select");
      selector.className = "fact-select";
      selector.setAttribute("aria-label", `Фактический результат ${data.machine}`);
      selector.append(new Option("Указать", ""), new Option("Норма", "normal"), new Option("Сбой", "failure"));
      selector.options[0].disabled = true;
      selector.value = data.actual_failure === null ? "" : data.actual_failure ? "failure" : "normal";
      selector.addEventListener("change", async () => {
        selector.disabled = true;
        try {
          await api(`/api/measurements/${data.id}/outcome`, "PATCH", { actual_failure: selector.value === "failure" });
          notice("Фактический результат сохранён");
          selector.blur();
          await refresh();
        } catch (error) {
          notice(error.message, true);
        } finally {
          selector.disabled = false;
        }
      });
      actual.append(selector);
    } else {
      actual.textContent = data.actual_failure === null ? "—" : data.actual_failure ? "Сбой" : "Норма";
    }
  }
}

async function refresh() {
  const version = ++revision;
  try {
    const data = await api(`/api/dashboard?${new URLSearchParams(new FormData(filters))}`);
    if (version !== revision) return;
    const t = data.totals;
    for (const name of ["received", "alerts", "tp", "fp", "fn", "tn"]) {
      element(name).textContent = formatted.format(t[name]);
    }
    element("scored").textContent = `обработано ${formatted.format(t.scored)} · ожидает ${formatted.format(t.received - t.scored)}`;
    element("alert-rate").textContent = `${percent(t.alerts, t.scored)} от обработанных`;
    element("recall").textContent = percent(t.tp, t.tp + t.fn);
    element("precision").textContent = `точность предупреждений ${percent(t.tp, t.tp + t.fp)}`;
    element("latency").textContent = t.p95_ms === null ? "—" : `${formatted.format(t.p95_ms)} мс`;
    element("signal").classList.add("online");
    element("signal-text").textContent = "Приём телеметрии";
    showChart(data.chart, data.bucket_seconds);
    showRows(data.history);
  } catch (error) {
    if (version !== revision) return;
    element("signal").classList.remove("online");
    element("signal-text").textContent = "Связь прервана";
  }
}

async function submit(button, url, data, message, done) {
  button.disabled = true;
  try {
    const result = await api(url, "POST", data);
    filters.reset();
    notice(message(result));
    done?.();
    await refresh();
  } catch (error) {
    notice(error.message, true);
  } finally {
    button.disabled = false;
  }
}

filters.addEventListener("submit", event => event.preventDefault());
filters.addEventListener("change", refresh);
element("manual").addEventListener("click", () => dialog.showModal());
dialog.querySelectorAll("[data-close]").forEach(button => button.addEventListener("click", () => dialog.close()));
element("measurement-form").addEventListener("submit", event => {
  event.preventDefault();
  const { machine, ...raw } = Object.fromEntries(new FormData(event.currentTarget));
  const features = Object.fromEntries(Object.entries(raw).map(([field, value]) => [field, Number(value)]));
  submit(event.submitter, "/api/measurements", { machine, features },
    () => `Замер ${machine} принят`, () => dialog.close());
});
element("replay").addEventListener("click", event => {
  submit(event.currentTarget, "/api/replay", { count: 100, seed: 42 },
    result => `Принято ${result.accepted} замеров`);
});
api("/api/model").then(data => {
  element("model").textContent = data.model_version;
  const target = new URL(location.href);
  target.port = data.grafana_port;
  target.pathname = "/d/equipment";
  element("grafana").href = target;
}).catch(() => {});
refresh();
setInterval(refresh, 2000);
