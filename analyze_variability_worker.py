#!/usr/bin/env python3
# ==============================================================================
# WORKER script for NuSTAR Variability Analysis (Python/Stingray Version)
#
# Processes a SINGLE ObsID.
# 1. Creates variability folder.
# 2. Uses Stingray to sum FPMA/B light curves and create net (src-bkg) LCs.
# 3. Uses FTOOLS (lcurve, lcmath) to create hardness ratio (HR) and
#    intensity (H+S) LCs for various time bins.
# 4. Uses FTOOLS (battblocks) to run Bayesian Block analysis.
# ==============================================================================
# Usage: python analyze_variability_worker.py <CONFIG_FILE> <OBS_ID>

import argparse
import configparser
import logging
import subprocess
import sys
import warnings
from pathlib import Path

# --- Stingray Import ---
try:
    from stingray import Lightcurve
    # Suppress specific Stingray UserWarnings about missing keywords if desired
    warnings.filterwarnings('ignore', category=UserWarning, append=True)
except ImportError:
    print("ERROR: Stingray library not found. Please install it (`pip install stingray`).")
    sys.exit(1)

# --- Configuration Loading Function ---
def load_config(config_file):
    """Loads configuration from a bash-style config file."""
    config = {}
    with open(config_file, 'r') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            try:
                key, value = line.split('=', 1)
                # Remove potential quotes and comments
                value = value.split('#')[0].strip().strip('"').strip("'")
                config[key.strip()] = value
            except ValueError:
                logging.warning(f"Skipping malformed line: {line}")
    return config

# --- FTOOL Execution Function ---
def run_ftool(command_list, log_file):
    """Runs an FTOOL command, logs output, and checks for errors."""
    command_str = " ".join(command_list)
    logging.info(f"Executing: {command_str}")
    try:
        # Use shell=False for security and better argument handling
        result = subprocess.run(
            command_list,
            capture_output=True,
            text=True,
            check=True,  # Raise exception on non-zero exit code
            encoding='utf-8' # Ensure text decoding
        )
        # Log stdout and stderr only if they are not empty
        if result.stdout:
             logging.info(f"STDOUT:\n{result.stdout.strip()}")
        if result.stderr:
             logging.warning(f"STDERR:\n{result.stderr.strip()}")
        return True
    except subprocess.CalledProcessError as e:
        logging.error(f"Command failed with exit code {e.returncode}: {command_str}")
        if e.stdout:
             logging.error(f"STDOUT:\n{e.stdout.strip()}")
        if e.stderr:
             logging.error(f"STDERR:\n{e.stderr.strip()}")
        return False
    except FileNotFoundError:
        logging.error(f"Command not found: {command_list[0]}. Is HEASoft initialized?")
        return False
    except Exception as e:
        logging.error(f"An unexpected error occurred: {e}")
        return False


