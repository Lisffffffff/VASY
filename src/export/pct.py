"""Machine-checkable parts of the WIPO PCT draft profile."""
import re


RULES = {number: f"https://www.wipo.int/en/web/pct-system/texts/rules/r{number}"
         for number in (5, 6, 8, 11)}
SECTIONS = ("technical_field", "background", "summary", "detailed_description", "examples",
            "industrial_applicability", "claims", "abstract")
FIGURE = re.compile(r"(?m)^!\[[^\]\n]+\]\(([A-Za-z0-9_-]+\.png)\)$")
WORD = re.compile(r"\b[\w]+(?:[-’'][\w]+)*\b")
CYRILLIC = re.compile(r"[\u0400-\u052f]")
INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
MANUAL_CHECKS = [
    "Проверить текст, опору каждого притязания в описании и корректность ссылок на первоисточники.",
    "Открыть DOCX и проверить после рендера физическую высоту прописных (≥2,8 мм), разрывы, поля, листы и нумерацию строк.",
    "Если есть чертежи: проверить обозначения, высоту букв/цифр ≥3,2 мм, масштаб и читаемость при уменьшении до 2/3.",
    "Проверить заявление PCT/RO/101, применимость приложений и требования выбранного принимающего ведомства.",
]


def validate_sections(sections: dict[str, str], figures: set[str], *, open_claims_note: str | None = None) -> dict:
    errors = []
    warnings = []
    if set(sections) != set(SECTIONS):
        errors.append("Необходимы все разделы описания, формулы и реферат.")
    for key, text in sections.items():
        if not text.startswith("## ") or not text.partition("\n")[2].strip():
            errors.append(f"Раздел {key} пуст или не содержит заголовок.")
        if CYRILLIC.search(text):
            errors.append(f"Раздел {key} содержит кириллицу; проверьте английский текст.")
        if INVALID_XML.search(text):
            errors.append(f"Раздел {key} содержит управляющие символы.")
        if re.search(r"\[(?:INSERT|TBD|TODO)\b|\{\{", text, re.I):
            errors.append(f"Раздел {key} содержит незаполненный шаблон.")
        if any(line.startswith("![") and not FIGURE.fullmatch(line) for line in text.splitlines()):
            errors.append(f"Раздел {key} содержит недопустимую ссылку на рисунок.")
        unknown = set(FIGURE.findall(text)) - figures
        if unknown:
            errors.append(f"Раздел {key}: нет формул {', '.join(sorted(unknown))}.")
    abstract = sections.get("abstract", "").partition("\n")[2]
    words = len(WORD.findall(FIGURE.sub("", abstract)))
    if not 50 <= words <= 150:
        warnings.append(f"Реферат: {words} слов; PCT 8.1 рекомендует 50–150 для английского текста.")
    claims = sections.get("claims", "").partition("\n")[2].strip()
    open_claims = open_claims_note is not None and claims == open_claims_note
    if open_claims:
        warnings.append("Объём притязаний открыт; документ предназначен только для ревью.")
    elif not claims:
        errors.append("Нет пунктов формулы изобретения.")
    for index, block in enumerate([] if open_claims else re.split(r"\n\s*\n", claims), 1):
        claim = " ".join(FIGURE.sub("", block).split())
        match = re.fullmatch(r"(\d+)\.\s+(.+\.)", claim)
        if match is None or int(match[1]) != index:
            errors.append(f"Пункт {index}: нужна последовательная нумерация и точка в конце.")
            continue
        if re.search(r"[.!?](?=\s)", match[2]):
            errors.append(f"Пункт {index}: ожидается одно предложение.")
        for reference in re.finditer(r"\bclaims?\s+((?:\d+(?:\s*(?:,|or|and|to|[-–])\s*)?)+)",
                                     match[2], re.I):
            if any(not 0 < int(item) < index for item in re.findall(r"\d+", reference[1])):
                errors.append(f"Пункт {index} ссылается на несуществующий или последующий пункт.")
    return {"ok": not errors, "errors": errors, "warnings": warnings, "abstract_words": words,
            "style_profile": "wipo-pct-en-v1", "rules": RULES, "manual_checks": MANUAL_CHECKS}
