#!/usr/bin/env python3
# ==============================================================================
# WORKER script for NuSTAR Variability Analysis (Python/Stingray Version)
#
# Processes a SINGLE ObsID.
# CORRECTED:
# 1. Removed 'nfiles=1' from lcurve call (invalid command-line arg).
# 2. Removed 'ncp_prior=INDEF' from battblocks call (was causing param error).
# ==============================================================================
# Usage: python analyze_variability_worker.py <CONFIG_FILE> <OBS_ID>

import argparse
import configparser
import logging
import os
import subprocess
import sys
import warnings
from pathlib import Path
import numpy as np
import copy

# --- Stingray & Astropy Imports ---
try:
    from stingray import Lightcurve
    from astropy.io import fits
    warnings.filterwarnings('ignore', category=UserWarning, append=True)
except ImportError:
    print("ERROR: Stingray or Astropy library not found. Please install them.")
    sys.exit(1)

# --- Configuration Loading Function ---
def load_config(config_file):
    config = {}
    with open(config_file, 'r') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            try:
                key, value = line.split('=', 1)
                value = value.split('#')[0].strip().strip('"').strip("'")
                config[key.strip()] = value
            except ValueError:
                logging.warning(f"Skipping malformed line: {line}")
    return config

# --- FTOOL Execution Function ---
def run_ftool(command_list, log_file):
    command_str = " ".join(command_list)
    logging.info(f"Executing: {command_str}")
    try:
        result = subprocess.run(
            command_list, capture_output=True, text=True, check=True, encoding='utf-8'
        )
        if result.stdout: logging.info(f"STDOUT:\n{result.stdout.strip()}")
        if result.stderr: logging.warning(f"STDERR:\n{result.stderr.strip()}")
        return True
    except subprocess.CalledProcessError as e:
        logging.error(f"Command failed with exit code {e.returncode}: {command_str}")
        if e.stdout: logging.error(f"STDOUT:\n{e.stdout.strip()}")
        if e.stderr: logging.error(f"STDERR:\n{e.stderr.strip()}")
        return False
    except FileNotFoundError:
        logging.error(f"Command not found: {command_list[0]}. Is HEASoft initialized?")
        return False
    except Exception as e:
        logging.error(f"An unexpected error occurred: {e}")
        return False

