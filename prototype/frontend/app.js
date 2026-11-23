const API = localStorage.getItem("apiBase") || window.location.origin;

const queryInput = document.getElementById("query");
const statusEl = document.getElementById("status");
const directionsEl = document.getElementById("directions");
const resultsBody = document.querySelector("#results-table tbody");
const statsChart = document.getElementById("stats-chart");
const statsTotal = document.getElementById("stats-total");

const relLabel = {
  high: "Высокая",
  medium: "Средняя",
  low: "Низкая",
};

const signalLabel = {
  abstract: "по аннотации",
  body: "по тексту",
  "abstract+body": "аннотация + текст",
};

/** @type {{ by_year: {year:number,count:number}[], periods: {period_years:number,count:number}[], year_now: number } | null} */
let lastStats = null;
let selectedHorizon = 15;

function setStatus(text) {
  statusEl.textContent = text;
}

function filterByHorizon(byYear, yearNow, horizon) {
  const start = yearNow - horizon + 1;
  return byYear.filter((row) => row.year >= start && row.year <= yearNow);
}

function periodTotal(periods, horizon) {
  const hit = (periods || []).find((p) => p.period_years === horizon);
  return hit ? hit.count : 0;
}

function renderStatsChart(byYear) {
  statsChart.innerHTML = "";
  if (!byYear || !byYear.length) {
    statsChart.innerHTML = '<p class="chart-empty">Нет данных</p>';
    return;
  }

  const max = Math.max(1, ...byYear.map((p) => p.count));
  const plot = document.createElement("div");
  plot.className = "stats-chart-plot";
  if (byYear.length > 8) {
    plot.classList.add("stats-chart-plot--dense");
  }

  byYear.forEach((p) => {
    const col = document.createElement("div");
    col.className = "stats-col";

    const value = document.createElement("div");
    value.className = "stats-value";
    value.textContent = String(p.count);

    const track = document.createElement("div");
    track.className = "stats-bar-track";

    const bar = document.createElement("div");
    bar.className = "stats-bar";
    const pct = Math.round((p.count / max) * 100);
    bar.style.height = `${Math.max(pct, p.count > 0 ? 8 : 0)}%`;
    bar.title = `${p.year}: ${p.count}`;
    track.appendChild(bar);

    const label = document.createElement("div");
    label.className = "stats-label";
    label.textContent = String(p.year);

    col.appendChild(value);
    col.appendChild(track);
    col.appendChild(label);
    plot.appendChild(col);
  });

  statsChart.appendChild(plot);
}

function applyStatsView() {
  if (!lastStats) return;
  const byYear = Array.isArray(lastStats.by_year) ? lastStats.by_year : [];
  const yearNow = Number(lastStats.year_now) || new Date().getFullYear();
  const sliced = filterByHorizon(byYear, yearNow, selectedHorizon);
  renderStatsChart(sliced);
  const total = periodTotal(lastStats.periods, selectedHorizon);
  const start = yearNow - selectedHorizon + 1;
  statsTotal.textContent = `Горизонт ${selectedHorizon} лет (${start}–${yearNow}): всего ${total} близких OA-работ`;
}

function setHorizon(years) {
  selectedHorizon = years;
  document.querySelectorAll(".period-btn").forEach((btn) => {
    btn.classList.toggle("is-active", Number(btn.dataset.years) === years);
  });
  applyStatsView();
}

async function runSearch() {
  const q = queryInput.value.trim();
  if (q.length < 2) {
    setStatus("Введите тему (минимум 2 символа).");
    return;
  }
  setStatus("Поиск…");
  directionsEl.innerHTML = "";
  resultsBody.innerHTML = "";
  statsChart.innerHTML = "";
  statsTotal.textContent = "";

  try {
    const [searchRes, statsRes] = await Promise.all([
      fetch(`${API}/search?q=${encodeURIComponent(q)}`),
      fetch(`${API}/stats?q=${encodeURIComponent(q)}`),
    ]);
    if (!searchRes.ok) throw new Error(`search HTTP ${searchRes.status}`);
    if (!statsRes.ok) throw new Error(`stats HTTP ${statsRes.status}`);
    const search = await searchRes.json();
    const stats = await statsRes.json();

    if (!search.directions.length) {
      directionsEl.innerHTML = "<li>Направления не найдены</li>";
    } else {
      search.directions.forEach((d) => {
        const li = document.createElement("li");
        li.textContent = `${d.name} (score ${d.score})`;
        directionsEl.appendChild(li);
      });
    }

    lastStats = stats;
    applyStatsView();

    if (!search.results.length) {
      resultsBody.innerHTML = `<tr><td colspan="6">Ничего не найдено в демо-корпусе</td></tr>`;
    } else {
      search.results.forEach((r) => {
        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td>${r.rank}</td>
          <td>${r.year}</td>
          <td><a href="${r.url_oa}" target="_blank" rel="noopener noreferrer">${escapeHtml(r.title)}</a></td>
          <td><span class="badge ${r.relevance}">${relLabel[r.relevance] || r.relevance}</span></td>
          <td>${signalLabel[r.signal] || r.signal}</td>
          <td>${escapeHtml(r.source)}</td>
        `;
        resultsBody.appendChild(tr);
      });
    }
    setStatus(`Готово: ${search.results.length} результатов · API ${API}`);
  } catch (err) {
    console.error(err);
    setStatus(`Ошибка запроса к API (${API}). Запустите: uvicorn app.main:app --reload --host 127.0.0.1 --port 8080`);
  }
}

function escapeHtml(s) {
  return String(s)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

async function ingestArxiv() {
  const q = queryInput.value.trim();
  if (q.length < 2) {
    setStatus("Введите тему (минимум 2 символа) перед загрузкой с arXiv.");
    return;
  }
  const btn = document.getElementById("btn-arxiv");
  btn.disabled = true;
  setStatus("Загрузка с arXiv…");
  try {
    const res = await fetch(
      `${API}/ingest/arxiv?q=${encodeURIComponent(q)}&limit=20`,
      { method: "POST" }
    );
    if (!res.ok) {
      const detail = await res.text();
      throw new Error(`ingest HTTP ${res.status}: ${detail}`);
    }
    const data = await res.json();
    setStatus(
      `arXiv: принято ${data.accepted} из ${data.fetched} · всего в корпусе ${data.papers_total}`
    );
    await runSearch();
  } catch (err) {
    console.error(err);
    setStatus(`Ошибка загрузки arXiv: ${err && err.message ? err.message : err}`);
  } finally {
    btn.disabled = false;
  }
}

document.getElementById("btn-search").addEventListener("click", runSearch);
document.getElementById("btn-arxiv").addEventListener("click", ingestArxiv);
queryInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter") runSearch();
});

document.querySelectorAll(".period-btn").forEach((btn) => {
  btn.addEventListener("click", () => setHorizon(Number(btn.dataset.years)));
});

queryInput.value = "семантический поиск научных публикаций";
