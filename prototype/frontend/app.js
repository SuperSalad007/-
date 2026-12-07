const API = localStorage.getItem("apiBase") || window.location.origin;

const queryInput = document.getElementById("query");
const statusEl = document.getElementById("status");
const crawlEl = document.getElementById("crawl-status");
const directionsEl = document.getElementById("directions");
const relatedEl = document.getElementById("related-topics");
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
  if (relatedEl) relatedEl.innerHTML = "";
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

    if (relatedEl) {
      const related = search.related_topics || [];
      if (!related.length) {
        relatedEl.innerHTML = "<li>Смежные темы появятся после наполнения корпуса</li>";
      } else {
        related.forEach((t) => {
          const li = document.createElement("li");
          if (t.example_url && t.example_title) {
            li.innerHTML = `${escapeHtml(t.name)} — <a href="${t.example_url}" target="_blank" rel="noopener noreferrer">${escapeHtml(t.example_title)}</a>`;
          } else {
            li.textContent = `${t.name}${t.reason ? ` (${t.reason})` : ""}`;
          }
          relatedEl.appendChild(li);
        });
      }
    }

    lastStats = stats;
    applyStatsView();

    if (!search.results.length) {
      resultsBody.innerHTML = `<tr><td colspan="6">Ничего не найдено — уточните запрос или дождитесь фоновой загрузки</td></tr>`;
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

function selectedSources() {
  return Array.from(document.querySelectorAll('input[name="src"]:checked')).map((el) => el.value);
}

const phaseLabel = {
  running: "идёт",
  waiting: "ожидание",
  closed: "год закрыт",
};

let hydratingSources = false;
let sourcesSynced = false;

function renderCrawl(data) {
  if (!crawlEl || !data) return;
  const phase = phaseLabel[data.phase] || data.phase;
  const lines = (data.by_source || []).map((row) => {
    const total = row.total == null ? "" : ` · в выдаче ${row.total}`;
    const note = row.note ? ` · ${row.note}` : "";
    const error = row.error ? ` · ${row.error}` : "";
    return `${row.label}: новых ${row.new}, пропущено ${row.skipped}${total}${note}${error}`;
  });
  crawlEl.innerHTML = `<strong>Загрузка: ${data.year}</strong> <span>· ${escapeHtml(phase)}</span>${
    lines.length ? `<br><span>${lines.map(escapeHtml).join("<br>")}</span>` : ""
  }`;
}

async function refreshCrawl() {
  try {
    const res = await fetch(`${API}/crawl/status`);
    if (!res.ok) return;
    const data = await res.json();
    if (!sourcesSynced) {
      hydratingSources = true;
      const selected = new Set(data.sources || []);
      document.querySelectorAll('input[name="src"]').forEach((el) => {
        el.checked = selected.has(el.value);
      });
      hydratingSources = false;
      sourcesSynced = true;
    }
    renderCrawl(data);
  } catch (_) {
    hydratingSources = false;
  }
}

async function saveSources() {
  if (hydratingSources) return;
  const sources = selectedSources();
  try {
    const res = await fetch(`${API}/crawl/sources`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sources }),
    });
    if (!res.ok) {
      setStatus("Не удалось сохранить площадки.");
      return;
    }
    await refreshCrawl();
  } catch (err) {
    console.error(err);
  }
}

document.getElementById("btn-search").addEventListener("click", runSearch);
document.querySelectorAll('input[name="src"]').forEach((el) => {
  el.addEventListener("change", saveSources);
});
queryInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter") runSearch();
});

document.querySelectorAll(".period-btn").forEach((btn) => {
  btn.addEventListener("click", () => setHorizon(Number(btn.dataset.years)));
});

queryInput.value = "семантический поиск научных публикаций";
refreshCrawl();
setInterval(refreshCrawl, 4000);
