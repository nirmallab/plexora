"""The SCIMAP notebook's server half. Nothing here imports `scimappro` at module level."""

import warnings

# pandas 3 calls `df[key] = value` chained assignment when the frame has few references and is not a local of
# the calling Python frame. Inside SCIMAP Pro's compiled modules both hold for every plain column assignment:
# compiled code keeps one reference fewer and has no Python frame, so pandas looks at the nearest Python one
# (the Plexora line that called SCIMAP Pro) and warns there, once per line -- a false alarm, and the assignment
# is made. Ignored only where it is put on Plexora's own lines. Plexora's code has none of its own: its whole
# test suite passes with the warning raised as an error against SCIMAP Pro run from source (2026-12-11).
# Matched by message, so pandas without the class still imports this.
warnings.filterwarnings("ignore", message=r"A value is being set on a copy of a DataFrame or Series through "
                        r"chained assignment", module=r"plexora(\.|$)")
