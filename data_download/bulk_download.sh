#!/bin/bash

# Nome del file contenente l'elenco dei comandi wget
WGET_LIST="nustar_wget_commands.txt"

# Directory di destinazione dove saranno scaricati i dati
DOWNLOAD_DIR="/heronas/X-Ray/dai/ppanda/repository/ngc7793p13"

# Crea la directory di destinazione se non esiste
mkdir -p "$DOWNLOAD_DIR"
cd "$DOWNLOAD_DIR" || exit

# Controlla se il file con l'elenco dei comandi esiste
if [ ! -f "../$WGET_LIST" ]; then
    echo "Errore: File $WGET_LIST non trovato nella directory superiore."
    exit 1
fi

# Contiamo il numero totale di download da eseguire
TOTAL_DOWNLOADS=$(wc -l < "../$WGET_LIST")
DOWNLOAD_COUNT=0
SUCCESS_COUNT=0
FAILURE_COUNT=0

echo "--- Inizio Download Massivo ---"
echo "Totale comandi da eseguire: $TOTAL_DOWNLOADS"

# Legge il file riga per riga e esegue il comando
while IFS= read -r WGET_COMMAND || [[ -n "$WGET_COMMAND" ]]; do
    
    # Salta le righe vuote o i commenti (prevenzione bug 1)
    [[ -z "$WGET_COMMAND" || "$WGET_COMMAND" =~ ^\#.* ]] && continue
    
    DOWNLOAD_COUNT=$((DOWNLOAD_COUNT + 1))
    
    # CORREZIONE: Usa awk per estrarre l'ObsID e garantire compatibilità (risoluzione bug 2)
    # Estrae l'ultima cartella numerica (ObsID) dalla URL del comando wget
    OBS_ID=$(echo "$WGET_COMMAND" | awk -F'/' '/data\/obs\// {print $(NF-1)}')
    
    echo ""
    echo "----------------------------------------------------"
    echo "Processing Obs $DOWNLOAD_COUNT of $TOTAL_DOWNLOADS (${OBS_ID:-N/A})."
    echo "Progress: $((DOWNLOAD_COUNT * 100 / TOTAL_DOWNLOADS))%"
    echo "----------------------------------------------------"
    
    # Esegue il comando wget con opzioni di ripristino/continua
    $WGET_COMMAND
    
    # Verifica l'esito del comando precedente
    if [ $? -eq 0 ]; then
        SUCCESS_COUNT=$((SUCCESS_COUNT + 1))
        echo "✅ Download ObsID ${OBS_ID:-N/A} completato con successo."
    else
        FAILURE_COUNT=$((FAILURE_COUNT + 1))
        echo "❌ Errore durante il download ObsID ${OBS_ID:-N/A}. Tentare un riavvio (opzione -c è attiva)."
    fi

done < "../$WGET_LIST"

cd ..

echo ""
echo "--- Riepilogo Download ---"
echo "Totale tentativi: $TOTAL_DOWNLOADS"
echo "Download completati (tentativi OK): $SUCCESS_COUNT"
echo "Download falliti (tentativi con errore): $FAILURE_COUNT"

## Verifica Sommaria dell'Integrità (File Count)
EXPECTED_DIRS=$TOTAL_DOWNLOADS
ACTUAL_DIRS=$(find "$DOWNLOAD_DIR" -mindepth 1 -maxdepth 1 -type d | wc -l)

echo "Verifica Integrità (Conteggio cartelle):"
echo "Cartelle NuSTAR create: $ACTUAL_DIRS / $EXPECTED_DIRS"

if [ "$ACTUAL_DIRS" -eq "$EXPECTED_DIRS" ]; then
    echo "👍 Integrità di base OK: Tutte le directory di ObsID sembrano essere presenti."
else
    echo "⚠️ Avviso: $ACTUAL_DIRS cartelle trovate, attese $EXPECTED_DIRS. Controllare i log di errore."
fi

echo "--- Fine Script ---"

