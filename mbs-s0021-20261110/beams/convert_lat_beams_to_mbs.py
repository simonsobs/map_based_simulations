#!/usr/bin/env python3
"""Convert the SO LAT 20260825 instantaneous beam product to mbs IPAC tables.

Source product (NERSC CFS and Tiger3):
  /global/cfs/cdirs/sobs/lat-iso/beams/instantaneous/20260825/profiles_v1r4/data/mainsrc+tube_slot+band

Per tube slot (c1, i1 to i6, o1 to o6) and band there is, for each epoch and
detector split:
  model_window_...txt    columns ell, bl, then 20 profile eigenmodes of the
                         window uncertainty
  model_profile_...txt   columns r (arcsec), profile (normalized at the
                         center), then 20 profile eigenmodes

`bl` is the transform of the radial model (healpy beam2bl convention): its
ell = 0 value is the beam solid angle, verified against the radial profile
(2 pi integral of the profile in arcsec). The mapsims beam table holds the
amplitude beam B(ell), normalized to 1 at ell = 0:

    B(ell) = bl(ell) / bl(0)

Tail. The model window is only physical while it decreases and stays
positive; beyond that the fit artifact makes it turn over and go negative
(around ell 11500 for f090 and 15900 for f150). As for the SAT beams, the
tail is replaced by a Gaussian with the measured core FWHM, matched at lmax:

    B(ell) = B(lmax) * exp(-0.5 (ell (ell + 1) - lmax (lmax + 1)) sigma^2)

with sigma = FWHM / (60 sqrt(8 ln 2)) in radians. lmax is the last ell with a
positive window, so f220 and f280, whose windows stay positive and decreasing
to ell 20000, keep the model window over the whole range.

Epoch. The ISO epoch 1756699200_1767243600 only exists for c1, i1, i3, i4,
i5 and i6 (12 of the 26 array and band combinations). i2, o1 to o5 and o6
only have the later epoch that starts at 1777213800, so those fall back to
it. This mixed scheme is provisional, pending the LAT beams POC answer on
whether the release should use a single epoch for the whole focal plane.

Bands. The default is the four measured bands f090, f150, f220 and f280.
The o6 f030 and f040 windows look anomalous (f030 rises above 1 at small
radii, the f040 window is short) and are excluded until that is resolved;
those two bands keep the nominal Gaussian beams.

Table length. Unlike the SAT product, whose window stops at ell 1999, the LAT
product gives ell 0 to 20000, so the tables keep the full range and the
Gaussian tail actually fills the unphysical part.

Usage (on NERSC, then copy the tables back):
    python convert_lat_beams_to_mbs.py --output-dir /pscratch/sd/z/zonca/lat_beams_mbs21/beams
    python convert_lat_beams_to_mbs.py --compare-epochs comparison.csv
"""
import argparse
import csv
import os

import numpy as np

INPUT_DEFAULT = (
    "/global/cfs/cdirs/sobs/lat-iso/beams/instantaneous/20260825/"
    "profiles_v1r4/data/mainsrc+tube_slot+band"
)
ISO_EPOCH = "1756699200_1767243600"
LATE_EPOCH = "1777213800_200000000000"
ISO_EPOCH_ARRAYS = ("c1", "i1", "i3", "i4", "i5", "i6")
LATE_EPOCH_ARRAYS = ("i2", "o1", "o2", "o3", "o4", "o5", "o6")
DEFAULT_BANDS = ("f090", "f150", "f220", "f280")
NOMINAL_FWHM = {"f030": 7.4, "f040": 5.1, "f090": 2.2, "f150": 1.4,
                "f220": 1.0, "f280": 0.9}


def parse_combo(name):
    """mainsrc+c1+f220 -> (c1, f220)."""
    parts = name.split("+")
    if len(parts) != 3 or parts[0] != "mainsrc":
        raise ValueError("unexpected combo name %r" % name)
    return parts[1], parts[2]


