# Six-dimensional growing-array experiment

This directory reproduces Figure 2 of the article, Figures E.1–E.2 and Tables E.14–E.16 of Online Resource 1. It also evaluates the analytic width-one risk ratio in Supplement B. The experiment uses synthetic populations throughout. Each full-rank sampling direction has three populations; nested prefixes contain 512, 1,024, 2,048 or 4,096 units. The expected sample size is one eighth of the population. The rank-deficient check embeds the same six coordinates in eight dimensions.

## Recover the tables and plots

From the repository root, run `python fetch_data.py theory` to retrieve the eight draw archives. Then run:

```sh
cd theory_checks
python -m pip install numpy scipy matplotlib threadpoolctl
python summarize.py --out reconstructed
```

The script reads the records directly from `draws/cells-*.zip`. It checks the packed inclusion masks against realized sample sizes, recalculates risk, covariance errors and coverage, and compares the three CSV tables with the published values in `reference/`. It writes the matching LaTeX table bodies, three plots, and a JSON record per cell in `reconstructed/validated-cells.json`. It also prints the three risks for the row Nesterov example at budget 128 and the width-one limiting risk ratio (1.057915).

| Manuscript item | Reconstructed file |
| --- | --- |
| Figure 2, risk and joint coverage | `risk_coverage.pdf` |
| Figure E.1, marginal quantiles and covariance diagnostics | `score_diagnostics.pdf` |
| Figure E.2, shared-inclusion LS coverage | `ls_coverage.pdf` |
| Tables E.14, E.15 and E.16 | `limits_exact.tex`, `limits_methods.tex`, `limits_ls.tex` |

Each of the 484 cells stores a `summary.json` with its indexing and seed information and a `draws.npz` with 2,000 independently sampled masks, inclusion probabilities, the full covariance, complete coefficient loss, remainder and coverage diagnostics. The 28 shared least-squares cells also store the test statistics and gaps of eight finite paths on the same inclusions. There are 968,000 main draws and 1,416,000 fitted outputs. The six full-rank identifiability directions are retained in both the coefficient loss and the fit. Column inference uses two prescribed contrasts.

## Regenerate fits or replay saved draws

These commands require a C++11 compiler. The stored simulations used Python 3.8, NumPy 1.23.5 and double precision. The archive reconstruction and numerical checks have also run with Python 3.12 and NumPy 1.26.4. To build the kernels on Linux:

```sh
g++ -std=c++11 -O3 -ffp-contract=off -fopenmp-simd -fPIC -shared c7.cpp literal_steps.cpp -o limits.so
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
```

With 64-bit MinGW on Windows, use `g++ -std=c++11 -O3 -ffp-contract=off -fopenmp-simd -shared -static c7.cpp literal_steps.cpp -o limits.dll`. Run the Python commands from this directory:

```sh
python validate.py --output checks.json
python replay.py --out replay.json
python tail_spectrum.py tails.json
python run.py --out fresh --start 0 --stop 484 --batch 128
python summarize.py --draw-dir fresh --out fresh_tables
```

`validate.py` checks finite-difference influences, sampled covariance weights, rank deficiency, and direct vector or rectangular least-squares solutions. `replay.py` applies independent vector recurrences to the first sampled input in every cell and checks the tails of the shared-sample comparisons. `tail_spectrum.py` recovers the largest observed row gaps for Landweber and Nesterov at budget 64. To regenerate a subset, set `--start` and `--stop` to a half-open cell-ID interval; e.g., `--start 0 --stop 1` for the first ridge cell. Independent workers can process disjoint cell ranges. A separate output directory is required when changing the number of repetitions.

`run.py` generates the bounded populations, scores, probabilities, inclusions and outputs. The root seed is 20261201 and the random streams use NumPy PCG64. For each sampled Gram matrix all six eigen-coordinates are retained. Landweber advances every step; Showalter and HBF execute the four RK4 stages at each step. Nesterov advances the prescribed recurrence. SOAR and its scoring tangent use Wang et al.'s discrete (C.7) with (s=1/2). Polynomial and transition-matrix evaluations provide scores and residual-grid diagnostics for the other finite methods. Floating-point roundoff, especially in almost-zero gaps from least squares, depends on the compiler and BLAS implementation.

The archived `reference/stepwise-audit.json` records the comparison for 680,000 affected Landweber, Showalter and HBF fits. `literal-checks.json` records the 104 independent SOAR checks, and `tail-spectrum.json` gives the observed tail diagnostics. The historical code digests in the draw metadata identify the run that produced each record. New draws carry the digest of the source files used to regenerate them.
