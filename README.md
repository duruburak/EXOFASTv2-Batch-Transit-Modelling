# EXOFASTv2 Batch Transit Modelling

[![CI](https://github.com/duruburak/EXOFASTv2-Batch-Transit-Modelling/actions/workflows/ci.yml/badge.svg)](https://github.com/duruburak/EXOFASTv2-Batch-Transit-Modelling/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](https://www.python.org/)

> 🌐 **Language:** **English** | [Türkçe (README.tr.md)](README.tr.md)

A lightweight, portable CLI and runner wrapper for modeling **dozens or hundreds of single exoplanet transit light curves in parallel** with [**EXOFASTv2**](https://github.com/jdeast/EXOFASTv2) — without needing a commercial IDL license (via open-source **GDL v1.1+** on Windows WSL, Linux, or macOS) while also supporting **commercial IDL**.

Built and battle-tested on **hundreds of real transits** (TESS, ETD, literature, and ground-based observations) with automated data cleaning, parallel batching, auto-resume, quality-control plots, and chronological mid-transit time (`tc` & `tco`) export.

---

## Why Use This?

Fitting transits one by one with EXOFASTv2 requires manually formatting filenames, cleaning malformed rows, watching convergence logs, and parsing output CSVs. This repository keeps things **simple** (just 3 core files: `batch_exofastv2.py`, `fit_transit_single.pro`, `gdl_shims.pro`):

- **Your raw data stays untouched:** point `--data-dir` to your folder; all cleaned copies and outputs go into `--out-dir`.
- **Works anywhere:** Windows + WSL + GDL, native Linux/macOS + GDL, or commercial IDL (`--runtime wsl-gdl | gdl | idl`).
- **No upstream edits needed:** you clone Jason Eastman's official [`jdeast/EXOFASTv2`](https://github.com/jdeast/EXOFASTv2) anywhere on your machine and pass its path.
- **Parallel + resumable batches:** choose `--workers` and optional `--batch-size`; already-converged fits are skipped automatically on re-run.
- **Astrophysical & GDL guardrails built in:** prevents silent pitfalls discovered across large production transit batches (detailed below).

---

## 1. Prerequisites & Installing Upstream EXOFASTv2

> **Important:** Full upstream `EXOFASTv2` is **not bundled** in this repository (only two small GDL compatibility wrappers in `gdl_shims.pro` and an optional patch in `patches/` are adapted from upstream under BSD 3-Clause; see [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md)). Please clone upstream directly and cite **Eastman et al. (2019, arXiv:1907.09480)** when publishing results.

**Minimum requirements:** **Python >= 3.10**, and either **GDL >= 1.1** (required for native `SAVE` support) or **commercial IDL >= 8.5**.

### Step 1A — Clone upstream EXOFASTv2 (anywhere on disk)

You can place `EXOFASTv2` **anywhere you want** (it does *not* have to be inside this repository), **provided the directory path contains the literal name `EXOFASTv2`** (checked by upstream `exofastv2.pro`):

```bash
git clone https://github.com/jdeast/EXOFASTv2.git /path/to/EXOFASTv2
```

> **WSL tip:** Cloning `EXOFASTv2` inside the WSL Linux filesystem (e.g. `~/EXOFASTv2`) avoids external-drive mount issues and speeds up startup file scanning compared to `/mnt/c` or `/mnt/e`.

How `batch_exofastv2.py` finds your `EXOFASTv2` folder (in priority order):
1. CLI flag: `--exofast-dir /path/to/EXOFASTv2` (on Windows + WSL, both `E:\Tools\EXOFASTv2` and `/home/user/EXOFASTv2` work!)
2. Config file: `exofast_dir: "/path/to/EXOFASTv2"` in `config.yaml`
3. Environment variable: `EXOFAST_PATH=/path/to/EXOFASTv2`
4. Auto-fallback: `./EXOFASTv2` inside this repo folder (if you happen to clone it there)

### Step 1B — Set up your execution engine (pick ONE)

#### Option 1: Windows + WSL + GDL >= 1.1 (Free, no IDL license needed — tested setup)
1. Install WSL Ubuntu from PowerShell: `wsl --install -d Ubuntu`
2. Inside WSL, install **GDL >= 1.1** and the astronomy/Coyote libraries:
   - *Ubuntu version note:* `apt install gnudatalanguage` provides GDL 1.0.1 on Ubuntu 22.04 and 1.0.4 on Ubuntu 24.04 (too old for native `SAVE`). Use Ubuntu 25.04+ / Debian testing (which ships GDL 1.1+), or build GDL 1.1+ from [gnudatalanguage/gdl](https://github.com/gnudatalanguage/gdl). Verify with `gdl --version`.
   ```bash
   sudo apt update
   sudo apt install -y gnudatalanguage git
   # Install IDL Astronomy User's Library (astrolib) and Coyote into /usr/share/gnudatalanguage/
   # (or anywhere else and list them under `extra_lib_dirs` in config.yaml)
   sudo mkdir -p /usr/share/gnudatalanguage
   sudo git clone https://github.com/wlandsman/IDLAstro.git /usr/share/gnudatalanguage/astrolib
   sudo git clone https://github.com/idl-coyote/coyote.git /usr/share/gnudatalanguage/coyote
   ```
3. On Windows, install Python dependencies (Python >= 3.10):
   ```bash
   pip install -r requirements.txt
   ```
4. Use `--runtime wsl-gdl` (or `--runtime auto`, which selects `wsl-gdl` automatically on Windows).
   - *External drives on WSL:* If your data or `EXOFASTv2` lives on an external Windows drive (e.g. `E:`) that WSL did not auto-mount, mount it once inside WSL with `sudo mkdir -p /mnt/e && sudo mount -t drvfs E: /mnt/e`.

#### Option 2: Native Linux or macOS + GDL >= 1.1 (Free — *native Linux/macOS paths are currently untested*)
1. Install **GDL >= 1.1** (Linux: check `gdl --version` or build from [gnudatalanguage/gdl](https://github.com/gnudatalanguage/gdl); macOS: see MacPorts `gnudatalanguage` or official GDL releases) plus `IDLAstro` and `coyote`.
2. Install Python dependencies: `pip install -r requirements.txt`.
3. Use `--runtime gdl` (or `--runtime auto`). If `astrolib`/`coyote` are outside `/usr/share/gnudatalanguage/`, add them to `extra_lib_dirs` in `config.yaml` or `GDL_PATH`.

#### Option 3: Commercial IDL >= 8.5 (Linux / macOS / Windows — *currently untested*)
1. Ensure `idl` is on your `PATH`, along with `IDLAstro` and `coyote` on your IDL path (or in `extra_lib_dirs`).
2. Install Python dependencies: `pip install -r requirements.txt`.
3. Run with `--runtime idl`. **Note:** In `idl` mode, `gdl_shims.pro` is **not** loaded so upstream EXOFASTv2 routines run natively; you may also pass `--nthreads N` for multi-threaded fits inside IDL.

### Step 1C — Verify your environment

```bash
python batch_exofastv2.py check --exofast-dir /path/to/EXOFASTv2
```

---

## 2. Preparing Your Inputs

### A. Folder Structure

Two layouts are supported out of the box (see [`examples/expected_layout.md`](examples/expected_layout.md)):

**Flat folder (simplest):**
```text
my_transits/
├── n20230225.TESS.TESS.dat
├── n20230228.TESS.TESS.dat
└── transit_03.txt
```

**Nested subfolders (recommended for multi-telescope / multi-sector datasets):**
```text
my_transits/
├── TESS/
│   ├── Sector14/lc_01.dat
│   └── Sector40/lc_02.dat
└── Ground_R/
    └── 20240815_obs.txt
```

### B. Light Curve Format & Naming Rules

- **Columns:** Whitespace-separated **3 columns**: `BJD_TDB  FLUX  ERR` (normalized flux around `1.0`, positive uncertainties).
  - *Auto-cleaning:* 4-column Pandas-indexed exports (`idx BJD_TDB FLUX ERR`, common in TESS scripts), blank lines, `NaN`/`Inf` rows, and `err <= 0` rows are cleaned automatically during `prepare`.
  - *Detrending columns:* Extra columns (`4+` columns where column 0 is `BJD_TDB > 2400000`) and their `#` header (e.g. `#BJD_TDB FLUX ERR MAIRMASS SKY`) are preserved.
- **EXOFASTv2 naming convention:** `nYYYYMMDD.BAND.TEL.dat` (e.g. `n20240529.TESS.TESS.dat`).
  - If your files **already** follow this pattern, `BAND` and `TEL` are parsed automatically from the filename.
  - Otherwise, `prepare` automatically creates cleaned copies named `nYYYYMMDD.BAND.TEL.dat` inside `--out-dir/runs/<id>/` using `--band`/`--telescope` or the regex `rules` in `config.yaml`.
- **Valid Claret limb-darkening `BAND` names:**
  `U`, `B`, `V`, `R`, `I`, `J`, `H`, `K`, `Sloanu`, `Sloang`, `Sloanr`, `Sloani`, `Sloanz`, `Kepler`, `CoRoT`, `TESS`, `Spit36`, `Spit45`, `Spit58`, `Spit80`, `u`, `b`, `v`, `y`.

### C. Prior File (`.priors`)

See [`examples/sample.priors`](examples/sample.priors) for a commented template. Basic syntax:
- `param value` → starting guess only (free parameter)
- `param value width` → Gaussian prior (`value ± width`)
- `param value 0` → **fixed** parameter

For **single-transit timing (TTV / O−C)** fits:
1. **Fix the orbital period:** `logp <log10(P_days)> 0`
2. **Do NOT put a prior on `tc`:** let EXOFASTv2 center on each light curve automatically.
3. **Provide literature stellar priors** (`rstar`, `teff`, `feh`) and starting guesses (`logmstar`, `p`, `cosi`).
4. **If you know planet mass**, add `mpsun <M_p/M_sun> <err>`. If not, our runner safely handles it (see Section 5).

---

## 3. Running the Pipeline (4 Simple Steps)

### Quick Start (CLI only — no config file needed)

```bash
# 1. Prepare & clean light curves (originals are never modified)
python batch_exofastv2.py prepare \
  --data-dir ./examples \
  --prior ./examples/sample.priors \
  --out-dir ./results_example \
  --target ExamplePlanetb \
  --period 3.0 \
  --band TESS --telescope TESS

# 2. Run fits in parallel (auto-resumes if interrupted!)
python batch_exofastv2.py run \
  --out-dir ./results_example \
  --exofast-dir /path/to/EXOFASTv2 \
  --workers 4

# 3. Quality control summary + diagnostic fit/residual PNG plots
python batch_exofastv2.py qc --out-dir ./results_example

# 4. Export chronological mid-transit time table (tc & tco)
python batch_exofastv2.py export --out-dir ./results_example
```

### Recommended for Real Projects (Using `config.yaml`)

Copy [`config.example.yaml`](config.example.yaml) to `config.yaml`, edit your paths/filters/priors once, then run:

```bash
python batch_exofastv2.py check   --config config.yaml
python batch_exofastv2.py prepare --config config.yaml
python batch_exofastv2.py run     --config config.yaml --workers 4 --batch-size 20
python batch_exofastv2.py qc      --config config.yaml
python batch_exofastv2.py export  --config config.yaml
```

> **Batching & resuming:** Passing `--batch-size 20` runs at most 20 unconverged transits and stops cleanly. Running the same command again automatically skips converged fits (`Rz < 1.01` and `Tz > 1000`) and processes the next 20!

---

## 4. Recommended Parallelism & Expected Runtimes

Because GDL executes each EXOFASTv2 fit on **1 CPU thread**, parallelism comes from running multiple independent transits simultaneously via `--workers`. Each worker uses only **~0.3–0.6 GB of RAM**, so CPU cores are the main limit.

### Recommended `--workers` Range

| Machine CPU | Recommended `--workers` | Notes |
| :--- | :---: | :--- |
| 4-core laptop | `2–3` | Leaves headroom for OS and responsiveness |
| 6–8 core desktop/laptop | **`4–5`** *(default: 4)* | Sweet spot for speed vs. thermal throttling |
| 12–16+ core workstation | `6–10` | Avoid exceeding ~75% of physical cores |

### Typical Runtimes (Measured on Real Transits, WSL + GDL v1.1.3)

With default single-transit settings (`nomist=[1B]`, `chen=[0B]`, `ntemps=1`, `maxsteps=5000`, `nthin=5`):

| Model Type | Per Transit (TESS high-SNR) | Per Transit (Ground-based) | Batch of 20 (`workers=4`) | Batch of 100 (`workers=5`) |
| :--- | :---: | :---: | :---: | :---: |
| **Circular** (`circular=[1B]`, 11 free params) | **2–4 min** | **3–6 min** | ~15–25 min | ~1.0–1.5 hours |
| **Eccentric** (`circular=[0B]`, `novcve=[1B]`, 14 free params) | **7–12 min** | **10–25 min** | ~45–75 min | ~3.5–5.5 hours |

> **Tip:** On 12–16+ logical-core workstations, benchmark a small batch first (`--batch-size 4`) to pick the best `--workers` count (`OMP_NUM_THREADS=1` is set automatically for GDL workers to avoid thread contention). Commercial IDL also supports multi-threaded MCMC via `--nthreads`. If you enable MIST (`--use-mist`) or parallel tempering (`--ntemps 8`), expect **2–8× longer** runtimes per transit.

---

## 5. Things to Consider & Be Cautious About

Before running a large batch or changing the default flags, check which scenario matches your dataset. The defaults in this repository are tuned for **single-transit timing (TTV / O−C)** runs, so you should adjust them if your science goal is different.

### Quick Decision Guide (What to Turn ON / OFF)

| If you are working on... | Recommended Settings | Why / What to Watch Out For |
| :--- | :--- | :--- |
| **Single-transit TTV / $T_C$ extraction** with known literature stellar priors (`rstar`, `teff`, `feh`) | Keep **`--nomist`** (`nomist=[1B]`), fix **`logp`** (`width = 0`), leave **`tc` free** (no prior) | Prevents MIST isochrones from double-counting your stellar priors, avoids wrong evolutionary-branch jumps (especially on hot A/F stars), and speeds up fits by 2–8×. |
| **Transit-only data (no RV)** — especially **inflated hot Jupiters** | Keep **`--no-chen`** (`chen=[0B]`) + default `mpsun` guard (or put known `mpsun` in `.priors`) | Without RV, `chen=[1B]` uses the empirical Chen & Kipping (2017) M–R relation, which can assign unphysical brown-dwarf/stellar masses to inflated planets. Conversely, setting `chen=[0B]` *without* a mass prior leaves `mpsun` unconstrained due to an upstream `mkss.pro` quirk, creating artificial Roemer timing shifts (~tens of seconds). |
| **Global planet + star characterization** (multi-transit + RV + SED + Gaia parallax) | Enable **`--use-mist`** (`nomist=[0B]`) and **`--ntemps 8`**; let `logp` float | When you want self-consistent stellar evolutionary constraints alongside RV and SED data, MIST should be ON. With RV data provided, planet mass and $(e, \omega)$ are constrained directly by the data. |
| **Small, uninflated planet** with no RV mass where you explicitly want an empirical M–R mass estimate | Pass **`--use-chen`** (`chen=[1B]`) | Safe only when the planet sits on the normal M–R sequence (not strongly inflated). |
| **Eccentric planet ($e > 0$)** modeled one transit at a time | Pass **`--eccentric --ecc-prior VAL ERR --omega-prior VAL ERR`** | A single primary transit without RV or occultations cannot constrain $e$ and $\omega$ alone — leaving them free causes severe drift (e.g., $e$ drifting 10× above the true value). Passing `--eccentric` also enables `novcve=[1B]`. |
| **Long-cadence photometry** (Kepler 29.4 min, TESS 10/30 min FFI) | Pass **`--exptime <minutes>`** (and optionally `--ninterp`) | Prevents ingress/egress smearing from biasing impact parameter $b$, $R_p/R_*$, and transit duration. Not needed for 2-min TESS or fast ground-based data. |

### Key Astrophysical & Data Details to Double-Check

- **MIST (`nomist=[1B]` vs. `nomist=[0B]`):** If you are fitting hot stars (e.g., A/F-type stars with $T_{\rm eff} \gtrsim 7000\text{ K}$) or already supply tight external priors on `rstar`, `teff`, and `feh`, be cautious about turning MIST on with `ntemps=1` — MIST can get stuck on an evolved branch and pull $T_{\rm eff}$ off by thousands of Kelvin, distorting limb darkening ($u_1, u_2$) and stellar density ($\rho_*$).
- **Planet mass guard (`chen=[0B]` + `mpsun`):** If you know the planet's mass from RV literature, simply add `mpsun <M_p/M_sun> <err>` to your `.priors` file. If you omit it and run with `--no-chen`, `fit_transit_single.pro` automatically appends **`mpsun 1e-6 0`** (negligible mass; not exact `0` to avoid division-by-zero in `exofast_chi2v2.pro`) to a temporary `_runtime_*.priors` copy inside the output directory without touching your original `.priors` file.
- **Do not mix `tc` and `tco` (Roemer light-travel time):** EXOFASTv2 outputs both **`tc`** (barycentric, Roemer-corrected) and **`tco`** (observed, including the Roemer delay across the orbit). For massive or short-period planets, `tc` and `tco` can differ by **10–30+ seconds**. Always use the same definition consistently across your O−C diagram; when comparing against observational catalogs or EXOFASTv1 tables, check `tco`.
- **Period recentering (`exofast_recenter`):** EXOFASTv2 occasionally reports `tc_0` shifted by an integer multiple of the orbital period. Always supply `--period` (or `period_days` in `config.yaml`) so `qc` and `export` automatically align `tc` and `tco` back to the actual transit epoch.
- **Noisy or partial transits:** Partial ingress/egress or high photometric scatter can push fits toward grazing solutions (high $b$, inflated $R_p/R_*$) or fail to reach $R_z < 1.01$ within `maxtime`. Review `qc_summary.csv` flags and `*.qc_plot.png` before including flagged transits in TTV fits.

### Technical Notes for GDL v1.1+ Users (Handled Automatically)

| GDL v1.1+ Quirk | How This Repo Handles It (Upstream Untouched) |
| :--- | :--- |
| Missing `cmsave` (`cmsvlib` not installed) | `gdl_shims.pro` wraps GDL v1.1+ native `save` |
| `findvariable` fails due to GDL `SIZE()` dim diff on 1-element structs | `gdl_shims.pro` replaces it using `size(..., /type)` |
| `exofast_fixps` crashes on GDL split `.1.ps` / `.2.ps` files | `gdl_shims.pro` guards with `file_test(psname)` |
| Rare (~2%) `Subscript out of range` crash in `exofast_demcpt_multi.pro:432` when 32-bit `RANDOMU == 1.0` | `batch_exofastv2.py` auto-retries on this crash (`--retries 2`). **Recommended for large GDL batches:** apply the 1-line optional patch once to your local clone: `git -C /path/to/EXOFASTv2 apply patches/exofast_demcpt_multi_randomu.patch` |
| Fast `<5%` convergence leaves `Rz=10, Tz=0` in `.log` | `parse_log_status` reads real final `Rz`/`Tz` from `_engine_stdout.log` |

---

## 6. Output Files & Where They Go

Your `--data-dir` is **never modified**. Everything is written under `--out-dir`:

```text
<out-dir>/
├── manifest.json                         # Inventory of all discovered & cleaned transits
├── qc_summary.csv                        # Convergence (Rz, Tz), Rp/R*, b, RMS (ppt), flags
├── <Target>_midtransit_times.txt         # Chronological TSV (tc & tco + asymmetric 1-sigma errors)
├── <Target>_midtransit_times.csv         # Same table in CSV format
└── runs/<transit_id>/
    ├── nYYYYMMDD.BAND.TEL.dat            # Cleaned light-curve copy fed to EXOFASTv2
    ├── _run_transit.pro                  # Exact GDL/IDL command executed (reproducible)
    ├── _runtime_<prior>.priors           # Runtime prior copy (only created if guards applied)
    ├── _engine_stdout.log                # Full GDL/IDL stdout + stderr
    ├── <Target>.log                      # EXOFASTv2 diagnostic log
    ├── <Target>.median.csv               # All fitted & derived parameter medians + errors
    ├── <Target>.transits.csv             # Numerically solved transit times (T_T), depth, b
    ├── <Target>.mcmc.idl                 # Saved MCMC chains
    ├── <Target>.qc_plot.png              # Transit fit + O-C residuals diagnostic plot
    └── modelfiles/                       # High-res model curve & residuals text files
```

---

## 7. Running Unit Tests

You can verify the Python pipeline without installing EXOFASTv2 or GDL:

```bash
python -m unittest discover -s tests -v
```

---

## Citation & License

- This wrapper repository is released under the [MIT License](LICENSE).
- Two GDL compatibility routines in `gdl_shims.pro` (`findvariable`, `exofast_fixps`) and the optional patch in [`patches/exofast_demcpt_multi_randomu.patch`](patches/exofast_demcpt_multi_randomu.patch) are adapted from upstream **EXOFASTv2** under the **BSD 3-Clause License** — see [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md).
- All transit physics and MCMC modeling are powered by **EXOFASTv2** ([`jdeast/EXOFASTv2`](https://github.com/jdeast/EXOFASTv2)). Please cite **Eastman et al. (2019), *EXOFASTv2: A public, generalized, publication-quality exoplanet modeling code*** (`arXiv:1907.09480`) in any work that uses this pipeline.
