# Архитектура ИС подбора OA-источников (как спроектировано)

## Описание проекта

**OA Source Finder** — прототип информационной системы для автоматизированного подбора **открытых (Open Access)** научных публикаций по теме исследования.

**Цель:** сократить время подбора литературы: по текстовому запросу (RU/EN) выдать топ-10 OA-работ со ссылками на полный текст, близкие направления **ACM CCS** и статистику числа релевантных публикаций за горизонты **3 / 5 / 10 / 15** лет.

**Состав (проектное решение):**

| Слой | Назначение |
|------|------------|
| Клиент (WebClient) | Строка поиска, блок CCS, таблица топ-10, гистограмма по периодам |
| Сервер FastAPI | Ingest с фильтром OA, чанкинг abstract/body, эмбеддинги, поиск, статистика |
| SQLite | Метаданные `Paper`, `Chunk`, `CCSNode` |
| Chroma | Два векторных индекса: узлы CCS и чанки статей |
| Коннекторы OA | arXiv, OpenAlex, Semantic Scholar, задел под КиберЛенинку |

**Ключевое ограничение:** в корпус попадают только записи с `is_oa = true` и непустым `url_oa` — для легального доступа к полному тексту и двухуровневой оценки релевантности (аннотация + тело).

Диаграммы ниже отражают **спроектированную** архитектуру (глава 3 ВКР), а не упрощения текущего каркаса прототипа.

Нотация: UML 2.x ([component diagrams](https://www.uml-diagrams.org/component-diagrams.html), [deployment diagrams](https://www.uml-diagrams.org/deployment-diagrams-overview.html)).

## Диаграмма компонентов

Исходник: [`diagrams/components.puml`](diagrams/components.puml)  
Рисунок для ВКР: [`../thesis/figures/components.png`](../thesis/figures/components.png)

Компоненты связываются через **provided / required interfaces** (ball-and-socket): клиент использует HTTP API шлюза; шлюз делегирует ingest / search / stats; ingest опирается на коннекторы OA, чанкинг, эмбеддинги, метаданные и запись в векторный индекс; поиск — на эмбеддинги, CCS-матчер, метаданные и запросы к индексу.

## Диаграмма развёртывания

Исходник: [`diagrams/deployment.puml`](diagrams/deployment.puml)  
Рисунок для ВКР: [`../thesis/figures/deployment.png`](../thesis/figures/deployment.png)

Уровень: **specification** (без имён конкретных хостов). На узлы размещаются **artifacts**; серверный пакет `app` манифестирует серверные компоненты, сборка `frontend` — WebClient. Пути связи: HTTP :8080 (браузер ↔ ApplicationServer) и HTTPS (сервер ↔ внешние OA API).

## Рендер схем

```powershell
# при наличии Java и plantuml.jar:
java -jar plantuml.jar -tpng docs\diagrams\components.puml -o ..\..\thesis\figures
java -jar plantuml.jar -tpng docs\diagrams\deployment.puml -o ..\..\thesis\figures
```
