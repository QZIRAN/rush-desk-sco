"use strict";
const el = id => document.getElementById(id);
const safe = x => String(x).replace(/[&<>"']/g, c => "&#" + c.charCodeAt(0) + ";");
const fmt = x => Number(x).toLocaleString("en-US");
const sum = (rows, key) => rows.reduce((total, row) => total + (row[key] || 0), 0);
const pct = x => Number(x).toFixed(1) + "%";
const displayDate = x => new Date(x + "T12:00:00Z").toLocaleDateString("en-US",
  {month:"short", day:"numeric", year:"numeric", timeZone:"UTC"});
let inventory, climate, sequence = 0;

async function api(url, options) {
  const response = await fetch(url, options);
  const body = await response.json();
  if (!response.ok && !(response.status === 404 && body.totals)) throw Error(body.error);
  return body;
}

function fail() {
  el("error").hidden = false;
  el("error").textContent = "Unable to verify the current SCO response. Pause decisions and reload after checking the services.";
  el("connection").textContent = "Check connection";
  el("connection").classList.remove("up");
  el("advance").disabled = el("item").disabled = el("allLots").disabled = true;
}

function dialog(title, html) {
  el("detailTitle").textContent = title;
  el("content").innerHTML = html;
  el("detail").showModal();
  el("detail").scrollTop = 0;
}
el("close").onclick = () => el("detail").close();
el("method").onclick = () => dialog("On-time delivery", `
  <p>Each warehouse purchase order due by Dec 11 counts once. Every active line must be received in full by its requested delivery date. Early units on one line cannot cover another.</p>
  <p>Only delivered shipments through Friday count. An incomplete due order stays in the denominator. Later commitments never move the target.</p>
  <p>Call order follows units still due. These are purchase order balances, not net shortages after available stock. Bars below 85% flag suppliers for review.</p>`);

function supplierDetail(g) {
  const cases = g.cases.map(c => {
    const gaps = Object.entries(c.gaps).map(([item,qty]) =>
      `<button class="quiet" data-item="${safe(item)}">Check ${safe(item)} · ${fmt(qty)} due</button>`).join("");
    const proof = c.receipts.map(r =>
      `<div class="sub">${safe(r.date)} · ${safe(r.item)} · ${fmt(r.units)} received</div>
       <span class="lotId">${safe(r.shipment)}</span>`).join("");
    return `<article class="case"><h3>${c.completed ? "Received " + c.days + "d late" :
      c.state === "short" ? "Partly received" : "No receipt"} · due ${displayDate(c.due)}</h3>
      <span class="lotId">PO ${safe(c.order)}</span>${gaps}${proof}</article>`;
  }).join("");
  dialog(g.name, `<p><strong>${g.onTime} of ${g.due} on time</strong> · ${g.late} late · ${g.short} partial · ${g.missing} missing</p>
    <p>Confirm the next arrival for the open balances first. Match the PO and item before releasing a substitute.</p>${cases}`);
  el("content").querySelectorAll("[data-item]").forEach(button => button.onclick = () => {
    el("detail").close();
    el("item").value = button.dataset.item;
    selectLot().catch(fail);
    el("item").focus();
  });
}

function suppliers(groups) {
  const due = sum(groups,"due"), ok = sum(groups,"onTime"), top = groups[0];
  el("supplierSummary").innerHTML = `<div class="callout"><div class="big">${pct(100*ok/due)}</div>
    <p><strong>${fmt(ok)} of ${fmt(due)} on time</strong>Call ${safe(top.name)} first.</p></div>`;
  el("calls").replaceChildren();
  for (const g of groups) {
    const row = document.createElement("button");
    row.className = "supplier";
    row.innerHTML = `<span>${safe(g.name)}</span><span>${pct(g.kpi)}
      <span class="track"><i class="${g.kpi<85?"bad":""}" style="width:${Number(g.kpi)}%"></i></span></span>
      <span class="due">${fmt(g.openUnits)}</span>`;
    row.onclick = () => supplierDetail(g);
    el("calls").append(row);
  }
  el("totals").textContent = `${sum(groups,"late")} late but complete · ${sum(groups,"missing")+sum(groups,"short")} still open · ${fmt(sum(groups,"openUnits"))} units due`;
}

async function selectLot() {
  const serial = ++sequence;
  el("allLots").disabled = true;
  el("pick").textContent = "Checking the IRIS lot API…";
  el("stock").textContent = "";
  const r = await api("/api/lots?item=" + encodeURIComponent(el("item").value));
  if (serial !== sequence) return;
  inventory = r;
  const p = r.pick;
  el("pick").innerHTML = p ? `<div class="ready"><div class="smallLabel">Pick first · ${p.days} days left</div>
    <div class="flex"><span class="big">${fmt(p.quantity)} units</span>
    <strong>Exp. ${displayDate(p.expires)}</strong></div>
    <span class="lotId">${safe(p.lot)}</span></div>` :
    `<div class="ready no"><h3>Do not pick</h3><p>${r.error === "out_of_stock" ?
      "No available stock here. Check replenishment." : "No lot clears the shelf-life rule. Escalate to purchasing."}</p></div>`;
  const totals = r.totals;
  const total = Object.values(totals).reduce((a,b) => a + b, 0);
  const entries = [["eligible","good","Ready"],["hold","hold","0–21 days"],["expired","expired","Expired"]];
  if (totals.undated) entries.push(["undated","hold","No date"]);
  el("stock").innerHTML = '<div class="stockbar">' + entries.filter(([key]) => totals[key])
    .map(([key,style]) => `<i class="${style}" style="width:${100*totals[key]/total}%"></i>`).join("") +
    '</div><div class="legend">' + entries.map(([key,style,label]) =>
      `<span><i class="dot ${style}"></i>${label}<b>${fmt(totals[key]||0)}</b></span>`).join("") + "</div>";
  el("allLots").disabled = !r.lots.length;
}
el("item").onchange = () => selectLot().catch(fail);
el("allLots").onclick = () => dialog(inventory.name, `<p>Warehouse time · expiry, lot number, then inventory ID. Quantities exclude reservations.</p>` +
  inventory.lots.map(r => `<article class="case"><h3>${safe(r.expiresAt?.replace("T"," ") || "Unknown")} · ${fmt(r.quantity)} units</h3>
    <span class="lotId">${safe(r.lot)}</span>
    <strong>${r.uid === inventory.pick?.uid ? "Pick first" :
      ({hold:"Hold · 21 days or less", expired:"Expired · isolate", undated:"Missing expiry · inspect", eligible:"Eligible"})[r.status]}</strong></article>`).join(""));

function showWeather(r) {
  climate = r;
  const s = r.sample, high = Boolean(s.open), ignored = r.rejected;
  el("conditions").classList.toggle("high", high);
  el("advance").disabled = r.last;
  if (r.last) el("advance").textContent = "Replay complete";
  const status = high ? "Inspect cookie stock and door seals" :
    r.action === "close" ? "Humidity recovered · verify stock separately" : "Monitor the loading bay";
  const trend = s.trend.map(x => `<i class="${x >= 75 ? "wet" : ""}" style="height:${Number(x)}%" title="${Number(x)}%"></i>`).join("");
  el("weather").innerHTML = `<div class="reading"><div><div class="big">${Number(r.kpi)}%</div>
    <span class="sub">Last accepted · ${safe(s.observed.slice(11,16))} UTC</span></div>
    <div><div class="trend" aria-label="Accepted readings">${trend}</div><span class="sub">Open ≥75% · recover ≤65%</span></div>
    <div><h3>${status}</h3>
      ${ignored ? `<strong class="badText">Ignored ${safe(r.action)} input · ${Number(r.inputRh)}% at ${safe(r.inputTime.slice(11,16))} UTC</strong>` : ""}
      <span class="sub">${r.ticket ? "SCO issue · " + safe(r.ticket.state) : "No open moisture issue"} · replay clock ${safe(r.clock.slice(11,16))} UTC</span>
      ${r.ticket ? `<span class="lotId">${safe(r.ticket.id)}</span>` : ""}</div></div>`;
}
el("advance").onclick = async () => {
  el("advance").disabled = true;
  try {
    showWeather(await api("/api/weather/" + (climate.step + 1), {method:"POST", headers:{"X-Rush-Desk":"advance"}}));
  } catch { fail(); }
};

async function start() {
  const body = await api("/api/brief");
  suppliers(body.suppliers);
  el("item").replaceChildren(...body.items.map(i => new Option(i.item + " · " + i.name, i.item)));
  el("item").value = "PART004";
  await selectLot();
  showWeather(await api("/api/weather"));
  el("item").disabled = false;
  el("connection").classList.add("up");
  el("connection").textContent = "SCO connected";
}
start().catch(fail);
