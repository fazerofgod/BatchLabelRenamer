# Changelog

## 1.0.1 — 2026-12-13

- Fenêtre « Nouveau label » : dossiers triés par ordre lexicographique (noms commençant par un caractère spécial en premier, sans tenir compte de la casse ni des accents) ; le premier dossier libre qui suit celui du label actif est présélectionné, avec son nom et sa recherche Discogs.
- `start.command` : la fenêtre Terminal se ferme toute seule, sans confirmation, quand on ferme l'app.
- Barre latérale « Mes labels » (ex-« Récents ») : la liste des labels que vous gérez, dans votre ordre (charger un label ne le déplace plus ; un nouveau label est ajouté en fin ; plus de limite de nombre). Image du label à gauche du nom, menu « ⋯ » (ou clic droit) : Renommer…, Supprimer… (confirmation, aucun fichier touché), Monter / Monter tout en haut / Descendre / Descendre tout en bas, Trier par ordre alphabétique ; le menu du sélecteur de label suit le même ordre.
- Réglages > Interface & Apparence : « Taille du texte » réglable de 8 à 16 px (curseur au point près, 13 px par défaut, bouton « Par défaut »), aperçue en direct (Annuler la restaure) à toute l'interface ; la hauteur des lignes de la liste s'adapte.
- Version affichée dans l'app ; incrémentée automatiquement à chaque commit.
- Correction : l'app pouvait se figer (puis planter à la fermeture) quand un traitement en arrière-plan écrivait dans le journal en même temps que l'interface.
- Nouveau label centré sur le dossier local : sélecteur de dossier à l'ouverture, nom déduit du dossier (modifiable), suggestions Discogs avec vignette et lien « Voir sur Discogs ↗ », URL manuelle ; « Ajouter et analyser » associe le dossier et le scanne aussitôt.
- Nouveau label : liste des dossiers du dossier parent (dossiers déjà ajoutés grisés, plus d'ouverture automatique du sélecteur) ; un dossier ou un label déjà présent dans l'app est refusé, et signalé dans les suggestions Discogs.
- Clic sur l'image d'une release, du label (en-tête) ou d'un label de « Mes labels » : aperçu en grand dans la fenêtre, en pleine résolution (l'original Discogs remplace la vignette dès qu'il arrive ; une pochette locale est montrée telle quelle). Fermeture par clic ou Échap. Le Finder d'une release reste sur son bouton dossier.
- Correction : le chevron d'une release l'ouvre et la ferme à nouveau au clic ; plus de chevron devant les pistes.
- Ouverture d'une release plus rapide : elle s'ouvre aussitôt (« Chargement des pistes… », chevron conservé) et sa tracklist Discogs ne fait plus la queue derrière l'analyse du label en arrière-plan (≈ 7,7 s → 2 s mesurés pendant un chargement).
- Soulseek à l'unité : chaque piste dépliée a son bouton « + SLSK », y compris les pistes des releases manquantes et les pistes absentes d'une release possédée. Sur une compilation, la recherche prend l'artiste de la piste et non « Various ». Les pistes déjà présentes dans la Wishlist affichent « ✓ Soulseek ».
- Fluidité : la Wishlist SoulseekQt n'est plus décodée à chaque vérification, seulement quand le fichier change (≈ 0,2 s de calcul qui ralentissait l'interface, 8 fois par chargement). Tags MP3 et pochettes (recherche, lecture, décodage) sont traités hors de l'interface ; l'animation de survol ne recolore plus que la ligne survolée.

## 1.0.0 — 2026-12-11

Première version publiée.

- Renommage des releases et des pistes d'un label à partir du catalogue Discogs.
- Éditeur de tags ID3 et pochettes.
- Filtres Tout / Possédées / Manquantes / Soulseek, recherche, barre Récents.
- Nouveau label (⌘N) : recherche Discogs pendant la saisie, suggestion avec logo, URL manuelle.
- Nom et URL du label synchronisés dans l'en-tête, la barre latérale et les tags.
- Ajout des releases manquantes à la liste de souhaits SoulseekQt.
- Application macOS (Apple Silicon et Intel), clair/sombre.
