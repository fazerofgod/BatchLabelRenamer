# BatchLabelRenamer

Application macOS pour ranger une collection de musique **label par label** à partir de [Discogs](https://www.discogs.com) : elle propose des noms de dossiers et de pistes propres, écrit les tags ID3 et repère les releases qui manquent encore.

![Fenêtre principale](docs/screenshots/fenetre-principale.png)

## Télécharger

➡️ **[Dernière version (.dmg)](../../releases/latest)** — Apple Silicon et Intel.

La version est affichée dans le titre de la fenêtre et dans Réglages ; elle s'incrémente à chaque commit (`commit_BatchLabelRenamer.command`, source : `VERSION` de `packaging/app.conf`).

Ouvrir le `.dmg`, glisser **BatchLabelRenamer** dans Applications. Au premier lancement, renseigner un jeton Discogs dans **Réglages** (⌘,) — à créer sur [discogs.com/settings/developers](https://www.discogs.com/settings/developers).

## Principe

1. **Choisir un label** Discogs (URL ou recherche par nom) et le **dossier local** qui contient ses releases, par exemple `[RF] Royal Flush Records/`.
2. L'app **charge le catalogue** du label sur Discogs et **associe chaque sous-dossier** à sa release grâce au numéro de catalogue (`[RF002] …`).
3. Pour chaque release et chaque piste, elle **propose un nom normalisé** (`[RF002] The Funksters - Essential Grooves Part 1 (1999)`, `01 - Artiste - Titre.mp3`) : un clic sur **Renommer** l'applique.
4. **Tags** ouvre l'éditeur ID3 pré-rempli (artiste, titre, label, année, pochette).
5. Les releases absentes du disque apparaissent dans **Manquantes** ; **+ SLSK** les ajoute à la liste de souhaits de SoulseekQt.

Le label actif (nom + URL Discogs) est mémorisé : la barre **Mes labels** (ordre manuel, menu ⋯ : renommer, supprimer, monter/descendre) permet de passer d'un label à l'autre en un clic. La taille du texte se règle de 8 à 16 px dans Réglages > Interface & Apparence.

### Ajouter un label

⌘N ouvre **Nouveau label** avec la liste des dossiers du dossier parent (ceux déjà ajoutés sont grisés ; **Changer…** choisit un autre parent, **Autre dossier…** un dossier hors liste). Un dossier ou un label déjà présent est refusé. On part du **dossier local** : le nom du label est déduit du dossier (`[RF] Royal Flush Records` → « Royal Flush Records », modifiable), la recherche Discogs démarre aussitôt et propose les correspondances avec leur logo et un lien **Voir sur Discogs ↗**. L'URL peut être saisie à la main. **Ajouter et analyser** associe le dossier au label et le scanne immédiatement.

![Nouveau label](docs/screenshots/nouveau-label.png)

### Mode sombre

![Mode sombre](docs/screenshots/mode-sombre.png)

## Fonctions

- Renommage des dossiers de releases et des pistes, avec prévisualisation et motifs personnalisables
- Éditeur de tags ID3 et pochettes (Discogs, fichier local)
- Filtres **Tout / Possédées / Manquantes / Soulseek** (⌘1–⌘4) et recherche (⌘F)
- Ajout des releases manquantes à la liste de souhaits SoulseekQt
- Interface native macOS, clair/sombre automatique

## Depuis les sources

```bash
./run.sh            # crée .venv (Python avec Tk ≥ 8.6), installe requirements.txt, lance l'app
```

Copier `.env.example` en `.env` et y mettre `DISCOGS_TOKEN="…"`.

| Lanceur | Rôle |
|---|---|
| `start.command` | lance l'app depuis les sources |
| `build_BatchLabelRenamer.command` | construit les `.dmg` (Apple Silicon + Intel) dans `dist/` |
| `commit_BatchLabelRenamer.command` | tests, commit + push GitHub, puis (au choix) release avec le `.dmg` |
| `publish_BatchLabelRenamer.command` | release GitHub seule (build + `.dmg`) |
| `releases_manquantes.command` | liste en ligne de commande les releases manquantes d'un label |
| `soulseek_wishlist.command` | envoie `data/recherches.txt` vers la liste de souhaits SoulseekQt |

Tests : `.venv/bin/python -m unittest discover tests`
