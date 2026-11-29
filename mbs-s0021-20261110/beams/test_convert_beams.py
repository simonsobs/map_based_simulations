#!/usr/bin/env python3
"""Round trip test for convert_beams_to_mbs.py.

The converter is the only way to regenerate the committed beam tables, and the
per-wafer npz product it reads lives on Tiger3, so this test rebuilds the
inputs from the committed tables instead. Each synthetic npz holds the
normalized amplitude up to the fit lmax, an oscillating artifact floor beyond
it (the thing the converter has to replace), and the unnormalized B(0) of the
channel. Running the converter on those files must return the committed
tables, Gaussian tail included.

This catches the failure that matters for reproducibility: a converter that
writes the raw product instead of the adopted beam still produces 28 readable
tables, so only a comparison against the committed tables reveals it.

Usage: python test_convert_beams.py
"""
import csv
import os
import subprocess
import sys
import tempfile

import numpy as np
from astropy.table import Table

HERE = os.path.dirname(os.path.abspath(__file__))
SUMMARY = os.path.join(HERE, "beam_summary.csv")
CONVERTER = os.path.join(HERE, "convert_beams_to_mbs.py")
PREFIX = "20261104_bessel_ISO_beam_fitting_results_"
RTOL = 1e-3
ARTIFACT_LEVEL = 1e-3


def load_summary():
    with open(SUMMARY) as handle:
        return {row["channel"]: row for row in csv.DictReader(handle)}


def make_npz(path, beam, raw_zero, fwhm, lmax):
    """Synthetic product that must convert back to the committed table."""
    ell = np.arange(beam.size, dtype=float)
    raw = beam.copy()
    beyond = ell > lmax
    # the artifact the real product has beyond the fit: oscillates and floors
    raw[beyond] = ARTIFACT_LEVEL * (1.0 + 0.5 * np.sin(ell[beyond]))
    # converter applies 2 pi / omega and flips the global minus sign
    np.savez(
        path,
        TF_corrected_B_l=-raw * raw_zero,
        TF_corrected_omega_b=2.0 * np.pi,
        TF_corrected_fwhm=float(fwhm),
        lmax=int(lmax),
    )


def main():
    summary = load_summary()
    failures = []
    with tempfile.TemporaryDirectory() as workdir:
        indir = os.path.join(workdir, "npz")
        outdir = os.path.join(workdir, "tables")
        os.makedirs(indir)
        committed = {}
        for channel, row in summary.items():
            telescope, band, ws = channel.split("_")
            table = Table.read(os.path.join(HERE, "beam_%s.tbl" % channel), format="ascii.ipac")
            ell = np.asarray(table["ell"], dtype=float)
            beam = np.asarray(table["B"], dtype=float)
            committed[channel] = (ell, beam)
            make_npz(
                os.path.join(indir, "%s%s_%s_%s.npz" % (PREFIX, telescope, ws, band)),
                beam,
                float(row["raw_B0"]),
                float(row["fwhm_arcmin"]),
                int(row["fit_lmax"]),
            )

        subprocess.run(
            [sys.executable, CONVERTER, "--input-dir", indir, "--output-dir", outdir],
            check=True,
            capture_output=True,
        )

        with open(os.path.join(outdir, "beam_summary.csv")) as handle:
            regenerated = {row["channel"]: row for row in csv.DictReader(handle)}

        for channel, (ell, beam) in sorted(committed.items()):
            path = os.path.join(outdir, "beam_%s.tbl" % channel)
            if not os.path.exists(path):
                failures.append("%s: no table written" % channel)
                continue
            out = Table.read(path, format="ascii.ipac")
            if not np.array_equal(np.asarray(out["ell"], dtype=float), ell):
                failures.append("%s: ell column changed" % channel)
                continue
            regenerated_beam = np.asarray(out["B"], dtype=float)
            if not np.all(np.isfinite(regenerated_beam)) or regenerated_beam.min() < 0:
                failures.append("%s: non finite or negative regenerated beam" % channel)
                continue
            relative = np.max(np.abs(regenerated_beam / beam - 1.0))
            if relative > RTOL:
                failures.append("%s: max relative difference %.2e" % (channel, relative))
            row = regenerated.get(channel)
            if row is None:
                failures.append("%s: missing row in beam_summary.csv" % channel)
                continue
            if "fit_lmax" not in row or int(row["fit_lmax"]) != int(summary[channel]["fit_lmax"]):
                failures.append("%s: missing or wrong fit_lmax in summary" % channel)
            if "tail_from" not in row or int(row["tail_from"]) != int(summary[channel]["fit_lmax"]):
                failures.append("%s: missing or wrong tail_from in summary" % channel)

    if failures:
        print("FAILED")
        for failure in failures:
            print("  " + failure)
        raise SystemExit(1)
    print("round trip OK: %d tables regenerated from synthetic npz inputs" % len(committed))


if __name__ == "__main__":
    main()
