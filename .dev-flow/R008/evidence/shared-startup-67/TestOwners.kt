package com.pantas.debug.controlplane.flutter

/** Test-only shorthand; every model instance still receives a distinct local host authority. */
internal fun SharedStartup(factory: () -> SharedStartup.Resource): SharedStartup =
    SharedStartup(factory, SharedStartup.HostAuthority())

internal fun SharedStartup(factory: () -> SharedStartup.Resource, verifier: (SharedStartup.Engine, Any) -> Boolean): SharedStartup =
    SharedStartup(factory, verifier, SharedStartup.HostAuthority())
