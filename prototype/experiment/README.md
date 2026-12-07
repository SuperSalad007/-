# Эксперимент главы 5

## Статус корпуса (прогон 2026-12-02)

- papers: **503**, with_fulltext: **497** (98.8%), chunks: 6692
- источники: arXiv 191, КиберЛенинка 305, OpenAlex 7
- сводка: `../backend/data/logs/corpus_summary.json`
- метрики: `metrics_report.json` (черновик на bootstrap-gold)

## Файлы

- `queries.json` — 15 запросов RU/EN для оценки
- `gold.json` — релевантные `paper_id` по каждому запросу (создаётся `eval_ch5.py --bootstrap-gold`, затем правится экспертом)
- `metrics_report.json` — Precision@10 / nDCG@10 / latency

## Запуск оценки

```powershell
cd prototype\backend
.\.venv\Scripts\python.exe scripts\eval_ch5.py --bootstrap-gold
# после экспертной правки gold.json:
.\.venv\Scripts\python.exe scripts\eval_ch5.py
```

## Наполнение корпуса

```powershell
.\.venv\Scripts\python.exe scripts\batch_ingest.py --queries-file scripts/batch_queries.txt --sources arxiv,cyberleninka --limit 18 --target 500
.\.venv\Scripts\python.exe scripts\corpus_summary.py --out data/logs/corpus_summary.json
```
