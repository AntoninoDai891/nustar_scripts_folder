#!/bin/bash
# ==============================================================================
# Batch NuSTAR processing script with parallel execution
# ==============================================================================
# Usage: bash process_nustar.sh <CONFIG_FILE>

CONFIG_FILE="$1"
if [ -z "$CONFIG_FILE" ]; then
    echo "ERROR: Please provide a configuration file."
    exit 1
fi

# Load configuration
source "$CONFIG_FILE"

# -------------------------------
# Disable interactive prompts
# -------------------------------
export HEADASPROMPT=NO
export HEADASNOQUERY=YES

# -------------------------------
# Determine number of cores
# -------------------------------
if [[ -z "$N_CORES" || "$N_CORES" -le 0 ]]; then
    if command -v nproc &> /dev/null; then
        TOTAL_CORES=$(nproc)
    elif command -v sysctl &> /dev/null; then
        TOTAL_CORES=$(sysctl -n hw.ncpu)
    else
        TOTAL_CORES=3
    fi
    N_CORES=$(( TOTAL_CORES > 1 ? TOTAL_CORES-1 : 1 ))
else
    TOTAL_CORES="$N_CORES"
fi

echo "Using $N_CORES parallel processes out of $TOTAL_CORES total cores."

# -------------------------------
# Determine ObsIDs to process
# -------------------------------
if [[ "$OBSIDS" == "ALL" ]]; then
    OBSIDS=($(find "$BASE_INPUT_DIR" -mindepth 1 -maxdepth 1 -type d -printf "%f\n"))
else
    IFS=' ' read -r -a OBSIDS <<< "$OBSIDS"
fi

echo "Processing ${#OBSIDS[@]} ObsIDs..."

# -------------------------------
# Run each ObsID in parallel using xargs
# -------------------------------
for OBSID in "${OBSIDS[@]}"; do
    echo "$OBSID"
done | xargs -P "$N_CORES" -n 1 -I {} bash -c \
    './process_nupipeline_worker.sh "$@"' _ {} "$BASE_INPUT_DIR" "$BASE_OUTPUT_DIR" "$SRC_RA" "$SRC_DEC" "$CLOBBER"

echo "=== NuSTAR pipeline processing completed ==="

