# BatchLabelRenamer — Design system « Calme »

Stack : Python 3.15 + Tkinter/ttk (Tk 9.1 Aqua). Source unique des tokens : `app/ui/theming.py`.
Références HIG (skill apple-design) : `color.md`, `typography.md`, `layout.md`, `toolbars.md`, `sidebars.md`,
`lists-and-tables.md`, `motion.md`, `loading.md`, `dark-mode.md`.

## 1. Surfaces (nettes, filets 1 px, aucune ombre hors popovers)

| Rôle | Clair | Sombre |
|---|---|---|
| `bg` — fond de fenêtre | `#FBFBFC` | `#101012` |
| `bar` — barre d'outils, sidebar, barre d'état | `#F4F4F6` | `#161618` |
| `content` — liste, modales | `#FFFFFF` | `#1A1A1D` |
| `hairline` — filets 1 px | `#E6E6EA` | `#26262B` |
| `hover` — survol de ligne (sur `bar` : `bar_hover` = mix bar→text 5 %) | `#F2F2F5` | `#212125` |
| `selection` — sélection franche (accent ~12 %), texte `text` | `#E9EAFB` | `#2A2C4A` |

## 2. Texte et signal (contrastes WCAG testés dans `tests/test_design.py`)

| Rôle | Clair | Sombre | Contraste min. |
|---|---|---|---|
| `text` | `#1B1B1F` | `#EDEDF0` | ≥ 4.5 |
| `secondary` | `#62626B` | `#9A9AA4` | ≥ 4.5 |
| `tertiary` — texte NON essentiel (en-têtes, raccourcis, compteurs, lignes manquantes) | `#7C7C86` | `#7D7D88` | ≥ 3.0 |
| `accent` — **seule couleur d'accent** (indigo) | `#5560C9` | `#8B93F0` | ≥ 4.5 |
| `accent_fill` (un seul bouton plein par vue, texte blanc) | `#5E6AD2` | `#5E6AD2` | blanc ≥ 4.5 |
| `success` / `warning` / `error` | `#1A7A3A` / `#9A4A00` / `#C4001A` | `#3DD158` / `#F5A524` / `#FF6B62` | ≥ 4.5 |

Une couleur = un sens. Vert/orange/rouge ne servent qu'aux états. Pas de bleu système : sélection = `selection` + `text`.

## 3. Typographie (police système)

| Style | Taille | Graisse / couleur | Usage |
|---|---|---|---|
| `title` | 12 | semibold | titre dans la barre d'outils |
| `section` | 11 | semibold | titres de section (modales) |
| `body` | 11 | normal | liste, champs |
| `button` | 11 | medium | libellés de boutons |
| `heading` | 10 | normal, `tertiary` | en-têtes de colonnes |
| `meta` | 10 | normal, `secondary`/`tertiary` | métadonnées, statut |
| `num` | 10 | SF Mono → Menlo | compteurs, journal |

Toutes les polices nommées Tk (TkDefaultFont, TkTextFont, TkMenuFont, TkHeadingFont, TkCaptionFont) : 11.
Semibold/medium : `theming._face` sonde `tkfont.families()` (SF Pro Text/Display Semibold|Medium, .SF NS Text, Inter Semi Bold|Medium). Sur cette machine aucune n'est exposée par Tk (SF est invisible, Inter absent) : repli **bold** pour semibold, **normal** pour medium (`root.font_faces` le dit). Helvetica Neue Medium existe mais mélangerait deux familles : non utilisée.

## 4. Mise en page (grille de 4 px : SP1..SP6 = 4, 8, 12, 16, 20, 24)

- Barre d'outils 44 px (padding latéral 16, gaps 12) ; barre d'état 26 px (padding 16, compteur `num` à droite) ; sidebar 200 px (items 28 px, espacés de 2 px, marges 12) ; lignes de liste 32 px, pochette 20 px ; padding des conteneurs/modales 20 (`PAD`) ; marges entre sections 16-24.
- Métadonnées et raccourcis à droite : compteur d'état, nombre de récents (tertiary), « ⌘, » à droite de Settings, accélérateurs des menus.

