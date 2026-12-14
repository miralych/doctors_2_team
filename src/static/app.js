const $ = (id) => document.getElementById(id),
  demo = "2026-12-14",
  dialog = document.querySelector("dialog");
const paths = {
  calendar: "M4 5h16v16H4zM4 10h16M8 3v4m8-4v4",
  chart: "M4 3v17h17M9 15v-4m5 4V5m5 10V8",
  user: "M4 21a8 7 0 0 1 16 0M12 3a4 4 0 1 0 .01 0",
  plus: "M4 12h16M12 4v16",
  clock: "M12 2a10 10 0 1 0 .01 0M12 6v6l4 2",
};
const icon = (k) =>
  `<i><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[k]}"/></svg></i>`;
document
  .querySelectorAll("i")
  .forEach((i) => (i.outerHTML = icon(i.dataset.i)));
const esc = (v) =>
  String(v)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
const opt = (k, v) => `<option value="${esc(k)}">${esc(v)}</option>`;
const add = (s, n) =>
  new Date(Date.parse(s) + 86400000 * n).toISOString().slice(0, 10);
const fmt = (s, o) =>
  new Date(s).toLocaleDateString("ru-RU", { ...o, timeZone: "UTC" });
const short = (s) => s.slice(8, 10) + "." + s.slice(5, 7);
let page = 0,
  start = demo,
  count = 7,
  doctor = "D1",
  specialty = "",
  data,
  seq = 0,
  timer;
const role = () => $("role").value;
const query = () =>
  new URLSearchParams({ start, end: add(start, count - 1), doctor, specialty });
function toast(s) {
  clearTimeout(timer);
  $("toast").textContent = s;
  $("toast").hidden = false;
  timer = setTimeout(() => ($("toast").hidden = true), 4000);
}
async function api(url, body) {
  let r = await fetch("/api/" + url, {
    method: body === undefined ? "GET" : "POST",
    headers: {
      "X-Role": role(),
      "Content-Type":
        typeof body === "string" ? "text/csv" : "application/json",
    },
    body: typeof body === "string" ? body : JSON.stringify(body),
  });
  if (!r.ok) {
    let err = await r.json();
    throw Error(
      typeof err.detail === "string" ? err.detail : "Проверьте поля формы",
    );
  }
  return r;
}
function go(p) {
  page = p;
  if (!page && !doctor) {
    doctor = data.doctors.find(
      (d) => !specialty || d.specialty === specialty,
    ).doctor_id;
  }
  refresh();
}
document
  .querySelectorAll("nav button")
  .forEach((b) => (b.onclick = () => go(+b.dataset.page)));
$("role").onchange = () => {
  specialty = "";
  doctor = "D1";
  go(0);
};
$("specialty").onchange = (e) => {
  specialty = e.target.value;
  doctor = page
    ? ""
    : data.doctors.find((d) => !specialty || d.specialty === specialty)
        .doctor_id;
  refresh();
};
$("doctor").onchange = (e) => {
  doctor = e.target.value;
  refresh();
};
$("prev").onclick = () => {
  start = add(start, -count);
  refresh();
};
$("next").onclick = () => {
  start = add(start, count);
  refresh();
};
$("day").onclick = () => {
  count = 1;
  refresh();
};
$("week").onclick = () => {
  count = 7;
  refresh();
};
$("reset").onclick = () => {
  count = 7;
  start = demo;
  go(0);
};
$("close").onclick = () => dialog.close();
function show(title, html, callback, label = "Сохранить") {
  document.querySelector("h2").textContent = title;
  $("fields").innerHTML = html;
  $("error").textContent = "";
  $("submit").textContent = label;
  $("form").onsubmit = async (e) => {
    e.preventDefault();
    $("submit").disabled = true;
    try {
      await callback();
      dialog.close();
      await refresh();
    } catch (err) {
      $("error").textContent = err.message;
    } finally {
      $("submit").disabled = false;
    }
  };
  dialog.showModal();
}
$("period").onclick = () =>
  show(
    "Начало периода",
    `<label>Дата<input type="date" required id="date" min="1900-01-01" max="2100-12-31" value="${start}"></label>`,
    () => (start = $("date").value),
    "Показать",
  );
