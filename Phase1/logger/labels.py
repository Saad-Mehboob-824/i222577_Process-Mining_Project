"""Turn UI elements into short, repeatable activity labels.

Process discovery (Alpha, Inductive Miner) treats every distinct activity label
as a separate step, so labels must repeat across cases: "Click button 'Save'"
yes, "Click text '<a whole paragraph>'" no. Only real controls keep their
name in the label; the rest are labelled by type alone.
"""
import re

# Controls a user deliberately operates. Their names are UI labels, not content.
ACTIONABLE = {
    "button", "splitbutton", "menuitem", "tabitem", "hyperlink", "listitem",
    "checkbox", "radiobutton", "combobox", "treeitem", "headeritem", "dataitem",
    "edit",  # text boxes: the name is the field's label ("Search", "File name")
}

# Structural containers: a short name ("Chat messages", "Navigation") is kept as
# an attribute for context, never used in the label.
STRUCTURAL_NAME_MAX = 40

# Text and documents: the name *is* the content (a paragraph, a document body).
CONTENT_TYPES = {"text", "document"}

MAX_LABEL_NAME = 40

# A "control" name longer than this is content, not a label: a list item that
# holds a whole chat message, a link wrapping a paragraph. Dropped like text.
CONTENT_NAME_MIN = 60


def short_type(control_type_name):
    """'ButtonControl' -> 'button'."""
    return (control_type_name or "").replace("Control", "").lower()


def _is_content(name):
    return len(name) > CONTENT_NAME_MIN


def normalize_name(name):
    """Make a control name stable across repetitions: numbers become '#', long names are cut."""
    if not name:
        return ""
    name = re.sub(r"\s+", " ", name).strip()
    name = re.sub(r"\d+", "#", name)
    if len(name) > MAX_LABEL_NAME:
        name = name[:MAX_LABEL_NAME].rstrip() + "…"
    return name


def element_fields(etype, name):
    """Which name to store in the log for this element (privacy filter)."""
    if not name or etype in CONTENT_TYPES:
        return None
    name = re.sub(r"\s+", " ", name).strip()
    if etype in ACTIONABLE:
        return None if _is_content(name) else name
    if len(name) <= STRUCTURAL_NAME_MAX:
        return name
    return None


def element_label(etype, name):
    """The part of an activity label that names the element."""
    if etype in ACTIONABLE and name and not _is_content(name):
        return f"{etype} '{normalize_name(name)}'"
    return etype or "element"