def epoch_for(array):
    if array in ISO_EPOCH_ARRAYS:
        return ISO_EPOCH
    if array in LATE_EPOCH_ARRAYS:
        return LATE_EPOCH
    raise ValueError("unknown LAT array %r" % array)


def load_window(path):
    data = np.loadtxt(path, usecols=(0, 1))
    ell = data[:, 0]
    bl = data[:, 1]
    if not np.array_equal(ell, np.arange(bl.size, dtype=float)):
        raise ValueError("%s: ell column is not 0..N-1" % path)
    if not np.all(np.isfinite(bl)):
        raise ValueError("%s: non finite window" % path)
    if bl[0] <= 0:
        raise ValueError("%s: bl(0) = %r, expected a positive solid angle" % (path, bl[0]))
    # the product stores the window with a global sign in some versions
    beam = bl / bl[0]
    if beam[0] < 0:
        beam = -beam
    return beam


def load_fwhm(path):
    """Core FWHM in arcmin from a radial profile with r in arcsec."""
    data = np.loadtxt(path, usecols=(0, 1))
    r = data[:, 0]
    profile = data[:, 1]
    above = np.where(profile > 0.5)[0]
    if above.size == 0 or above[-1] + 1 >= r.size:
        raise ValueError("%s: no half maximum crossing" % path)
    i = above[-1]
    r_half = np.interp(0.5, [profile[i + 1], profile[i]], [r[i + 1], r[i]])
    return 2.0 * r_half / 60.0


def fit_lmax(beam):
    """Last ell with a positive window: beyond it the fit turns over."""
    negative = np.where(beam <= 0)[0]
    if negative.size:
        return int(negative[0] - 1)
    return int(beam.size - 1)


def gaussian_tail(beam, fwhm_arcmin, lmax):
    """Same tail replacement as the SAT beams: Gaussian matched at lmax."""
    ell = np.arange(beam.size, dtype=float)
    sigma = np.deg2rad(fwhm_arcmin / 60.0 / np.sqrt(8.0 * np.log(2.0)))
    beyond = ell > lmax
    out = beam.copy()
    out[beyond] = beam[lmax] * np.exp(
        -0.5 * (ell[beyond] * (ell[beyond] + 1) - lmax * (lmax + 1)) * sigma**2
    )
    return out


def write_ipac(path, beam, array, band, epoch, fwhm, lmax):
    with open(path, "w") as handle:
        handle.write("\\ Text file in IPAC table format, read with astropy\n")
        handle.write(
            "\\ mbs-0021 LAT beam from SO 20260825 instantaneous (profiles_v1r4), "
            "%s %s, epoch %s, TF correction not applied, "
            "Gaussian tail beyond lmax=%d, normalized at ell=0\n"
            % (array, band, epoch, lmax)
        )
        handle.write("|    ell|                     B|\n")
        handle.write("| double|                double|\n")
        handle.write("|       |                      |\n")
        handle.write("|   null|                  null|\n")
        for e, value in zip(np.arange(beam.size, dtype=float), beam):
            handle.write("%9.1f %21.14e\n" % (e, value))


