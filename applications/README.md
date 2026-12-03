# Four SOAR regression tasks

This directory reproduces the application comparisons in the article, the CD19 score-width diagnostic in Online Resource 1, and the LUCAS horizon, site and implementation checks. All formal fits use Wang et al., Supplement C.2.3, equation (C.7), with the matched discrete gain for POWER scoring. The historical comparisons explicitly labeled RK4 use four stages per step. Run the commands below from `applications/`.

## Read the published measurements

```bash
python verify.py
python checks/verify_width.py
```

The first command uses only the Python standard library. It verifies the values in `data/main_summary.csv` directly from 664 individual CPU/GPU runs and 388 prediction-loss records. A FULL row is repeated at each budget for comparison. For the coefficient MSE the target is the full fit on the same training matrix and grid. `old_mse` uses the earlier RK4 reference. Each sampled arm contributes eight GPU draws (four scoring seeds, two independent inclusion draws per seed) and five timed repetitions per device. Speedup divides the median full time by the median sampled time on the same device. The two RNA responses share one training matrix and donor. `K` in the per-fit CSV is the realized number of selected units; `steps` in `fit/parameters.json` counts solver updates.

`data/horizons/` contains nine LUCAS horizons, each with 48 paired POWER8 fits at 1,024 rows. `data/lucas_sites.json` contains the inner selection and the two outer-site refits. `data/implementation/` contains the sixteen paired timings for each of four horizons and three budgets and their full baselines. `data/site_method_comparison.json` contains the historical RK4 and C.7 site comparison at 256 and 1,024 rows. Prediction files contain a scalar loss for each fit, not predictions or outcomes for individual participants. `checks/verify_width.py` uses NumPy and SciPy to recompute the CD19 first-order risks from the 19,690 gene-level scores for each design.

## Prepare the training matrices and holdouts

Use 64-bit Python 3.11 or later, NumPy, SciPy, pandas, PyArrow, h5py, requests, threadpoolctl and PyTorch. Linux, a C++ compiler and a CUDA-capable PyTorch installation with the CUDA compiler are needed for the published comparison on both devices. Allow several GB of RAM for matrix assembly and about 20 GB of local disk for source derivatives, arrays, and coefficients. The published GPU runs used an RTX 4090. Generated inputs and rerun outputs go in `work/`.

- **PBMC**. CD19 and CD14 are log-antibody responses from the [10x Genomics filtered feature-barcode matrix](https://www.10xgenomics.com/datasets/10-k-pbm-cs-from-a-healthy-donor-gene-expression-and-cell-surface-protein-3-standard-3-0-0), Cell Ranger 3.0.0, released 19 November 2018 under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The scripts normalize RNA library sizes, take `log1p`, and center/scale from the training cells.
- **LUCAS**. The reflectance and organic carbon data are from [Open Soil Spectral Library v1.3](https://doi.org/10.5281/zenodo.23815431), [LUCAS download page and reuse terms](https://docs.soilspectroscopy.org/datasets/LUCAS.html). The European Commission provided the LUCAS topsoil data through the [European Soil Data Centre](https://esdac.jrc.ec.europa.eu/), managed by the Joint Research Centre. See also [Orgiazzi et al.](https://doi.org/10.1111/ejss.12499). The reserve was previously inspected during tuning. The separate site-disjoint refit uses 13,114 fitting, 3,000 inner-validation and 4,924 evaluation layers.
- **OpenBHB**. Download the [pinned dataset revision](https://huggingface.co/datasets/benoit-dufumier/openBHB/tree/db110bd518a1436d346a45a659e48b490981ee04) under the [provider's CC BY-NC-SA 3.0 and original cohort terms](https://huggingface.co/datasets/benoit-dufumier/openBHB#licence-and-data-usage-agreement); see [Dufumier et al.](https://doi.org/10.1016/j.neuroimage.2022.119637). The scripts retrieve five slices of each preprocessed image, use 3,227 training participants, and evaluate 395 participants labeled `external_test` in the public validation directory.

```bash
mkdir -p work
python prepare/fetch_cohort_sources.py work/sources work/downloads.json
python prepare/prepare_candidate_inputs.py PBMC work/sources work
python prepare/prepare_candidate_inputs.py LUCAS work/sources work
python prepare/prepare_mri.py work/MRI --jobs 6
python prepare/pbmc_holdout.py
python prepare/lucas_holdout.py
python prepare/mri_holdout.py --workers 6
python prepare/lucas_sites.py
```

The source manifest pins the PBMC and LUCAS downloads. The raw MRI release is pinned by its revision. The fitting program checks each training matrix and centered response against the original byte hash, with an ordered four-decimal fingerprint for roundoff or array-container differences across platforms. All units, feature orders and split identifiers are generated locally from the provider inputs.

## Refit and evaluate

```bash
export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=1
g++ -O3 -shared -fPIC fit/gain.cpp -o fit/gain.so
nvcc -O3 -arch=sm_89 -shared -Xcompiler -fPIC fit/c7.cu -o fit/verlet_kernel.so
python fit/run_formal.py --hardware cpu
python fit/run_formal.py --hardware gpu
python fit/predict.py LUCAS CD19 CD14 MRI
python fit/summarize.py
```

Set `-arch` for the installed GPU. `--tasks CD19` restricts a fit to one task. Full historical coefficients used as secondary targets are reconstructed on first use before timing. Deployment timing includes the complete fit starting from host arrays through return of the full coefficient. The training and prediction commands write per-fit outputs under `work/results`, `work/coeff`, `work/cpu_coeff` and `work/holdout`. Actual times depend on hardware and libraries.

```bash
g++ -O3 -fPIC -shared checks/score_gain.cpp -o checks/score_gain.so
python checks/cd19_width.py --steps 388 --threads 3
python checks/lucas.py horizon
python checks/lucas.py sites
nvcc -O3 -arch=sm_89 -shared -Xcompiler -fPIC implementation/fused.cu -o implementation/fused.so
python implementation/confirm.py
g++ -O3 -fPIC -shared implementation/rk4_gain.cpp -o implementation/rk4_gain.so
python implementation/site_comparison.py
```

The width diagnostic computes all CD19 gene scores offline. `horizon` evaluates each horizon against both the full fit at that horizon and the fixed C.7 fit at 1,000. `sites` freezes the horizon selected on inner sites before evaluating the outer sites. The implementation comparison pairs the direct two-force and fused affine updates and checks selection masks and coefficient differences. Its fixed reference uses 1,300 historical RK4 steps with damping parameter 1; the main LUCAS historical reference uses 12,248 RK4 steps with damping parameter 0.5.
