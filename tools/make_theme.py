"""Build templates/theme.json: customtkinter's defaults (radius, borders, colours) matched to the app's design tokens.

    python tools/make_theme.py

Every widget the app does not style itself (and every one a future screen forgets to style) then still looks like the
rest: 8 px corners, 1 px quiet borders, neutral dropdowns, a blue ACCENT for ticks / switches / selected tabs, and red
kept for the one main action. Keep the colours in step with the tokens at the top of client_intake.pyw.
"""
import json
from pathlib import Path

import customtkinter

BG = ["#FBEEE3", "#1C1410"]
SURFACE = ["#FFF8F2", "#2A1E17"]
SURFACE_ALT = ["#FFEFE3", "#33251C"]
FIELD = ["#FFFFFF", "#3A2B21"]
BORDER = ["#EBCFBB", "#4A372B"]
TEXT = ["#3B2A20", "#F3E6DC"]
MUTED = ["#8C6F5B", "#C2A894"]
PRIMARY = ["#E0452B", "#EE5C42"]
PRIMARY_HOVER = ["#C23A22", "#D44D35"]
ACCENT = ["#D9622B", "#F08A5D"]
ACCENT_HOVER = ["#BF5322", "#E07A4C"]
HOVER = ["#FFE6D6", "#3D2D23"]

SRC = Path(customtkinter.__file__).parent / "assets" / "themes" / "blue.json"
OUT = Path(__file__).resolve().parent.parent / "templates" / "theme.json"


def main():
    t = json.loads(SRC.read_text(encoding="utf-8"))
    t["CTkFrame"].update(corner_radius=20, border_width=0, fg_color=SURFACE, top_fg_color=SURFACE_ALT,
                         border_color=BORDER)
    t["CTkButton"].update(corner_radius=20, border_width=0, fg_color=PRIMARY, hover_color=PRIMARY_HOVER,
                          border_color=BORDER, text_color=["#FFFFFF", "#FFFFFF"], text_color_disabled=MUTED)
    t["CTkEntry"].update(corner_radius=14, border_width=1, fg_color=FIELD, border_color=BORDER, text_color=TEXT,
                         placeholder_text_color=MUTED)
    t["CTkComboBox"].update(corner_radius=14, border_width=1, fg_color=FIELD, border_color=BORDER, button_color=BORDER,
                            button_hover_color=MUTED, text_color=TEXT)
    t["CTkOptionMenu"].update(corner_radius=14, fg_color=FIELD, button_color=BORDER, button_hover_color=MUTED,
                              text_color=TEXT)
    t["CTkSegmentedButton"].update(corner_radius=18, border_width=0, fg_color=SURFACE_ALT, selected_color=ACCENT,
                                   selected_hover_color=ACCENT_HOVER, unselected_color=SURFACE_ALT,
                                   unselected_hover_color=HOVER, text_color=TEXT)
    t["CTkCheckBox"].update(corner_radius=5, border_width=2, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                            border_color=MUTED, checkmark_color=["#FFFFFF", "#FFFFFF"], text_color=TEXT)
    t["CTkRadioButton"].update(fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=MUTED, text_color=TEXT)
    t["CTkSwitch"].update(progress_color=ACCENT, fg_color=["#E0C2AC", "#5A4435"], button_color=["#FFFFFF", "#E6EAF0"],
                          button_hover_color=["#F3F5F8", "#FFFFFF"], text_color=TEXT)
    t["CTkTextbox"].update(corner_radius=14, border_width=1, fg_color=FIELD, border_color=BORDER, text_color=TEXT)
    t["CTkScrollbar"].update(button_color=["#E8C9B3", "#5A4435"], button_hover_color=["#D9AE90", "#7A5C48"])
    t["CTkProgressBar"].update(progress_color=ACCENT)
    t["CTkFont"] = {"family": "Segoe UI", "size": 14, "weight": "normal"}
    OUT.write_text(json.dumps(t, indent=2), encoding="utf-8")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
