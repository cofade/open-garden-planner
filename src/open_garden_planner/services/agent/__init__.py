"""The service half of the Agent API (#813): the garden curation (``domain``),
the file exports and the canvas render.

They live below ``agent_api`` because ``ui/operations`` needs them and ``ui`` may not
import ``agent_api``. The old ``agent_api.<module>`` paths are aliases of these
modules (see each ``agent_api`` shim).
"""