# --- Main Script Logic ---
def main():
    # --- Argument Parsing ---
    parser = argparse.ArgumentParser(description="NuSTAR Variability Analysis Worker")
    parser.add_argument("config_file", help="Path to the configuration file")
    parser.add_argument("obsid", help="Observation ID to process")
    args = parser.parse_args()

    # --- Load Configuration ---
    try:
        config = load_config(args.config_file)
    except FileNotFoundError:
        print(f"ERROR: Configuration file not found: {args.config_file}")
        sys.exit(1)

    # Check essential variables
    required_vars = [
        'BASE_OUTPUT_DIR', 'LC_DIR_NAME', 'ENERGY_BANDS',
        'CLOBBER', 'HR_SOFT_BAND', 'HR_HARD_BAND'
    ]
    missing_vars = [var for var in required_vars if var not in config]
    if missing_vars:
        print(f"ERROR [{args.obsid}]: Missing variables in config file: {', '.join(missing_vars)}")
        print("       >>>>> PLEASE ADD: HR_SOFT_BAND=\"3-7\" and HR_HARD_BAND=\"7-30\"")
        sys.exit(1)

    base_output_dir = Path(config['BASE_OUTPUT_DIR'])
    lc_dir_name = config['LC_DIR_NAME']
    energy_bands = config['ENERGY_BANDS'].split()
    clobber = config['CLOBBER'].lower() == 'yes'
    clobber_ftool = "yes" if clobber else "no" # FTOOLS expect lowercase yes/no
    hr_soft_band = config['HR_SOFT_BAND']
    hr_hard_band = config['HR_HARD_BAND']

    # --- 1. Setup Paths & Logging ---
    out_obsid_dir = base_output_dir / args.obsid
    lc_dir = out_obsid_dir / lc_dir_name
    log_dir = out_obsid_dir / "logs"
    var_dir = out_obsid_dir / "variability"
    var_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True) # Ensure log dir exists

    log_file = log_dir / f"{args.obsid}_variability.log"

    # Setup logging
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s [%(levelname)s] %(message)s',
        handlers=[
            logging.FileHandler(log_file, mode='w'),
            logging.StreamHandler(sys.stdout) # Also print to console
        ]
    )
    logging.info(f"➡️ Starting variability analysis for {args.obsid}.")
    logging.info(f"   Source LC Dir: {lc_dir}")
    logging.info(f"   Output Dir: {var_dir}")

    # --- 2. Create Net LCs using Python/Stingray ---
    logging.info("-" * 65)
    logging.info("Creating net (background-subtracted) light curves using Stingray...")

    net_lc_files = {} # Store paths to created net LCs for later steps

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

        if lc_net_file.exists() and not clobber:
             logging.info(f"   Net LC {lc_net_file.name} already exists. Skipping (clobber=NO).")
             net_lc_files[e_band] = lc_net_file # Still record it for later steps
             continue

        try:
            lc_a_src = Lightcurve.read(str(lca_src_file), format_='hea')
            lc_a_bkg = Lightcurve.read(str(lca_bkg_file), format_='hea')
            lc_b_src = Lightcurve.read(str(lcb_src_file), format_='hea')
            lc_b_bkg = Lightcurve.read(str(lcb_bkg_file), format_='hea')

            lc_src_sum = lc_a_src + lc_b_src
            lc_bkg_sum = lc_a_bkg + lc_b_bkg
            lc_net = lc_src_sum - lc_bkg_sum

            # Save the net light curve
            lc_net.write(str(lc_net_file), format_='hea', clobber=clobber, skip_checks=True)
            logging.info(f"   Created net light curve: {lc_net_file.name}")
            net_lc_files[e_band] = lc_net_file # Store path upon successful creation

        except Exception as e:
            logging.error(f"   ❌ ERROR processing {e_band} with Stingray: {e}")
            # Decide whether to exit or continue with next band
            # For robustness, let's try to continue
            continue # Skip to next energy band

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

            # Check clobber before potentially long operations
            if Path(final_hr).exists() and Path(final_intensity).exists() and not clobber:
                 logging.info(f"     HR and Intensity files for {binsize}s exist. Skipping (clobber=NO).")
                 continue

            # 1. Rebin Soft LC
            cmd = ['lcurve', f'nfiles=1', f'lcfile1={net_soft_lc_path}', f'dtnb={binsize}',
                   f'outfile={temp_soft_rebin}', f'clobber={clobber_ftool}']
            if not run_ftool(cmd, log_file): step_failed = True
            if not step_failed and not Path(temp_soft_rebin).exists(): step_failed = True; logging.error("lcurve (soft) failed silently.")

            # 2. Rebin Hard LC
            if not step_failed:
                cmd = ['lcurve', f'nfiles=1', f'lcfile1={net_hard_lc_path}', f'dtnb={binsize}',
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
                # Continue to next bin size

    # --- 4. Bayesian Block Analysis using FTOOLS ---
    logging.info("-" * 65)
    logging.info("Running Bayesian Block analysis using FTOOLS (battblocks)...")

    # Assume the first energy band is the full band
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
            cmd = ['battblocks', f'infile={full_band_net_lc_path}', f'outfile={bb_file}',
                   'ncp_prior=INDEF', f'clobber={clobber_ftool}']
            if run_ftool(cmd, log_file) and Path(bb_file).exists():
                logging.info("   ✅ Bayesian Block analysis complete.")
            else:
                logging.error("   ❌ ERROR: battblocks failed. Check log.")

    logging.info(f"✅ Variability analysis finished for {args.obsid}.")

if __name__ == "__main__":
    main()
