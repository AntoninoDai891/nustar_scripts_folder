#!/bin/bash
# ==============================================================================
# PARALLEL MANAGER for NuSTAR Variability Analysis
#
# Reads a config file and launches a "worker" script for each ObsID in parallel,
# respecting the N_CORES limit.
# ==============================================================================
# Usage: ./analyze_variability_parallel.sh <CONFIG_FILE>

set -euo pipefail

# --- Input Validation ---
if [[ $# -ne 1 ]]; then
  echo "Usage: $0 <CONFIG_FILE>"
  echo "       This script requires 'analyze_variability_worker.py' to be in the same directory."
  exit 1
fi

CONFIG_FILE="$1"
if [[ ! -f "$CONFIG_FILE" ]]; then
  echo "Configuration file not found: $CONFIG_FILE"
  exit 1
fi

# Get the directory where this script is located
SCRIPT_DIR=$(dirname "$(readlink -f "$0")")
WORKER_SCRIPT="${SCRIPT_DIR}/analyze_variability_worker.py" # Now calls the .py script

if [[ ! -f "$WORKER_SCRIPT" ]]; then
    echo "ERROR: Worker script not found: $WORKER_SCRIPT"
    exit 1
fi
if [[ ! -x "$WORKER_SCRIPT" ]]; then
    echo "ERROR: Worker script is not executable. Please run:"
    echo "       chmod +x $WORKER_SCRIPT"
    exit 1
fi

# --- Load Configuration ---
# We only need OBSIDS and N_CORES from the config
source "$CONFIG_FILE"

# Check for the variables we need
if [[ -z "${OBSIDS:-}" || -z "${N_CORES:-}" ]]; then
  echo "ERROR: OBSIDS or N_CORES not set in config file: $CONFIG_FILE"
  exit 1
fi

# --- Determine Number of Cores ---
if [[ "$N_CORES" -le 0 ]]; then
    NUM_PHYS_CORES=$(nproc --all)
    if [[ "$NUM_PHYS_CORES" -gt 1 ]]; then
        MAX_JOBS=$((NUM_PHYS_CORES - 1))
    else
        MAX_JOBS=1
    fi
    echo "🚀 Starting parallel variability analysis..."
    echo "   N_CORES set to 0 (auto). Using $MAX_JOBS cores."
else
    MAX_JOBS=$N_CORES
    echo "🚀 Starting parallel variability analysis..."
    echo "   N_CORES set to $N_CORES. Using $MAX_JOBS cores."
fi

echo "   Config File: $CONFIG_FILE"
echo "   Worker Script: $WORKER_SCRIPT"
echo "   ObsIDs to process: $OBSIDS"
echo "================================================================="

# --- Main Loop Over ObsIDs ---
for OBS_ID in $OBSIDS; do
    # Check if we have too many jobs running
    while [[ $(jobs -p | wc -l) -ge $MAX_JOBS ]]; do
        sleep 5
    done
    
    # We have a free slot, launch the next job
    echo "--- Spawning variability job for $OBS_ID ---"
    
    # Call the python worker script with python -u (unbuffered)
    # This ensures Python errors print to the log immediately
    python -u "$WORKER_SCRIPT" "$CONFIG_FILE" "$OBS_ID" &
    
    sleep 1 # Small sleep to let the job start
done

# --- Wait for all jobs ---
echo "================================================================="
echo "All jobs spawned. Waiting for remaining processes to finish..."
wait
echo "🎉 Batch variability analysis complete for all ObsIDs."
exit 0
