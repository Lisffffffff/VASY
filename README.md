# Подготовка патентного черновика через MCP

MVP для малых молекул собирает редактируемый англоязычный DOCX и отчёт о происхождении данных. Исходники и манифест находятся в `input/`; проект, решения и ревизии сохраняются в SQLite. [План разработки](plan.md) описывает цели и критерии пилота.

## Запуск

```sh
docker compose up --build
```

Подключите локальный MCP-клиент с транспортом Streamable HTTP к `http://127.0.0.1:8000/mcp`. Endpoint рассчитан на локальное подключение. Входные файлы берутся из `input/`, а DOCX сохраняется в `exports/`. База проектов находится в именованном томе `state`.

## Полный сценарий: от проекта до DOCX

Первый вызов — `start_patent` (`project` и `filename` необязательны). MCP возвращает поля `plan` (нумерованный текст), `steps` (машиночитаемый маршрут), `ready_to_import` и `missing_documents`. У каждой позиции есть `code`, название, `stage`, `path` и `status`. `stage: draft` блокирует импорт, если нет пригодных исходников; `stage: filing` сообщает о материалах для подачи и не блокирует черновик. План также есть в ответах остальных инструментов.

1. **Получите чек-лист:** `start_patent(project="pct-demo")`. Для чистого проекта сервис перечислит недостающие материалы; в комплектном демо останется заявление PCT.
2. **Импортируйте пакет:** `import_patent_package(project="pct-demo")`. Сохраните `version`: повтор неизменённого импорта сохраняет версию, изменение исходников создаёт новую.
3. **Проверьте связи:** `review_patent_records(project, version)`. В демо запись `R4` не имеет подтверждённого образца. `resolve_patent_record(project, version, record="R4", compound=null, reason="Для X99 нет подтверждённой структуры")` фиксирует исключение. Для связи укажите выбранный пользователем `Compound N` и основание.
4. **Выберите объём:** `compare_markush_variants(project, version)` возвращает покрытие и ссылку на SVG, если нашёл общий каркас. `select_markush_variant(project, version, variant="Narrow", reason="Только наблюдавшиеся структуры")` закрепляет выбор. `Exact` и `Narrow` перечисляют наблюдавшиеся структуры в притязаниях; `Narrow` также включает каркас и наблюдавшиеся комбинации в описание. Для `Medium` и `Broad` требуется согласованный текст притязаний в `expert_claims`.
5. **При необходимости настройте категории:** `set_activity_rules(project, version, rules={"reading":{"unit":"nM","bands":[{"label":"A","lower":0,"upper":10},{"label":"B","lower":10,"upper":null}]}})`. Интервалы `[lower, upper)` должны без пробелов покрывать `[0, ∞)`. Неоднозначное неравенство остаётся без категории, числовой результат не меняется.
6. **Соберите и отредактируйте текст:** `build_patent_draft(project, version)` вернёт `draft`. Читайте разделы через `get_patent_draft_section`; `save_patent_draft` принимает изменённые разделы с заголовками `## ...` и возвращает новую ревизию.
7. **Проверьте и выгрузите:** `validate_patent_draft(project, version, draft)` возвращает ошибки, рекомендации WIPO и список материалов для подачи. `export_patent_draft` сохраняет DOCX и `.evidence.json` с исходными значениями, позициями, решениями и хешами. Ссылки в ответе — относительные пути внутри `exports/`.
8. **Проверьте в Word/LibreOffice** рендер, полноту раскрытия и комплект подачи с патентным специалистом. Полученный документ предназначен для ревью.

### Что положить в `input/`

