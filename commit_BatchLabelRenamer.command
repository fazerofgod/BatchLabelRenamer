#!/usr/bin/env bash
# Double-clic : commit + push de tout le projet (code, README, captures docs/screenshots) sur GitHub,
# puis, sur confirmation, release vVERSION avec les .dmg (via packaging/publish_release.sh).
# Premier lancement : crée le dépôt git local et le dépôt GitHub PRIVÉ indiqué par REPO (packaging/app.conf).
# Prérequis : gh connecté (gh auth login). Les secrets (.env, data/) sont exclus par .gitignore.
cd "$(dirname "$0")" || exit 1
pause() { echo; read -r -p "Appuyez sur Entrée pour fermer…" _; }
die() { echo; echo "❌ $*"; pause; exit 1; }
ask() { read -r -p "$1 [o/N] " r; [[ "$r" =~ ^[oOyY]$ ]]; }

# --- Versionnage (BEGIN versionnage : extrait tel quel par les tests) ---
# bump_version X.Y.Z[-suffixe] p|m|M -> nouvelle version (le suffixe de pré-version est retiré avant l'incrément)
bump_version() {
  local IFS=.; local a b c; read -r a b c <<<"${1%%-*}"
  case "$2" in m) echo "$a.$((b+1)).0" ;; M) echo "$((a+1)).0.0" ;; *) echo "$a.$b.$((c+1))" ;; esac
}
# write_version NEW MSG CONF CHANGELOG : VERSION dans app.conf (commentaire conservé) + section du CHANGELOG
write_version() {
  local new="$1" msg="$2" conf="$3" log="$4" head="## $1 — $(date +%F)"
  sed -i '' -E "s/^VERSION=\"[^\"]*\"/VERSION=\"$new\"/" "$conf"
  [[ -f "$log" ]] || return 0
  if grep -q '^## Non publié' "$log"; then
    HEAD="$head" awk '!d && /^## Non publié/{print ENVIRON["HEAD"]; d=1; next} {print}' "$log" > "$log.tmp" && mv "$log.tmp" "$log"
  else
    HEAD="$head" M="$msg" awk '{print} !d && /^# Changelog/{print ""; print ENVIRON["HEAD"]; print ""; print "- " ENVIRON["M"]; d=1}' "$log" > "$log.tmp" && mv "$log.tmp" "$log"
  fi
}
# --- END versionnage ---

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
  MSG="${MSG:-Mise à jour du $(date +%d/%m/%Y)}"
  NEW="$(bump_version "$VERSION" p)"
  echo "Version actuelle $VERSION → nouvelle $NEW."
  read -r -p "[Entrée] = correctif ($NEW), m = mineure ($(bump_version "$VERSION" m)), M = majeure ($(bump_version "$VERSION" M)), s = ne pas changer : " CH
  case "$CH" in s|S) ;; *)
    [[ "$CH" == m || "$CH" == M ]] && NEW="$(bump_version "$VERSION" "$CH")"
    write_version "$NEW" "$MSG" packaging/app.conf CHANGELOG.md
    source packaging/app.conf; git add -A
    MSG="v$VERSION — $MSG" ;;
  esac
  git commit -q -m "$MSG" || die "le commit a échoué."
  [[ "$CH" == s || "$CH" == S ]] || git rev-parse -q --verify "refs/tags/v$VERSION" >/dev/null \
    || git tag -a "v$VERSION" -m "Version $VERSION"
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
git push -u origin HEAD --follow-tags || die "le push a échoué."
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
