"""Check for new releases and install them.

The running server only checks and downloads (`service`). Files are replaced by
``python -m inkcraft.update``, which the Windows launcher runs before the server starts: nothing is
in use then, and no writing job can be interrupted. `bundle` and `apply` use the standard library
only, so that step holds no third-party package open while dependencies are upgraded.
"""
