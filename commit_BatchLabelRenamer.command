#!/usr/bin/env bash
# Double-clic : commit + push de tout le projet (code, README, captures docs/screenshots) sur GitHub,
# puis, sur confirmation, release vVERSION avec les .dmg (via packaging/publish_release.sh).
# Premier lancement : crée le dépôt git local et le dépôt GitHub PRIVÉ indiqué par REPO (packaging/app.conf).
# Prérequis : gh connecté (gh auth login). Les secrets (.env, data/) sont exclus par .gitignore.
cd "$(dirname "$0")" || exit 1
pause() { echo; read -r -p "Appuyez sur Entrée pour fermer…" _; }
die() { echo; echo "❌ $*"; pause; exit 1; }
ask() { read -r -p "$1 [o/N] " r; [[ "$r" =~ ^[oOyY]$ ]]; }

# shellcheck source=/dev/null
source packaging/app.conf
[[ -n "${REPO:-}" ]] || die "REPO manquant dans packaging/app.conf (ex. REPO=\"compte/depot\")."
command -v gh >/dev/null || die "gh introuvable : brew install gh"
gh auth status >/dev/null 2>&1 || die "gh n'est pas connecté : lancez « gh auth login »."

# 1. Dépôt git local
[[ -d .git ]] || { git init -q -b main && echo "Dépôt git créé."; }

# 2. Garde-fou : aucun secret ni donnée personnelle ne doit partir
for f in .env data data/memory.json data/secret; do
  if [[ -e "$f" ]] && ! git check-ignore -q "$f"; then die "$f n'est pas ignoré par .gitignore : publication refusée."; fi
done

# 3. Tests
echo "==> Tests"
.venv/bin/python -W ignore -m unittest discover -s tests -t . -q 2>&1 | tail -3
[[ ${PIPESTATUS[0]} -eq 0 ]] || die "les tests échouent : rien n'a été commité."

# 4. Commit
git add -A
if git diff --cached --quiet; then
  echo "Rien de nouveau à commiter."
else
  echo; git status --short; echo
  read -r -p "Message du commit [Mise à jour du $(date +%d/%m/%Y)] : " MSG
  git commit -q -m "${MSG:-Mise à jour du $(date +%d/%m/%Y)}" || die "le commit a échoué."
fi

# 5. Dépôt GitHub (créé privé au premier lancement) + push
if ! git remote get-url origin >/dev/null 2>&1; then
  if gh repo view "$REPO" >/dev/null 2>&1; then
    git remote add origin "https://github.com/$REPO.git"
  else
    echo "==> Création du dépôt privé github.com/$REPO"
    gh repo create "$REPO" --private --source . --remote origin \
      --description "Renomme et tague une collection musicale label par label à partir de Discogs (macOS)" \
      || die "création du dépôt GitHub impossible."
  fi
fi
echo "==> Push"
git push -u origin HEAD || die "le push a échoué."
echo "✅ Code poussé : https://github.com/$REPO"

# 6. Release avec le .dmg (facultatif)
TAG="v$VERSION"
if [[ "$(gh release view "$TAG" --repo "$REPO" --json isDraft --jq .isDraft 2>/dev/null)" == "false" ]]; then
  echo "La release $TAG est déjà publiée : augmentez VERSION dans packaging/app.conf (et ajoutez sa section au CHANGELOG) pour en publier une nouvelle."
elif ask "Publier la release $TAG avec le .dmg à télécharger ?"; then
  OPTS=(--skip-tests)
  if [[ -f "dist/$APP_NAME v$VERSION (Apple Silicon).dmg" && -f "dist/$APP_NAME v$VERSION (Intel).dmg" ]] \
     && ask "Réutiliser les .dmg déjà présents dans dist/ (sinon reconstruction) ?"; then
    OPTS+=(--skip-build)
  fi
  bash packaging/publish_release.sh "${OPTS[@]}" || die "la publication de la release n'a pas abouti (relancer ce lanceur reprend le brouillon)."
fi
pause
