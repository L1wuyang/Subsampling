"""Audit CD19 first-order risks from the released gene-level scores."""
import json
import sys
from pathlib import Path

import numpy as np

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE/"fit"))
from v8core import protected


def main():
    published = json.loads((BASE/"data/cd19_width.json").read_text())
    with np.load(BASE/"data/cd19_scores.npz",allow_pickle=False) as scores:
        exact, energy = scores["exact"], scores["energy"]
        assert len(exact) == len(energy) == 19690
        for row in published["rows"]:
            budget = row["budget"]
            def risk(values):
                q = protected(values,energy,budget)
                np.testing.assert_allclose(q.sum(),budget,atol=1e-7)
                return np.sum(exact**2 * (1/q-1)) / len(exact)**2
            np.testing.assert_allclose(risk(exact),row["oracle"],rtol=1e-11)
            for width in (8,16):
                name = f"power{width}_design{row['design']}"
                np.testing.assert_allclose(risk(scores[name]),row[f"risk{width}"],rtol=1e-11)
    print("Verified all 12 CD19 width comparisons from anonymous gene-level scores.")


if __name__ == "__main__":
    main()
