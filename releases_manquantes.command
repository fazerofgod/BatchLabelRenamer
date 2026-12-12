#!/bin/bash
# Double-clic : sorties d'un label Discogs absentes du dossier local -> data/recherches.txt (après confirmation).
cd "$(dirname "$0")" || exit 1
read -r -p "Glisse ici le dossier du label puis Entrée : " DIR
DIR="${DIR%"${DIR##*[![:space:]]}"}"   # espace final ajouté par le glisser-déposer
DIR="${DIR//\\/}"                       # échappements ajoutés par Terminal (espaces, crochets…)
read -r -p "URL (ou id) Discogs du label : " LABEL
.venv/bin/python -W ignore tools/releases_manquantes.py "$DIR" --label "$LABEL" --ecrire
code=$?
[ $code -ne 0 ] && echo "Code de sortie : $code"
read -r -p "Entrée pour fermer"
