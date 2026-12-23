"""One module per AI. To add one, write providers/<name>.py with:

    ID, NAME        short id (also its theme in themes.py) and the label on the switch
    available()     True if this AI is set up on this computer
    snapshot()      dict from common.build(...)
    sign_in()       optional: start a browser sign-in, return the process

and add it to ALL below. The rest of the app needs no changes.
"""
from . import claude, codex

ALL = [claude, codex]


def enabled():
    """Providers to show: config.PROVIDERS ("auto" = every one that is set up here), never empty."""
    from config import PROVIDERS
    if PROVIDERS != "auto":
        picked = [p for p in ALL if p.ID in PROVIDERS]
    else:
        picked = [p for p in ALL if p.available()]
    return picked or [claude]
