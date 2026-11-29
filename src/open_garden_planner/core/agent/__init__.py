"""The Qt-free half of the Agent API (#813): the wire schema, the snapshot
mapping and queries, the history read, and the create/edit validators.

They live below ``agent_api`` because ``ui/operations`` needs them and ``ui`` may not
import ``agent_api``. The old ``agent_api.<module>`` paths are aliases of these
modules (see each ``agent_api`` shim).
"""
