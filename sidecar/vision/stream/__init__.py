"""2-Stage / single-pass continuous stream watcher package.

Public entry: import StreamConfigStore, StreamWatcher, and helpers via vision.stream_watcher.
Invariant: Acyclic layering (config/frame_diff -> watcher_base/tick_* mixins -> facade).
"""
