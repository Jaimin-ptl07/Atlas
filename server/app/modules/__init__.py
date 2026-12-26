"""Atlas domain modules (modular monolith, ADR-0010).

A module's public interface is what its package ``__init__`` exports.
Other modules import from ``app.modules.<name>`` only, never from its
internals. tests/unit/test_architecture.py enforces this.
"""
