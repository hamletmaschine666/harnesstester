"""Interactive terminal (``harnesstester`` without arguments).

Design: ``plans/2026-12-17T09-00-00Z_tui-design.md``. ``core`` decides (pure, frozen values),
``views`` turns values into rich renderables, ``shell`` is the only code that does I/O.
"""
