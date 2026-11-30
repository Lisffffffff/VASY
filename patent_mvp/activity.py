"""Per-assay categorization without changing the reported observations."""
from decimal import Decimal

from pydantic import Field

from .package_schema import StrictModel

_SCALE = {"M": 0, "mM": -3, "uM": -6, "µM": -6, "μM": -6, "nM": -9, "pM": -12}


class Band(StrictModel):
    label: str = Field(min_length=1, max_length=40)
    lower: Decimal = Field(ge=0)
    upper: Decimal | None = Field(default=None, gt=0)


class ActivityRule(StrictModel):
    unit: str
    bands: list[Band] = Field(min_length=1, max_length=20)

    def check_for(self, unit: str) -> None:
        if unit != self.unit and not {unit, self.unit} <= _SCALE.keys():
            raise ValueError("Единицы правила и измерения несовместимы.")
        if len({band.label for band in self.bands}) != len(self.bands):
            raise ValueError("Названия категорий должны быть уникальны.")
        expected = Decimal(0)
        for band in self.bands:
            if band.lower != expected or band.upper is not None and band.upper <= band.lower:
                raise ValueError("Интервалы [lower, upper) должны покрывать [0, ∞) без пробелов и пересечений.")
            expected = band.upper
        if expected is not None:
            raise ValueError("Последний интервал должен быть открыт сверху (upper: null).")

    def category(self, raw: str, unit: str, operator: str) -> str | None:
        value = Decimal(raw)
        if unit != self.unit:
            value = value.scaleb(_SCALE[unit] - _SCALE[self.unit])
        if operator == "<" and value == 0:
            return None
        for band in self.bands:
            if operator == "=" and band.lower <= value and (band.upper is None or value < band.upper):
                return band.label
            if operator in {"<", "<=", "≤"} and band.lower == 0 and (
                band.upper is None or value < band.upper or operator == "<" and value == band.upper
            ):
                return band.label
            if operator in {">", ">=", "≥"} and band.upper is None and value >= band.lower:
                return band.label
        return None
