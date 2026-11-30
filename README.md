# Прототип подготовки патентного черновика

Первый сценарий из [плана](plan.md) проходит от импорта тестового JSON до редактируемого DOCX. В комплекте два вымышленных образца и один пример с двумя кандидатами для сверки.

## Запуск

```sh
docker compose up --build
```

Подключите локальный MCP-клиент с транспортом Streamable HTTP к `http://127.0.0.1:8000/mcp`. Endpoint рассчитан на локальное подключение. Входные файлы берутся из `input/`, а DOCX сохраняется в `exports/`. База проектов находится в именованном томе `state`.

## Проверка сценария

1. Вызовите `import_sources` с `project: demo` и `filename: demo.json`. Сохраните возвращённое значение `version`.
2. Вызовите `review_matches` с `project: demo` и полученной версией. Для примера `E1` появятся образцы `C1` и `C2` с позициями в исходном JSON.
3. После явного выбора образца пользователем вызовите `record_match_decision` с тем же проектом и версией, `example: E1` и выбранным ID в поле `compound`.
4. Вызовите `export_docx` с проектом и версией, затем откройте файл по возвращённому пути внутри `exports/`. При незавершённой сверке инструмент возвращает список спорных примеров.
5. Выполните `docker compose up -d --force-recreate` и повторите `review_matches` с той же версией. В поле `selected` должен остаться выбранный ID.

Повторный импорт файла с тем же содержимым и относительным путём возвращает прежнюю версию. Изменённый файл создаёт новую версию со своей сверкой. Повторная запись того же выбора безопасна. Англоязычный пробный DOCX выводит связи и позиции в источнике. Разделы CLAIMS и ABSTRACT содержат поля для будущего текста.

Проверку ядра можно запустить без агента после установки зависимостей из `requirements.txt`.

```sh
python -m unittest discover -s tests -v
```

## Статус реализации

Для первого прогона кандидаты заданы в тестовом JSON. Структурное сопоставление, импорт SDF, XLSX и DOCX, правила активности и формула Маркуша относятся к следующим этапам плана.

Проверка MCP через SDK из контейнера работает без модели и без установки Python на хосте.

```sh
docker compose exec -T patent python - < tests/mcp_smoke.py
```

Команда выводит проект, версию и путь к DOCX. После пересоздания контейнера передайте выведенные проект и версию, чтобы проверить восстановление решения.

```sh
docker compose up -d --force-recreate
docker compose exec -T patent python - --project PROJECT --version VERSION < tests/mcp_smoke.py
```

## Импорт лабораторных материалов

Библиотека `ingestion` принимает любое подмножество исходников. Парсеры `SDFParser`,
`TableParser` и `TextParser` поддерживают вызов `parse(path)`. Для объединения
результатов используйте пакетный импорт.

```python
from ingestion import ingest

result = ingest(
    sdf_paths=["structures.sdf", "additional.sdf"],
    table_paths=["measurements.xlsx"],
    synthesis_paths=["synthesis.docx"],
    bio_protocol_paths=["assays.txt"],
)
```

`result.compounds` содержит уникальные изомерические структуры с объектами Mol.
Результаты повторных измерений сохраняются в списках. Исходные строки, операторы
сравнения и ссылки на ячейки доступны в `table_records`. Записи без однозначной
связи остаются в `unmatched_tables` и `unmatched_synthesis`. Биологические протоколы
доступны в `text_records`. В JSON-представлении объект Mol исключён, его можно
восстановить из SMILES при необходимости.

Проверка покрытия модуля после установки зависимостей и пакета `coverage`.

```sh
python -m coverage run --source=ingestion -m unittest discover -s tests -v
python -m coverage report --fail-under=80
```

## Построение вариантов формулы Маркуша

```python
from ingestion import ingest
from src.markush import MarkushBuilder, number_compounds

data = ingest(sdf_paths=["structures.sdf"])
family = number_compounds(data.compounds)
report = MarkushBuilder().build(
    family,
    active_numbers=["Compound 1", "Compound 2"],
    output_dir="output",
)
```

`active_numbers` задаёт семейство для поиска общего ядра. Покрытие считается по
всему переданному списку. Если у соединения нет активного ядра, сборка сообщает
его номер. При поиске ядра сохраняются целые кольца. Номера атомов в
`attachments` соответствуют порядку атомов в SMARTS и начинаются с единицы.
Пустой список фрагментов означает отсутствие заместителя. Несколько точек
присоединения одного фрагмента хранятся совместно.

Narrow хранит наблюдавшиеся комбинации, Medium добавляет одношаговые аналоги.
Broad добавляет распознаваемые классы и явные списки членов классов для
терминальных замен в сложных фрагментах. Отчёт и схема сохраняются в
`output/markush_variants.json` и `output/markush_core.svg`.

## Генерация разделов заявки

`src.generation.unified_data.write_unified_data` экспортирует из ingestion
пронумерованные структуры и наблюдения выбранных анализов. Затем из корня
репозитория запустите:

```sh
python -m src.generation.patent_generator
```

Генератор сверяет нумерацию и структуры с отчётом Маркуша и сохраняет
`output/draft_sections.json`. Swiss-type claim формируется при наличии явного
поля `therapeutic_indication`. Названия анализов и клеточных моделей сохраняются
как сведения об экспериментах.

## Пересборка черновика USP1 после сверки

Используйте `output/unified_data.json`, `output/markush_variants.json` и локальный
`input/usp1_review.json`. Последний файл содержит сверку с опубликованными
структурами, ссылки на абзацы лабораторных записок и английские тексты протоколов.
Он привязан к точным структурам и номерам соединений.

```sh
python -m src.generation.final_export
python -m unittest discover -s tests -q
```

Сборка создаёт `output/final_patent_draft.docx`,
`output/final_draft_sections.json`, структурные формулы в `output/patent_figures/`
и `output/usp1_prior_art_comparison.csv`. Записи с расхождением структур
сохраняются в отчёте и исключаются из формулы и диапазонов IC50.
Точные исходные значения остаются доступны в отчёте. Пункты формулы в DOCX
служат для внутренней проверки на фоне выявленного совпадения с публикацией.