def conversion_for(array, band, input_dir, split):
    epoch = epoch_for(array)
    directory = os.path.join(input_dir, "mainsrc+%s+%s" % (array, band))
    window = os.path.join(directory, "model_window_mainsrc+%s+%s_%s_%s.txt"
                          % (array, band, split, epoch))
    profile = os.path.join(directory, "model_profile_mainsrc+%s+%s_%s_%s.txt"
                           % (array, band, split, epoch))
    beam = load_window(window)
    fwhm = load_fwhm(profile)
    lmax = fit_lmax(beam)
    raw = beam
    beam = gaussian_tail(raw, fwhm, lmax)
    return beam, raw, fwhm, lmax, epoch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", default=INPUT_DEFAULT)
    parser.add_argument("--output-dir", default="beams")
    parser.add_argument("--split", default="full", help="detector split (full, inout0, inout1)")
    parser.add_argument("--bands", nargs="+", default=list(DEFAULT_BANDS))
    parser.add_argument("--summary", default=None, help="CSV summary path (default: inside --output-dir)")
    parser.add_argument(
        "--compare-epochs",
        default=None,
        help="also compare ISO and later epochs where both exist, write CSV here",
    )
    args = parser.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)
    rows = []
    comparisons = []
    combos = sorted(
        name for name in os.listdir(args.input_dir)
        if name.startswith("mainsrc+") and os.path.isdir(os.path.join(args.input_dir, name))
    )
    for combo in combos:
        array, band = parse_combo(combo)
        if band not in args.bands:
            continue
        beam, raw, fwhm, lmax, epoch = conversion_for(array, band, args.input_dir, args.split)
        name = "beam_lat_%s_%s.tbl" % (array, band)
        write_ipac(os.path.join(args.output_dir, name), beam,
                   array, band, epoch, fwhm, lmax)
        rows.append({
            "array": array,
            "band": band,
            "epoch": epoch,
            "file": name,
            "n_ell": beam.size,
            "lmax_tail": lmax,
            "fwhm_arcmin": "%.3f" % fwhm,
            "nominal_fwhm_arcmin": "%.1f" % NOMINAL_FWHM[band],
            "B_ell_100": "%.6f" % beam[100],
            "B_ell_500": "%.6f" % beam[500],
            "B_ell_1000": "%.6f" % beam[1000],
            "B_ell_2000": "%.6f" % beam[2000],
            "min_B": "%.6f" % beam.min(),
            "monotone": "yes" if np.all(np.diff(beam) <= 0) else "no",
        })
        print("%-4s %-5s %-24s fwhm %.3f  lmax %5d  B(1000) %.4f  B(2000) %.4f"
              % (array, band, epoch, fwhm, lmax, beam[1000], beam[2000]))

        if args.compare_epochs and array in ISO_EPOCH_ARRAYS:
            prefix = "model_window_mainsrc+%s+%s_%s_" % (array, band, args.split)
            dirpath = os.path.join(args.input_dir, combo)
            iso_path = os.path.join(dirpath, prefix + ISO_EPOCH + ".txt")
            late_path = os.path.join(dirpath, prefix + LATE_EPOCH + ".txt")
            iso_prof = os.path.join(
                dirpath, "model_profile_mainsrc+%s+%s_%s_%s.txt" % (array, band, args.split, ISO_EPOCH))
            late_prof = os.path.join(
                dirpath, "model_profile_mainsrc+%s+%s_%s_%s.txt" % (array, band, args.split, LATE_EPOCH))
            if not (os.path.exists(late_path) and os.path.exists(late_prof)):
                continue
            iso = load_window(iso_path)
            late = load_window(late_path)
            fwhm_iso = load_fwhm(iso_prof)
            fwhm_late = load_fwhm(late_prof)
            comparisons.append({
                "array": array,
                "band": band,
                "fwhm_iso": "%.3f" % fwhm_iso,
                "fwhm_late": "%.3f" % fwhm_late,
                "ratio_ell_100": "%.5f" % (late[100] / iso[100]),
                "ratio_ell_500": "%.5f" % (late[500] / iso[500]),
                "ratio_ell_1000": "%.5f" % (late[1000] / iso[1000]),
            })

    summary_path = args.summary or os.path.join(args.output_dir, "beam_summary_lat.csv")
    with open(summary_path, "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print("wrote %d tables and %s" % (len(rows), summary_path))

    if args.compare_epochs is not None:
        with open(args.compare_epochs, "w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(comparisons[0].keys()))
            writer.writeheader()
            writer.writerows(comparisons)
        print("wrote %d epoch comparisons to %s" % (len(comparisons), args.compare_epochs))


if __name__ == "__main__":
    main()
