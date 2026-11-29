"""The Agent API's tools, resources and prompts, one module per domain (#812).

Each module exposes ``register(r, providers)``; ``build_server()`` in
``agent_api/server.py`` imports every module with a plain ``import`` statement (so
PyInstaller bundles them) and calls them in a fixed order. ``r`` is the
:class:`~open_garden_planner.agent_api.registry.Registrar`; ``providers`` is the
``AgentProviders`` bundle whose callables reach the live plan on the Qt main thread.

A write tool is declared inside an ``if r.writes_active:`` block, one indentation
level deeper than a read tool, as it was inside ``build_server()``. The block is
there for the docstrings: Python 3.11 keeps a docstring's indentation in
``__doc__``, the SDK publishes ``__doc__`` as the tool description, and the golden
surface snapshot (``tests/data/agent_api_surface.json``) pins those descriptions
byte for byte. The registrar enforces the write gate on its own as well: a
``write_token`` tool declared while writes are off is not registered.
"""