# --- Main Script Logic ---
def main():
    parser = argparse.ArgumentParser(description="NuSTAR Variability Analysis Worker")
    parser.add_argument("config_file", help="Path to the configuration file")
    parser.add_argument("obsid", help="Observation ID to process")
    args = parser.parse_args()

    try:
        config = load_config(args.config_file)
    except FileNotFoundError:
        print(f"ERROR: Configuration file not found: {args.config_file}")
        sys.exit(1)

    required_vars = [
        'BASE_OUTPUT_DIR', 'LC_DIR_NAME', 'SPEC_DIR_NAME', 'ENERGY_BANDS',
        'CLOBBER', 'HR_SOFT_BAND', 'HR_HARD_BAND', 'SOURCE_NAME'
    ]
    missing_vars = [var for var in required_vars if var not in config]
    if missing_vars:
        print(f"ERROR [{args.obsid}]: Missing variables in config file: {', '.join(missing_vars)}")
        print("       >>>>> Check required variables including SOURCE_NAME, HR_SOFT_BAND, HR_HARD_BAND, SPEC_DIR_NAME")
        sys.exit(1)

    base_output_dir_template = config['BASE_OUTPUT_DIR']
    source_name = config.get('SOURCE_NAME', 'UNKNOWN_SOURCE')
    base_output_dir_str = base_output_dir_template.replace('${SOURCE_NAME}', source_name)
    base_output_dir = Path(base_output_dir_str)

    lc_dir_name = config['LC_DIR_NAME']
    spec_dir_name = config['SPEC_DIR_NAME']
    energy_bands = config['ENERGY_BANDS'].split()
    clobber = config['CLOBBER'].lower() == 'yes'
    clobber_ftool = "yes" if clobber else "no"
    hr_soft_band = config['HR_SOFT_BAND']
    hr_hard_band = config['HR_HARD_BAND']

    out_obsid_dir = base_output_dir / args.obsid
    lc_dir = out_obsid_dir / lc_dir_name
    spec_dir = out_obsid_dir / spec_dir_name # Need path to spectra
    log_dir = out_obsid_dir / "logs"
    var_dir = out_obsid_dir / "variability"
    var_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)

    log_file = log_dir / f"{args.obsid}_variability.log"

    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s [%(levelname)s] %(message)s',
        handlers=[ logging.FileHandler(log_file, mode='w'), logging.StreamHandler(sys.stdout) ]
    )
    logging.info(f"➡️ Starting variability analysis for {args.obsid}.")
    logging.info(f"   Source LC Dir: {lc_dir}")
    logging.info(f"   Spectrum Dir: {spec_dir} (for BACKSCALE)")
    logging.info(f"   Output Dir: {var_dir}")

    logging.info("-" * 65)
    logging.info("Creating net (background-subtracted) light curves using Stingray...")
    net_lc_files = {}

    for e_band in energy_bands:
        stem_eband = e_band.replace('-', '_')
        logging.info(f"   Processing band: {e_band} keV")

        lca_src_file = lc_dir / f"nu{args.obsid}A_lc_{stem_eband}keV_sr.lc"
        lca_bkg_file = lc_dir / f"nu{args.obsid}A_lc_{stem_eband}keV_bk.lc"
        lcb_src_file = lc_dir / f"nu{args.obsid}B_lc_{stem_eband}keV_sr.lc"
        lcb_bkg_file = lc_dir / f"nu{args.obsid}B_lc_{stem_eband}keV_bk.lc"
        lc_net_file = var_dir / f"nu{args.obsid}_lc_{stem_eband}keV_net.lc"

        input_files = [lca_src_file, lca_bkg_file, lcb_src_file, lcb_bkg_file]
        if not all(f.exists() for f in input_files):
            logging.warning(f"   ⚠️ WARNING: Missing one or more FPM A/B src/bkg LCs for {e_band}. Skipping.")
            continue

        if lc_net_file.exists():
            if not clobber:
                logging.info(f"   Net LC {lc_net_file.name} already exists. Skipping (clobber=NO).")
                net_lc_files[e_band] = lc_net_file
                continue
            else:
                logging.info(f"   Deleting existing file {lc_net_file.name} (clobber=YES).")
                try:
                    os.remove(lc_net_file)
                except OSError as e:
                    logging.error(f"   ❌ ERROR: Could not delete existing file {lc_net_file.name}: {e}")
                    continue
        
        try:
            # --- Get Scaling Factor from Spectrum Files ---
            spec_a_src = spec_dir / f"nu{args.obsid}A_spec_sr.pha"
            spec_a_bkg = spec_dir / f"nu{args.obsid}A_spec_bk.pha"
            spec_b_src = spec_dir / f"nu{args.obsid}B_spec_sr.pha"
            spec_b_bkg = spec_dir / f"nu{args.obsid}B_spec_bk.pha"

            if not (spec_a_src.exists() and spec_a_bkg.exists() and spec_b_src.exists() and spec_b_bkg.exists()):
                 logging.error(f"   ❌ ERROR: Missing one or more PHA files in {spec_dir}. Cannot get BACKSCALE. Skipping band.")
                 continue

            with fits.open(spec_a_src) as hdul:
                backscale_a_src = hdul[1].header['BACKSCAL']
            with fits.open(spec_a_bkg) as hdul:
                backscale_a_bkg = hdul[1].header['BACKSCAL']
            with fits.open(spec_b_src) as hdul:
                backscale_b_src = hdul[1].header['BACKSCAL']
            with fits.open(spec_b_bkg) as hdul:
                backscale_b_bkg = hdul[1].header['BACKSCAL']

            if backscale_a_bkg == 0 or backscale_b_bkg == 0:
                logging.error(f"   ❌ ERROR: Background BACKSCALE is zero for one or both FPMs. Cannot scale. Skipping band.")
                continue

            scale_a = backscale_a_src / backscale_a_bkg
            scale_b = backscale_b_src / backscale_b_bkg
            
            logging.info(f"   Using BACKSCALE FPMA: Src={backscale_a_src}, Bkg={backscale_a_bkg}, Scale={scale_a:.4f}")
            logging.info(f"   Using BACKSCALE FPMB: Src={backscale_b_src}, Bkg={backscale_b_bkg}, Scale={scale_b:.4f}")
            # --- End Scaling Factor ---

            # Now load the LCs for the *current* energy band
            lc_a_src = Lightcurve.read(str(lca_src_file), format_='hea')
            lc_a_bkg = Lightcurve.read(str(lca_bkg_file), format_='hea')
            lc_b_src = Lightcurve.read(str(lcb_src_file), format_='hea')
            lc_b_kg = Lightcurve.read(str(lcb_bkg_file), format_='hea')

            # --- CORRECTED SCALING AND SUBTRACTION ---
            # Create new scaled background light curves using copy.deepcopy()
            
            # Scale FPMA
            lc_bkg_scaled_a = copy.deepcopy(lc_a_bkg)
            lc_bkg_scaled_a.counts = lc_a_bkg.counts * scale_a
            lc_bkg_scaled_a.counts_err = lc_a_bkg.counts_err * scale_a

            # Scale FPMB
            lc_bkg_scaled_b = copy.deepcopy(lc_b_bkg)
            lc_bkg_scaled_b.counts = lc_b_bkg.counts * scale_b
            lc_bkg_scaled_b.counts_err = lc_b_bkg.counts_err * scale_b

            # Now Stingray's subtraction and addition operators will work correctly
            lc_src_sum = lc_a_src + lc_b_src
            lc_bkg_sum = lc_bkg_scaled_a + lc_bkg_scaled_b
            
            # Perform subtraction
            lc_sub = lc_src_sum - lc_bkg_sum
            
            # Explicitly create the final Lightcurve object with skip_checks=True
            # AND cast arrays to float64 to prevent float128 errors
            dt = lc_sub.dt if np.isfinite(lc_sub.dt) else lc_a_src.dt
            
            safe_time = lc_sub.time.astype(np.float64)
            safe_counts = lc_sub.counts.astype(np.float64)
            safe_err = lc_sub.counts_err.astype(np.float64)
            
            lc_net = Lightcurve(safe_time, safe_counts, err=safe_err, skip_checks=True, dt=dt, mjdref=lc_sub.mjdref)
            # --- END CORRECTION ---
            
            # Save the final net light curve using 'fits' format
            lc_net.write(str(lc_net_file), format_='fits')

            if lc_net_file.exists():
                logging.info(f"   Created net light curve: {lc_net_file.name}")
                net_lc_files[e_band] = lc_net_file
            else:
                 logging.error(f"   ❌ ERROR: Stingray write command finished but file {lc_net_file.name} not found.")

        except Exception as e:
            logging.error(f"   ❌ ERROR processing {e_band} with Stingray: {e}")
            continue

    # --- 3. Create Hardness Ratio vs. Intensity using FTOOLS ---
    logging.info("-" * 65)
    logging.info("Creating Hardness Ratio and Intensity LCs using FTOOLS...")
    logging.info(f"   Soft Band: {hr_soft_band} keV")
    logging.info(f"   Hard Band: {hr_hard_band} keV")

    if hr_soft_band not in net_lc_files or hr_hard_band not in net_lc_files:
        logging.error("   ❌ ERROR: Net Soft/Hard LCs (created by Stingray) not found. Cannot create HIDs. Skipping.")
    else:
        net_soft_lc_path = str(net_lc_files[hr_soft_band])
        net_hard_lc_path = str(net_lc_files[hr_hard_band])

        for binsize in [1, 5, 10, 20, 50]:
            logging.info(f"   Creating HR and Intensity LCs for {binsize} s binning...")

            temp_soft_rebin = str(var_dir / f"temp_soft_{binsize}s.lc")
            temp_hard_rebin = str(var_dir / f"temp_hard_{binsize}s.lc")
            temp_h_s = str(var_dir / f"temp_H-S_{binsize}s.lc")
            final_hr = str(var_dir / f"nu{args.obsid}_hr_{binsize}s.lc")
            final_intensity = str(var_dir / f"nu{args.obsid}_intensity_{binsize}s.lc")

            step_failed = False

            if Path(final_hr).exists() and Path(final_intensity).exists() and not clobber:
                 logging.info(f"     HR and Intensity files for {binsize}s exist. Skipping (clobber=NO).")
                 continue

            # 1. Rebin Soft LC
            # --- FIXED: Removed 'nfiles=1' ---
            cmd = [f'lcurve', f'lcfile1={net_soft_lc_path}', f'dtnb={binsize}',
                   f'outfile={temp_soft_rebin}', f'clobber={clobber_ftool}']
            if not run_ftool(cmd, log_file): step_failed = True
            if not step_failed and not Path(temp_soft_rebin).exists(): step_failed = True; logging.error("lcurve (soft) failed silently.")

            # 2. Rebin Hard LC
            # --- FIXED: Removed 'nfiles=1' ---
            if not step_failed:
                cmd = ['lcurve', f'lcfile1={net_hard_lc_path}', f'dtnb={binsize}',
                       f'outfile={temp_hard_rebin}', f'clobber={clobber_ftool}']
                if not run_ftool(cmd, log_file): step_failed = True
                if not step_failed and not Path(temp_hard_rebin).exists(): step_failed = True; logging.error("lcurve (hard) failed silently.")

            # 3. Create Intensity LC (H+S)
            if not step_failed:
                cmd = ['lcmath', f'infile1={temp_hard_rebin}', f'infile2={temp_soft_rebin}', f'outfile={final_intensity}',
                       f'operation=add', f'clobber={clobber_ftool}']
                if not run_ftool(cmd, log_file): step_failed = True
                if not step_failed and Path(final_intensity).exists(): logging.info(f"     Created Intensity LC: {Path(final_intensity).name}")
                else: step_failed = True; logging.error("lcmath (H+S) failed.")

            # 4. Create (H-S)
            if not step_failed:
                cmd = ['lcmath', f'infile1={temp_hard_rebin}', f'infile2={temp_soft_rebin}', f'outfile={temp_h_s}',
                       f'operation=sub', f'clobber={clobber_ftool}']
                if not run_ftool(cmd, log_file): step_failed = True
                if not step_failed and not Path(temp_h_s).exists(): step_failed = True; logging.error("lcmath (H-S) failed silently.")

            # 5. Create Hardness Ratio LC (H-S)/(H+S)
            if not step_failed:
                cmd = ['lcmath', f'infile1={temp_h_s}', f'infile2={final_intensity}', f'outfile={final_hr}',
                       f'operation=div', f'clobber={clobber_ftool}']
                if not run_ftool(cmd, log_file): step_failed = True
                if not step_failed and Path(final_hr).exists(): logging.info(f"     Created Hardness Ratio LC: {Path(final_hr).name}")
                else: step_failed = True; logging.error("lcmath (HR) failed.")

            # 6. Clean up temporary files
            logging.debug("Cleaning temporary HR files...")
            for temp_f in [temp_soft_rebin, temp_hard_rebin, temp_h_s]:
                try:
                    Path(temp_f).unlink(missing_ok=True)
                except OSError as e:
                     logging.warning(f"Could not delete temp file {temp_f}: {e}")

            if step_failed:
                logging.error(f"   ❌ Failed to create HR/Intensity for {binsize}s binning. See logs.")

    # --- 4. Bayesian Block Analysis using FTOOLS ---
    logging.info("-" * 65)
    logging.info("Running Bayesian Block analysis using FTOOLS (battblocks)...")

    full_band = energy_bands[0]
    if full_band not in net_lc_files:
        logging.error(f"   ❌ ERROR: Full-band net LC ({full_band} keV) not found. Skipping Bayesian Blocks.")
    else:
        full_band_net_lc_path = str(net_lc_files[full_band])
        bb_file = str(var_dir / f"nu{args.obsid}_battblocks.fits")

        logging.info(f"   Using: {Path(full_band_net_lc_path).name}")
        logging.info(f"   Output: {Path(bb_file).name}")

        if Path(bb_file).exists() and not clobber:
             logging.info(f"   Bayesian blocks file {Path(bb_file).name} exists. Skipping (clobber=NO).")
        else:
            # --- FIXED: Removed 'ncp_prior=INDEF' ---
            cmd = ['battblocks', f'infile={full_band_net_lc_path}', f'outfile={bb_file}',
                   f'clobber={clobber_ftool}']
            if run_ftool(cmd, log_file) and Path(bb_file).exists():
                logging.info("   ✅ Bayesian Block analysis complete.")
            else:
                logging.error("   ❌ ERROR: battblocks failed. Check log.")

    logging.info(f"✅ Variability analysis finished for {args.obsid}.")

if __name__ == "__main__":
    main()
