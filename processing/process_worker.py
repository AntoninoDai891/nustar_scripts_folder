import os, sys
import shutil
from importlib import reload
from astropy.io import fits as pf
from nustarpipeline import process, utils
import pyxmmsas as pysas
from scipy import interpolate
import logging
from time import gmtime, strftime
from pathlib import Path
# Note: Astropy Table and norm aren't used in code_min.py, so I've omitted them

###########################
## Utility
###########################

# Your setup_logger function stays exactly the same
def setup_logger(log_dir, name="nustar_utils"):
    """
    Create a logger writing INFO+ messages to:
      • a timestamped file under log_dir/
      • the console
    """
    os.makedirs(log_dir, exist_ok=True)

    timestamp = strftime("%Y-%m-%dT%H:%M:%S", gmtime())
    logfile = os.path.join(log_dir, f"{name}_{timestamp}.log")

    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)

    formatter = logging.Formatter(" %(levelname)s - %(message)s")

    file_handler = logging.FileHandler(logfile)
    file_handler.setFormatter(formatter)
    file_handler.setLevel(logging.INFO)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    console_handler.setLevel(logging.INFO)

    if not logger.handlers:
        logger.addHandler(file_handler)
        logger.addHandler(console_handler)

    return logger

###########################
## Main Processing Function
###########################

# We move all the logic from your old script into this function.
# It takes the obsid and a 'config' dictionary as arguments.
def run_processing(obsid, config):
    """
    Runs the full NuSTAR pipeline for a single observation ID.
    """
    try:
        # Get settings from the config dict
        source = config['source']
        rep_loc = config['rep_loc']
        sourcefolder = config['sourcefolder']
        pfilesfolder = config['pfilesfolder']
        
        # Create source + obsid directory tree
        source_dir = os.path.join(sourcefolder, source)
        obsid_dir = os.path.join(source_dir, obsid)

        os.makedirs(obsid_dir, exist_ok=True)

        subdirs = [
            "ep_matrices", "logs", "regions",
            "timing", "variability",
        ]
        for d in subdirs:
            os.makedirs(os.path.join(obsid_dir, d), exist_ok=True)

        # Setting local PFILES
        # This is safe to run in parallel as all processes set the same path
        os.makedirs(pfilesfolder, exist_ok=True)
        pfiles_orig = os.environ.get("PFILES", "").split(";")
        system_pfiles = pfiles_orig[1] if len(pfiles_orig) > 1 else ""
        os.environ["PFILES"] = f"{pfilesfolder};{system_pfiles}"

        # Logging
        # This is parallel-safe because logs go into the unique obsid_dir
        logs_dir = os.path.join(obsid_dir, "logs")
        logger = setup_logger(log_dir=logs_dir)

        logger.info(f"Starting NuSTAR pipeline for {obsid}")
        
        # Change to the observation's directory
        os.chdir(obsid_dir)
        
        if config['rerun_nustar_pipeline']:
            logger.info(f"Running NuSTAR pipeline for {obsid}...")
            reload(process)
            process.wrap_process(
                obsid, 
                config['ra_src'], 
                config['dec_src'], 
                "obs", 
                pipeline_flag=True, 
                repository_location=rep_loc
            )
            logger.info(f"NuSTAR pipeline complete for {obsid}.")
        
        return f"SUCCESS: {obsid}"

    except Exception as e:
        # Log the error to its specific log file
        try:
            logs_dir = os.path.join(config['sourcefolder'], config['source'], obsid, "logs")
            logger = setup_logger(log_dir=logs_dir)
            logger.error(f"FAILED processing for {obsid}: {e}", exc_info=True)
        except Exception:
            pass # If logging fails, just print
        
        print(f"--- ERROR processing {obsid}: {e} ---")
        return f"FAILED: {obsid}"
