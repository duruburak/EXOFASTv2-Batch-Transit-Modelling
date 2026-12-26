import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock
import sys

REPO_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_DIR))

import batch_exofastv2 as mod  # noqa: E402


class TestBatchExofastv2(unittest.TestCase):
    # ---- Path & formatting tests (P0-5, P1-10, P1-15) ----

    def test_win_to_wsl_path_and_unc(self):
        self.assertEqual(mod.win_to_wsl_path("/home/alice/EXOFASTv2"), "/home/alice/EXOFASTv2")
        self.assertEqual(mod.win_to_wsl_path("~/EXOFASTv2"), "~/EXOFASTv2")
        self.assertEqual(
            mod.win_to_wsl_path(r"\\wsl$\Ubuntu\home\alice\EXOFASTv2"),
            "/home/alice/EXOFASTv2",
        )
        self.assertEqual(
            mod.win_to_wsl_path(r"\\wsl.localhost\Ubuntu\home\alice\EXOFASTv2"),
            "/home/alice/EXOFASTv2",
        )
        with self.assertRaises(ValueError):
            mod.win_to_wsl_path(r"\\fileserver\share\EXOFASTv2")
        if Path("E:/").drive:
            self.assertEqual(
                mod.win_to_wsl_path(r"E:\Tools\EXOFASTv2"),
                "/mnt/e/Tools/EXOFASTv2",
            )

    def test_idl_double_scientific_notation(self):
        self.assertEqual(mod.idl_double(5e-5), "5d-05")
        self.assertEqual(mod.idl_double(0.0051), "0.0051d0")
        self.assertEqual(mod.idl_double(900), "900.0d0")
        self.assertNotIn("e", mod.idl_double(1.23e-7).lower())

    def test_build_engine_script_gdl_vs_idl_and_small_priors(self):
        item = {
            "id": "lc1",
            "clean_path": "/tmp/n20230225.TESS.TESS.dat",
            "prior_path": "/tmp/sample.priors",
            "out_dir": "/tmp/out/runs/lc1",
            "prefix_name": "Testb",
        }
        gdl_script = mod.build_engine_script(
            item, "gdl", "/opt/EXOFASTv2", {"circular": True, "nomist": True, "chen": False}
        )
        self.assertIn("gdl_shims.pro", gdl_script)
        self.assertIn("fit_transit_single.pro", gdl_script)
        self.assertIn("circular=[1B]", gdl_script)

        idl_script = mod.build_engine_script(
            item,
            "idl",
            "/opt/EXOFASTv2",
            {
                "circular": False,
                "nomist": False,
                "chen": True,
                "ecc_prior": [5e-5, 1e-5],
                "omega_prior": [270.0, 3.0],
                "nthreads": 4,
            },
        )
        self.assertNotIn("gdl_shims.pro", idl_script)
        self.assertIn("circular=[0B]", idl_script)
        self.assertIn("nomist=[0B]", idl_script)
        self.assertIn("chen=[1B]", idl_script)
        self.assertIn("ecc_prior=[5d-05,1d-05]", idl_script)
        self.assertIn("nthreads=4L", idl_script)

    # ---- Light-curve discovery & cleaning (P1-1, P1-2, P1-3, P1-4, P1-5, P1-6) ----

    def test_clean_and_parse_modal_columns_and_dropped_non_numeric(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "corrupted_first_row.dat"
            # First numeric row has 5 columns (corrupted), remaining 5 rows are valid 3-column data
            p.write_text(
                "BJD_TDB FLUX ERR\n"
                "2459000.4900 1.0000 0.0005 99.0 88.0\n"
                "2459000.5000 0.9900 0.0004\n"
                "BAD_LINE_IN_MIDDLE\n"
                "2459000.5100 0.9950 0.0004\n"
                "2459000.5200 1.0001 0.0005\n"
                "2459000.5300 0.9999 0.0005\n"
                "2459000.5400 1.0002 0.0005\n",
                encoding="utf-8",
            )
            rows, hdr, dropped, t_mid, _ = mod.clean_and_parse_lc(p)
            self.assertEqual(len(rows), 5)
            # 1 mismatched-column row + 1 non-numeric row after data started
            self.assertEqual(dropped, 2)
            self.assertEqual(hdr, "#BJD_TDB FLUX ERR")
            self.assertAlmostEqual(t_mid, 2459000.52, places=6)

    def test_clean_and_parse_indexed_and_hints(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "tess_dirty.txt"
            p.write_text(
                "idx time flux err\n"
                "0 2459000.5100 1.0001 0.0005\n"
                "1 2459000.5000 0.9900 0.0004\n"
                "2 2459000.5050 nan 0.0004\n"
                "3 2459000.5060 1.0000 0.0\n"
                "4 2459000.5070\n",
                encoding="utf-8",
            )
            rows, hdr, dropped, t_mid, dt_min = mod.clean_and_parse_lc(p)
            self.assertEqual(len(rows), 2)
            self.assertEqual(dropped, 3)
            self.assertEqual(hdr, "#BJD_TDB FLUX ERR")
            self.assertLess(rows[0][0], rows[1][0])
            self.assertAlmostEqual(t_mid, 2459000.505, places=6)
            self.assertAlmostEqual(dt_min, 14.4, places=2)

            # BTJD hint (not silently converted)
            p_btjd = Path(tmp) / "btjd.dat"
            p_btjd.write_text("1500.5 1.0000 0.0005\n1500.6 0.9900 0.0005\n", encoding="utf-8")
            with self.assertRaises(RuntimeError) as ctx:
                mod.clean_and_parse_lc(p_btjd)
            self.assertIn("BTJD", str(ctx.exception))

            # CSV hint
            p_csv = Path(tmp) / "comma.txt"
            p_csv.write_text("2459000.5,1.0000,0.0005\n2459000.6,0.9900,0.0005\n", encoding="utf-8")
            with self.assertRaises(RuntimeError) as ctx2:
                mod.clean_and_parse_lc(p_csv)
            self.assertIn("comma-separated", str(ctx2.exception))

    def test_id_collision_out_dir_exclusion_and_obs_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            out_dir = data_dir / "results_inside"  # Nested inside data_dir (P1-2)
            data_dir.mkdir(parents=True)
            lc_content = "2460000.4 1.000 0.0005\n2460000.5 0.990 0.0005\n2460000.6 1.000 0.0005\n"
            for name in ("a.dat", "a.txt", "a_2.dat", "obs_1.dat"):
                (data_dir / name).write_text(lc_content, encoding="utf-8")
            prior = root / "p.priors"
            prior.write_text("logp 0.4771212547 0\n", encoding="utf-8")

            # Run prepare twice; second run must NOT pick up cleaned copies under out_dir
            for _ in range(2):
                mod.main([
                    "prepare",
                    "--data-dir", str(data_dir),
                    "--prior", str(prior),
                    "--out-dir", str(out_dir),
                    "--target", "Testb",
                    "--period", "3.0",
                ])

            manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
            ids = [m["id"] for m in manifest["items"]]
            self.assertEqual(len(ids), 4)
            # All 4 IDs must be strictly unique (P1-1) and obs_1.dat must not be skipped (P1-3)
            self.assertEqual(len(set(ids)), 4)
            self.assertIn("obs_1", ids)

    def test_match_metadata_from_filename_and_rules(self):
        rules = [{"match": "ground_R", "band": "R", "telescope": "Obs1", "source": "GroundR"}]
        b, t, s = mod.match_metadata(
            Path("n20240529.Sloani.DEMONEXT.dat"),
            "Lit/n20240529.Sloani.DEMONEXT.dat",
            rules,
            "TESS",
            "TESS",
            "TESS",
        )
        self.assertEqual((b, t, s), ("Sloani", "DEMONEXT", "DEMONEXT"))

        b2, t2, s2 = mod.match_metadata(
            Path("lc1.dat"), "ground_R/lc1.dat", rules, "TESS", "TESS", "TESS"
        )
        self.assertEqual((b2, t2, s2), ("R", "Obs1", "GroundR"))

    # ---- Log status parsing (P1-7, P1-8, P1-9) ----

    def test_parse_log_status_missing_nan_and_hours(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            # Missing Rz/Tz must NOT be converged (P1-7)
            log1 = d / "a.log"
            log1.write_text(
                "EXOFAST_DEMC: done in 1.50 hours; accepted 20.0%\n"
                "The fit is done and can be interrupted without losing any results\n",
                encoding="utf-8",
            )
            st1 = mod.parse_log_status(log1)
            self.assertFalse(st1["converged"])
            self.assertEqual(st1["elapsed_min"], 90.0)

            # Final NaN must NOT fall back to an earlier good line (P1-8)
            log2 = d / "b.log"
            log2.write_text(
                "EXOFAST_DEMC: 5.0% done; tz = 1500.00 (>1000); GelmanRubin = 1.0050 (<1.01)\n"
                "EXOFAST_DEMC: 10.0% done; tz = NaN (>1000); GelmanRubin = NaN (<1.01)\n"
                "EXOFAST_DEMC: done in 2.00 minutes; accepted 20.0%\n"
                "The fit is done and can be interrupted without losing any results\n",
                encoding="utf-8",
            )
            st2 = mod.parse_log_status(log2)
            self.assertFalse(st2["converged"])
            self.assertIsNone(st2["max_rz"])
            self.assertIsNone(st2["min_tz"])

    # ---- Stale outputs, run signatures, retries & crash reporting (P0-4, P0-6, O-3) ----

    def test_stale_outputs_archived_on_crash_and_no_retry_on_permanent_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "run1"
            run_dir.mkdir()
            clean = run_dir / "n20230225.TESS.TESS.dat"
            clean.write_text("#BJD_TDB FLUX ERR\n2460000.5 0.99 0.001\n", encoding="utf-8")
            prior = Path(tmp) / "p.priors"
            prior.write_text("logp 0.4771212547 0\n", encoding="utf-8")

            # Seed stale converged files from an older run
            (run_dir / "Testb.log").write_text(
                "EXOFAST_DEMC: 5% done; tz = 1400 (>1000); GelmanRubin = 1.005 (<1.01)\n"
                "EXOFAST_DEMC: done in 2.0 minutes; accepted 22.0%\n"
                "The fit is done and can be interrupted\n",
                encoding="utf-8",
            )
            (run_dir / "Testb.median.csv").write_text("tc_0,2460000.5,0.0001,0.0001\n", encoding="utf-8")
            (run_dir / "Testb.transits.csv").write_text("0,0,0,2460000.5,0.0001,0.0001,0.3,0,0,0.01,0,0,0.1,0,0\n", encoding="utf-8")

            item = {
                "id": "lc1",
                "clean_path": str(clean),
                "prior_path": str(prior),
                "out_dir": str(run_dir),
                "prefix_name": "Testb",
                "band": "TESS",
            }
            fake_proc = subprocess.CompletedProcess(
                args=["gdl", "-q"], returncode=1, stdout=b"", stderr=b"% ERROR: bad path\n"
            )
            with mock.patch("subprocess.run", return_value=fake_proc) as mrun:
                res = mod.run_one_transit(item, "gdl", "/opt/EXOFASTv2", {"circular": True}, retries=2)

            # Must NOT report stale convergence (P0-4), must NOT retry permanent error (O-3)
            self.assertEqual(res["status"], "failed")
            self.assertFalse(res["converged"])
            self.assertFalse(res["has_median"])
            self.assertEqual(mrun.call_count, 1)
            self.assertIn("bad path", res["error"])
            self.assertTrue((run_dir / "_prev_run" / "Testb.median.csv").exists())

    def test_signature_invalidation_when_fit_flags_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "run1"
            run_dir.mkdir()
            clean = run_dir / "n20230225.TESS.TESS.dat"
            clean.write_text("#BJD_TDB FLUX ERR\n2460000.5 0.99 0.001\n", encoding="utf-8")
            prior = Path(tmp) / "p.priors"
            prior.write_text("logp 0.4771212547 0\n", encoding="utf-8")
            (run_dir / "Testb.log").write_text(
                "EXOFAST_DEMC: 5% done; tz = 1400 (>1000); GelmanRubin = 1.005 (<1.01)\n"
                "EXOFAST_DEMC: done in 2.0 minutes; accepted 22.0%\n"
                "The fit is done and can be interrupted\n",
                encoding="utf-8",
            )
            (run_dir / "Testb.median.csv").write_text("tc_0,2460000.5,0.0001,0.0001\n", encoding="utf-8")
            (run_dir / "Testb.transits.csv").write_text("0,0,0,2460000.5,0.0001,0.0001,0.3,0,0,0.01,0,0,0.1,0,0\n", encoding="utf-8")

            item = {
                "id": "lc1",
                "clean_path": str(clean),
                "prior_path": str(prior),
                "out_dir": str(run_dir),
                "prefix_name": "Testb",
                "band": "TESS",
            }
            sig_circ = mod.compute_run_signature(item, {"circular": True, "nomist": True})
            (run_dir / "run_meta.json").write_text(json.dumps({"signature": sig_circ}), encoding="utf-8")

            self.assertTrue(mod.is_already_converged(item, expected_sig=sig_circ))
            sig_ecc = mod.compute_run_signature(item, {"circular": False, "nomist": True})
            self.assertFalse(mod.is_already_converged(item, expected_sig=sig_ecc))

    # ---- Recentering, QC resilience (P1-11), empty config sections (P1-12), E2E mock ----

    def test_recenter_to_data(self):
        val, n = mod.recenter_to_data(2459994.501, 2460000.500, 3.0)
        self.assertEqual(n, 2)
        self.assertAlmostEqual(val, 2460000.501, places=6)

    def test_empty_config_sections_and_missing_tc_in_qc(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            out_dir = tmp_path / "results"
            cfg_fp = tmp_path / "empty_sections.yaml"
            cfg_fp.write_text(
                f"data_dir: '{(REPO_DIR / 'examples' / 'sample_transit.dat').as_posix()}'\n"
                f"prior_file: '{(REPO_DIR / 'examples' / 'sample.priors').as_posix()}'\n"
                f"out_dir: '{out_dir.as_posix()}'\n"
                "rules:\n"
                "fit:\n"
                "qc:\n",
                encoding="utf-8",
            )
            mod.main(["prepare", "--config", str(cfg_fp)])
            manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
            run_dir = Path(manifest["items"][0]["out_dir"])
            (run_dir / "Target.log").write_text(
                "EXOFAST_DEMC: 5% done; tz = 1400 (>1000); GelmanRubin = 1.005 (<1.01)\n"
                "EXOFAST_DEMC: done in 2.0 minutes; accepted 22.0%\n"
                "The fit is done and can be interrupted\n",
                encoding="utf-8",
            )
            # Missing tc_0 row must NOT raise KeyError (P1-11)
            (run_dir / "Target.median.csv").write_text("p_0,0.11,0.01,0.01\n", encoding="utf-8")
            (run_dir / "Target.transits.csv").write_text("0,0,0,2460000.5,0.0001,0.0001,0.3,0,0,0.01,0,0,0.1,0,0\n", encoding="utf-8")

            mod.main(["qc", "--config", str(cfg_fp), "--no-plots"])
            qc_txt = (out_dir / "qc_summary.csv").read_text(encoding="utf-8")
            self.assertIn("MISSING_TC_IN_MEDIAN", qc_txt)

    def test_prepare_and_export_end_to_end_mock(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            out_dir = tmp_path / "results"
            mod.main([
                "prepare",
                "--data-dir", str(REPO_DIR / "examples" / "sample_transit.dat"),
                "--prior", str(REPO_DIR / "examples" / "sample.priors"),
                "--out-dir", str(out_dir),
                "--target", "Synthb",
                "--period", "3.0",
                "--band", "TESS",
                "--telescope", "TESS",
            ])
            manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(len(manifest["items"]), 1)
            item = manifest["items"][0]
            self.assertTrue(Path(item["clean_path"]).exists())

            run_dir = Path(item["out_dir"])
            (run_dir / "Synthb.log").write_text(
                "EXOFAST_DEMC: 0.02% done; tz = 0.00 (>1000); GelmanRubin = 10.0000 (<1.01)\n"
                "EXOFAST_DEMC: done in 2.50 minutes; accepted 22.0%\n"
                "The fit is done and can be interrupted without losing any results\n",
                encoding="utf-8",
            )
            (run_dir / "_engine_stdout.log").write_text(
                "EXOFAST_DEMC: 4.50% done; tz = 1350.00 (>1000); GelmanRubin = 1.0075 (<1.01)\n"
                "WARNING: there are 1 bad chains\n",
                encoding="utf-8",
            )
            (run_dir / "Synthb.median.csv").write_text(
                "tc_0,2459997.50012,0.00015,0.00014\n"
                "tco_0,2459997.50002,0.00015,0.00014\n"
                "p_0,0.1105,0.0010,0.0010\n"
                "b_0,0.35,0.05,0.05\n",
                encoding="utf-8",
            )
            (run_dir / "Synthb.transits.csv").write_text(
                "0,0,0,2460000.50012,0.00015,0.00014,0.35,0.05,0.05,0.012,0,0,0.1105,0,0\n",
                encoding="utf-8",
            )

            mod.main(["qc", "--out-dir", str(out_dir), "--no-plots"])
            mod.main(["export", "--out-dir", str(out_dir)])

            qc_txt = (out_dir / "qc_summary.csv").read_text(encoding="utf-8")
            self.assertIn("True,1.0075,1350.0", qc_txt)

            exp_txt = (out_dir / "Synthb_midtransit_times.txt").read_text(encoding="utf-8")
            self.assertIn("2460000.50012000", exp_txt)
            self.assertIn("2460000.50002000", exp_txt)


if __name__ == "__main__":
    unittest.main()
