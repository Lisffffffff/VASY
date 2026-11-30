from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from rdkit import Chem


class SourceRef(BaseModel):
    path: str
    position: int = Field(ge=1)
    sheet: str | None = None


class CompoundRecord(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    internal_codes: list[str]
    smiles: str
    mol_weight: float = Field(gt=0, allow_inf_nan=False)
    mol_object: Chem.Mol = Field(exclude=True, repr=False)
    synthesis_text: str | None = None
    bio_results: dict[str, Any] = Field(default_factory=dict)
    raw_properties: dict[str, Any] = Field(default_factory=dict)
    sources: list[SourceRef] = Field(default_factory=list)

    @field_validator("smiles")
    @classmethod
    def validate_smiles(cls, value: str) -> str:
        molecule = Chem.MolFromSmiles(value)
        if molecule is None or not molecule.GetNumAtoms():
            raise ValueError("Invalid SMILES")
        return Chem.MolToSmiles(molecule, canonical=True, isomericSmiles=True)


class TableRecord(BaseModel):
    internal_codes: list[str]
    numeric_results: dict[str, float]
    operators: dict[str, str] = Field(default_factory=dict)
    raw_values: dict[str, Any]
    columns: dict[str, int] = Field(default_factory=dict)
    source: SourceRef


class TextRecord(BaseModel):
    kind: Literal["synthesis", "bio_protocol", "unclassified"]
    internal_codes: list[str] = Field(default_factory=list)
    text: str
    source: SourceRef


class IngestionResult(BaseModel):
    compounds: list[CompoundRecord] = Field(default_factory=list)
    table_records: list[TableRecord] = Field(default_factory=list)
    text_records: list[TextRecord] = Field(default_factory=list)
    unmatched_tables: list[TableRecord] = Field(default_factory=list)
    unmatched_synthesis: list[TextRecord] = Field(default_factory=list)
