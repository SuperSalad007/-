# Прототип ИС подбора OA-источников

Запрос → направления ACM CCS → топ-10 OA-статей (сигнал аннотация/полный текст) → гистограмма по годам (3/5/10/15).  
Корпус наполняется **реальными источниками** (arXiv, OpenAlex, Semantic Scholar, КиберЛенинка): metadata → PDF/HTML → чанки → эмбеддинги (Chroma) → метки CCS.  
Метаданные статей сохраняются в **SQLite**; векторы — в Chroma. Seed-статьи при старте **не** подгружаются (только дерево CCS).

## Быстрый старт

```powershell
cd prototype\backend
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8080
```

UI: http://127.0.0.1:8080/  
Первый запуск скачает модель MiniLM. Загрузка PDF с arXiv занимает время (rate-limit ~1 с между файлами).

## Как пользоваться

1. Введите тему.
2. Отметьте источники и нажмите **«Загрузить источники»** (тянет статьи + fulltext).
3. **«Найти»** — семантический поиск по корпусу.

`/health`: `papers`, `chunks`, `with_fulltext`, `search_backend` (`chroma` / `jaccard`).

## API

- `GET /search?q=`
- `GET /stats?q=`
- `POST /ingest/arxiv|openalex|semantic-scholar|cyberleninka`
- `POST /ingest/from-sources?sources=arxiv,openalex&limit=5&fetch_pdf=true`
- `POST /ingest` — ручная подача `Paper` JSON

## Пакетный корпус (гл. 5)

```powershell
.\.venv\Scripts\python.exe scripts\batch_ingest.py --query "semantic retrieval" --sources arxiv,openalex --limit 15
```

## Структура

```
prototype/
  backend/app/     FastAPI, store, embeddings, pdf_extract, connectors, persistence
  backend/data/    chroma/, pdfs/, store.sqlite3 (gitignore)
  data/            ccs_seed.json, papers_seed.json (fixture, LOAD_SEED_PAPERS=1)
  frontend/        UI
```

Для подгрузки старого демо-корпуса: `$env:LOAD_SEED_PAPERS=1` перед запуском uvicorn.
