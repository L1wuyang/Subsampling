"""Read the published blocks or the output directory of a fresh run."""
from contextlib import contextmanager
import io
import json
from zipfile import ZipFile

import numpy as np


@contextmanager
def read_record(directory, cell_id):
    prefix = f"cell_{cell_id:03d}"
    cell = directory / prefix
    if cell.is_dir():
        meta = json.loads((cell / "summary.json").read_text())
        with np.load(cell / "draws.npz", allow_pickle=False) as data:
            yield meta, data
    else:
        first = cell_id // 64 * 64
        last = min(first + 63, 483)
        archive = directory / f"cells-{first:03d}-{last:03d}.zip"
        with ZipFile(archive) as block:
            meta = json.loads(block.read(f"{prefix}/summary.json"))
            with np.load(io.BytesIO(block.read(f"{prefix}/draws.npz")), allow_pickle=False) as data:
                yield meta, data
