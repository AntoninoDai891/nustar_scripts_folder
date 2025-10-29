#!/bin/bash
# =============================================================
# NuSTAR Pipeline Log Checker (Robust Loop Version)
# =============================================================

# Use less strict error checking initially for debugging
# set -euo pipefail 
set -u # Only exit on unset variables

# --- Input Validation ---
if [[ $# -lt 1 ]]; then
  echo "Usage: $0 <config_file> [--failed-only]"
  exit 1
fi

CONFIG_FILE="$1"
FAILED_ONLY=false
if [[ "${2:-}" == "--failed-only" ]]; then
  FAILED_ONLY=true
fi

# --- Load Configuration ---
if [[ ! -f "$CONFIG_FILE" ]]; then
  echo "Configuration file not found: $CONFIG_FILE"
  exit 1
fi
source "$CONFIG_FILE"
if [[ -z "${BASE_OUTPUT_DIR:-}" ]]; then
  echo "BASE_OUTPUT_DIR not set in config file: $CONFIG_FILE"
  exit 1
fi

# --- Setup ---
LOG_ROOT_DIR="$BASE_OUTPUT_DIR"
REPORT_FILE="./pipeline_log_report.txt"
> "$REPORT_FILE"

# --- Colors ---
RED=$(tput setaf 1 || true); GREEN=$(tput setaf 2 || true)
YELLOW=$(tput setaf 3 || true); BOLD=$(tput bold || true); RESET=$(tput sgr0 || true)

# --- Initial Report Header ---
echo "Scanning logs for source: ${SOURCE_NAME:-M82_X2}" | tee -a "$REPORT_FILE"
echo "Log files root dir: $LOG_ROOT_DIR" | tee -a "$REPORT_FILE"
echo "Report: $REPORT_FILE" | tee -a "$REPORT_FILE"
echo "------------------------------------------------------------" | tee -a "$REPORT_FILE"

# --- Counters ---
ok_count=0
fail_count=0
unknown_count=0

# --- Error Patterns ---
FATAL_PATTERN="nupipeline_.*ERROR|nupipeline failed for|ERROR: running 'nuscreen'|nuscreen_.*Error:|PIL initialization failed|PIL ERROR|Task .* terminating with status|segmentation fault|Input parameter .* out of range|ffchdu|ffmahd"
DIAG_PATTERN="Permission denied|Operation not permitted|FITSIO status|Invalid parameter|hkfile|cannot create|clobber=no|File not found|No such file|No such device|Error while closing HDU|Error in extractor"

# --- Helper Function ---
log_line() { printf "%s\n" "$1" | tee -a "$REPORT_FILE"; }

# --- Main Processing Loop (Using Process Substitution) ---
processed_count=0
while IFS= read -r log_file; do
  ((processed_count++))
  echo "DEBUG: Processing log file #$processed_count: $log_file" # Debugging line

  obsid=$(basename "$log_file" | sed 's/_processing\.log//')
  
  # --- Check 1: Explicit Success ---
  if grep -q "Exit with no errors" "$log_file"; then
    suspicious_errors=$(grep -Ei "FITSIO status|Error Status Returned|Error while closing HDU" "$log_file" | \
                        grep -vE 'Error while closing HDU: 0' || true | \
			grep -vE 'Error Status Returned : 2' || true)
    if [[ -n "$suspicious_errors" ]]; then
      echo -e "${RED}❌ $obsid → FAILED (Potenziali errori FITSIO/I/O interni)${RESET}"
      log_line "❌ $obsid → FAILED (Potenziali errori FITSIO/I/O interni)"
      echo "$suspicious_errors" | head -n 20 | sed 's/^/    /' >> "$REPORT_FILE"
      ((fail_count++))
    else
      echo -e "${GREEN}✅ $obsid → OK (pipeline exited cleanly)${RESET}"
      log_line "✅ $obsid → OK (pipeline exited cleanly)"
      ((ok_count++))
    fi
  # --- Check 2: Explicit Fatal Error ---
  elif grep -Eiq "$FATAL_PATTERN" "$log_file"; then
    fatal_snips=$(grep -Ei "$FATAL_PATTERN" "$log_file" | head -n 20 | sed 's/^/    /')
    echo -e "${RED}❌ $obsid → FAILED (terminazione fatale: ${fatal_snips%%$'\n'*})${RESET}"
    log_line "❌ $obsid → FAILED (terminazione fatale)"
    log_line "$fatal_snips"
    diag_snips=$(grep -Ei "$DIAG_PATTERN" "$log_file" | head -n 10 | sed 's/^/    /' || true)
    if [[ -n "$diag_snips" ]]; then
      log_line "    Diagnostics:"
      log_line "$diag_snips"
    fi
    ((fail_count++))
  # --- Check 3: Generic Errors (Fallback) ---
  else
    err_lines=$(grep -iE "(Error|failed|failure|Permission denied|FITSIO|not permitted|cannot|Invalid parameter|Error Status Returned)" "$log_file" | \
                grep -viE "no errors|without errors|Exit with no errors" || true)
    if [[ -n "$err_lines" ]]; then
      echo -e "${RED}❌ $obsid → FAILED (errore non classificato)${RESET}"
      log_line "❌ $obsid → FAILED (errore non classificato)"
      echo "$err_lines" | head -n 30 | sed 's/^/    /' >> "$REPORT_FILE"
      ((fail_count++))
    else
      # No success, no fatal, no generic error found
      echo -e "${YELLOW}⚠️  $obsid → UNKNOWN (Log incompleto o stato ambiguo)${RESET}"
      log_line "⚠️ $obsid → UNKNOWN (Log incompleto o stato ambiguo)"
      ((unknown_count++))
    fi
  fi
  echo "DEBUG: Finished processing $obsid" # Debugging line

# Use process substitution instead of pipe
done < <(find "$LOG_ROOT_DIR" -mindepth 3 -maxdepth 3 -type f -name "*processing.log" -print | sort)


# --- Final Summary ---
echo "" | tee -a "$REPORT_FILE"
echo "============================================================" | tee -a "$REPORT_FILE"
echo "Total log files processed: $processed_count" | tee -a "$REPORT_FILE" # Added total count
echo "Summary: Successful=$ok_count  Failed=$fail_count  Unknown/Incomplete=$unknown_count" | tee -a "$REPORT_FILE"
echo "Report saved to: $REPORT_FILE" | tee -a "$REPORT_FILE"

# --- Optional: Output only failed ObsIDs ---
if [[ "$FAILED_ONLY" == true ]]; then
  echo ""
  echo "${BOLD}Failed ObsIDs:${RESET}"
  awk '/^❌/ {print $2}' "$REPORT_FILE"
fi

# Restore stricter error checking if desired after debugging
# set -eo pipefail