Скопируйте структуру [манифеста демо](input/pct-demo/package.json) в `input/<project>/package.json`. Пути в нём относительны к папке манифеста. Нужны английские реквизиты, техническая область, уровень техники и промышленная применимость, `structures` (SDF с ID образцов), `measurements` (электронные таблицы с колонкой образца), `synthesis` (DOCX/TXT с заголовками `Example <ID>` и текстом) и `assays` (ключ — заголовок колонки в нижнем регистре, значения — `name`, `unit`, `protocol`). Подготовьте проверенный английский текст методик и примеров. Импорт не распознаёт структуры на картинках в XLSX/DOCX; исходные изображения для листов указываются отдельно.

В необязательном объекте `filing` укажите применимость: `priority_claimed`, `representative_appointed`, `drawings_required` и `sequence_listing_required`. Пути к документам задаются в `request` (PCT/RO/101 PDF или XML ePCT), `priority_document`, `power_of_attorney`, `sequence_listing` и `drawings` (массив чёрно-белых PNG). `priority_details` и `representative` — текст на английском. Для файлов подачи проверяются наличие и формат имени; их юридическое содержание и ST.26 XML не валидируются.

### Профиль оформления `wipo-pct-en-v1`

- [PCT Rule 11](https://www.wipo.int/en/web/pct-system/texts/rules/r11): A4, поля текста 20/25/20/30 мм (верх/лево/право/низ), чёрный текст, интервал 1,5, последовательные номера страниц по центру. Описание, формула, реферат и листы чертежей начинаются с новых страниц; в описании и формуле задана нумерация каждой пятой строки. Листы чертежей отдельные, с чёрно-белыми изображениями; химические формулы допускаются внутри текста.
- [PCT Rule 5](https://www.wipo.int/en/web/pct-system/texts/rules/r5) и [Rule 6](https://www.wipo.int/en/web/pct-system/texts/rules/r6): отдельные разделы описания, последовательная нумерация пунктов и проверка ссылок на предыдущие пункты.
- [PCT Rule 8](https://www.wipo.int/en/web/pct-system/texts/rules/r8): отдельный реферат, предупреждение при выходе за рекомендуемые 50–150 слов на английском.
- Times New Roman 13 pt — настройка шаблона, а не требование WIPO. Физическую высоту прописных, поля после рендера, читаемость и обозначения на чертежах проверяют отдельно.

Проверка через MCP без модели (после запуска Compose):

```sh
docker compose exec -T patent python - --package < tests/mcp_smoke.py
```

Если Docker Desktop на macOS видит папку в `Documents`, но возвращает `Operation not permitted` при чтении, разрешите Docker доступ к папке или передайте `PATENT_INPUT_DIR` и `PATENT_EXPORT_DIR` с абсолютными путями в каталог, доступный Docker Desktop.

## Старый демонстрационный JSON: отчёт о сверке

1. Вызовите `import_sources` с `project: demo` и `filename: demo.json`. Сохраните возвращённое значение `version`.
2. Вызовите `review_matches` с `project: demo` и полученной версией. Для примера `E1` появятся образцы `C1` и `C2` с позициями в исходном JSON.
3. После явного выбора образца пользователем вызовите `record_match_decision` с тем же проектом и версией, `example: E1` и выбранным ID в поле `compound`.
4. Вызовите `export_review_report` с проектом и версией, затем откройте файл по возвращённому пути внутри `exports/`. При незавершённой сверке инструмент возвращает список спорных примеров. Старый `export_docx` используется для предварительно подготовленных манифестов проверенного текста.
5. Выполните `docker compose up -d --force-recreate` и повторите `review_matches` с той же версией. В поле `selected` должен остаться выбранный ID.

Повторный импорт файла с тем же содержимым и относительным путём возвращает прежнюю версию. Изменённый файл создаёт новую версию со своей сверкой. Повторная запись того же выбора безопасна. Англоязычный пробный DOCX выводит связи и позиции в источнике. Разделы CLAIMS и ABSTRACT содержат поля для будущего текста.

Проверку ядра можно запустить без агента после установки зависимостей из `requirements.txt`.

```sh
python -m unittest discover -s tests -v
```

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
