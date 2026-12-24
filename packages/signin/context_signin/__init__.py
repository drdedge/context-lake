"""Optional sign-in modules for the Enterprise Context Lake.

The lake never imports this package unless ``AUTH_MODE`` asks for it. A module only answers "who is
this?" (``context_core.access.SignedIn``). What that person may see is decided by the lake.
"""
