#!/bin/bash
# Double-clic : aperçu de la synchro data/recherches.txt -> Wishlist SoulseekQt, puis confirmation avant écriture.
# Option : glisser un autre fichier .txt en argument. Pour aussi retirer les absentes : ajouter --supprimer-absentes.
cd "$(dirname "$0")" || exit 1
SRC="${1:-data/recherches.txt}"
.venv/bin/python -W ignore tools/soulseek_wishlist.py "$SRC" --appliquer "${@:2}"
code=$?
[ $code -ne 0 ] && echo "Code de sortie : $code (voir data/logs/soulseek_wishlist.log)"
read -r -p "Entrée pour fermer"
