from astropy.table import Table
from scipy.stats import norm
import shutil
import os, sys
from importlib import reload
from astropy.io import fits as pf
from nustarpipeline import process, utils
import pyxmmsas as pysas
from scipy import interpolate
import logging
from time import gmtime, strftime
from pathlib import Path


###########################
## Utility
###########################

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
## Main
###########################
if __name__ == "__main__":

    ## General
    source: str = 'ngc7793p13'
    ra_src = 359.46208
    dec_src = -32.62389

    lc_timebin: float = 1
    run_nustar_tasks = True
    rerun_nustar_pipeline = True

    rep_loc = '/home/dai/hmx/Repository/ngc7793p13'
    sourcefolder = '/home/dai/hmx/HMXB'
    pfilesfolder = '/home/dai/hmx/pfiles'
    obsid = '30302005002'

    # Create source + obsid directory tree
    source_dir = os.path.join(sourcefolder, source)
    obsid_dir = os.path.join(source_dir, obsid)

    os.makedirs(obsid_dir, exist_ok=True)

    subdirs = [
        "ep_matrices",
        "logs",
        "regions",
        "timing",
        "variability",
    ]
    for d in subdirs:
        os.makedirs(os.path.join(obsid_dir, d), exist_ok=True)

    # Setting local PFILES
    os.makedirs(pfilesfolder, exist_ok=True)
    pfiles_orig = os.environ.get("PFILES", "").split(";")
    system_pfiles = pfiles_orig[1] if len(pfiles_orig) > 1 else ""
    os.environ["PFILES"] = f"{pfilesfolder};{system_pfiles}"

    # Logging
    logs_dir = os.path.join(obsid_dir, "logs")
    logger = setup_logger(log_dir=logs_dir)

    logger.info("Starting NuSTAR pipeline")
    

    if run_nustar_tasks:
        logger.info("Running NuSTAR pipeline...")
        os.chdir(obsid_dir)
        #process.wrap_process(obsid, ra_src, dec_src, 'obs', region_flag=True,  no_ds9_flag=False,
        #             repository_location= rep_loc
        #                )
        #process.wrap_process(obsid, ra_src, dec_src, 'obs', lc_flag=True, t_bin=lc_timebin, e_min=3.0, e_max=70.0,
        #            repository_location=rep_loc
        #            )
        #process.wrap_process(obsid, ra_src, dec_src, 'obs', lc_flag=True, t_bin=lc_timebin, e_min=3.0, e_max=7.0,
        #            repository_location=rep_loc
        #            )
        #process.wrap_process(obsid, ra_src, dec_src, 'obs', lc_flag=True, t_bin=lc_timebin, e_min=7.0, e_max=30.0,
        #            write_baryevtfile_flag=True, filter_evt_flag=True, repository_location=rep_loc
        #            )
        #process.wrap_process(obsid, ra_src, dec_src, 'obs',  spec_flag=True,
        #            repository_location=rep_loc
        #            )
        logger.info("NuSTAR pipeline complete.")

