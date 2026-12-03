# Beam tables

28 IPAC tables, `beam_{telescope}_{band}_{ws}.tbl`, one per telescope, band and
focal plane wafer slot, produced by `convert_beams_to_mbs.py` from the Simons
Observatory `20261104_bessel` per-wafer npz product.

Each table has two columns, `ell` (0 to 1999) and `B(ell)`, the amplitude beam
window function normalized to 1 at ell = 0, ready for the mapsims `beam_file`
column (mapsims reads the `B` column and PySM multiplies it into the alms).

## Source

`/scratch/gpfs/SIMONSOBS/sat-iso/beams/planets/20261104_bessel/20261104_bessel_ISO_beam_fitting_results_{telescope}_{ws}_{band}.npz`,
28 files of about 128 MB. Relevant keys:

- `TF_corrected_B_l`: beam transform coefficient, ell 0 to 1999
- `TF_corrected_B_theta`, `theta_arcmin`: radial profile
- `TF_corrected_omega_b`: TF corrected solid angle
- `TF_corrected_fwhm`: TF corrected FWHM in arcmin
- `lmax`: largest multipole of the Bessel fit
- `TF_B_l_cov`, `cov_Bl_analytic`, `cov_Bl_lmax`, `cov_Bl_theta1`: covariances

The product was written with numpy 2; load it with a numpy 2 environment.

## Conversion

```
B(ell) = |TF_corrected_B_l| * (2 pi / TF_corrected_omega_b)
```

then divide by `B(0)`. For `ell > lmax` the stored values are a fit artifact, so
the tail is replaced by a Gaussian with the measured FWHM, matched at `lmax`:

```
B(ell) = B(lmax) * exp(-0.5 * (ell (ell + 1) - lmax (lmax + 1)) sigma^2)
```

with `sigma = FWHM / (60 * sqrt(8 ln 2))` in radians (2.35482, the exact Gaussian
FWHM constant; the 2.355 shortcut is 0.3 percent off in the far tail).

The converter applies this tail itself, so a rerun from the npz product
reproduces the committed tables. `test_convert_beams.py` checks exactly that.

## Plots

```bash
python plot_beams.py
python plot_beams_diagnostic.py --raw beams_raw.npz
```

`plot_beams.py` makes `beams_all.png` from the tables alone. The diagnostic plot
also needs `beams_raw.npz`, a dump of the raw `TF_corrected_B_l` per channel, not
committed because it is 1.5 MB of duplicated numbers. `convert_beams_to_mbs.py
--dump-arrays` writes the adopted arrays, and the raw dump is a two line numpy
save on Tiger3.

## Validation

```bash
python validate_beams.py
python test_convert_beams.py
```

Reads the instrument model and every beam table with astropy, the exact call
mapsims makes, and checks normalization, monotonicity, the Gaussian tail and the
amplitude convention against `hp.smoothing`.

`test_convert_beams.py` rebuilds synthetic per-wafer npz inputs from the
committed tables, with the oscillating artifact floor beyond `lmax` that the real
product has, runs the converter on them and checks that it returns the committed
tables. This keeps the product reproducible from the repository without access to
Tiger3.

## LAT beams

`convert_lat_beams_to_mbs.py` produces `beam_lat_{array}_{band}.tbl`, one per
LAT tube slot and band, from the SO `20260825` instantaneous product
(`profiles_v1r4`), for the four measured bands f090, f150, f220 and f280
(24 tables, ell 0 to 20000).

Source (NERSC CFS copy of the product):
`/global/cfs/cdirs/sobs/lat-iso/beams/instantaneous/20260825/profiles_v1r4/data/mainsrc+tube_slot+band`.
Per tube slot and band there is a `model_window` text file (ell, bl, then the
profile eigenmodes) and a `model_profile` text file (r in arcsec, profile).
The window is the healpy `beam2bl` transform of the radial model, so `bl(0)`
is the beam solid angle (checked against `2 pi` times the integral of the
radial profile); the tables hold `B(ell) = bl / bl(0)`, normalized at
`ell = 0`.

Tail. The model window is only physical while it decreases and stays
positive: f090 turns over and goes negative around ell 11500 and f150 around
15900. As for the SAT beams, the tail beyond the last positive ell is
replaced by a Gaussian with the measured core FWHM, matched in value at lmax
(`B(ell) = B(lmax) exp(-0.5 (ell (ell + 1) - lmax (lmax + 1)) sigma^2)`,
`sigma = FWHM / (60 sqrt(8 ln 2))`). f220 and f280 stay positive and
decreasing to ell 20000 and keep the model window over the whole range.

Epoch. The ISO epoch `1756699200_1767243600` exists for c1, i1, i3, i4, i5
and i6 only, so i2, o1 to o5 fall back to the later epoch starting
`1777213800`. `--compare-epochs` writes the difference between the two
epochs where both exist; it reaches 14 percent in the window at ell 1000 for
i3 f090 and about 2 percent in the FWHM.

Bands. The o6 f030 and f040 windows are anomalous (f030 rises above one at
small radii, the f040 window is short) and are excluded; those bands keep the
nominal Gaussian beams.

Open points before these tables can replace the Gaussian LAT beams: the
product has not been confirmed to be transfer function corrected, the epoch
mixing is unresolved, and the tube slot to instrument model wafer mapping is
open. See simonsobs/map_based_simulations#77 "[mbs-0021] LAT beams".
