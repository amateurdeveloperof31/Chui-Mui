"""Chui-Mui design tokens: the single source for colour, shape and type.

Change values here to retheme the app; ``ui/theme.py`` and every painted
component read from this module.
"""

# --------------------------------------------------------------- surfaces
SURFACE = "#EEF3F9"          # app background and raised neumorphic surfaces
SURFACE_INSET = "#E6EDF6"    # pressed-in fields
SURFACE_HOVER = "#F2F6FB"
SURFACE_SOFT = "#E2ECFB"     # icon badges, soft highlights
SURFACE_SELECTED = "#DCE9FC"
SURFACE_BUBBLE = "#F6F9FD"   # assistant message bubbles

# Neumorphic light sources: light from the top-left, shade to the bottom-right.
SHADOW_DARK = (163, 177, 198)    # RGB, alpha applied per component
SHADOW_LIGHT = (255, 255, 255)
HIGHLIGHT_EDGE = (255, 255, 255, 200)

# ------------------------------------------------------------------ brand
PRIMARY = "#3278E8"
PRIMARY_HOVER = "#4284EB"
PRIMARY_PRESSED = "#2869CF"
PRIMARY_DISABLED = "#AFC3DE"
PRIMARY_TEXT = "#155FD0"

# ------------------------------------------------------------------- text
TEXT_STRONG = "#102C55"
TEXT = "#18345D"
TEXT_BODY = "#294B78"
TEXT_SECONDARY = "#557096"
TEXT_MUTED = "#7890AF"
TEXT_FAINT = "#8A9CB5"
TEXT_ON_PRIMARY = "#FFFFFF"

# ----------------------------------------------------------------- status
SUCCESS = "#21A36E"
WARNING = "#E2A03F"
DANGER = "#D95468"

# ----------------------------------------------------------------- shapes
RADIUS_PANEL = 28
RADIUS_CARD = 22
RADIUS_FIELD = 20
RADIUS_PILL = 17
RADIUS_BADGE = 13

DEPTH_LOW = 4
DEPTH_MID = 6
DEPTH_HIGH = 8

# ------------------------------------------------------------------- type
FONT_FAMILY = '"Segoe UI Variable Text", "Segoe UI", "Inter", sans-serif'
FONT_SIZE_BODY = 14
FONT_SIZE_SMALL = 12
FONT_SIZE_CAPTION = 11
FONT_SIZE_TITLE = 22
FONT_SIZE_SECTION = 21
FONT_SIZE_DISPLAY = 38
