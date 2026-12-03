# Poisson subsampling for generator-based linear regression

This is the numerical companion to *Poisson subsampling for generator-based linear regression with approximate influence scores*, version V8. [Release v2026.12.03.1](https://github.com/L1wuyang/Subsampling/releases/tag/v2026.12.03.1) contains the code, experimental records and downloadable simulated data used in the article and Online Resource 1.

| Paper result | Code and data |
| --- | --- |
| Row and column simulations, Figure 1 and the simulation tables | [Six methods, three arrays per direction and two sampling budgets](simulation/README.md) |
| Four real-data tasks, Figure 3 and the application tables | [CD19, CD14, brain age and soil organic carbon](applications/README.md) |
| Figure 2 and the supplementary risk, coverage and least-squares checks | [Six-dimensional simulations and saved inclusions](theory_checks/README.md) |

## Reproduce the primary comparisons

From the root of the extracted source tree, run:

```sh
python simulation/verify.py
python applications/verify.py
python results/render.py --tables-only
```

These commands use the Python standard library (3.10 or later). They check the simulation and application summaries against the individual fits, compare all 180 rows of [paired_summary.csv](results/paired_summary.csv) with the study-specific summaries and reconstruct the five primary LaTeX table files in `build/tables/`. Running `python results/render.py` with Matplotlib installed also generates Figures 1 and 3. The three study READMEs give the dependencies and commands for rerunning the experiments. CPU and GPU speedups compare a sampled fit with the full-data fit on the same device; the timings in the tables are the recorded measurements.

## Download generated data

The release includes six NumPy archives of the actual simulation inputs and eight ZIP files containing the fixed-dimensional draws. From the repository root, use either or both commands:

```sh
python fetch_data.py simulation
python fetch_data.py theory
```

Each download is checked against the byte count and SHA-256 in [assets.json](assets.json). The simulation arrays occupy 1.56 GB in total; the fixed-dimensional draws occupy 243 MB. The simulation files in `simulation/inputs/` contain `X` (observations by features), `y` (response), and `beta` (generating coefficient). Row sampling has shape 18,000 × 1,800 and column sampling has shape 1,800 × 18,000. Indices 310, 311 and 312 identify the three independent data sets in each direction. The 2.5% and 5% comparisons use the same arrays. The [original input fingerprints](simulation/input_hashes.json) identify each matrix, response and coefficient separately. After downloading the theory files, follow [the reconstruction commands](theory_checks/README.md) for Figure 2 and the supplementary tables and figures.

## Sources for the real-data analyses

The application code prepares the real inputs locally from the [10x Genomics PBMC data](https://www.10xgenomics.com/datasets/10-k-pbm-cs-from-a-healthy-donor-gene-expression-and-cell-surface-protein-3-standard-3-0-0), [pinned OpenBHB revision](https://huggingface.co/datasets/benoit-dufumier/openBHB/tree/db110bd518a1436d346a45a659e48b490981ee04) and [LUCAS distribution](https://docs.soilspectroscopy.org/datasets/LUCAS.html) of the [Open Soil Spectral Library v1.3](https://zenodo.org/records/23815431). CD19 and CD14 share the same PBMC gene-expression matrix. The European Commission made the LUCAS topsoil data available through the [European Soil Data Centre](https://esdac.jrc.ec.europa.eu/), managed by the Joint Research Centre. The application results in this release report losses and timings per fit.
