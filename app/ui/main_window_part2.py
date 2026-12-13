from __future__ import annotations

"""
MixinLayoutAndStyles (part2)
- Auto-fit des colonnes du Treeview (Nom / Proposition s'ajustent, Action / ID3 fixes)
- Chevrons personnalisés pour l'expansion (►/▼) à la place de l'indicateur natif
- Ajustement de la fenêtre pour garder le footer visible et dimension à la taille du contenu
- Sans effet de bord si la méthode est déjà fournie par un autre mixin

À intégrer en héritant dans MainApp:
class MainApp(..., MixinLayoutAndStyles, ...):
    ...

Dépendances: Pillow (PIL) pour générer les petites icônes.
"""

import logging
from typing import Optional

from PIL import Image, ImageDraw, ImageFont, ImageTk
import tkinter as tk
from tkinter import ttk

log = logging.getLogger(__name__)


class MixinLayoutAndStyles:
    # Références internes pour images (éviter le garbage collector tkinter)
    _img_ind_closed: Optional[ImageTk.PhotoImage] = None
    _img_ind_open: Optional[ImageTk.PhotoImage] = None

    # ---------- Colonnes ----------
    def _auto_fit_columns(self) -> None:
        """
        Répartit la largeur disponible du Treeview:
        - Action et ID3 conservent leur largeur actuelle (et minwidth)
        - Le reste est partagé entre la colonne Nom (#0) et "proposal"
        Appelle cette méthode sur <Configure>, open/close, select...
        """
        try:
            if not hasattr(self, "tree"):
                return
            self.update_idletasks()
            total = max(200, self.tree.winfo_width())

            # Largeurs fixes actuelles pour action/id3
            try:
                w_action = int(self.tree.column("action", width=None) or 180)
            except Exception:
                w_action = 180
            try:
                w_id3 = int(self.tree.column("id3", width=None) or 110)
            except Exception:
                w_id3 = 110

            try:
                w_slsk = int(self.tree.column("slsk", width=None) or 110)
            except Exception:
                w_slsk = 110
            fixed = w_action + w_id3 + w_slsk + 30  # marges internes
            avail = max(120, total - fixed)

            # Partage 50/50 (ajustable si besoin)
            w0 = int(avail * 0.5)  # Nom
            w1 = avail - w0        # Proposition

            self.tree.column("#0", width=w0, anchor="w")
            self.tree.column("proposal", width=w1, anchor="w")

            # Optionnel: réaligner les overlays si le mixin existe
            if hasattr(self, "_schedule_reflow_overlays"):
                self._schedule_reflow_overlays(60)
        except Exception as e:
            log.debug("_auto_fit_columns KO: %s", e)

    # ---------- Indicateurs (chevrons) ----------
    def _arrow_pil(self, opened: bool) -> Image.Image:
        """Triangle ►/▼ 14 px (dessiné à 4x puis réduit : anticrénelé) en couleur `secondary` de la palette."""
        k, c = 4, self.winfo_rgb(self.palette.secondary)
        img = Image.new("RGBA", (14 * k, 14 * k), (0, 0, 0, 0))
        pts = [(3, 4), (11, 4), (7, 10)] if opened else [(4, 3), (10, 7), (4, 11)]
        ImageDraw.Draw(img).polygon([(x * k, y * k) for x, y in pts], fill=(c[0] // 257, c[1] // 257, c[2] // 257, 255))
        return img.resize((14, 14), Image.LANCZOS)

    def _recolor_indicators(self) -> None:
        """Appelé par apply_palette : repeint les images existantes (les éléments ttk les référencent)."""
        if self._img_ind_closed is not None:
            self._img_ind_closed.paste(self._arrow_pil(False))
            self._img_ind_open.paste(self._arrow_pil(True))

    def _install_indicator_glyphs(self) -> None:
        """
        Remplace l'indicateur Treeview natif par une image:
        ► (fermé) / ▼ (ouvert). Fallback si le thème refuse l'override.

        À appeler après la création du Treeview.
        """
        try:
            style = ttk.Style(self)
            cur_theme = style.theme_use()

            # Mémorise les images pour éviter leur GC ; recolorées en place par _recolor_indicators
            self._img_ind_closed = ImageTk.PhotoImage(self._arrow_pil(False))
            self._img_ind_open = ImageTk.PhotoImage(self._arrow_pil(True))
            self._img_ind_leaf = ImageTk.PhotoImage(Image.new("RGBA", (14, 14), (0, 0, 0, 0)))

            # Essaye d'override l'élément Treeitem.indicator
            try:
                style.element_create(
                    "Treeitem.indicator",
                    "image",
                    self._img_ind_closed,
                    ("leaf", self._img_ind_leaf),
                    ("open", self._img_ind_open),
                )
                log.debug("Indicator override via Treeitem.indicator réussi (thème: %s).", cur_theme)
                return
            except Exception:
                pass

            # Fallback: crée un layout custom s'il est nécessaire
            try:
                # nom en « *Treeitem.indicator » : ttk::treeview::Press ne bascule qu'un élément ainsi nommé ; « leaf » = pistes sans chevron
                style.element_create("Youpi.Treeitem.indicator", "image", self._img_ind_closed,
                                     ("leaf", self._img_ind_leaf), ("open", self._img_ind_open))
                layout = [
                    ("Treeitem.padding", {
                        "sticky": "nswe",
                        "children": [
                            ("Youpi.Treeitem.indicator", {"side": "left", "sticky": ""}),
                            ("Treeitem.image", {"side": "left", "sticky": ""}),
                            ("Treeitem.text", {"side": "left", "sticky": "w"}),
                        ],
                    })
                ]
                style.layout("Youpi.Treeview.Item", layout)
                style.layout("Youpi.Treeview", style.layout("Treeview"))
                # Si self.tree existe, applique le style
                if hasattr(self, "tree"):
                    self.tree.configure(style="Youpi.Treeview")
                log.debug("Indicator override via Youpi.Treeview (fallback) appliqué.")
            except Exception:
                log.debug("Impossible d'installer les glyphes indicateurs (fallback).")
        except Exception as e:
            log.debug("_install_indicator_glyphs KO: %s", e)

    # ---------- Fenêtre ----------
    def _ensure_footer_visible(self) -> None:
        """
        Ajuste la hauteur de la fenêtre pour s'assurer que le footer ne sort pas de l'écran.
        """
        try:
            self.update_idletasks()
            header_h = self.header.winfo_height() if hasattr(self, "header") else 56
            table_h = self.tree.winfo_height() if hasattr(self, "tree") else 300
            footer_h = self.footer.winfo_height() if hasattr(self, "footer") else 56
            paddings = 30
            need_h = header_h + table_h + footer_h + paddings

            cur_w, cur_h = self.winfo_width(), self.winfo_height()
            if need_h > cur_h:
                self.geometry(f"{cur_w}x{need_h + 8}")
        except Exception as e:
            log.debug("_ensure_footer_visible KO: %s", e)

    def _resize_to_content(self, approx_rows: int | None = None) -> None:
        """
        Ne force plus de hauteur après scan (le footer, packé en side="bottom", reste visible,
        et la taille/minsize sont posées une fois dans MainApp.__init__). Conservé pour compatibilité.
        """
        return
        try:  # code historique (inaccessible)
            self.update_idletasks()
            rows = approx_rows if approx_rows is not None else (
                max(8, len(self.tree.get_children(""))) if hasattr(self, "tree") else 10
            )
            header_h = self.header.winfo_height() if hasattr(self, "header") else 56
            footer_h = self.footer.winfo_height() if hasattr(self, "footer") else 56
            rowh = int(getattr(self, "ROWH", 72))
            center_h = min(14 * rowh, rows * rowh)
            total_h = header_h + center_h + footer_h + 30

            sh = self.winfo_screenheight()
            height = min(total_h, int(sh * 0.9))
            width = self.winfo_width()
            self.geometry(f"{width}x{height}")
        except Exception as e:
            log.debug("_resize_to_content KO: %s", e)
