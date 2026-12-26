#!/usr/bin/env python3
"""
EXOFASTv2 Batch Transit Modelling
=================================
Simple, portable CLI for preparing, running, quality-checking, and exporting
large sets of single-transit light curves with EXOFASTv2 using:
  - Windows + WSL + GDL v1.1+  (--runtime wsl-gdl)
  - Native Linux / macOS + GDL (--runtime gdl)
  - Commercial IDL v8.5+       (--runtime idl)

Upstream EXOFASTv2 (https://github.com/jdeast/EXOFASTv2) is NOT bundled in full;
point to any local clone via --exofast-dir, config.yaml, or $EXOFAST_PATH.
"""

from __future__ import annotations

import argparse
from collections import Counter
import concurrent.futures
import csv
import datetime
import hashlib
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

REPO_DIR = Path(__file__).resolve().parent

VALID_CLARET_BANDS = {
    "U", "B", "V", "R", "I", "J", "H", "K",
    "Sloanu", "Sloang", "Sloanr", "Sloani", "Sloanz",
    "Kepler", "CoRoT", "TESS",
    "Spit36", "Spit45", "Spit58", "Spit80",
    "u", "b", "v", "y",
}

EXOFAST_NAME_RE = re.compile(
    r"^n(?P<ymd>\d{8})\.(?P<band>[A-Za-z0-9_]+)\.(?P<tel>[A-Za-z0-9_-]+)(?:\.[^.]+)*\.(?P<ext>dat|txt)$"
)

SKIP_SUFFIXES = {
    ".priors", ".prior", ".yaml", ".yml", ".json", ".csv", ".log",
    ".png", ".jpg", ".jpeg", ".pdf", ".ps", ".eps", ".idl", ".pro",
    ".py", ".md", ".fits", ".fit",
}

# Narrow token list for known non-light-curve tool/metadata files.
# Other arbitrary text files (e.g. notes.txt) are still skipped gracefully during parsing.
SKIP_EXACT_STEMS = {
    "readme", "license", "notice", "exofast_results", "manifest",
    "expected_layout", "third_party_licenses",
}
SKIP_PREFIXES = ("qc_summary", "midtransit_times")

FIT_SIGNATURE_KEYS = (
    "circular", "nomist", "chen", "novcve", "negligible_mass_guard",
    "ecc_prior", "omega_prior", "exptime", "ninterp",
    "maxsteps", "nthin", "ntemps",
)


# ---------------------------------------------------------------------------
# Path, formatting & config helpers
# ---------------------------------------------------------------------------

def is_posix_abs(path_str: str) -> bool:
    return path_str.startswith("/") or path_str.startswith("~")


def win_to_wsl_path(path_value: str | Path) -> str:
    """Convert Windows drive or \\\\wsl$ paths to WSL POSIX paths.
    Leaves already-POSIX paths (e.g. /home/user/EXOFASTv2) untouched.
    """
    raw = str(path_value).strip()
    if is_posix_abs(raw):
        return raw

    # Handle \\wsl$\<distro>\... or \\wsl.localhost\<distro>\...
    m_wsl = re.match(r"^\\\\(?:wsl\$|wsl\.localhost)\\[^\\]+(?:\\(.*))?$", raw, flags=re.IGNORECASE)
    if m_wsl:
        rest = (m_wsl.group(1) or "").replace("\\", "/").lstrip("/")
        return "/" + rest

    if raw.startswith("\\\\"):
        raise ValueError(
            f"Unsupported Windows UNC network path for WSL: '{raw}'. "
            "Use a local drive path (e.g. C:\\...) or a WSL POSIX path (e.g. /home/...)."
        )

    p = Path(raw).resolve()
    drive = p.drive.rstrip(":").lower()
    if drive:
        parts = p.as_posix().split(":", 1)
        if len(parts) == 2:
            rel = parts[1].lstrip("/")
            return f"/mnt/{drive}/{rel}"
    return p.as_posix()


def format_path_for_runtime(path_value: str | Path, runtime: str) -> str:
    if runtime == "wsl-gdl":
        return win_to_wsl_path(path_value)
    raw = str(path_value).strip()
    if is_posix_abs(raw):
        return raw
    return str(Path(raw).resolve())


def detect_runtime(requested: str) -> str:
    if requested != "auto":
        return requested
    if os.name == "nt":
        if shutil.which("wsl"):
            return "wsl-gdl"
        if shutil.which("idl"):
            return "idl"
        return "wsl-gdl"
    if shutil.which("gdl"):
        return "gdl"
    if shutil.which("idl"):
        return "idl"
    return "gdl"


def resolve_exofast_dir(cli_val: Optional[str], cfg: Dict[str, Any]) -> Optional[str]:
    for cand in (cli_val, cfg.get("exofast_dir"), os.environ.get("EXOFAST_PATH")):
        if cand and str(cand).strip():
            return str(cand).strip()
    local_default = REPO_DIR / "EXOFASTv2"
    if local_default.is_dir():
        return str(local_default)
    return None


def idl_escape(s: str) -> str:
    return s.replace("'", "''")


def idl_double(val: float) -> str:
    """Format a Python float as a valid IDL/GDL double-precision literal.
    Examples: 5e-5 -> '5d-05', 0.0051 -> '0.0051d0', 900 -> '900.0d0'.
    """
    s = repr(float(val))
    if "e" in s or "E" in s:
        return s.replace("e", "d").replace("E", "d")
    return f"{s}d0"


def load_config(config_path: Optional[str]) -> Dict[str, Any]:
    if not config_path:
        return {}
    p = Path(config_path)
    if not p.exists():
        raise FileNotFoundError(f"Config file not found: {p}")
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"Config file must contain a YAML mapping: {p}")
    return data


def require_setting(cli_val: Optional[str], cfg: Dict[str, Any], cfg_key: str, flag_name: str) -> str:
    val = cli_val or cfg.get(cfg_key)
    if not val or not str(val).strip():
        raise SystemExit(
            f"Error: Missing required option {flag_name} (or '{cfg_key}' in config.yaml)."
        )
    return str(val).strip()


def sanitize_id(rel_path: str) -> str:
    s = rel_path.replace("\\", "/")
    s = re.sub(r"\.(dat|txt)$", "", s, flags=re.IGNORECASE)
    s = re.sub(r"[^A-Za-z0-9._/-]+", "_", s)
    return s.strip("/") or "transit"


def jd_to_ymd(jd: float) -> str:
    dt = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc) + datetime.timedelta(
        days=jd - 2440587.5
    )
    return dt.strftime("%Y%m%d")


def parse_prior_info(prior_path: Path) -> Dict[str, Any]:
    """Read key parameters from an EXOFASTv2 prior file for sanity checks."""
    info: Dict[str, Any] = {
        "period_days": None,
        "has_ecc": False,
        "has_omega": False,
    }
    if not prior_path.is_file():
        return info
    for raw_ln in prior_path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = raw_ln.strip()
        if not s or s.startswith("#"):
            continue
        clean = s.split("#", 1)[0].strip()
        toks = clean.split()
        if len(toks) < 2:
            continue
        raw_name = toks[0].lower()
        base = raw_name.split("_", 1)[0]
        idx_ok = ("_" not in raw_name) or raw_name.endswith("_0")
        if not idx_ok:
            continue
        try:
            val = float(toks[1])
        except ValueError:
            continue
        if base == "logp":
            info["period_days"] = 10.0 ** val
        elif base == "period" and info["period_days"] is None:
            info["period_days"] = val
        elif base in ("e", "ecosw", "esinw", "secosw", "sesinw"):
            info["has_ecc"] = True
        elif base in ("omega", "omegadeg", "ecosw", "esinw", "secosw", "sesinw"):
            info["has_omega"] = True
    return info


# ---------------------------------------------------------------------------
# Light-curve discovery & cleaning
# ---------------------------------------------------------------------------

def is_candidate_lc(fp: Path) -> bool:
    if not fp.is_file():
        return False
    if fp.suffix.lower() in SKIP_SUFFIXES:
        return False
    stem = fp.stem.lower()
    if stem in SKIP_EXACT_STEMS:
        return False
    if any(stem.startswith(pfx) for pfx in SKIP_PREFIXES):
        return False
    return fp.suffix.lower() in (".dat", ".txt", "")


