import multiprocessing
from functools import partial
from process_worker import run_processing  # Import our worker function

# --- Configuration ---
# Set the number of cores you want to use
# multiprocessing.cpu_count() gives the total number on your machine
# It's good practice to use slightly fewer to keep your system responsive
NUM_CORES = multiprocessing.cpu_count() - 2
if NUM_CORES <= 0:
    NUM_CORES = 1

# This dictionary holds all the settings that are SHARED by all jobs
CONFIG = {
    'source': 'ngc7793p13',
    'ra_src': 359.46208,
    'dec_src': -32.62389,
    'lc_timebin': 1,
    'run_nustar_tasks': True,
    'rerun_nustar_pipeline': True,
    'rep_loc': '/home/dai/hmx/Repository/ngc7793p13',
    'sourcefolder': '/home/dai/hmx/HMXB',
    'pfilesfolder': '/home/dai/hmx/pfiles',
}

# The text file containing your list of obsids
OBSID_LIST_FILE = 'obsids.txt'
# ------------------------

def main():
    # 1. Read the list of obsids from the text file
    print(f"Reading obsids from {OBSID_LIST_FILE}...")
    with open(OBSID_LIST_FILE, 'r') as f:
        # Read lines, strip whitespace, and ignore empty lines
        obsids_to_process = [line.strip() for line in f if line.strip()]

    if not obsids_to_process:
        print("No obsids found in file. Exiting.")
        return

    print(f"Found {len(obsids_to_process)} obsids to process.")
    print(f"Starting processing pool with {NUM_CORES} cores...")

    # 2. Set up the processing pool
    # We use functools.partial to "freeze" the 'config' argument,
    # so the pool only needs to map the changing 'obsid' argument.
    process_task = partial(run_processing, config=CONFIG)

    # The 'with' block automatically manages the pool's setup and shutdown
    with multiprocessing.Pool(processes=NUM_CORES) as pool:
        # 'pool.map' runs the 'process_task' function for every
        # item in 'obsids_to_process' and distributes them across the cores.
        # It also collects the return values ("SUCCESS" or "FAILED")
        results = pool.map(process_task, obsids_to_process)

    # 3. Print the results
    print("\n--- Processing Complete ---")
    success_count = 0
    fail_count = 0
    for res in results:
        print(res)
        if "SUCCESS" in res:
            success_count += 1
        if "FAILED" in res:
            fail_count += 1
    
    print(f"\nSummary: {success_count} succeeded, {fail_count} failed.")

if __name__ == "__main__":
    main()