async function refresh() {
  const token = ++seq;
  try {
    const result = await (await api("schedule?" + query())).json();
    if (token !== seq) return;
    data = result;
    const { rows, doctors } = data;
    document.querySelectorAll("nav button").forEach((b, i) => {
      b.classList.toggle("on", page === i);
      b.hidden = i === 2 && role() !== "admin";
    });
    document.querySelector("h1").textContent = [
      "Расписание врача",
      "Загрузка расписания",
      "Импорт и журнал",
    ][page];
    $("primary").hidden = page === 2 || (!page && role() !== "desk");
    $("primary").innerHTML = page
      ? "↓ Скачать CSV"
      : icon("plus") + "Новая запись";
    $("primary").onclick = page ? download : () => edit();
    $("legend").hidden = page !== 0;
    $("filters").hidden = page === 2;
    $("day").classList.toggle("on", count === 1);
    $("week").classList.toggle("on", count === 7);
    let end = add(start, count - 1);
    $("period").innerHTML =
      icon("calendar") +
      (count > 1
        ? (start.slice(0, 7) === end.slice(0, 7)
            ? start.slice(-2)
            : short(start)) + " — "
        : "") +
      fmt(end, { day: "numeric", month: "long", year: "numeric" });
    $("specialty").innerHTML =
      opt("", "Все специальности") +
      [...new Set(doctors.map((d) => d.specialty))]
        .map((s) => opt(s, s))
        .join("");
    $("specialty").value = specialty;
    $("doctor").innerHTML =
      (page ? opt("", "Все врачи") : "") +
      doctors
        .filter((d) => !specialty || d.specialty === specialty)
        .map((d) => opt(d.doctor_id, d.fio))
        .join("");
    $("doctor").value = doctor;
    const sum = (k) => rows.reduce((a, r) => a + r[k], 0),
      total = sum("slots_total"),
      busy = sum("slots_booked");
    $("summary").textContent = `Свободно ${total - busy} из ${total}`;
    if (page === 2) return admin();
    if (!total) {
      $("content").innerHTML =
        '<div class="empty">Нет смен. Выберите другой период или вернитесь к демо-неделе.</div>';
      return;
    }
    const dates = Array.from({ length: count }, (_, i) => add(start, i));
    if (page) return report(rows, dates, total, busy, sum("slots_canceled"));
    const times = [
      ...new Set(
        rows.flatMap((r) => [
          ...r.times.map((t) => t.slice(11)),
          ...(r.break_start ? [r.break_start] : []),
        ]),
      ),
    ].sort();
    function cell(date, t) {
      const r = rows.find((r) => r.date === date),
        key = date + "T" + t,
        a = r?.active[key];
      if (!r?.times.includes(key))
        return r && t === r.break_start
          ? '<button disabled class="grey">Перерыв</button>'
          : "—";
      return `<button ${role() !== "desk" || a?.status === "completed" ? "disabled" : ""} data-key="${key}" class="${!a ? "green" : a.status === "booked" ? "blue" : "purple"}">${a ? "Пациент " + esc(a.patient_code.slice(1)) : "+ Свободно"}</button>`;
    }
    $("content").innerHTML =
      `<table class="grid" style="min-width:${80 + count * 134}px"><tr><th>${icon("clock")}</th>${dates.map((d) => `<th>${fmt(d, { weekday: "short" }).toUpperCase()}, ${short(d)}</th>`).join("")}</tr>${times.map((t) => `<tr><td>${t}</td>${dates.map((d) => `<td>${cell(d, t)}</td>`).join("")}</tr>`).join("")}</table>`;
    document
      .querySelectorAll("[data-key]")
      .forEach((b) => (b.onclick = () => edit(b.dataset.key)));
  } catch (err) {
    toast(err.message);
  }
}
function edit(key) {
  const a = data.rows.find((r) => r.date === key?.slice(0, 10))?.active[key];
  const free = data.rows.flatMap((r) => r.times.filter((t) => !r.active[t]));
  if (!a && !free.length) return toast("В этом периоде нет свободных слотов");
  const slot = `<label id="timeField">Свободное время<select id="when">${free.map((t) => opt(t, short(t) + " · " + t.slice(11))).join("")}</select></label>`;
  const details = a
    ? `<p>${esc(a.patient_code)} · ${short(key)} · ${key.slice(11)}</p><label>Действие<select id="action">${free.length ? opt("move", "Перенести") : ""}${opt("cancel", "Отменить")}${opt("complete", "Завершить")}</select></label><label id="why">Причина<input id="reason" maxlength="150" placeholder="Например, по просьбе пациента"></label>`
    : `<label>Пациент<select id="patient">${data.patients.map((p) => opt(p, p)).join("")}</select></label>`;
  show(
    a ? "Управление записью" : "Новая запись",
    `<p>${esc($("doctor").selectedOptions[0].text)}</p>` + details + slot,
    async () => {
      await api("visit", {
        action: a ? $("action").value : "book",
        id: a?.appt_id,
        doctor,
        patient: $("patient")?.value,
        when: $("when").value,
        reason: $("reason")?.value,
      });
      toast("Изменения сохранены");
    },
  );
  if (a) {
    const update = () => {
      $("timeField").hidden = $("action").value !== "move";
      $("why").hidden = $("action").value === "complete";
    };
    $("action").onchange = update;
    update();
  } else if (key) $("when").value = key;
}
function table(headers, rows) {
  return `<table><tr>${headers.map((h) => `<th>${h}</th>`).join("")}</tr>${rows.map((row) => `<tr>${row.map((v) => `<td>${esc(v)}</td>`).join("")}</tr>`).join("")}</table>`;
}
function report(rows, dates, total, busy, canceled) {
  $("content").innerHTML =
    `<div class="panel"><h2>Загрузка ${((100 * busy) / total).toFixed(1)}%</h2>Занято: ${busy} из ${total} · Отменено: ${canceled} · Цель: 75%<div class="bars">${dates
      .map((d) => {
        const day = rows.filter((r) => r.date === d),
          n = day.reduce((s, r) => s + r.slots_total, 0),
          v = n
            ? Math.round(
                (100 * day.reduce((s, r) => s + r.slots_booked, 0)) / n,
              )
            : 0;
        return `<div>${n ? v + "%" : "—"}<b style="height:${v}px"></b>${short(d)}</div>`;
      })
      .join("")}</div></div>` +
    table(
      [
        "Дата",
        "Врач",
        "Специальность",
        "Слотов",
        "Занято",
        "Отменено",
        "Загрузка",
      ],
      rows.map((r) => [
        r.date,
        r.fio,
        r.specialty,
        r.slots_total,
        r.slots_booked,
        r.slots_canceled,
        r.utilization + "%",
      ]),
    );
}
async function download() {
  try {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await (await api("report?" + query())).blob());
    a.download = `SlotDoc-${start}.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  } catch (e) {
    toast(e.message);
  }
}
function admin() {
  $("content").innerHTML =
    `<div class="panel"><h2>Загрузка CSV</h2>UTF-8, запятая, до 1 МБ. Сначала загрузите смены, затем записи.<p><select id="kind">${opt("work_slots", "Смены")}${opt("appointments", "Записи")}</select> <input type="file" id="file" accept=".csv"></p><button class="solid" id="upload">Импортировать</button></div>` +
    table(
      ["Время", "Роль", "Операция", "Объект", "Причина / количество"],
      data.audit.map((r) => [r.ts, r.actor, r.action, r.target, r.reason]),
    );
  $("upload").onclick = async () => {
    try {
      const f = $("file").files[0];
      if (!f) return toast("Выберите файл");
      const r = await (
        await api("import/" + $("kind").value, await f.text())
      ).json();
      toast("Добавлено строк: " + r.added);
      refresh();
    } catch (e) {
      toast(e.message);
    }
  };
}
refresh();
