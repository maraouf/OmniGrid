"""Forget everything read from the database.

For the two operations that change stored data behind the normal setters'
backs: restoring a backup and importing a config snapshot. Without this the
app keeps answering from what it read before, some of it until a restart.
"""
from __future__ import annotations


def drop_all_caches() -> None:
    """Clear every in-process copy of stored data. Safe from any thread."""
    from logic import auth, db, gather, oidc, portainer, registry
    db.invalidate_settings_cache()
    auth.invalidate_auth_settings_cache()
    auth.invalidate_user_profile()
    oidc.invalidate_cache()
    portainer.invalidate_portainer_cache()
    registry.invalidate_auth_caches()
    gather.forget_cached_snapshots()
    try:
        from main_pkg.apps_routes import invalidate_host_provider_cache
        invalidate_host_provider_cache()
    except ImportError:
        pass  # running without the web app (a script, a test)