## 5. Composants

- Boutons (`widgets.Pill`) : rayon 6, hauteur 24 (primary 26), padding horizontal 10, police `button`. Un seul primary par vue. Pastilles de ligne Renommer/Tags/+ SLSK : `plain`, texte `secondary`, renforcé au survol.
- Badge Soulseek présent : « ✓ Soulseek » sur fond mix(content→success, 10 %), texte success ; au survol le libellé devient « Retirer » (texte error, fond error 12 %) — le clic retire.
- Liste : survol `hover`, sélection `selection`, lignes manquantes en `tertiary` (tag `missing`), possédées en `text` avec « ✓ ». RÈGLE ttk : constaté : un tag d'état (even/odd…) avec foreground écrasait `missing` ; les tags d'état (even/odd/hover/renamed/flash…) ne portent donc QUE le fond, la couleur de texte vient du style `Treeview` ou du tag `missing`. La `style.map("Treeview")` ne garde que « selected ».
- Filtres rapides (`app/ui/filters.py`) : rangée 28 px (`FILTERBAR_H`, filet dessous) au-dessus de la liste. Segments « Tout · Possédées · Manquantes · Soulseek » compacts : libellé `body` + compteur `num` (tertiary) ; actif = fond `selection` + texte `text`, inactif = texte `secondary`. Raccourcis ⌘1…⌘4 (menu Présentation). Ne filtre que les lignes racines (`tree.detach`, ordre conservé) ; le filtre persiste après rescan / fusion / tri.
- Recherche (⌘F) : champ 24 px à droite de la rangée, cadre filet 1 px (anneau `accent` au focus), loupe et placeholder « Filtrer… » en `tertiary` ; debounce 120 ms ; sous-chaîne insensible à la casse et aux accents (texte + catno + proposition), combinée au segment ; Échap efface et rend le focus à la liste.
- « Tout ajouter à Soulseek (N) » : bouton `plain` aligné à droite, visible seulement s'il reste des manquantes visibles absentes de Soulseek ; un seul lot `SlskQueue`, sans confirmation (menu Soulseek : « Ajouter toutes les manquantes »).
- Colonnes : Action / ID3 / Soulseek = libellé de pastille le plus long (`font_button`) + padding ; Nom prioritaire (≥ 40 % de la largeur), Proposition ≥ max(100 px, 20 % du flexible). Texte de liste clippé net par Tk (pas de « … » : réécrire le texte des lignes casserait les lectures de `tree.item`). Ligne manquante sélectionnée : tag `missing_sel` (`secondary`, ≥ 4.5:1 sur `selection`). Libellé de statut : occupe l'espace restant, tronqué par « … » (`filters.truncate_text`).
- Sidebar : en-tête « Récents » + compteur, liste défilante (Canvas, molette, sans scrollbar), « × » au survol (zone réservée), menu contextuel (Charger / Copier l'URL / Retirer de la liste), Delete/BackSpace ; pied « ⚙ Settings  ⌘, » sous un filet. Retrait annulable 6 s (bouton « Annuler » dans la barre d'état ou ⌘Z).
- Toplevel (Settings, Tags, Soulseek) : `theming.follow_palette` les recolore au changement d'apparence.

## 6. Mouvement

- Durées 150–200 ms, courbe `cubic-bezier(0.22, 1, 0.36, 1)` (`theming.ease_calm`) ; fondus de couleur, apparition des modales par alpha 0→1, repli de la barre latérale.
- Pression : bouton compressé (~0.98, retrait de 1 px) pendant l'appui.
- Chargements : barre fine en haut de la liste + texte dans la barre d'état ; **aucune fenêtre de chargement** (pas de vol de focus).
- « Réduire les animations » (macOS) : changements instantanés, barre déterminée sans reflet.

## 7. Règle fenêtre / focus (non négociable)

Aucun `lift`, `focus_force`, `grab_set`, `Toplevel`, `messagebox` ou `filedialog` sans action explicite de l'utilisateur (clic, raccourci, menu). Les traitements en arrière-plan ne communiquent que par la barre d'état et la liste. Info-bulles seulement si l'app est active.
