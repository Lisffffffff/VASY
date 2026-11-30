import logging
import re
from pathlib import Path

from pydantic import ValidationError
from rdkit import Chem
from rdkit.Chem import rdMolDescriptors

from .models import CompoundRecord, SourceRef

logger = logging.getLogger(__name__)
_IDENTIFIER = re.compile(r"(?:^|[^a-z])(?:id|code|name|alias|compound|sample|identifier|number|no|номер|код)(?:[^a-z]|$)", re.I)
_CODE_VALUE = re.compile(r"[A-Z]{1,3}[- ]?\d+", re.I)
_RDKIT_METADATA = {"_Name", "_MolFileInfo", "_MolFileComments", "_MolFileChiralFlag"}


class SDFParser:
    def __init__(self, *, strict: bool = False):
        self.strict = strict

    def parse(self, path: str | Path) -> list[CompoundRecord]:
        records = []
        with Path(path).open("rb") as handle:
            supplier = Chem.ForwardSDMolSupplier(handle)
            for index, molecule in enumerate(supplier, 1):
                if molecule is None or not molecule.GetNumAtoms():
                    if self.strict:
                        raise ValueError(f"Invalid SDF record {index}")
                    logger.warning("Skipped invalid SDF record %s:%d", path, index)
                    continue
                properties = {
                    key: molecule.GetProp(key)
                    for key in molecule.GetPropNames(includePrivate=True)
                    if key not in _RDKIT_METADATA
                }
                name = molecule.GetProp("_Name").strip() if molecule.HasProp("_Name") else ""
                aliases = [name] if name else []
                for key, value in properties.items():
                    field = re.sub(r"([a-z])([A-Z])", r"\1_\2", key)
                    if _IDENTIFIER.search(field) or _CODE_VALUE.fullmatch(value.strip()):
                        aliases.extend(part.strip() for part in re.split(r"[,;\n]", value) if part.strip())
                try:
                    record = CompoundRecord(
                        internal_codes=list(dict.fromkeys(aliases)),
                        smiles=Chem.MolToSmiles(molecule, canonical=True, isomericSmiles=True),
                        mol_weight=rdMolDescriptors.CalcExactMolWt(molecule),
                        mol_object=molecule,
                        raw_properties={"_Name": name, **properties} if name else properties,
                        sources=[SourceRef(path=str(path), position=index)],
                    )
                except (ValidationError, ValueError, RuntimeError) as error:
                    if self.strict:
                        raise ValueError(f"Invalid SDF record {index}") from error
                    logger.warning("Skipped invalid molecule %s:%d: %s", path, index, error)
                    continue
                records.append(record)
                logger.info("Parsed SDF record %s:%d", path, index)
        return records
