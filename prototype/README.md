# Каркас прототипа ИС подбора OA-источников

Клиент: строка запроса → близкие ACM CCS → топ-10 статей со ссылками OA → статистика за 3 / 5 / 10 / 15 лет.  
Сервер: ingest с фильтром OA, чанкинг abstract+fulltext, поиск по чанкам (на каркасе — лексическое сходство Jaccard как заглушка эмбеддингов).  
Фронт отдаётся **тем же** FastAPI — второй сервер на порту 5500 не нужен.

## Структура

```
prototype/
  backend/app/          FastAPI, модели, store, chunking, connectors/*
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
uvicorn app.main:app --reload --host 127.0.0.1 --port 8080
```

Если команда `python` не находится, используйте `py -3`.

Откройте в браузере:

- UI: http://127.0.0.1:8080/
- health: http://127.0.0.1:8080/health
- docs: http://127.0.0.1:8080/docs

Демо-запрос на странице: «семантический поиск научных публикаций».

API по умолчанию берётся из `window.location.origin`. При необходимости:  
`localStorage.setItem('apiBase', 'http://127.0.0.1:8080')`.

### Если снова WinError 10013

Порт занят или зарезервирован Windows. Попробуйте другой:

```powershell
uvicorn app.main:app --reload --host 127.0.0.1 --port 8765
```

и откройте http://127.0.0.1:8765/

Проверка занятых/исключённых диапазонов:

```powershell
netstat -ano | findstr :8080
netsh interface ipv4 show excludedportrange protocol=tcp
```

Не открывайте старый адрес `http://127.0.0.1:5500/` — отдельный `http.server` больше не нужен (ошибка `-102` как раз из‑за незапущенного 5500).

## Почему такой стек (кратко)

| Выбрано | Почему не альтернатива |
|---------|-------------------------|
| Python + FastAPI | Быстрый прототип NLP/API; Flask беднее контрактами, Django тяжелее |
| SQLite позже / сейчас memory+JSON seed | Для каркаса достаточно; связи Paper–Chunk–CCS сохраняются в моделях |
| Chroma + sentence-transformers (следующий этап) | В `requirements.txt` закомментированы; каркас ищет Jaccard-ом без тяжёлых моделей |
| Multilingual MiniLM (план) | Только EN ломает RU-запросы; облачный API = ключи |
| Только OA (`is_oa` + `url_oa`) | Иначе нет легального full text для уровня 2 |
| Порт 8080 | 8000 часто блокируется Windows (10013) |

Подробные таблицы обоснования — в `thesis/chapters/04_implementation.tex`.

## OA-фильтр

`POST /ingest` отклоняет записи без `is_oa=true` или без `url_oa`.  
Коннекторы в `app/connectors/` возвращают только OA после `filter_oa`.

## Куда подключать реальные источники

| Модуль | API / канал | Что сделать |
|--------|-------------|-------------|
| `connectors/arxiv_stub.py` | http://export.arxiv.org/api/query | Парсить Atom → Paper + PDF URL |
| `connectors/openalex_stub.py` | https://api.openalex.org/works?filter=is_oa:true | Маппинг метаданных + `open_access.oa_url` |
| `connectors/semantic_scholar_stub.py` | https://api.semanticscholar.org/ | Брать `openAccessPdf.url`, иначе skip |
| `connectors/cyberleninka_stub.py` | КиберЛенинка (RU OA) | Реализовать выгрузку метаданных/текста с соблюдением ToS |

После получения текста: `chunking.build_chunks_for_paper` → store / Chroma.  
Классификация CCS: сходство title+abstract с узлами из `data/ccs_seed.json` (расширить дерево).

## Эндпоинты

- `GET /` — UI
- `GET /health`
- `GET /search?q=`
- `GET /stats?q=`
- `POST /ingest` — тело `{"paper": { ... }}`
- `GET /ccs`

## Следующие шаги к «боевому» прототипу

1. Подключить `sentence-transformers` + Chroma вместо Jaccard в `store.search`.
2. Реализовать хотя бы один коннектор (arXiv) end-to-end.
3. Заполнить таблицы эксперимента в главе 5 текста ВКР.
