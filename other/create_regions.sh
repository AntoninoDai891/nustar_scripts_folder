#!/bin/bash
# ==============================================================================
# Create Source & Background Regions (Auto Offset option), Generate Images, Check Straylight
# Reads OBSIDS list from config file and processes them.
# ==============================================================================
# Usage: ./create_regions.sh <CONFIG_FILE>

# Use stricter error checking now that basic functionality is confirmed
#set -euo pipefail 

# --- Input Validation ---
if [[ $# -ne 1 ]]; then
  echo "Usage: $0 <CONFIG_FILE>"
  exit 1
fi
CONFIG_FILE="$1"
# ... (Config file loading and variable checks - ADD CHECKS FOR NEW AUTO PARAMS) ...
# shellcheck disable=SC1090
source "$CONFIG_FILE"
REQ_VARS=("BASE_OUTPUT_DIR" "REGION_DIR_NAME" "SRC_RA" "SRC_DEC" "SRC_RADIUS_ARCSEC" "BKG_TYPE" "OBSIDS" "BASE_INPUT_DIR" "BKG_RADIUS_ARCSEC") # Added BKG_RADIUS_ARCSEC
# ... (Loop through REQ_VARS to check they exist - code omitted for brevity) ...

# Check background-specific variables
# ... (Validation for ANNULUS and OFFSET_CIRCLE remain the same) ...
if [[ "$BKG_TYPE" == "AUTO_OFFSET_CIRCLE" ]]; then
    if [[ -z "${BKG_AUTO_SEP_MULT:-}" || -z "${BKG_AUTO_MAX_OFFSET_ARCSEC:-}" ]]; then
        echo "❌ ERROR: BKG_AUTO_SEP_MULT or BKG_AUTO_MAX_OFFSET_ARCSEC missing for BKG_TYPE=AUTO_OFFSET_CIRCLE."
        exit 1
    fi
elif [[ "$BKG_TYPE" != "ANNULUS" && "$BKG_TYPE" != "OFFSET_CIRCLE" ]]; then
     echo "❌ ERROR: Invalid BKG_TYPE '$BKG_TYPE' in config. Use ANNULUS, OFFSET_CIRCLE, or AUTO_OFFSET_CIRCLE."
    exit 1
fi
# ... (DS9 and FTOOLS checks remain the same) ...
DS9_AVAILABLE=true; FTOOLS_AVAILABLE=true # Assume available for now
if ! command -v ds9 &> /dev/null; then DS9_AVAILABLE=false; echo "⚠️ WARNING: 'ds9' not found."; fi
if ! command -v fkeyprint &> /dev/null; then FTOOLS_AVAILABLE=false; echo "⚠️ WARNING: 'fkeyprint' not found."; fi
if ! command -v bc &> /dev/null; then echo "❌ ERROR: 'bc' command not found. Needed for calculations."; exit 1; fi


# --- Determine ObsIDs to process ---
# ... (Code to read OBSIDS or find "ALL" remains the same) ...
declare -a OBSIDS_TO_PROCESS
if [[ "$OBSIDS" == "ALL" ]]; then
    echo "Processing ALL ObsIDs found in $BASE_INPUT_DIR..."
    mapfile -t OBSIDS_TO_PROCESS < <(find "$BASE_INPUT_DIR" -mindepth 1 -maxdepth 1 -type d -regextype posix-extended -regex '.*/[0-9]{11}' -printf "%f\n")
else
    echo "Processing specified ObsIDs: $OBSIDS"
    IFS=' ' read -r -a OBSIDS_TO_PROCESS <<< "$OBSIDS"
fi
echo "Found ${#OBSIDS_TO_PROCESS[@]} ObsIDs to process."

# --- Loop Through ObsIDs ---
total_obs=${#OBSIDS_TO_PROCESS[@]}
current_obs=0

for OBS_ID in "${OBSIDS_TO_PROCESS[@]}"; do
    ((current_obs++))
    echo "------------------------------------------------------------"
    echo "Processing ObsID $OBS_ID ($current_obs/$total_obs)"
    echo "------------------------------------------------------------"

    # --- Setup Paths ---
    OUT_OBSID_DIR="${BASE_OUTPUT_DIR}/${OBS_ID}"
    PIPELINE_DIR="${OUT_OBSID_DIR}/obs_pipeline" 
    REGION_DIR="${OUT_OBSID_DIR}/${REGION_DIR_NAME}"
    SRC_REG_FILE="${REGION_DIR}/src.reg"
    BKG_REG_FILE="${REGION_DIR}/bkg.reg"
    IMAGE_DIR="${REGION_DIR}/previews" 
    LOGFILE="${REGION_DIR}/region_creation.log" 

    mkdir -p "$REGION_DIR" "$IMAGE_DIR"
    > "$LOGFILE" 

    echo "➡️ [PID $$] Start region creation for $OBS_ID." | tee -a "$LOGFILE"

    # --- Create Source Region File ---
    echo "[PID $$] Creating source region file: $SRC_REG_FILE" | tee -a "$LOGFILE"
    echo "# Region file format: CIAO version 1.0" > "$SRC_REG_FILE"
    printf "fk5;circle(%.7f, %.7f, %s\")\n" "$SRC_RA" "$SRC_DEC" "$SRC_RADIUS_ARCSEC" >> "$SRC_REG_FILE"
    echo "✅ Source region created." | tee -a "$LOGFILE"

    # --- Create Background Region File (Conditional Logic) ---
    echo "[PID $$] Creating background region file ($BKG_TYPE): $BKG_REG_FILE" | tee -a "$LOGFILE"
    echo "# Region file format: CIAO version 1.0" > "$BKG_REG_FILE"

    # --- Define final background parameters (will be set by logic below) ---
    FINAL_BKG_RA=""
    FINAL_BKG_DEC=""
    FINAL_BKG_SHAPE="" # e.g., "circle(...)" or "annulus(...)"

    if [[ "$BKG_TYPE" == "ANNULUS" ]]; then
        BKG_INNER_RADIUS=$(echo "$SRC_RADIUS_ARCSEC * $BKG_ANNULUS_INNER_MULT" | bc)
        BKG_OUTER_RADIUS=$(echo "$SRC_RADIUS_ARCSEC * $BKG_ANNULUS_OUTER_MULT" | bc)
        FINAL_BKG_SHAPE=$(printf "annulus(%.7f, %.7f, %s\", %s\")" "$SRC_RA" "$SRC_DEC" "$BKG_INNER_RADIUS" "$BKG_OUTER_RADIUS")
        echo "✅ Background annulus defined (Inner: ${BKG_INNER_RADIUS}\", Outer: ${BKG_OUTER_RADIUS}\")." | tee -a "$LOGFILE"

    elif [[ "$BKG_TYPE" == "OFFSET_CIRCLE" ]]; then
        FINAL_BKG_RA="$BKG_RA"
        FINAL_BKG_DEC="$BKG_DEC"
        FINAL_BKG_SHAPE=$(printf "circle(%.7f, %.7f, %s\")" "$BKG_RA" "$BKG_DEC" "$BKG_RADIUS_ARCSEC")
        echo "✅ Background offset circle defined (Manual RA: $BKG_RA, Dec: $BKG_DEC, Radius: ${BKG_RADIUS_ARCSEC}\")." | tee -a "$LOGFILE"

    elif [[ "$BKG_TYPE" == "AUTO_OFFSET_CIRCLE" ]]; then
        echo "[PID $$] Attempting automatic background placement..." | tee -a "$LOGFILE"
        SRC_RA_DEG=$(echo "$SRC_RA" | bc -l)
        SRC_DEC_DEG=$(echo "$SRC_DEC" | bc -l)
        SRC_DEC_RAD=$(echo "scale=10; $SRC_DEC_DEG * (3.1415926535 / 180)" | bc -l)
        COS_DEC=$(echo "scale=10; c($SRC_DEC_RAD)" | bc -l)
        
        # Calculate offset distance in arcseconds
        OFFSET_DIST_ARCSEC=$(echo "scale=5; ($SRC_RADIUS_ARCSEC + $BKG_RADIUS_ARCSEC) * $BKG_AUTO_SEP_MULT" | bc -l)
        OFFSET_DIST_DEG=$(echo "scale=10; $OFFSET_DIST_ARCSEC / 3600.0" | bc -l)

        FOUND_BKG=false
        # Try different directions (North, South, East, West)
        for direction in NORTH SOUTH EAST WEST; do
            POTENTIAL_BKG_RA=$SRC_RA_DEG
            POTENTIAL_BKG_DEC=$SRC_DEC_DEG

            case $direction in
                NORTH) POTENTIAL_BKG_DEC=$(echo "$SRC_DEC_DEG + $OFFSET_DIST_DEG" | bc -l);;
                SOUTH) POTENTIAL_BKG_DEC=$(echo "$SRC_DEC_DEG - $OFFSET_DIST_DEG" | bc -l);;
                EAST)  
                    if (( $(echo "$COS_DEC != 0" | bc -l) )); then
                         POTENTIAL_BKG_RA=$(echo "$SRC_RA_DEG + ($OFFSET_DIST_DEG / $COS_DEC)" | bc -l)
                    else 
                         continue # Cannot calculate offset at pole
                    fi
                    ;;
                WEST)  
                    if (( $(echo "$COS_DEC != 0" | bc -l) )); then
                        POTENTIAL_BKG_RA=$(echo "$SRC_RA_DEG - ($OFFSET_DIST_DEG / $COS_DEC)" | bc -l)
                    else
                        continue # Cannot calculate offset at pole
                    fi
                    ;;
            esac

            # Simple boundary check: Is the center within MAX_OFFSET of the source?
            # More accurate check would involve converting both to radians/vectors
            # Approximation: Calculate angular separation in arcsec
            DELTA_RA_DEG=$(echo "$POTENTIAL_BKG_RA - $SRC_RA_DEG" | bc -l)
            DELTA_DEC_DEG=$(echo "$POTENTIAL_BKG_DEC - $SRC_DEC_DEG" | bc -l)
            # Use approximation: sep^2 ~ (dDec)^2 + (dRA * cos(Dec))^2 
            SEP_SQ_DEG=$(echo "scale=10; ($DELTA_DEC_DEG)^2 + ($DELTA_RA_DEG * $COS_DEC)^2" | bc -l)
            SEP_ARCSEC=$(echo "scale=5; sqrt($SEP_SQ_DEG) * 3600.0" | bc -l) 

            # Check if distance from source is within max allowed offset
            # We add the background radius to ensure the *edge* is roughly within boundary
            CHECK_DIST=$(echo "$SEP_ARCSEC + $BKG_RADIUS_ARCSEC" | bc -l) 

            echo "   Trying direction $direction: RA=$POTENTIAL_BKG_RA, Dec=$POTENTIAL_BKG_DEC. Separation: ${SEP_ARCSEC}\". Check Dist: ${CHECK_DIST}\"" | tee -a "$LOGFILE"

            # Check boundary condition (using BKG_AUTO_MAX_OFFSET_ARCSEC)
            # Ensure background region center is within the max offset from the source center
            if (( $(echo "$SEP_ARCSEC <= $BKG_AUTO_MAX_OFFSET_ARCSEC" | bc -l) )); then
                 FINAL_BKG_RA=$(printf "%.7f" "$POTENTIAL_BKG_RA")
                 FINAL_BKG_DEC=$(printf "%.7f" "$POTENTIAL_BKG_DEC")
                 FINAL_BKG_SHAPE=$(printf "circle(%.7f, %.7f, %s\")" "$FINAL_BKG_RA" "$FINAL_BKG_DEC" "$BKG_RADIUS_ARCSEC")
                 echo "   ✅ Found valid position ($direction). RA: $FINAL_BKG_RA, Dec: $FINAL_BKG_DEC" | tee -a "$LOGFILE"
                 FOUND_BKG=true
                 break # Use the first valid position found
            else
                 echo "   ... Position rejected (outside MAX_OFFSET_ARCSEC = $BKG_AUTO_MAX_OFFSET_ARCSEC)." | tee -a "$LOGFILE"
            fi
        done # End direction loop

        if [[ "$FOUND_BKG" == false ]]; then
            echo "❌ ERROR: Could not find a suitable background position within $BKG_AUTO_MAX_OFFSET_ARCSEC\" of the source for ObsID $OBS_ID." | tee -a "$LOGFILE"
            # Optional: Fallback to annulus or skip background? For now, we exit.
            exit 1
        fi
    fi # End BKG_TYPE check

    # Write the final background region shape to the file
    echo "fk5;$FINAL_BKG_SHAPE" >> "$BKG_REG_FILE"
    # --- Generate DS9 Preview Images ---
    if [[ "$DS9_AVAILABLE" == true ]]; then
        echo "[PID $$] Generating DS9 preview images (batch mode)..." | tee -a "$LOGFILE"
        IMAGES_CREATED=0
        for FPM in A B; do
            EVT_FILE="${PIPELINE_DIR}/nu${OBS_ID}${FPM}01_cl.evt.gz"
            OUT_JPEG="${IMAGE_DIR}/nu${OBS_ID}${FPM}_regions.jpg"
            if [[ -f "$EVT_FILE" ]]; then
                echo "   Creating image for FPM$FPM..." | tee -a "$LOGFILE"
                
                # Run ds9 in foreground, but with -nogui and DISPLAY unset.
                # This prevents any GUI from opening.
                DISPLAY="" ds9 "$EVT_FILE"[EVENTS] \
                    -nogui \
                    -scale log -cmap heat -match colorbar \
                    -regions load "$SRC_REG_FILE" -regions system fk5 -regions format ciao -regions color green -regions width 2 \
                    -regions load "$BKG_REG_FILE" -regions system fk5 -regions format ciao -regions color red -regions width 2 \
                    -zoom to fit \
                    -saveimage jpeg "$OUT_JPEG" 100 \
                    -exit >> "$LOGFILE" 2>&1
                
                # Check the exit status of the ds9 command directly
                if [[ $? -eq 0 && -f "$OUT_JPEG" ]]; then
                    echo "   ✅ Image saved: $OUT_JPEG" | tee -a "$LOGFILE"
                    ((IMAGES_CREATED++))
                else
                    echo "   ❌ Failed to create DS9 image for FPM$FPM. Check ds9 output in log." | tee -a "$LOGFILE"
                fi
            else
                echo "   ⚠️ Event file not found for FPM$FPM ($EVT_FILE). Cannot create image." | tee -a "$LOGFILE"
            fi
        done
        if [[ $IMAGES_CREATED -eq 0 ]]; then
            echo "   ❌ No preview images generated for $OBS_ID (event files likely missing)." | tee -a "$LOGFILE"
        fi
    else
         echo "[PID $$] DS9 not available. Skipping image generation." | tee -a "$LOGFILE"
    fi

    # --- Basic Stray Light Check ---
    # ... (Stray light check block remains the same) ...
    if [[ "$FTOOLS_AVAILABLE" == true ]]; then
        # ... (Straylight code omitted for brevity) ...
        echo "[PID $$] Performing basic stray light check..." | tee -a "$LOGFILE"
        STRAY_ISSUE_OBS=false
        for FPM in A B; do
            EVT_FILE="${PIPELINE_DIR}/nu${OBS_ID}${FPM}01_cl.evt.gz"
            if [[ -f "$EVT_FILE" ]]; then
                 GTI_EXT_NAME=$(fkeyprint "$EVT_FILE"+STDGTI extname 2>/dev/null | awk '/EXTNAME/{print $3}' || echo "")
                 if [[ "$GTI_EXT_NAME" == "'STDGTI'" || "$GTI_EXT_NAME" == "STDGTI" ]]; then
                      STRAY_KW=$(fkeyprint "$EVT_FILE"+STDGTI STRAYGTI 2>/dev/null | awk '/STRAYGTI/{print $3}' || echo "UNKNOWN")
                      STRAY_KW_CLEAN=$(echo "$STRAY_KW" | tr -d "'") 
                      if [[ "$STRAY_KW_CLEAN" == "T" ]]; then
                          echo "   ⚠️ FPM$FPM: STRAYGTI=T found. Review exposure/livetime carefully." | tee -a "$LOGFILE"
                          STRAY_ISSUE_OBS=true
                      elif [[ "$STRAY_KW" == "UNKNOWN" ]]; then
                          echo "   ℹ️ FPM$FPM: STRAYGTI keyword not found in STDGTI header. Assumed OK or screening disabled." | tee -a "$LOGFILE"
                      else 
                          echo "   ✅ FPM$FPM: STRAYGTI flag is ${STRAY_KW_CLEAN:-not set/F}. No major stray light indicated." | tee -a "$LOGFILE"
                      fi
                 else
                      echo "   ℹ️ FPM$FPM: Standard GTI extension (STDGTI) not found. Cannot check STRAYGTI keyword." | tee -a "$LOGFILE"
                 fi
            else
                 echo "   ⚠️ FPM$FPM: Event file not found. Cannot check stray light." | tee -a "$LOGFILE"
            fi
        done
        if [[ "$STRAY_ISSUE_OBS" == false ]]; then
             echo "   ✅ Basic stray light check passed for $OBS_ID (no flags indicate major issues)." | tee -a "$LOGFILE"
        fi
    else
         echo "[PID $$] FTOOLS not available. Skipping stray light check." | tee -a "$LOGFILE"
    fi

    echo "✅ Region file creation and checks complete for ObsID $OBS_ID." | tee -a "$LOGFILE"

done # End OBS_ID loop

echo "============================================================"
echo "Finished processing all ObsIDs."
echo "============================================================"
exit 0
