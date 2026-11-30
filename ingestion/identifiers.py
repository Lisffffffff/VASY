import re

_CODE = re.compile(r"([A-Z]{1,3})[ -]?(\d+)", re.IGNORECASE)


def normalize_code(value: str) -> str:
    value = value.strip()
    match = _CODE.fullmatch(value)
    if match:
        return f"{match[1].upper()}-{match[2]}"
    return " ".join(value.casefold().split())
