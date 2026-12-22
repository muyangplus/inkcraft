"""MCP server that lets AI assistants prepare handwriting layouts.

``tools`` defines the tools over the REST API, ``http`` serves them at ``/mcp`` inside the main
process, and ``python -m inkcraft.mcp_server`` bridges them to clients that only speak stdio.
"""
