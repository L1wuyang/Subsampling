# Large-array regression simulations

The paper compares row sampling from an 18,000 by 1,800 matrix and column sampling from a 1,800 by 18,000 matrix. The expected sample sizes are 450 and 900 in both directions. Three independently generated arrays per direction have indices 310, 311 and 312. The six regressions are ridge, Landweber, Showalter, HBF, Nesterov and SOAR.

## Read and reproduce the published comparisons

Run these commands in this directory. The first uses only the Python standard library.

```sh
python verify.py
python summarize.py --main main --out rebuilt
python summarize.py --sensitivity --main sensitivity --out rebuilt/row_sensitivity
```

* `summary.csv` contains 120 rows (24 method–budget–direction settings, five fits per setting). `by_array.csv` gives results for each array. The `main/` JSON files contain full-precision parameters, input hashes, score and draw seeds, inclusion-mask digests, sample sizes, relative squared coefficient errors and all five CPU and GPU timing rounds. The four sampling arms in each file share random draws. Each arm has 20 accuracy draws (four scoring seeds, five draws per seed).
* `rel_mse` targets the full-data fit at the selected parameters. `base_rel_mse` targets the full fit at the original parameters, using the same discretization. `truth_rel_mse` targets the generating coefficient. Each denominator is the squared norm of its own target. The summary gives each array equal weight. Device times are averaged across the three array-specific five-round medians. The speedup divides the full time by the sampled time on the same device.
* `pilot/` contains every candidate result for the two reported budgets on independent index 300 and the 24 frozen selections. The verifier replays the published guardrails and 1% timing tie-break. The numerical candidate checks, original-reference change and known-coefficient errors are included for unsuccessful candidates as well. `deps/selected_parameters.csv` gives the actual frozen parameters on indices 310–312.
* `sensitivity/` contains the reported POWER8–energy mixtures in four row settings. The energy weight is selected on indices 410 and 411 and retested with independent scoring and sampling seeds on the formal arrays.
* `rk4_reference/` contains the historical SOAR measurements for the paper's matched-step discretization comparison. Its 12 files have the same arrays, parameter values and seed sequences as the corresponding SOAR files in `main/`. Each version is compared to its own full fit. Independent timing sessions used different RTX 4090 cards. `comparison.csv` shows their absolute timings. `main/` and the primary tables use Wang et al. (C.7) for every SOAR fit and score.

## Generated inputs

From the repository root, `python fetch_data.py simulation` downloads the six frozen matrices, responses and generating coefficients into `simulation/inputs/`. The formal drivers read the available `v8-simulation-{row,column}-{310,311,312}.npz` files, restore the internal design orientation and verify the three original array digests before fitting. To use an existing download, set `V8_SIMULATION_INPUTS` to the directory containing the six files. If an asset is missing the driver generates that input and applies the same checks. The independent row score-mixture tuning arrays 410 and 411 are always generated from their seeds.

`deps/data.py` defines the independent generator. To regenerate the six datasets from scratch in sample-by-feature orientation, run in this directory:

```sh
python generate_inputs.py --out generated
```

This step requires NumPy and SciPy, approximately 1.6 GB of uncompressed array storage and sufficient memory for one matrix at a time. `input_hashes.json` records SHA-256 of contiguous float64 buffers used by the benchmark. In the column experiment the internal buffer `v` equals `X.T`. The row experiment uses `v = X`. Exact byte reproduction, particularly for matrix–vector products, depends on the original numerical stack and CPU instructions. The generator checks every expected digest before writing its archive. Numerical environments are recorded in `environment_*.json`.

## Rerun fits and timings

The recorded sessions used Linux, Python 3.12, single-threaded OpenBLAS 0.3.27, NumPy 1.26.4 and PyTorch 2.2.2 with CUDA 12.1 on an RTX 4090. The benchmark also uses SciPy, Numba and threadpoolctl, plus a C++ compiler and the CUDA toolkit for the C.7 kernels. Select one GPU and one CPU core for each paired timing session. These examples use GPU 0. On another GPU adjust the CUDA architecture and check cooperative kernel support.

```sh
export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=1 CUDA_VISIBLE_DEVICES=0
python run_study.py --out rerun/main
nvcc -shared -Xcompiler=-fPIC -O3 -arch=sm_89 c7/c7.cu -o c7/c7.so
g++ -shared -fPIC -O3 c7/gain.cpp -o c7/gain.so
python c7/verify_c7.py
python c7/run_c7.py --out rerun/main
python summarize.py --main rerun/main --out rerun
python score_sensitivity.py --main main --out rerun/sensitivity
python run_study.py --methods SOAR --out rerun/rk4_reference
```

The five-method driver uses Cholesky for ridge and executes every specified update for the iterative methods. The current SOAR driver executes C.7 and changes the scoring gain accordingly. Full and sampled fits use the same prescribed parameters, steps and horizon. End-to-end measurements start with host input arrays and end with the recovered coefficients on the host, including scoring, allocation, sampling, Gram construction, fitting and transfers. Setup, warm-up, independent reference checks and stability certificates are recorded outside timing. Output files are resumable; use a fresh output directory for an independent timing session. The sensitivity command uses the experiment's frozen trigger from the supplied primary records; pass a complete fresh main directory to repeat the trigger decision on new measurements.