def _is_under(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def discover_light_curves(
    data_dir: Path,
    recursive: bool = True,
    glob_pattern: Optional[str] = None,
    exclude_dir: Optional[Path] = None,
) -> List[Path]:
    if not data_dir.exists():
        raise FileNotFoundError(f"Data directory not found: {data_dir}")
    if data_dir.is_file():
        return [data_dir]

    if glob_pattern:
        cands = sorted(p for p in data_dir.glob(glob_pattern) if p.is_file())
    else:
        iterator = data_dir.rglob("*") if recursive else data_dir.iterdir()
        cands = sorted(p for p in iterator if is_candidate_lc(p))

    if exclude_dir is not None:
        cands = [p for p in cands if not _is_under(p, exclude_dir)]
    return cands


def match_metadata(
    fp: Path,
    rel_posix: str,
    rules: List[Dict[str, Any]],
    default_band: str,
    default_tel: str,
    default_source: str,
) -> Tuple[str, str, str]:
    """Determine (band, telescope, source) from filename, config rules, or defaults."""
    m = EXOFAST_NAME_RE.match(fp.name)
    if m:
        band = m.group("band")
        tel = m.group("tel")
        source = tel
        for rule in rules:
            pat = rule.get("match")
            if pat and re.search(pat, rel_posix, flags=re.IGNORECASE):
                source = rule.get("source", source)
                break
        return band, tel, source

    for rule in rules:
        pat = rule.get("match")
        if pat and re.search(pat, rel_posix, flags=re.IGNORECASE):
            return (
                str(rule.get("band", default_band)),
                str(rule.get("telescope", default_tel)),
                str(rule.get("source", default_source)),
            )

    return default_band, default_tel, default_source


def clean_and_parse_lc(fp: Path) -> Tuple[List[List[float]], str, int, float, float]:
    """Parse and clean a transit light curve into EXOFASTv2-ready rows.

    Supports:
      - Standard 3-column files:  BJD_TDB  FLUX  ERR
      - 4-column Pandas-indexed files (common in TESS exports): IDX  BJD_TDB  FLUX  ERR
      - Detrending files (4+ columns where column 0 is BJD_TDB > 2400000)

    Drops blank lines, non-numeric data lines, NaN/Inf values, and rows with err <= 0.
    Uses the modal (most frequent) column count so a single corrupted leading row
    cannot discard the rest of the light curve.
    """
    candidates: List[List[float]] = []
    dropped = 0
    header_cols: Optional[List[str]] = None
    saw_numeric_data = False
    saw_commas = False
    saw_btjd = False
    saw_mjd = False

    for raw_ln in fp.read_text(encoding="utf-8", errors="replace").splitlines():
        s = raw_ln.strip()
        if not s:
            continue
        if s.startswith("#"):
            hdr = s.lstrip("#").strip().split()
            if len(hdr) >= 3 and header_cols is None:
                header_cols = hdr
            continue
        if s.startswith("\\"):
            continue

        if "," in s and len(s.split()) <= 2:
            saw_commas = True

        parts = s.split()
        try:
            vals = [float(x) for x in parts]
        except ValueError:
            if saw_numeric_data:
                dropped += 1
            elif header_cols is None and len(parts) >= 3:
                header_cols = parts
            continue

        saw_numeric_data = True

        # Detect 4-column indexed format: idx, BJD_TDB, flux, err
        if len(vals) == 4 and vals[0] < 2400000 and vals[1] > 2400000:
            clean_vals = [vals[1], vals[2], vals[3]]
        elif len(vals) >= 3 and vals[0] > 2400000:
            clean_vals = vals
        else:
            if len(vals) >= 3:
                t0 = vals[0]
                if 0 < t0 < 20000:
                    saw_btjd = True
                elif 40000 < t0 < 90000:
                    saw_mjd = True
            dropped += 1
            continue

        t, f, e = clean_vals[0], clean_vals[1], clean_vals[2]
        if not all(math.isfinite(v) for v in clean_vals) or e <= 0:
            dropped += 1
            continue

        candidates.append(clean_vals)

    if not candidates:
        hints = []
        if saw_commas:
            hints.append("file appears to be comma-separated (CSV); EXOFASTv2 requires whitespace-separated columns")
        if saw_btjd:
            hints.append("timestamps look like BTJD (BJD - 2457000); convert to full BJD_TDB (> 2400000) explicitly before running")
        elif saw_mjd:
            hints.append("timestamps look like MJD; convert to full BJD_TDB (> 2400000) explicitly before running")
        detail = f" ({'; '.join(hints)})" if hints else ""
        raise RuntimeError(f"No valid numeric transit rows found in {fp}{detail}")

    # Pick modal column count (break ties in favor of standard 3-column format)
    col_counts = Counter(len(r) for r in candidates)
    modal_ncols = max(col_counts.items(), key=lambda kv: (kv[1], kv[0] == 3))[0]
    rows = [r for r in candidates if len(r) == modal_ncols]
    dropped += len(candidates) - len(rows)

    rows.sort(key=lambda r: r[0])
    ts = [r[0] for r in rows]
    dts = [ts[i + 1] - ts[i] for i in range(len(ts) - 1) if ts[i + 1] > ts[i]]
    dt_min = statistics.median(dts) * 1440.0 if dts else 0.0
    t_mid = 0.5 * (ts[0] + ts[-1])

    ncols = len(rows[0])
    if header_cols and len(header_cols) == ncols:
        header_line = "#" + " ".join(header_cols)
    elif ncols == 3:
        header_line = "#BJD_TDB FLUX ERR"
    else:
        extra = [f"DETREND{i}" for i in range(1, ncols - 2)]
        header_line = "#BJD_TDB FLUX ERR " + " ".join(extra)

    return rows, header_line, dropped, t_mid, dt_min


# ---------------------------------------------------------------------------
# Log, CSV & recentering parsers
# ---------------------------------------------------------------------------

def _parse_finite_float(token: str) -> Optional[float]:
    try:
        v = float(token)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def parse_log_status(log_path: Path) -> Dict[str, Any]:
    if not log_path.exists():
        return {
            "exists": False,
            "finished": False,
            "converged": False,
            "max_rz": None,
            "min_tz": None,
            "elapsed_min": None,
            "acc_pct": None,
            "bad_chains": 0,
        }

    txt = log_path.read_text(encoding="utf-8", errors="replace")
    done_demc = "EXOFAST_DEMC: done in" in txt
    finished = "The fit is done and can be interrupted" in txt

    m_time = re.search(
        r"EXOFAST_DEMC: done in ([\d.]+) (seconds|minutes|hours); accepted ([\d.]+)%",
        txt,
    )
    elapsed_min = None
    acc_pct = None
    if m_time:
        val = float(m_time.group(1))
        unit = m_time.group(2)
        if unit == "seconds":
            elapsed_min = val / 60.0
        elif unit == "hours":
            elapsed_min = val * 60.0
        else:
            elapsed_min = val
        acc_pct = float(m_time.group(3))

    # Match numbers as well as NaN/Inf so non-finite final diagnostics are not silently skipped
    num_pat = r"([+-]?(?:[\d.]+(?:[eE][+-]?\d+)?|nan|inf|infinity))"
    status_re = re.compile(
        rf"tz\s*=\s*{num_pat}.*?GelmanRubin\s*=\s*{num_pat}",
        flags=re.IGNORECASE,
    )

    # Check engine stdout log first: captures final Rz/Tz even on <5% early convergence
    stdout_path = log_path.parent / "_engine_stdout.log"
    m_status: List[Tuple[str, str]] = []
    if stdout_path.exists():
        stxt = stdout_path.read_text(encoding="utf-8", errors="replace")
        m_status = status_re.findall(stxt)
    if not m_status:
        m_status = status_re.findall(txt)

    last_tz = _parse_finite_float(m_status[-1][0]) if m_status else None
    last_rz = _parse_finite_float(m_status[-1][1]) if m_status else None

    unconv_warn = "WARNING: The Gelman-Rubin statistic indicates" in txt
    bad_chains = 0
    m_bc = re.search(r"WARNING: there are (\d+) bad chains", txt)
    if m_bc:
        bad_chains = int(m_bc.group(1))

    # Require explicit, finite convergence diagnostics (unknown != converged)
    converged = (
        finished
        and done_demc
        and (not unconv_warn)
        and last_rz is not None
        and last_tz is not None
        and last_rz < 1.01
        and last_tz > 1000
    )
    return {
        "exists": True,
        "finished": finished,
        "converged": converged,
        "max_rz": last_rz,
        "min_tz": last_tz,
        "elapsed_min": round(elapsed_min, 2) if elapsed_min is not None else None,
        "acc_pct": acc_pct,
        "bad_chains": bad_chains,
    }


def read_median_csv(csv_path: Path) -> Dict[str, Tuple[float, float, float]]:
    data: Dict[str, Tuple[float, float, float]] = {}
    if not csv_path.exists():
        return data
    for ln in csv_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not ln.strip() or ln.startswith("#"):
            continue
        parts = [x.strip() for x in ln.split(",")]
        if len(parts) < 4:
            continue
        name = parts[0]
        scale = 1.0
        if len(parts) >= 5 and "\\times 10^" in parts[4]:
            m = re.search(r"10\^\{([+-]?\d+)\}", parts[4])
            if m:
                scale = 10.0 ** int(m.group(1))
        try:
            data[name] = (
                float(parts[1]) * scale,
                float(parts[2]) * scale,
                float(parts[3]) * scale,
            )
        except ValueError:
            pass
    return data


def read_transits_csv(csv_path: Path) -> Optional[Dict[str, float]]:
    if not csv_path.exists():
        return None
    for ln in csv_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not ln.strip() or ln.startswith("#"):
            continue
        parts = [x.strip() for x in ln.split(",")]
        if len(parts) >= 15:
            try:
                return {
                    "tt": float(parts[3]),
                    "tt_hi": float(parts[4]),
                    "tt_lo": float(parts[5]),
                    "b": float(parts[6]),
                    "b_hi": float(parts[7]),
                    "b_lo": float(parts[8]),
                    "depth": float(parts[9]),
                    "p": float(parts[12]),
                }
            except ValueError:
                continue
    return None


def recenter_to_data(val: float, t_mid: float, period: Optional[float]) -> Tuple[float, int]:
    if not period or period <= 0:
        return val, 0
    n = round((t_mid - val) / period)
    return val + n * period, int(n)


# ---------------------------------------------------------------------------
# Run signature, stale-output protection & engine invocation
# ---------------------------------------------------------------------------

def _sha256_file(p: Path) -> str:
    if not p.is_file():
        return "MISSING"
    return hashlib.sha256(p.read_bytes()).hexdigest()


def compute_run_signature(item: Dict[str, Any], fit_opts: Dict[str, Any]) -> str:
    """Hash inputs and scientific fit flags so changing priors/flags invalidates old fits."""
    norm_opts = {k: fit_opts.get(k) for k in FIT_SIGNATURE_KEYS}
    payload = {
        "clean_sha256": _sha256_file(Path(item["clean_path"])),
        "prior_sha256": _sha256_file(Path(item["prior_path"])),
        "band": item.get("band"),
        "fit_opts": norm_opts,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _archive_previous_outputs(out_dir: Path, pfx: str) -> None:
    """Move stale run artifacts out of the way before a new run so crashes cannot read old results."""
    targets = [
        out_dir / f"{pfx}.log",
        out_dir / f"{pfx}.median.csv",
        out_dir / f"{pfx}.transits.csv",
        out_dir / "_engine_stdout.log",
        out_dir / "run_meta.json",
    ]
    existing = [p for p in targets if p.exists()]
    if not existing:
        return
    prev_dir = out_dir / "_prev_run"
    prev_dir.mkdir(parents=True, exist_ok=True)
    for src in existing:
        dst = prev_dir / src.name
        if dst.exists():
            dst.unlink()
        shutil.move(str(src), str(dst))


def _extract_error_hint(out_dir: Path, pfx: str) -> str:
    """Extract the most informative error line from engine stdout or EXOFASTv2 log."""
    for log_fp in (out_dir / "_engine_stdout.log", out_dir / f"{pfx}.log"):
        if not log_fp.exists():
            continue
        lines = [ln.strip() for ln in log_fp.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
        for ln in reversed(lines):
            if ln.startswith("% ") and not ln.startswith("% Compiled module"):
                return ln
            if "ERROR" in ln.upper() or "FATAL" in ln.upper() or "SUBSCRIPT OUT OF RANGE" in ln.upper():
                return ln
    return "No median output produced"


def build_engine_script(
    item: Dict[str, Any],
    runtime: str,
    exofast_dir: str,
    fit_opts: Dict[str, Any],
) -> str:
    shims_path = format_path_for_runtime(REPO_DIR / "gdl_shims.pro", runtime)
    runner_path = format_path_for_runtime(REPO_DIR / "fit_transit_single.pro", runtime)
    tran_path = format_path_for_runtime(item["clean_path"], runtime)
    prior_path = format_path_for_runtime(item["prior_path"], runtime)
    exofast_path = format_path_for_runtime(exofast_dir, runtime)
    prefix_dir = format_path_for_runtime(item["out_dir"], runtime)
    sep = "/" if runtime in ("wsl-gdl", "gdl") or is_posix_abs(prefix_dir) else "\\"
    clean_prefix_dir = prefix_dir.rstrip("/\\")
    prefix = f"{clean_prefix_dir}{sep}{item['prefix_name']}."

    circular = 1 if fit_opts.get("circular", True) else 0
    nomist = 1 if fit_opts.get("nomist", True) else 0
    chen = 1 if fit_opts.get("chen", False) else 0
    novcve = 1 if fit_opts.get("novcve", not fit_opts.get("circular", True)) else 0

    kw_parts = [
        f"tranpath='{idl_escape(tran_path)}'",
        f"priorfile='{idl_escape(prior_path)}'",
        f"prefix='{idl_escape(prefix)}'",
        f"exofast_dir='{idl_escape(exofast_path)}'",
        f"circular=[{circular}B]",
        f"nomist=[{nomist}B]",
        f"chen=[{chen}B]",
        f"novcve=[{novcve}B]",
        f"maxsteps={int(fit_opts.get('maxsteps', 5000))}L",
        f"nthin={int(fit_opts.get('nthin', 5))}L",
        f"ntemps={int(fit_opts.get('ntemps', 1))}L",
        f"maxtime={idl_double(fit_opts.get('maxtime', 900))}",
        f"nthreads={int(fit_opts.get('nthreads', 1))}L",
    ]

    if not fit_opts.get("negligible_mass_guard", True):
        kw_parts.append("/no_mass_guard")

    ecc_prior = fit_opts.get("ecc_prior")
    if ecc_prior and len(ecc_prior) == 2 and circular == 0:
        kw_parts.append(f"ecc_prior=[{idl_double(ecc_prior[0])},{idl_double(ecc_prior[1])}]")

    omega_prior = fit_opts.get("omega_prior")
    if omega_prior and len(omega_prior) == 2 and circular == 0:
        kw_parts.append(f"omega_prior=[{idl_double(omega_prior[0])},{idl_double(omega_prior[1])}]")

    exptime = fit_opts.get("exptime")
    if exptime is not None:
        kw_parts.append(f"exptime=[{idl_double(exptime)}]")
        ninterp = fit_opts.get("ninterp")
        if ninterp is not None:
            kw_parts.append(f"ninterp=[{int(ninterp)}L]")

    extra_libs = fit_opts.get("extra_lib_dirs") or []
    if extra_libs:
        formatted = [f"'{idl_escape(format_path_for_runtime(p, runtime))}'" for p in extra_libs]
        kw_parts.append("extra_lib_dirs=[" + ",".join(formatted) + "]")

    lines = []
    # Load GDL compatibility shims ONLY on GDL (never shadow upstream routines on IDL)
    if runtime in ("wsl-gdl", "gdl"):
        lines.append(f".compile '{idl_escape(shims_path)}'")
    lines.append(f".compile '{idl_escape(runner_path)}'")
    lines.append("fit_transit_single, " + ", $\n  ".join(kw_parts))
    lines.append("exit")
    return "\n".join(lines) + "\n"


def is_already_converged(item: Dict[str, Any], expected_sig: Optional[str] = None) -> bool:
    out_dir = Path(item["out_dir"])
    pfx = item["prefix_name"]
    med = out_dir / f"{pfx}.median.csv"
    tr = out_dir / f"{pfx}.transits.csv"
    log = out_dir / f"{pfx}.log"
    if not (med.exists() and tr.exists() and log.exists()):
        return False
    if not parse_log_status(log)["converged"]:
        return False
    if expected_sig is not None:
        meta_fp = out_dir / "run_meta.json"
        if meta_fp.exists():
            try:
                meta = json.loads(meta_fp.read_text(encoding="utf-8"))
                if meta.get("signature") != expected_sig:
                    return False
            except (ValueError, OSError):
                return False
    return True


def run_one_transit(
    item: Dict[str, Any],
    runtime: str,
    exofast_dir: str,
    fit_opts: Dict[str, Any],
    retries: int = 2,
    wsl_distro: Optional[str] = None,
    timeout_s: Optional[float] = None,
) -> Dict[str, Any]:
    out_dir = Path(item["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    pfx = item["prefix_name"]

    # Archive any previous outputs so a failed/crashed run can never report stale convergence
    _archive_previous_outputs(out_dir, pfx)

    script_text = build_engine_script(item, runtime, exofast_dir, fit_opts)
    cmd_file = out_dir / "_run_transit.pro"
    cmd_file.write_text(script_text, encoding="utf-8", newline="\n")

    sub_env = None
    if runtime == "wsl-gdl":
        cmd = ["wsl"]
        if wsl_distro:
            cmd += ["-d", wsl_distro]
        # Avoid OpenMP oversubscription across parallel GDL workers
        cmd += ["env", "OMP_NUM_THREADS=1", "gdl", "-q"]
    elif runtime == "gdl":
        cmd = ["gdl", "-q"]
        sub_env = dict(os.environ)
        sub_env.setdefault("OMP_NUM_THREADS", "1")
    elif runtime == "idl":
        cmd = ["idl", "-quiet"]
    else:
        raise ValueError(f"Unsupported runtime: {runtime}")

    # Default process timeout = MCMC maxtime + 10 min headroom for startup/AMOEBA/plots
    if timeout_s is None:
        timeout_s = float(fit_opts.get("maxtime", 900)) + 600.0

    t0 = time.time()
    proc_rc = -1
    attempts_used = 0
    crash_reason: Optional[str] = None
    script_bytes = script_text.replace("\r\n", "\n").encode("utf-8")

    for attempt in range(1, max(1, retries) + 1):
        attempts_used = attempt
        crash_reason = None
        try:
            proc = subprocess.run(
                cmd,
                input=script_bytes,
                capture_output=True,
                env=sub_env,
                timeout=timeout_s if timeout_s > 0 else None,
            )
            proc_rc = proc.returncode
            stdout_txt = proc.stdout.decode("utf-8", errors="replace")
            stderr_txt = proc.stderr.decode("utf-8", errors="replace")
            combined = stdout_txt + "\n--- STDERR ---\n" + stderr_txt
            (out_dir / "_engine_stdout.log").write_text(combined, encoding="utf-8", errors="replace")
        except FileNotFoundError as exc:
            crash_reason = f"Engine executable not found: {cmd[0]} ({exc})"
            break
        except subprocess.TimeoutExpired:
            crash_reason = f"Timed out after {timeout_s:.0f}s"
            break
        except OSError as exc:
            crash_reason = f"OS error launching engine: {exc}"
            break

        # Only retry for the known transient GDL 32-bit RANDOMU==1.0 subscript crash
        if "Subscript out of range" in combined and attempt < max(1, retries):
            _archive_previous_outputs(out_dir, pfx)
            continue
        break

    wall_s = time.time() - t0
    st = parse_log_status(out_dir / f"{pfx}.log")
    med = read_median_csv(out_dir / f"{pfx}.median.csv")
    has_median = bool(med)

    if has_median:
        meta = {
            "signature": compute_run_signature(item, fit_opts),
            "finished_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "runtime": runtime,
            "converged": st["converged"],
        }
        (out_dir / "run_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    if crash_reason:
        status = "failed"
        error_hint = crash_reason
    elif not has_median:
        status = "failed"
        error_hint = _extract_error_hint(out_dir, pfx)
    elif st["converged"]:
        status = "converged"
        error_hint = ""
    else:
        status = "unconverged"
        error_hint = ""

    return {
        "id": item["id"],
        "status": status,
        "rc": proc_rc,
        "attempts": attempts_used,
        "wall_s": round(wall_s, 1),
        "converged": st["converged"],
        "rz": st["max_rz"],
        "tz": st["min_tz"],
        "has_median": has_median,
        "error": error_hint,
        "stdout_log": str(out_dir / "_engine_stdout.log"),
    }


# ---------------------------------------------------------------------------
# QC plot
# ---------------------------------------------------------------------------

def make_qc_plot(
    item: Dict[str, Any],
    med: Dict[str, Tuple[float, float, float]],
    st: Dict[str, Any],
    tc_v2: float,
    period: Optional[float],
) -> Tuple[Optional[Path], Optional[float]]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    out_dir = Path(item["out_dir"])
    pfx = item["prefix_name"]
    mfiles = out_dir / "modelfiles"
    pretty_fp = mfiles / f"{pfx}.mcmc.prettymodel.transit_000.planet_00.txt"
    resid_fp = mfiles / f"{pfx}.mcmc.residuals.transit_000.txt"
    clean_fp = Path(item["clean_path"])
    if not (pretty_fp.exists() and resid_fp.exists() and clean_fp.exists()):
        return None, None

    lc = np.loadtxt(clean_fp, comments="#")
    pm = np.loadtxt(pretty_fp)
    rs = np.loadtxt(resid_fp)

    bjd, flux, err = lc[:, 0], lc[:, 1], lc[:, 2]
    pm_t = pm[:, 0]
    if period and period > 0:
        pm_t_mid = 0.5 * (pm_t[0] + pm_t[-1])
        pm_t = pm_t + round((tc_v2 - pm_t_mid) / period) * period

    mask_pm = (pm_t >= bjd.min() - 0.01) & (pm_t <= bjd.max() + 0.01)
    f0 = med.get("f0_0", (1.0, 0.0, 0.0))[0]
    pm_flux = (pm[mask_pm, 1] + 1.0) * f0
    pm_x = (pm_t[mask_pm] - tc_v2) * 24.0
    x_hr = (bjd - tc_v2) * 24.0
    oc_ppt = rs[:, 1] * 1000.0
    rms_ppt = float(np.std(oc_ppt))

    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(7.2, 5.2), sharex=True,
        gridspec_kw={"height_ratios": [3, 1.2], "hspace": 0.06},
    )
    ax1.errorbar(x_hr, flux, yerr=err, fmt="o", ms=2.5, elinewidth=0.7, color="#374151", alpha=0.65, label="Data")
    ax1.plot(pm_x, pm_flux, color="#dc2626", lw=1.6, label="EXOFASTv2 best fit")
    ax1.axvline(0.0, color="#dc2626", ls="--", lw=0.9, alpha=0.7, label=f"Tc = {tc_v2:.5f}")
    ax1.set_ylabel("Normalized Flux")
    ax1.legend(loc="lower right", fontsize=8, framealpha=0.9)

    p_val = med.get("p_0", (0.0, 0.0, 0.0))[0]
    b_val = med.get("b_0", (0.0, 0.0, 0.0))[0]
    rz = st["max_rz"] if st["max_rz"] is not None else -1.0
    tz = st["min_tz"] if st["min_tz"] is not None else -1.0
    ax1.set_title(
        f"{item['id']} [{item['band']}] | Rz={rz:.4f} Tz={tz:.0f} | Rp/R*={p_val:.4f} b={b_val:.2f}",
        fontsize=9.5,
    )

    ax2.errorbar(x_hr, oc_ppt, yerr=rs[:, 2] * 1000.0, fmt="o", ms=2.2, elinewidth=0.6, color="#374151", alpha=0.65)
    ax2.axhline(0.0, color="#dc2626", ls="--", lw=1.0)
    ax2.set_ylabel("O - C (ppt)")
    ax2.set_xlabel(f"Time - Tc ({tc_v2:.5f} BJD_TDB) [hours]")
    ax2.text(
        0.015, 0.82, f"RMS = {rms_ppt:.2f} ppt", transform=ax2.transAxes, fontsize=8,
        bbox=dict(boxstyle="round,pad=0.2", facecolor="white", alpha=0.85, edgecolor="#d1d5db"),
    )

    out_png = out_dir / f"{pfx}.qc_plot.png"
    fig.savefig(out_png, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return out_png, rms_ppt


# ---------------------------------------------------------------------------
# Subcommands
# ---------------------------------------------------------------------------

def _parse_gdl_version(version_output: str) -> Optional[Tuple[int, int]]:
    m = re.search(r"(\d+)\.(\d+)", version_output)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def cmd_check(args: argparse.Namespace) -> None:
    cfg = load_config(args.config)
    runtime = detect_runtime(args.runtime or cfg.get("runtime") or "auto")
    exofast_dir = resolve_exofast_dir(args.exofast_dir, cfg)
    wsl_distro = args.wsl_distro or cfg.get("wsl_distro")
    extra_libs = cfg.get("extra_lib_dirs") or []

    print(f"OS             : {sys.platform}")
    print(f"Python         : {sys.version.split()[0]}")
    print(f"Runtime        : {runtime}")
    print(f"EXOFASTv2 dir  : {exofast_dir or '(NOT SET)'}")

    ok = True
    if not exofast_dir:
        print("[FAIL] EXOFASTv2 directory not configured. Pass --exofast-dir or set EXOFAST_PATH.")
        ok = False
    else:
        # Upstream exofastv2.pro refuses to run if EXOFAST_PATH does not contain 'EXOFASTv2'
        if "EXOFASTv2" not in exofast_dir:
            print(
                f"[FAIL] EXOFASTv2 path must contain the literal substring 'EXOFASTv2' "
                f"(required by upstream exofastv2.pro): {exofast_dir}"
            )
            ok = False
        if not is_posix_abs(exofast_dir):
            ef_p = Path(exofast_dir)
            if not ef_p.is_dir():
                print(f"[FAIL] EXOFASTv2 directory not found locally: {exofast_dir}")
                ok = False
            elif not (ef_p / "exofastv2.pro").is_file():
                print(f"[FAIL] 'exofastv2.pro' not found inside: {exofast_dir}")
                ok = False

    if runtime == "wsl-gdl":
        wsl_bin = shutil.which("wsl")
        if not wsl_bin:
            print("[FAIL] 'wsl' executable not found in PATH.")
            ok = False
        else:
            base_wsl = ["wsl"] + (["-d", wsl_distro] if wsl_distro else [])
            p = subprocess.run(
                base_wsl + ["bash", "-lc", "which gdl && gdl --version"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            if p.returncode == 0:
                ver_txt = (p.stdout + "\n" + p.stderr).strip()
                print(f"[OK]   WSL GDL detected:\n{ver_txt}")
                ver = _parse_gdl_version(ver_txt)
                if ver and ver < (1, 1):
                    print(f"[FAIL] GDL {ver[0]}.{ver[1]} detected; GDL >= 1.1 is required for native SAVE support.")
                    ok = False
            else:
                print(f"[FAIL] GDL not found inside WSL:\n{p.stderr.strip()}")
                ok = False

            if exofast_dir:
                wsl_ef = format_path_for_runtime(exofast_dir, "wsl-gdl")
                if subprocess.run(base_wsl + ["test", "-f", f"{wsl_ef}/exofastv2.pro"]).returncode == 0:
                    print(f"[OK]   WSL can access exofastv2.pro at {wsl_ef}")
                else:
                    print(
                        f"[FAIL] WSL cannot find '{wsl_ef}/exofastv2.pro'. If this is an external drive "
                        f"(e.g. E:), mount it in WSL first: sudo mount -t drvfs E: /mnt/e"
                    )
                    ok = False

            lib_checks = ["/usr/share/gnudatalanguage/astrolib", "/usr/share/gnudatalanguage/coyote"] + [
                format_path_for_runtime(x, "wsl-gdl") for x in extra_libs
            ]
            found_libs = [
                d for d in lib_checks
                if subprocess.run(base_wsl + ["test", "-d", d]).returncode == 0
            ]
            if found_libs:
                print(f"[OK]   WSL IDL libraries found: {', '.join(found_libs)}")
            else:
                print("[WARN] Neither astrolib nor coyote found in standard paths or extra_lib_dirs.")

    elif runtime == "gdl":
        gdl_bin = shutil.which("gdl")
        if gdl_bin:
            p = subprocess.run([gdl_bin, "--version"], capture_output=True, text=True)
            ver_txt = (p.stdout or p.stderr).strip()
            first_ln = ver_txt.splitlines()[0] if ver_txt else ""
            print(f"[OK]   GDL detected at {gdl_bin}: {first_ln}")
            ver = _parse_gdl_version(ver_txt)
            if ver and ver < (1, 1):
                print(f"[FAIL] GDL {ver[0]}.{ver[1]} detected; GDL >= 1.1 is required for native SAVE support.")
                ok = False
        else:
            print("[FAIL] 'gdl' not found in PATH.")
            ok = False
        if exofast_dir and is_posix_abs(exofast_dir):
            ef_p = Path(exofast_dir).expanduser()
            if not (ef_p / "exofastv2.pro").is_file():
                print(f"[FAIL] 'exofastv2.pro' not found inside: {ef_p}")
                ok = False
        lib_checks = [Path("/usr/share/gnudatalanguage/astrolib"), Path("/usr/share/gnudatalanguage/coyote")] + [
            Path(x).expanduser() for x in extra_libs
        ]
        found_libs = [str(d) for d in lib_checks if d.is_dir()]
        if found_libs:
            print(f"[OK]   IDL libraries found: {', '.join(found_libs)}")
        else:
            print("[WARN] Neither astrolib nor coyote found in standard paths or extra_lib_dirs.")

    elif runtime == "idl":
        idl_bin = shutil.which("idl")
        if idl_bin:
            print(f"[OK]   IDL detected at {idl_bin}")
        else:
            print("[FAIL] 'idl' not found in PATH.")
            ok = False

    if ok:
        print("\nEnvironment looks ready!")
    else:
        sys.exit(1)


def _warn_period_mismatch(period: Optional[float], prior_path: Path) -> None:
    if not period or period <= 0:
        return
    pinfo = parse_prior_info(prior_path)
    prior_p = pinfo.get("period_days")
    if prior_p and prior_p > 0:
        rel_diff = abs(period - prior_p) / prior_p
        if rel_diff > 1e-3:
            print(
                f"[WARN] --period ({period:.8f} d) differs from prior file period "
                f"({prior_p:.8f} d, diff={rel_diff * 100:.2f}%). "
                "Mismatched periods can shift recentered Tc by N * delta_P!"
            )


def cmd_prepare(args: argparse.Namespace) -> None:
    cfg = load_config(args.config)
    data_dir = Path(require_setting(args.data_dir, cfg, "data_dir", "--data-dir")).resolve()
    prior_path = Path(require_setting(args.prior, cfg, "prior_file", "--prior")).resolve()
    out_dir = Path(require_setting(args.out_dir, cfg, "out_dir", "--out-dir")).resolve()

    target = args.target or cfg.get("target_name") or "Target"
    period = args.period if args.period is not None else cfg.get("period_days")
    default_band = args.band or cfg.get("default_band") or "TESS"
    default_tel = args.telescope or cfg.get("default_telescope") or "TEL"
    default_source = args.source or cfg.get("default_source") or default_tel
    recursive = False if args.no_recursive else bool(cfg.get("recursive", True))
    glob_pattern = args.glob or cfg.get("glob")
    rules = cfg.get("rules") or []

    if not prior_path.is_file():
        raise FileNotFoundError(f"Prior file not found: {prior_path}")

    _warn_period_mismatch(float(period) if period is not None else None, prior_path)

    out_dir.mkdir(parents=True, exist_ok=True)
    lc_files = discover_light_curves(
        data_dir, recursive=recursive, glob_pattern=glob_pattern, exclude_dir=out_dir
    )
    if not lc_files:
        raise RuntimeError(f"No light curve files found under {data_dir}")

    manifest_items: List[Dict[str, Any]] = []
    used_ids: set[str] = set()
    warned_bands = set()

    for fp in lc_files:
        rel_posix = fp.name if data_dir.is_file() else fp.relative_to(data_dir).as_posix()
        band, tel, source = match_metadata(
            fp, rel_posix, rules, default_band, default_tel, default_source
        )
        if band not in VALID_CLARET_BANDS and band not in warned_bands:
            print(
                f"[WARN] Band '{band}' is not in standard Claret limb-darkening list. "
                f"Valid bands: {', '.join(sorted(VALID_CLARET_BANDS))}"
            )
            warned_bands.add(band)

        try:
            rows, header_line, dropped, t_mid, dt_min = clean_and_parse_lc(fp)
        except RuntimeError as exc:
            print(f"[SKIP] {rel_posix}: {exc}")
            continue

        total_seen = len(rows) + dropped
        if total_seen > 0 and (dropped / total_seen) > 0.20:
            print(
                f"[WARN] {rel_posix}: dropped {dropped}/{total_seen} rows "
                f"({100.0 * dropped / total_seen:.1f}%). Verify input format!"
            )

        ymd = jd_to_ymd(t_mid)
        clean_name = f"n{ymd}.{band}.{tel}.dat"

        base_id = sanitize_id(rel_posix)
        transit_id = base_id
        suffix = 2
        while transit_id in used_ids:
            transit_id = f"{base_id}_{suffix}"
            suffix += 1
        used_ids.add(transit_id)

        transit_out_dir = out_dir / "runs" / transit_id
        transit_out_dir.mkdir(parents=True, exist_ok=True)
        clean_fp = transit_out_dir / clean_name

        out_lines = [header_line] + [" ".join(f"{v:.8f}" for v in row) for row in rows]
        clean_fp.write_text("\n".join(out_lines) + "\n", encoding="utf-8", newline="\n")

        manifest_items.append({
            "id": transit_id,
            "target": target,
            "source": source,
            "band": band,
            "tel": tel,
            "orig_path": str(fp),
            "clean_file": clean_name,
            "clean_path": str(clean_fp),
            "prior_path": str(prior_path),
            "out_dir": str(transit_out_dir),
            "prefix_name": target,
            "n_pts": len(rows),
            "dropped_rows": dropped,
            "t_mid": round(t_mid, 6),
            "dt_min": round(dt_min, 2),
        })

    if not manifest_items:
        raise RuntimeError(f"No valid light curve files could be parsed under {data_dir}")

    manifest_doc = {
        "target_name": target,
        "period_days": float(period) if period is not None else None,
        "data_dir": str(data_dir),
        "prior_file": str(prior_path),
        "out_dir": str(out_dir),
        "created_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "items": manifest_items,
    }
    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest_doc, indent=2, ensure_ascii=False), encoding="utf-8")

    cleaned_cnt = sum(1 for m in manifest_items if m["dropped_rows"] > 0)
    print(f"Prepared {len(manifest_items)} transits for '{target}'.")
    print(f"Cleaned invalid/blank rows in {cleaned_cnt} files (originals untouched).")
    print(f"Manifest written to: {manifest_path}")


def load_manifest_doc(out_dir: Path) -> Dict[str, Any]:
    mp = out_dir / "manifest.json"
    if not mp.exists():
        raise FileNotFoundError(f"Manifest not found at {mp}. Run 'prepare' first.")
    return json.loads(mp.read_text(encoding="utf-8"))


def cmd_run(args: argparse.Namespace) -> None:
    cfg = load_config(args.config)
    out_dir = Path(require_setting(args.out_dir, cfg, "out_dir", "--out-dir")).resolve()
    manifest_doc = load_manifest_doc(out_dir)
    items: List[Dict[str, Any]] = manifest_doc["items"]

    runtime = detect_runtime(args.runtime or cfg.get("runtime") or "auto")
    exofast_dir = resolve_exofast_dir(args.exofast_dir, cfg)
    if not exofast_dir:
        raise SystemExit(
            "Error: EXOFASTv2 directory not set. Pass --exofast-dir, set 'exofast_dir' in config.yaml, or set $EXOFAST_PATH."
        )

    fit_cfg = dict(cfg.get("fit") or {})
    if args.eccentric:
        fit_cfg["circular"] = False
        fit_cfg.setdefault("novcve", True)
    elif args.circular:
        fit_cfg["circular"] = True
        fit_cfg["novcve"] = False
    if args.use_mist:
        fit_cfg["nomist"] = False
    elif args.nomist:
        fit_cfg["nomist"] = True
    if args.use_chen:
        fit_cfg["chen"] = True
    elif args.no_chen:
        fit_cfg["chen"] = False
    if args.no_mass_guard:
        fit_cfg["negligible_mass_guard"] = False
    if args.ecc_prior:
        fit_cfg["ecc_prior"] = args.ecc_prior
    if args.omega_prior:
        fit_cfg["omega_prior"] = args.omega_prior
    if args.maxsteps is not None:
        fit_cfg["maxsteps"] = args.maxsteps
    if args.nthin is not None:
        fit_cfg["nthin"] = args.nthin
    if args.ntemps is not None:
        fit_cfg["ntemps"] = args.ntemps
    if args.maxtime is not None:
        fit_cfg["maxtime"] = args.maxtime
    if args.nthreads is not None:
        fit_cfg["nthreads"] = args.nthreads
    if args.exptime is not None:
        fit_cfg["exptime"] = args.exptime
    if args.ninterp is not None:
        fit_cfg["ninterp"] = args.ninterp
    if cfg.get("extra_lib_dirs"):
        fit_cfg["extra_lib_dirs"] = cfg["extra_lib_dirs"]

    # Warn on eccentric/circular prior mismatches
    is_circular = bool(fit_cfg.get("circular", True))
    prior_info = parse_prior_info(Path(manifest_doc.get("prior_file", "")))
    if not is_circular:
        has_e = bool(fit_cfg.get("ecc_prior")) or prior_info["has_ecc"]
        has_w = bool(fit_cfg.get("omega_prior")) or prior_info["has_omega"]
        if not (has_e and has_w):
            print(
                "[WARN] Running in eccentric mode (--eccentric) without both e and omega priors. "
                "A single transit cannot constrain eccentricity alone; consider --ecc-prior and --omega-prior."
            )
    else:
        if fit_cfg.get("ecc_prior") or fit_cfg.get("omega_prior"):
            print(
                "[WARN] ecc_prior/omega_prior provided while circular=True; "
                "they are ignored unless --eccentric (circular: false) is set."
            )

    if args.filter:
        items = [
            m for m in items
            if args.filter.lower() in m["id"].lower() or args.filter.lower() in m["source"].lower()
        ]

    if args.force:
        todo = list(items)
    else:
        todo = []
        for m in items:
            sig = compute_run_signature(m, fit_cfg)
            if not is_already_converged(m, expected_sig=sig):
                todo.append(m)

    batch_size = args.batch_size if args.batch_size is not None else cfg.get("batch_size")
    if batch_size and int(batch_size) > 0:
        todo = todo[: int(batch_size)]

    workers = args.workers if args.workers is not None else int(cfg.get("workers") or 4)
    retries = args.retries if args.retries is not None else int(cfg.get("retries") or 2)
    timeout_s = args.timeout if args.timeout is not None else cfg.get("timeout")
    wsl_distro = args.wsl_distro or cfg.get("wsl_distro")

    print(
        f"Runtime={runtime} | Workers={workers} | Total={len(items)} | "
        f"Queued this batch={len(todo)} | Circular={is_circular} "
        f"NoMIST={fit_cfg.get('nomist', True)} Chen={fit_cfg.get('chen', False)}"
    )
    if not todo:
        print("All selected transits are already converged for the current settings! Use --force to re-run.")
        return

    done_cnt = 0
    conv_cnt = 0
    unconv_cnt = 0
    failed_cnt = 0
    t_start = time.time()

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {
            ex.submit(
                run_one_transit, it, runtime, exofast_dir, fit_cfg, retries, wsl_distro, timeout_s
            ): it
            for it in todo
        }
        for fut in concurrent.futures.as_completed(futs):
            it = futs[fut]
            done_cnt += 1
            try:
                res = fut.result()
            except Exception as exc:
                failed_cnt += 1
                print(f"[{done_cnt}/{len(todo)}] {it['id']} -> FAILED (worker exception: {exc})", flush=True)
                continue

            if res["status"] == "converged":
                conv_cnt += 1
            elif res["status"] == "unconverged":
                unconv_cnt += 1
            else:
                failed_cnt += 1

            elapsed_m = (time.time() - t_start) / 60.0
            eta_m = (elapsed_m / done_cnt) * (len(todo) - done_cnt)
            line = (
                f"[{done_cnt}/{len(todo)} | {elapsed_m:.1f}m elapsed | ETA ~{eta_m:.1f}m] "
                f"{res['id']} -> {res['status'].upper()} rc={res['rc']} "
                f"Rz={res['rz']} Tz={res['tz']} ({res['wall_s']}s, try={res['attempts']})"
            )
            if res["status"] == "failed" and res.get("error"):
                line += f"\n    reason: {res['error']}\n    log   : {res['stdout_log']}"
            print(line, flush=True)

    print(
        f"\nBatch finished: {conv_cnt} converged, {unconv_cnt} unconverged, "
        f"{failed_cnt} failed (of {done_cnt})."
    )
    if failed_cnt > 0:
        sys.exit(1)


def cmd_qc(args: argparse.Namespace) -> None:
    cfg = load_config(args.config)
    out_dir = Path(require_setting(args.out_dir, cfg, "out_dir", "--out-dir")).resolve()
    manifest_doc = load_manifest_doc(out_dir)
    period = args.period if args.period is not None else manifest_doc.get("period_days")
    qc_cfg = cfg.get("qc") or {}
    p_range = qc_cfg.get("p_range")
    b_max = qc_cfg.get("b_max", 0.90)

    rows = []
    flagged = []
    for item in manifest_doc["items"]:
        run_dir = Path(item["out_dir"])
        pfx = item["prefix_name"]
        st = parse_log_status(run_dir / f"{pfx}.log")
        med = read_median_csv(run_dir / f"{pfx}.median.csv")
        tr = read_transits_csv(run_dir / f"{pfx}.transits.csv")

        if not st["exists"] or not med or not tr or "tc_0" not in med or "tco_0" not in med:
            reason = "MISSING_OUTPUT" if not med else "MISSING_TC_IN_MEDIAN"
            flagged.append((item["id"], reason))
            rows.append({
                "id": item["id"],
                "source": item["source"],
                "band": item["band"],
                "converged": False,
                "flags": reason,
            })
            continue

        tc_raw, tc_up, tc_lo = med["tc_0"]
        tco_raw, tco_up, tco_lo = med["tco_0"]
        tc_val, n_shift = recenter_to_data(tc_raw, item["t_mid"], period)
        tco_val, _ = recenter_to_data(tco_raw, item["t_mid"], period)

        _, rms_ppt = (None, None)
        plot_err = None
        if not args.no_plots:
            try:
                _, rms_ppt = make_qc_plot(item, med, st, tc_val, period)
            except Exception as exc:
                plot_err = f"PLOT_ERROR({exc})"

        flags = []
        if not st["converged"]:
            flags.append(f"UNCONVERGED(Rz={st['max_rz']},Tz={st['min_tz']})")
        if st["bad_chains"] > 0:
            flags.append(f"BAD_CHAINS({st['bad_chains']})")
        if abs(tc_val - item["t_mid"]) > 0.25:
            flags.append(f"EPOCH_OFF({tc_val - item['t_mid']:.3f}d)")
        if abs(tc_val - tr["tt"]) > 0.001:
            flags.append(f"TC_TT_DIFF({(tc_val - tr['tt']) * 1440:.2f}m)")
        if plot_err:
            flags.append(plot_err)

        p_val = med.get("p_0", (0.0, 0.0, 0.0))[0]
        b_val = med.get("b_0", (0.0, 0.0, 0.0))[0]
        if p_range and len(p_range) == 2 and not (p_range[0] <= p_val <= p_range[1]):
            flags.append(f"OUTLIER_P(p={p_val:.4f})")
        if b_max is not None and b_val > float(b_max):
            flags.append(f"HIGH_B(b={b_val:.2f})")

        if flags:
            flagged.append((item["id"], "; ".join(flags)))

        rows.append({
            "id": item["id"],
            "source": item["source"],
            "band": item["band"],
            "converged": st["converged"],
            "rz": st["max_rz"],
            "tz": st["min_tz"],
            "elapsed_min": st["elapsed_min"],
            "bad_chains": st["bad_chains"],
            "tc": tc_val,
            "tc_up": tc_up,
            "tc_lo": tc_lo,
            "tco": tco_val,
            "tco_up": tco_up,
            "tco_lo": tco_lo,
            "n_shift": n_shift,
            "p": p_val,
            "b": b_val,
            "rms_ppt": round(rms_ppt, 3) if rms_ppt is not None else "",
            "flags": "; ".join(flags),
        })

    qc_csv = out_dir / "qc_summary.csv"
    fieldnames = [
        "id", "source", "band", "converged", "rz", "tz", "elapsed_min", "bad_chains",
        "tc", "tc_up", "tc_lo", "tco", "tco_up", "tco_lo", "n_shift",
        "p", "b", "rms_ppt", "flags",
    ]
    with qc_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fieldnames})

    conv_total = sum(1 for r in rows if r.get("converged"))
    print(f"QC Summary: {conv_total}/{len(rows)} converged, {len(flagged)} flagged -> {qc_csv}")
    for fid, fmsg in flagged:
        print(f"  FLAG: {fid} -> {fmsg}")


def cmd_export(args: argparse.Namespace) -> None:
    cfg = load_config(args.config)
    out_dir = Path(require_setting(args.out_dir, cfg, "out_dir", "--out-dir")).resolve()
    manifest_doc = load_manifest_doc(out_dir)
    target = manifest_doc.get("target_name", "Target")
    period = args.period if args.period is not None else manifest_doc.get("period_days")

    prior_file = manifest_doc.get("prior_file")
    if prior_file:
        _warn_period_mismatch(float(period) if period is not None else None, Path(prior_file))

    out_rows = []
    skipped = 0
    shifted = 0

    for item in manifest_doc["items"]:
        run_dir = Path(item["out_dir"])
        pfx = item["prefix_name"]
        med = read_median_csv(run_dir / f"{pfx}.median.csv")
        st = parse_log_status(run_dir / f"{pfx}.log")
        if not med or "tc_0" not in med or "tco_0" not in med:
            skipped += 1
            continue
        if not args.include_unconverged and not st["converged"]:
            skipped += 1
            continue

        tc_raw, tc_up, tc_lo = med["tc_0"]
        tco_raw, tco_up, tco_lo = med["tco_0"]
        tc_val, n_sh = recenter_to_data(tc_raw, item["t_mid"], period)
        tco_val, _ = recenter_to_data(tco_raw, item["t_mid"], period)
        if n_sh != 0:
            shifted += 1

        out_rows.append({
            "transit_id": item["id"],
            "source": item["source"],
            "band": item["band"],
            "converged": st["converged"],
            "tc": tc_val,
            "tc_err_up": tc_up,
            "tc_err_lo": tc_lo,
            "tco": tco_val,
            "tco_err_up": tco_up,
            "tco_err_lo": tco_lo,
        })

    out_rows.sort(key=lambda r: r["tc"])

    tsv_fp = out_dir / f"{target}_midtransit_times.txt"
    csv_fp = out_dir / f"{target}_midtransit_times.csv"
    cols = [
        "transit_id", "source", "band", "converged",
        "tc", "tc_err_up", "tc_err_lo", "tco", "tco_err_up", "tco_err_lo",
    ]

    tsv_lines = ["\t".join(cols)]
    for r in out_rows:
        tsv_lines.append(
            f"{r['transit_id']}\t{r['source']}\t{r['band']}\t{r['converged']}\t"
            f"{r['tc']:.8f}\t{r['tc_err_up']:.8f}\t{r['tc_err_lo']:.8f}\t"
            f"{r['tco']:.8f}\t{r['tco_err_up']:.8f}\t{r['tco_err_lo']:.8f}"
        )
    tsv_fp.write_text("\n".join(tsv_lines) + "\n", encoding="utf-8", newline="\n")

    with csv_fp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in out_rows:
            w.writerow({
                **r,
                "tc": f"{r['tc']:.8f}",
                "tc_err_up": f"{r['tc_err_up']:.8f}",
                "tc_err_lo": f"{r['tc_err_lo']:.8f}",
                "tco": f"{r['tco']:.8f}",
                "tco_err_up": f"{r['tco_err_up']:.8f}",
                "tco_err_lo": f"{r['tco_err_lo']:.8f}",
            })

    print(
        f"Exported {len(out_rows)} transits (skipped={skipped}, recentered={shifted}):\n"
        f"  TSV: {tsv_fp}\n"
        f"  CSV: {csv_fp}"
    )


# ---------------------------------------------------------------------------
# CLI parser
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="batch_exofastv2.py",
        description="Portable batch single-transit light-curve modeling with EXOFASTv2 (WSL+GDL, Linux/macOS GDL, or IDL).",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    # check
    sp_chk = sub.add_parser("check", help="Verify GDL/IDL runtime and EXOFASTv2 path.")
    sp_chk.add_argument("--config", help="Optional YAML config file.")
    sp_chk.add_argument("--runtime", choices=["auto", "wsl-gdl", "gdl", "idl"], help="Execution engine.")
    sp_chk.add_argument("--exofast-dir", help="Path to upstream EXOFASTv2 clone.")
    sp_chk.add_argument("--wsl-distro", help="Optional WSL distro name (e.g. Ubuntu).")
    sp_chk.set_defaults(func=cmd_check)

    # prepare
    sp_prep = sub.add_parser("prepare", help="Discover, clean, rename, and register input light curves.")
    sp_prep.add_argument("--config", help="Optional YAML config file.")
    sp_prep.add_argument("--data-dir", help="Input folder (or single file) containing raw light curves.")
    sp_prep.add_argument("--prior", help="Path to EXOFASTv2 .priors file.")
    sp_prep.add_argument("--out-dir", help="Output directory (original data is never modified).")
    sp_prep.add_argument("--target", help="Target label used as output file prefix (e.g. WASP-12b).")
    sp_prep.add_argument("--period", type=float, help="Orbital period in days (for recentering & QC).")
    sp_prep.add_argument("--band", help="Default filter name if not encoded in filename (default: TESS).")
    sp_prep.add_argument("--telescope", help="Default telescope tag if not encoded in filename (default: TEL).")
    sp_prep.add_argument("--source", help="Default source label for summary tables.")
    sp_prep.add_argument("--glob", help="Optional glob pattern inside --data-dir (e.g. '**/*.dat').")
    sp_prep.add_argument("--no-recursive", action="store_true", help="Scan only top level of --data-dir.")
    sp_prep.set_defaults(func=cmd_prepare)

    # run
    sp_run = sub.add_parser("run", help="Run EXOFASTv2 fits in parallel batches (auto-resumes converged fits).")
    sp_run.add_argument("--config", help="Optional YAML config file.")
    sp_run.add_argument("--out-dir", help="Output directory created by 'prepare'.")
    sp_run.add_argument("--exofast-dir", help="Path to upstream EXOFASTv2 clone (or set $EXOFAST_PATH).")
    sp_run.add_argument("--runtime", choices=["auto", "wsl-gdl", "gdl", "idl"], help="Execution engine.")
    sp_run.add_argument("--wsl-distro", help="Optional WSL distro name.")
    sp_run.add_argument("--workers", type=int, help="Number of transits to fit in parallel (recommended: 2-6).")
    sp_run.add_argument("--batch-size", type=int, help="Max transits to run in this invocation (default: all remaining).")
    sp_run.add_argument("--filter", help="Run only transits whose ID or source contains this substring.")
    sp_run.add_argument("--retries", type=int, help="Automatic retries on GDL subscript crash (default: 2).")
    sp_run.add_argument("--timeout", type=float, help="Hard per-transit process timeout in seconds (default: maxtime + 600).")
    sp_run.add_argument("--force", action="store_true", help="Re-run even if already converged.")

    grp_orb = sp_run.add_mutually_exclusive_group()
    grp_orb.add_argument("--circular", action="store_true", help="Force circular orbit (default).")
    grp_orb.add_argument("--eccentric", action="store_true", help="Fit eccentric orbit (sets novcve=[1B]).")
    sp_run.add_argument("--ecc-prior", type=float, nargs=2, metavar=("VAL", "ERR"), help="Gaussian prior on e.")
    sp_run.add_argument("--omega-prior", type=float, nargs=2, metavar=("VAL", "ERR"), help="Gaussian prior on omegadeg.")

    grp_mist = sp_run.add_mutually_exclusive_group()
    grp_mist.add_argument("--nomist", action="store_true", help="Disable MIST stellar tracks (default).")
    grp_mist.add_argument("--use-mist", action="store_true", help="Enable MIST stellar tracks.")

    grp_chen = sp_run.add_mutually_exclusive_group()
    grp_chen.add_argument("--no-chen", action="store_true", help="Disable Chen & Kipping M-R relation (default).")
    grp_chen.add_argument("--use-chen", action="store_true", help="Enable Chen & Kipping M-R relation.")
    sp_run.add_argument("--no-mass-guard", action="store_true", help="Do not auto-fix mpsun=1e-6 when chen=0 and no mass prior exists.")

    sp_run.add_argument("--maxsteps", type=int, help="EXOFASTv2 maxsteps (default: 5000).")
    sp_run.add_argument("--nthin", type=int, help="EXOFASTv2 nthin (default: 5).")
    sp_run.add_argument("--ntemps", type=int, help="EXOFASTv2 ntemps (default: 1).")
    sp_run.add_argument("--maxtime", type=float, help="Max MCMC wall time per transit in seconds (default: 900).")
    sp_run.add_argument("--nthreads", type=int, help="Threads per fit (commercial IDL only; default: 1).")
    sp_run.add_argument("--exptime", type=float, help="Exposure time in minutes for long-cadence data.")
    sp_run.add_argument("--ninterp", type=int, help="Supersampling steps for long-cadence integration.")
    sp_run.set_defaults(func=cmd_run)

    # qc
    sp_qc = sub.add_parser("qc", help="Compute convergence/RMS quality control table and diagnostic plots.")
    sp_qc.add_argument("--config", help="Optional YAML config file.")
    sp_qc.add_argument("--out-dir", help="Output directory created by 'prepare'.")
    sp_qc.add_argument("--period", type=float, help="Override orbital period in days for recentering.")
    sp_qc.add_argument("--no-plots", action="store_true", help="Skip generating PNG QC plots.")
    sp_qc.set_defaults(func=cmd_qc)

    # export
    sp_exp = sub.add_parser("export", help="Export chronological mid-transit time table (tc & tco).")
    sp_exp.add_argument("--config", help="Optional YAML config file.")
    sp_exp.add_argument("--out-dir", help="Output directory created by 'prepare'.")
    sp_exp.add_argument("--period", type=float, help="Override orbital period in days for recentering.")
    sp_exp.add_argument("--include-unconverged", action="store_true", help="Include unconverged fits in export table.")
    sp_exp.set_defaults(func=cmd_export)

    return p


def main(argv: Optional[List[str]] = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
