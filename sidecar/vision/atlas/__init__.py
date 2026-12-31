"""Generic multi-game Visual Atlas (DINOv2 ONNX + OCR + auto-discovery) package.

Public entry: import GameAtlasStore and helpers via vision.game_atlas.
Invariant: Acyclic layering (config/visual_checks/formatters -> store_* mixins -> facade).
"""
