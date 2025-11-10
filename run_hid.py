#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
NuSTAR HID + hardness ratio variability
- Handles FPMA, FPMB, and summed (A+B)
- Rebins using hratio.make_rebin_table()
- Produces HID diagrams and HR hist comparison
"""

import os
import re
import logging
import argparse
import numpy as np
import matplotlib.pyplot as plt
from datetime import datetime
from astropy.io import fits
from scipy.stats import ks_2samp, anderson_ksamp
from importlib import reload

# Project modules
from nustarpipeline import utils
import hratio


# ============================================================
# Minimal LC object (hratio-compatible for A+B merging)
# ============================================================

class LC:
    def __init__(self, times, rates, drates=None, timezero=0):
        self._times_   = np.array(times)
        self._rates_   = np.array(rates)
        self._drates_  = np.array(drates) if drates is not None else np.zeros_like(self._rates_)
        self._timezero_ = timezero
        self._dtimes_  = np.zeros_like(self._times_)   # dummy widths
        self._frac_exp_ = np.ones_like(self._times_)

    def rebin(self, table):
        """Use hratio.light_curve logic — copy into temporary and rebin."""
        tmp = hratio.light_curve()
        tmp.from_lc(self)
        tmp.rebin(table)
        self._times_  = tmp._times_
        self._dtimes_ = tmp._dtimes_
        self._rates_  = tmp._rates_
        self._drates_ = tmp._drates_
        self._frac_exp_ = tmp._frac_exp_

    def __add__(self, other):
        if len(self._times_) != len(other._times_):
            raise RuntimeError("LC +: length mismatch")

        r = self._rates_ + other._rates_
        e = np.sqrt(self._drates_**2 + other._drates_**2)
        return LC(self._times_, r, e, self._timezero_)

    def __truediv__(self, other):
        if len(self._times_) != len(other._times_):
            raise RuntimeError("LC division: length mismatch")

        ratio = self._rates_ / other._rates_
        e = ratio * np.sqrt((self._drates_/self._rates_)**2 +
                            (other._drates_/other._rates_)**2)
        return LC(self._times_, ratio, e, self._timezero_)


# ============================================================
# Helpers
# ============================================================

def read_config(conf_file):
    cfg = {}
    with open(conf_file, "r") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                k, v = line.split("=", 1)
                v = v.strip().strip('"').strip("'")
                cfg[k.strip()] = v
    return cfg


def expand_vars(s, mapping):
    return re.sub(r"\$\{(.*?)\}", lambda m: mapping.get(m.group(1), m.group(0)), s)


def ensure_dir(p):
    if not os.path.isdir(p):
        os.makedirs(p)


def merge_two_lc(lcA, lcB):
    """
    Create union time grid, interpolate both LC.
    """
    t = np.union1d(lcA._times_, lcB._times_)
    rA = np.interp(t, lcA._times_, lcA._rates_,  left=np.nan, right=np.nan)
    rB = np.interp(t, lcB._times_, lcB._rates_,  left=np.nan, right=np.nan)
    eA = np.interp(t, lcA._times_, lcA._drates_, left=np.nan, right=np.nan)
    eB = np.interp(t, lcB._times_, lcB._drates_, left=np.nan, right=np.nan)

    rAB = rA + rB
    eAB = np.sqrt(eA**2 + eB**2)
    return LC(t, rAB, eAB, lcA._timezero_)


def make_hid_plot(hr_obj, lc_soft, lc_hard, label, sn, target_name, obsid, outdir):
    lc_rate = lc_soft._rates_ + lc_hard._rates_
    lc_err  = np.sqrt(lc_soft._drates_**2 + lc_hard._drates_**2)

    plt.figure(figsize=(6,6))
    plt.errorbar(
        hr_obj._rates_, lc_rate,
        xerr=hr_obj._drates_, yerr=lc_err,
        linestyle='none'
    )
    plt.xlabel("Hardness")
    plt.ylabel("Intensity")
    plt.title(f"HID {label} S/N≥{sn} | {target_name} {obsid}")

    outf = os.path.join(
        outdir,
        f"{target_name.replace(' ','_')}_{obsid}_HID_{label}_sn{sn}.pdf"
    )
    plt.savefig(outf)
    plt.close()
    print(f"    Saved HID: {outf}")


# ============================================================
# MAIN OBSID ANALYSIS
# ============================================================

def analyze_obsid(obsid, cfg):

    print(f"\n=========== OBSID: {obsid} ===========")

    base_in  = cfg["BASE_INPUT_DIR"]
    base_out = cfg["BASE_OUTPUT_DIR"]

    obs_out_dir = os.path.join(base_out, obsid)
    ensure_dir(obs_out_dir)

    vari_dir = os.path.join(obs_out_dir, "variability")
    ensure_dir(vari_dir)

    lc_dir = os.path.join(obs_out_dir, cfg.get("LC_DIR_NAME", "obs_lc"))
    ensure_dir(lc_dir)

    logfile = f"{obsid}_{datetime.utcnow():%Y%m%dT%H%M%S}.log"
    logging.basicConfig(
        filename=os.path.join(vari_dir, logfile),
        level=logging.INFO,
        format="%(levelname)s - %(message)s"
    )

    # Coordinates — only logged
    ra  = float(cfg["SRC_RA"])
    dec = float(cfg["SRC_DEC"])
    logging.info(f"Target RA={ra} DEC={dec}")

    soft_band = cfg["HR_SOFT_BAND"].replace("-", "_")
    hard_band = cfg["HR_HARD_BAND"].replace("-", "_")

    # Files
    lcA_soft = os.path.join(lc_dir, f"nu{obsid}A_lc_{soft_band}keV_sr.lc")
    lcB_soft = os.path.join(lc_dir, f"nu{obsid}B_lc_{soft_band}keV_sr.lc")
    lcA_hard = os.path.join(lc_dir, f"nu{obsid}A_lc_{hard_band}keV_sr.lc")
    lcB_hard = os.path.join(lc_dir, f"nu{obsid}B_lc_{hard_band}keV_sr.lc")

    print("Looking for LC files:")
    for f in (lcA_soft, lcB_soft, lcA_hard, lcB_hard):
        print("    ", f)
        if not os.path.isfile(f):
            print(f"ERROR: missing LC file → {f}")
            logging.error(f"Missing LC file → {f}")
            return

    # Target name
    try:
        ff = fits.open(lcA_soft)
        target_name = ff[1].header.get("OBJECT", "target").replace("_", " ")
        ff.close()
    except:
        target_name = "target"

    # S/N list
    if "MIN_SNR_LIST" in cfg:
        try:
            sn_list = list(map(float, cfg["MIN_SNR_LIST"].split()))
        except:
            sn_list = [3, 5, 10, 30, 50]
    else:
        sn_list = [3, 5, 10, 30, 50]

    print("S/N thresholds:", sn_list)

    # ============================================================
    # LOOP OVER S/N
    # ============================================================

    for sn in sn_list:
        print(f"\n → Processing S/N ≥ {sn}")
        logging.info(f"S/N ≥ {sn}")

        reload(hratio)

        # === FPMA ===
        lcA_s, lcA_h, hrA = hratio.hratio_func(
            lcA_soft, lcA_hard,
            os.path.join(vari_dir, f"hratio_sn{sn}_A.qdp"),
            sn, flag_rebin=3
        )

        # === FPMB ===
        lcB_s, lcB_h, hrB = hratio.hratio_func(
            lcB_soft, lcB_hard,
            os.path.join(vari_dir, f"hratio_sn{sn}_B.qdp"),
            sn, flag_rebin=3
        )

        # === A+B combined ===
        lcAB_s = merge_two_lc(lcA_s, lcB_s)
        lcAB_h = merge_two_lc(lcA_h, lcB_h)

        # rebin driver
        sum_lc = lcAB_s + lcAB_h
        table = sum_lc.make_rebin_table(
            min_sn=sn,
            max_time=1e4,
            gti_threshold=100,
            min_bin_size=0,
            max_point_sn=100,
            single_point_check=False
        )

        # Rebin soft/hard
        lcAB_s_reb = LC(lcAB_s._times_, lcAB_s._rates_, lcAB_s._drates_, lcAB_s._timezero_)
        lcAB_h_reb = LC(lcAB_h._times_, lcAB_h._rates_, lcAB_h._drates_, lcAB_h._timezero_)
        lcAB_s_reb.rebin(table)
        lcAB_h_reb.rebin(table)

        # HR
        hrAB = lcAB_h_reb / lcAB_s_reb

        out_qdp = os.path.join(vari_dir, f"hratio_sn{sn}_AB.qdp")
        hratio.write_qdp(lcAB_s_reb, lcAB_h_reb, hrAB, out_qdp, -1)

        # HID
        make_hid_plot(hrA,  lcA_s,     lcA_h,     "A",  sn, target_name, obsid, vari_dir)
        make_hid_plot(hrB,  lcB_s,     lcB_h,     "B",  sn, target_name, obsid, vari_dir)
        make_hid_plot(hrAB, lcAB_s_reb, lcAB_h_reb, "AB", sn, target_name, obsid, vari_dir)

        # ============================================================
        # HR comparison A vs B
        # ============================================================

        maskA = np.isfinite(hrA._rates_)
        maskB = np.isfinite(hrB._rates_)
        hrA_vals = hrA._rates_[maskA]
        hrB_vals = hrB._rates_[maskB]

        if len(hrA_vals) > 5 and len(hrB_vals) > 5:
            D, p_ks = ks_2samp(hrA_vals, hrB_vals)
            try:
                ad_stat, crit, sig = anderson_ksamp([hrA_vals, hrB_vals])
            except:
                ad_stat, sig = np.nan, np.nan

            logging.info(f"HR KS p={p_ks:.3g}, AD sig={sig}")
            print(f"    KS p={p_ks:.3g}, AD sig={sig}")

            # Histogram
            plt.figure(figsize=(6,5))
            plt.hist(hrA_vals, bins=20, alpha=0.6, label='FPMA', density=True)
            plt.hist(hrB_vals, bins=20, alpha=0.6, label='FPMB', density=True)
            plt.xlabel("Hardness Ratio")
            plt.ylabel("Density")
            plt.legend()
            plt.title(f"HR comparison S/N≥{sn}\nKS p={p_ks:.3g}")

            out_h = os.path.join(
                vari_dir,
                f"{target_name.replace(' ','_')}_{obsid}_HR_comparison_sn{sn}.pdf"
            )
            plt.savefig(out_h)
            plt.close()

        else:
            print("    Not enough HR points for stats.")
            logging.info("Not enough HR points for stats.")

    print(f"[DONE] OBSID {obsid}\n")


# ============================================================
# Main
# ============================================================

if __name__ == "__main__":

    parser = argparse.ArgumentParser(description="Run NuSTAR HID / HR variability")
    parser.add_argument("config", help="Configuration file")
    args = parser.parse_args()

    cfg = read_config(args.config)

    # Expand ${VARS}
    for key, val in cfg.items():
        cfg[key] = expand_vars(val, cfg)

    if "OBSIDS" not in cfg:
        print("ERROR: OBSIDS missing in config.")
        exit(1)

    obsids = cfg["OBSIDS"].split()
    if len(obsids) == 1 and obsids[0].upper() == "ALL":
        obsids = sorted(os.listdir(cfg["BASE_INPUT_DIR"]))

    print("\nConfig OK. ObsIDs to process:")
    for o in obsids:
        print("   ", o)

    for ob in obsids:
        analyze_obsid(ob, cfg)

    print("\nAll ObsIDs processed.")

