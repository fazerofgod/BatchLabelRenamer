#!/bin/bash
# Double-clique pour lancer l'app en arrière-plan (détachée),
# et minimiser le Terminal (macOS).

cd "$(dirname "$0")"

# Optionnel: titre de la fenêtre Terminal
echo -ne "\033]0;BatchLabelRenamer\007"

# Lancer run.sh en mode Quick (pas de prompt), détaché ; sortie dans data/logs/start.log
mkdir -p data/logs
if [ ! -x .venv/bin/python ] || ! .venv/bin/python -c 'import tkinter,sys; sys.exit(0 if tkinter.TkVersion >= 8.6 else 1)' >/dev/null 2>&1; then
  echo "Première installation… voir data/logs/start.log"
fi
nohup ./run.sh --quick >data/logs/start.log 2>&1 &

# Attendre un peu que la fenêtre Tk apparaisse
sleep 1.2

# Minimiser le Terminal. Aucune mise au premier plan forcée de l'app :
# Tk active sa fenêtre une seule fois au lancement ; une boucle « frontmost » volait le focus.
osascript <<'APPLESCRIPT' >/dev/null 2>&1
tell application "Terminal"
	try
		if (count of windows) > 0 then set miniaturized of front window to true
	end try
end tell
APPLESCRIPT

exit 0
