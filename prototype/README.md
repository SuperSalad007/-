# Каркас прототипа ИС подбора OA-источников

Клиент: строка запроса → близкие ACM CCS → топ-10 статей со ссылками OA → гистограмма по годам (горизонт 3 / 5 / 10 / 15).  
Сервер: ingest с фильтром OA, чанкинг abstract+fulltext, поиск по чанкам через **sentence-transformers + Chroma** (fallback — Jaccard).  
Фронт отдаётся **тем же** FastAPI — второй сервер на порту 5500 не нужен.

## Структура

```
prototype/
  backend/app/          FastAPI, модели, store, embeddings, chunking, connectors/*
  backend/data/chroma/  локальный индекс Chroma (в .gitignore)
  data/                 ccs_seed.json, papers_seed.json (демо-корпус)
  frontend/             одна страница поиска (раздаётся с / )
  README.md
```

## Быстрый старт (один терминал)

Порт **8080** (на многих ПК Windows порт 8000 даёт `WinError 10013`).

```powershell
cd prototype\backend
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8080
```

Первый запуск скачает модель `paraphrase-multilingual-MiniLM-L12-v2` (нужен интернет). Пока модель не готова, `/search` работает Jaccard-fallback; в `/health` поле `search_backend`: `chroma` или `jaccard`.

Откройте в браузере:

- UI: http://127.0.0.1:8080/
- health: http://127.0.0.1:8080/health
- docs: http://127.0.0.1:8080/docs

Демо-запрос на странице: «семантический поиск научных публикаций». Кнопка **«Загрузить с arXiv»** тянет до 20 OA-препринтов в корпус.

API по умолчанию берётся из `window.location.origin`. При необходимости:  
`localStorage.setItem('apiBase', 'http://127.0.0.1:8080')`.

### Если снова WinError 10013

```powershell
uvicorn app.main:app --reload --host 127.0.0.1 --port 8765
```

## Почему такой стек (кратко)

| Выбрано | Почему не альтернатива |
|---------|-------------------------|
| Python + FastAPI | Быстрый прототип NLP/API; Flask беднее контрактами, Django тяжелее |
| SQLite позже / сейчас memory+JSON seed | Для каркаса достаточно; связи Paper–Chunk–CCS сохраняются в моделях |
| Chroma + multilingual MiniLM | Заявленный семантический поиск RU/EN; Jaccard остаётся fallback |
| Только OA (`is_oa` + `url_oa`) | Иначе нет легального full text для уровня 2 |
| Порт 8080 | 8000 часто блокируется Windows (10013) |

Подробные таблицы обоснования — в `thesis/chapters/04_implementation.tex`.

## OA-фильтр

`POST /ingest` отклоняет записи без `is_oa=true` или без `url_oa`.  
`POST /ingest/arxiv?q=&limit=` загружает метаданные с arXiv API (PDF URL как `url_oa`).

## Эндпоинты

- `GET /` — UI
- `GET /health` — в т.ч. `search_backend`
- `GET /search?q=`
- `GET /stats?q=` — `periods`, `by_year`, `year_now`
- `POST /ingest` — тело `{"paper": { ... }}`
- `POST /ingest/arxiv?q=&limit=` — подтянуть статьи с arXiv
- `GET /ccs`

## Следующие шаги

1. Заполнить таблицы эксперимента в главе 5 текста ВКР.
2. При необходимости — OpenAlex / КиберЛенинка и SQLite.
