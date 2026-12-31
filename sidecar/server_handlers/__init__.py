"""HTTP route handlers and VisionServiceContext mixins for the GPU Vision Sidecar.

Public entry: composed by sidecar/server.py (which keeps all "/v1/..." route literals verbatim).
Invariant: Acyclic layering (context_* mixins + route handler helpers -> server.py facade).
"""
