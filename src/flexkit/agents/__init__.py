"""Expose SimpleService actions to LLM agents (tool specs, optional MCP server).

Trust model: in-process and trusted. Only services the host explicitly passes
are reachable; there is no JWT or caller identity. Never pass vault handles or
services that need per-user authorization — route those through the HTTP API.
"""
