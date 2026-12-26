# Supported Input & Output Folder Layouts

## Option A — Flat Folder (Simplest)

```text
my_transits/
├── n20230225.TESS.TESS.dat
├── n20230228.TESS.TESS.dat
├── n20230410.R.MyObs.dat
└── transit_04.txt          # Uses --band / --telescope or config rules
```

## Option B — Nested Subfolders (Multi-Source / Multi-Sector)

```text
my_transits/
├── TESS/
│   ├── Sector14/
│   │   ├── lc_01.dat
│   │   └── lc_02.dat
│   └── Sector40/
│       └── lc_03.dat
├── Ground_R/
│   └── 20240815_obs.txt
└── Ground_I/
    └── 20240902_obs.dat
```

## Output Layout (Generated under `--out-dir`; Original `data_dir` Is Never Touched)

```text
results/
├── manifest.json                         # Inventory created by `prepare`
├── qc_summary.csv                        # Convergence & RMS table created by `qc`
├── <Target>_midtransit_times.txt         # Chronological TSV (tc & tco) created by `export`
├── <Target>_midtransit_times.csv         # Same table in CSV format
└── runs/
    └── <transit_id>/
        ├── nYYYYMMDD.BAND.TEL.dat        # Cleaned light-curve copy
        ├── _run_transit.pro              # Exact GDL/IDL script executed
        ├── _runtime_<target>.priors      # Runtime prior copy (only if auto-guards applied)
        ├── _engine_stdout.log            # Raw GDL/IDL stdout + stderr
        ├── <Target>.log                  # EXOFASTv2 log
        ├── <Target>.median.csv           # Posterior medians & asymmetric 1-sigma errors
        ├── <Target>.transits.csv         # Numerically solved transit times (T_T, depth, b)
        ├── <Target>.mcmc.idl             # Saved MCMC chains
        ├── <Target>.qc_plot.png          # Diagnostic fit + residuals plot
        └── modelfiles/                   # Best-fit curve & residuals text files
```
