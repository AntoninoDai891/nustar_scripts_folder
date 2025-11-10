#!/bin/bash
# ==============================================================================
# WORKER script for NuSTAR Product Extraction
#
# Processes a SINGLE ObsID. Designed to be called by a parallel manager script.
# ADDED: Post-processing step to barycenter-correct event files and light curves.
# ADDED: Filter barycentered events by region and place in regions folder.
# ADDED: Final cleanup step to remove auxiliary files and gzip original events.
# ==============================================================================
# Usage: ./extract_nuproducts_worker.sh <CONFIG_FILE> <OBS_ID>

set -euo pipefail

# --- Input Validation ---
if [[ $# -ne 2 ]]; then
  echo "Usage: $0 <CONFIG_FILE> <OBS_ID>"
  exit 1
fi

CONFIG_FILE="$1"
OBS_ID="$2"

if [[ ! -f "$CONFIG_FILE" ]]; then
  echo "Configuration file not found: $CONFIG_FILE"
  exit 1
fi

# --- Load Configuration ---
source "$CONFIG_FILE"

# Check essential variables from config (worker needs all of them)
if [[ -z "${BASE_OUTPUT_DIR:-}" || -z "${SOURCE_NAME:-}" || \
      -z "${BASE_INPUT_DIR:-}" || -z "${SRC_RA:-}" || -z "${SRC_DEC:-}" || \
      -z "${REGION_DIR_NAME:-}" || -z "${LC_DIR_NAME:-}" || \
      -z "${SPEC_DIR_NAME:-}" || -z "${ENERGY_BANDS:-}" || \
      -z "${SRC_RADIUS_ARCSEC:-}" || -z "${LC_BIN:-}" || \
      -z "${SPEC_GROUP_COUNTS:-}" || -z "${CLOBBER:-}" ]]; then
  echo "ERROR [$OBS_ID]: One or more essential variables missing in config file: $CONFIG_FILE"
  echo "       Check: BASE_INPUT_DIR, BASE_OUTPUT_DIR, SOURCE_NAME, SRC_RA, SRC_DEC, "
  echo "              REGION_DIR_NAME, LC_DIR_NAME, SPEC_DIR_NAME, ENERGY_BANDS, "
  echo "              SRC_RADIUS_ARCSEC, LC_BIN, SPEC_GROUP_COUNTS, CLOBBER"
  exit 1
fi

# --- Setup Paths ---
OUT_OBSID_DIR="${BASE_OUTPUT_DIR}/${OBS_ID}"
PIPELINE_DIR="${OUT_OBSID_DIR}/obs_pipeline"
REGION_DIR="${OUT_OBSID_DIR}/${REGION_DIR_NAME}"
LC_DIR="${OUT_OBSID_DIR}/${LC_DIR_NAME}"
SPEC_DIR="${OUT_OBSID_DIR}/${SPEC_DIR_NAME}"
LOG_DIR="${OUT_OBSID_DIR}/logs" # Log directory

mkdir -p "$LC_DIR" "$SPEC_DIR" "$LOG_DIR"

LOGFILE="${LOG_DIR}/${OBS_ID}_extraction.log"
> "$LOGFILE" # Clear log file

# Get PID for logging
PID="[PID $$]"

echo "➡️ $PID Start product extraction for $OBS_ID." | tee -a "$LOGFILE"
echo "   Output LC Dir: $LC_DIR" | tee -a "$LOGFILE"
echo "   Output Spec Dir: $SPEC_DIR" | tee -a "$LOGFILE"

# --- Region File Check ---
SRC_REG="${REGION_DIR}/src.reg"
BKG_REG="${REGION_DIR}/bkg.reg"

if [[ ! -f "$SRC_REG" ]] || [[ ! -f "$BKG_REG" ]]; then
    echo "❌ $PID ERROR: Region files not found for $OBS_ID. Skipping." | tee -a "$LOGFILE"
    exit 1
fi
echo "   Region files found: $SRC_REG, $BKG_REG" | tee -a "$LOGFILE"

# --- Run nuproducts for each FPM ---
for FPM in A B; do
    
    # --- Robust Event File Check ---
    EVT_FILE_GZ="${PIPELINE_DIR}/nu${OBS_ID}${FPM}01_cl.evt.gz"
    EVT_FILE_UNZIPPED="${PIPELINE_DIR}/nu${OBS_ID}${FPM}01_cl.evt"
    EVT_FILE="" 
    if [[ -f "$EVT_FILE_GZ" ]]; then
        EVT_FILE="$EVT_FILE_GZ"
    elif [[ -f "$EVT_FILE_UNZIPPED" ]]; then
        EVT_FILE="$EVT_FILE_UNZIPPED"
    else
        echo "⚠️ $PID WARNING: Cleaned event file not found for FPM$FPM." | tee -a "$LOGFILE"
        echo "   Searched for: nu${OBS_ID}${FPM}01_cl.evt.gz" | tee -a "$LOGFILE"
        echo "   Searched for: nu${OBS_ID}${FPM}01_cl.evt" | tee -a "$LOGFILE"
        echo "   Skipping FPM$FPM." | tee -a "$LOGFILE"
        continue
    fi
    echo "   Found event file: $EVT_FILE" | tee -a "$LOGFILE"
    # --- End Robust Check ---

    # --- Check that event file is NOT barycentered (must be TT) ---
    TASSIGN_OUT=$(ftkeypar "$EVT_FILE[1]" TASSIGN 2>&1)
    if [[ $? -ne 0 ]]; then
        echo "   Info: TASSIGN keyword not found (this is OK). Assuming file is NOT barycentered." | tee -a "$LOGFILE"
    else
        if [[ "$TASSIGN_OUT" == *"BARYCENT"* ]]; then
            echo "❌ $PID ERROR: Event file $EVT_FILE is already barycentered (TASSIGN=BARYCENT)." | tee -a "$LOGFILE"
            echo "   Please re-run nupipeline with barycorr=no for nulccorr to work." | tee -a "$LOGFILE"
            exit 1
        fi
    fi
    # --- End Barycenter Check ---

    INSTRUMENT="FPM${FPM}"

    # Extract Light Curves
    echo "$PID Extracting Light Curves for FPM$FPM..." | tee -a "$LOGFILE"
    for E_BAND in $ENERGY_BANDS; do
        STEMOUT_EBAND=$(echo "$E_BAND" | tr '-' '_')
        STEMOUT="nu${OBS_ID}${FPM}_lc_${STEMOUT_EBAND}keV"
        
        E_LOW_KEV=$(echo "$E_BAND" | cut -d'-' -f1)
        E_HIGH_KEV=$(echo "$E_BAND" | cut -d'-' -f2)
        
        PI_LOW=$(echo "$E_LOW_KEV" | awk '{printf "%.0f\n", ($1 - 1.6) / 0.04}')
        PI_HIGH=$(echo "$E_HIGH_KEV" | awk '{printf "%.0f\n", ($1 - 1.6) / 0.04}')
        
        echo "   Energy Band: $E_BAND keV (PI: $PI_LOW-$PI_HIGH), Bin: $LC_BIN s" | tee -a "$LOGFILE"
        
        nuproducts indir="$PIPELINE_DIR" instrument="$INSTRUMENT" steminputs="nu${OBS_ID}" \
            outdir="$LC_DIR" stemout="$STEMOUT" \
            srcregionfile="$SRC_REG" bkgregionfile="$BKG_REG" \
            runmkarf=no runmkrmf=no \
            binsize="$LC_BIN" pilow="$PI_LOW" pihigh="$PI_HIGH" \
            clobber="$CLOBBER" chatter=3 history=YES >> "$LOGFILE" 2>&1

        if [ $? -ne 0 ]; then
            echo "❌ $PID ERROR: nuproducts failed for FPM$FPM light curve ($E_BAND keV). Check log." | tee -a "$LOGFILE"
        else
             echo "   Light curve created: ${LC_DIR}/${STEMOUT}_sr.lc" | tee -a "$LOGFILE"
        fi
    done

    # Extract Spectrum
    echo "$PID Extracting Spectrum and Response Files for FPM$FPM..." | tee -a "$LOGFILE"
    STEMOUT_SPEC="nu${OBS_ID}${FPM}_spec"

    nuproducts indir="$PIPELINE_DIR" instrument="$INSTRUMENT" steminputs="nu${OBS_ID}" \
        outdir="$SPEC_DIR" stemout="$STEMOUT_SPEC" \
        srcregionfile="$SRC_REG" bkgregionfile="$BKG_REG" \
        runmkarf=yes runmkrmf=yes \
        binsize=-1 \
        clobber="$CLOBBER" chatter=3 history=YES >> "$LOGFILE" 2>&1

    if [ $? -ne 0 ]; then
        echo "❌ $PID ERROR: nuproducts failed for FPM$FPM spectrum extraction. Check log." | tee -a "$LOGFILE"
    else
        echo "   Spectrum products created: ${SPEC_DIR}/${STEMOUT_SPEC}_sr.pha, _bk.pha, .arf, .rmf" | tee -a "$LOGFILE"
        
        # --- Group the source spectrum ---
        echo "   Grouping source spectrum (min ${SPEC_GROUP_COUNTS} counts)..." | tee -a "$LOGFILE"
        
        IN_SPEC="${SPEC_DIR}/${STEMOUT_SPEC}_sr.pha"
        OUT_SPEC="${SPEC_DIR}/${STEMOUT_SPEC}_sr_grp.pha"
        RMF_FILE="${SPEC_DIR}/${STEMOUT_SPEC}_sr.rmf" # Corrected: needs _sr
        
        if [[ ! -f "$IN_SPEC" ]]; then
            echo "   ⚠️ $PID WARNING: Source spectrum $IN_SPEC not found. Skipping grouping." | tee -a "$LOGFILE"
            continue
        fi

        ftgrouppha infile="$IN_SPEC" outfile="$OUT_SPEC" \
            grouptype=optmin groupscale="$SPEC_GROUP_COUNTS" \
            respfile="$RMF_FILE" \
            clobber="$CLOBBER" >> "$LOGFILE" 2>&1 # Removed chatter/history
            
        if [ $? -ne 0 ]; then
            echo "   ⚠️ $PID WARNING: ftgrouppha failed for FPM$FPM. Grouped spectrum not created." | tee -a "$LOGFILE"
        else
            echo "   Grouped spectrum created: ${OUT_SPEC}" | tee -a "$LOGFILE"
        fi
    fi
done # End FPM loop

# --- Post-processing: Apply Barycenter Correction ---
echo "-----------------------------------------------------------------" | tee -a "$LOGFILE"
echo "$PID Applying barycenter correction to final products..." | tee -a "$LOGFILE"

# Find the orbit file in the RAW INPUT directory (auxil)
RAW_AUXIL_DIR="${BASE_INPUT_DIR}/${OBS_ID}/auxil"
ORBIT_FILE=$(find "$RAW_AUXIL_DIR" -name "nu${OBS_ID}*_orb.fits*")

if [[ -z "$ORBIT_FILE" || ! -f "$ORBIT_FILE" ]]; then
    echo "   ⚠️ $PID WARNING: Orbit file not found in $RAW_AUXIL_DIR. Skipping barycenter correction." | tee -a "$LOGFILE"
else
    echo "   Found orbit file: $ORBIT_FILE" | tee -a "$LOGFILE"

    # 1. Barycenter the *light curves*
    echo "   Barycentering light curves..." | tee -a "$LOGFILE"
    for FPM in A B; do
        for E_BAND in $ENERGY_BANDS; do
            STEMOUT_EBAND=$(echo "$E_BAND" | tr '-' '_')
            IN_LC="${LC_DIR}/nu${OBS_ID}${FPM}_lc_${STEMOUT_EBAND}keV_sr.lc"
            OUT_LC="${LC_DIR}/nu${OBS_ID}${FPM}_lc_${STEMOUT_EBAND}keV_sr_bary.lc"
            
            if [[ -f "$IN_LC" ]]; then
                barycorr infile="$IN_LC" outfile="$OUT_LC" \
                    orbitfile="$ORBIT_FILE" ra="${SRC_RA}" dec="${SRC_DEC}" \
                    clobber="$CLOBBER" >> "$LOGFILE" 2>&1
                
                if [ $? -ne 0 ]; then
                    echo "   ⚠️ $PID WARNING: barycorr failed for $IN_LC." | tee -a "$LOGFILE"
                else
                    echo "   Created $OUT_LC" | tee -a "$LOGFILE"
                fi
            else
                echo "   Skipping barycorr: $IN_LC not found." | tee -a "$LOGFILE"
            fi
        done
    done
    
    # 2. Barycenter the *cleaned event files*
    echo "   Barycentering cleaned event files..." | tee -a "$LOGFILE"
    for FPM in A B; do
        IN_EVT_GZ="${PIPELINE_DIR}/nu${OBS_ID}${FPM}01_cl.evt.gz"
        IN_EVT_UNZIPPED="${PIPELINE_DIR}/nu${OBS_ID}${FPM}01_cl.evt"
        OUT_EVT="${PIPELINE_DIR}/nu${OBS_ID}${FPM}01_cl_bary.evt.gz" 
        IN_EVT=""
        if [[ -f "$IN_EVT_GZ" ]]; then
            IN_EVT="$IN_EVT_GZ"
        elif [[ -f "$IN_EVT_UNZIPPED" ]]; then
            IN_EVT="$IN_EVT_UNZIPPED"
        fi
        
        if [[ -n "$IN_EVT" ]]; then 
            if [[ -f "$OUT_EVT" && "$CLOBBER" == "no" ]]; then
                 echo "   $OUT_EVT already exists. Skipping." | tee -a "$LOGFILE"
            else
                echo "   Running barycorr on $IN_EVT..." | tee -a "$LOGFILE"
                barycorr infile="$IN_EVT" outfile="$OUT_EVT" \
                    orbitfile="$ORBIT_FILE" ra="${SRC_RA}" dec="${SRC_DEC}" \
                    clobber="$CLOBBER" >> "$LOGFILE" 2>&1
                
                if [ $? -ne 0 ]; then
                    echo "   ⚠️ $PID WARNING: barycorr failed for $IN_EVT." | tee -a "$LOGFILE"
                else
                    echo "   Created $OUT_EVT" | tee -a "$LOGFILE"
                fi
            fi
        else
            echo "   Skipping barycorr: No event file found for FPM$FPM." | tee -a "$LOGFILE"
        fi
    done
fi
# --- End Barycenter Correction ---


# --- Filter Barycentered Events to Region Files ---
echo "-----------------------------------------------------------------" | tee -a "$LOGFILE"
echo "$PID Filtering barycentered events by region..." | tee -a "$LOGFILE"
echo "   Outputting to: $REGION_DIR" | tee -a "$LOGFILE"

for FPM in A B; do
    IN_BARY_EVT="${PIPELINE_DIR}/nu${OBS_ID}${FPM}01_cl_bary.evt.gz"
    
    if [[ ! -f "$IN_BARY_EVT" ]]; then
        echo "   ⚠️ $PID WARNING: Barycentered event file $IN_BARY_EVT not found. Skipping event filtering for FPM$FPM." | tee -a "$LOGFILE"
        continue
    fi

    # Define output event files in the regions directory
    OUT_SRC_EVT="${REGION_DIR}/nu${OBS_ID}${FPM}_src_bary.evt"
    OUT_BKG_EVT="${REGION_DIR}/nu${OBS_ID}${FPM}_bkg_bary.evt"

    # 1. Extract Source Events
    echo "   Filtering source events for FPM$FPM..." | tee -a "$LOGFILE"
    ftselect "$IN_BARY_EVT[EVENTS]" "$OUT_SRC_EVT" "region($SRC_REG)" clobber="$CLOBBER" history=YES >> "$LOGFILE" 2>&1
    if [ $? -ne 0 ]; then
        echo "   ⚠️ $PID WARNING: ftselect failed for FPM$FPM source events." | tee -a "$LOGFILE"
    else
        echo "   Created $OUT_SRC_EVT" | tee -a "$LOGFILE"
    fi

    # 2. Extract Background Events
    echo "   Filtering background events for FPM$FPM..." | tee -a "$LOGFILE"
    ftselect "$IN_BARY_EVT[EVENTS]" "$OUT_BKG_EVT" "region($BKG_REG)" clobber="$CLOBBER" history=YES >> "$LOGFILE" 2>&1
    if [ $? -ne 0 ]; then
        echo "   ⚠️ $PID WARNING: ftselect failed for FPM$FPM background events." | tee -a "$LOGFILE"
    else
        echo "   Created $OUT_BKG_EVT" | tee -a "$LOGFILE"
    fi
done
# --- End Event Filtering ---


# --- Final Cleanup ---
echo "-----------------------------------------------------------------" | tee -a "$LOGFILE"
echo "$PID Cleaning up auxiliary files..." | tee -a "$LOGFILE"

# Gzip original (non-barycentered) .evt files to save space
echo "   Gzipping original .evt files in $PIPELINE_DIR..." | tee -a "$LOGFILE"
find "$PIPELINE_DIR" -type f -name "*01_cl.evt" -exec gzip -f {} +

# Remove auxiliary .pha files from the light curve directory
echo "   Cleaning $LC_DIR..." | tee -a "$LOGFILE"
find "$LC_DIR" -type f -name "*_lc_*keV_*.pha" -exec rm -f {} +

# Remove auxiliary .lc files from the spectrum directory
echo "   Cleaning $SPEC_DIR..." | tee -a "$LOGFILE"
find "$SPEC_DIR" -type f -name "*_spec_*.lc" -exec rm -f {} +

# Remove all diagnostic plots/images from both directories
find "$LC_DIR" "$SPEC_DIR" -type f \( -name "*.gif" -o -name "*.flc" -o -name "*.img" \) -exec rm -f {} +
echo "   Cleanup complete." | tee -a "$LOGFILE"
# --- End Final Cleanup ---


echo "✅ $PID Product extraction finished for $OBS_ID." | tee -a "$LOGFILE"
exit 0
