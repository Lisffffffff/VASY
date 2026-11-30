"""SQLite storage and atomic publication of generated artifacts."""
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile


class Workspace:
    def __init__(self, input_dir: Path, state_dir: Path, export_dir: Path):
        self.input_dir = input_dir.resolve()
        self.export_dir = export_dir
        state_dir.mkdir(parents=True, exist_ok=True)
        self.database = state_dir / "projects.sqlite3"

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            yield db

    @contextmanager
    def temporary_file(self, target: Path, *, mode: int = 0o644):
        target.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=target.parent, suffix=target.suffix, delete=False) as temporary:
            path = Path(temporary.name)
        try:
            yield path
            path.chmod(mode)
            path.replace(target)
        finally:
            path.unlink(missing_ok=True)
