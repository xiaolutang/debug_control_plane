# R009 protocol laboratory — not integrated

This isolated candidate is copied from the current R008 working-tree v1 codec. It does not modify product files, R009 frozen documents, tasks or checkpoint; R008 is still the prerequisite for formal R009 execution.

`protocol.py` retains `(1,)` as the default accepted protocol set. Callers can explicitly opt into `(1, 2)` for the controlled transition or `(2,)` for final-only checks; the `capabilitiesChanged` frame exists only in v2 and uses the documented `instanceId`, `generation`, and `registryRevision` fields. The v2 registry revision has the JSON-safe upper bound; v1 behavior and `FIELDS` are preserved. This switch is not wired into any actual server/client, nor is flipping one constant an adequate v2 migration: BF013 must update all endpoints, tests, and fixtures atomically after BF012 transition.

Run from this directory:

```
HUB_FIXTURES_ROOT=/Users/shzj/txl/debug_control_plane/fixtures/hub-v1 python3 -m unittest -v test_protocol_v1 test_protocol_v2
```

23 tests passed (9 copied v1 tests and 14 new v2 tests), including 1,000 interleaved threaded decode operations; this has no socket, device, or Flutter dependency. The copied v1 test imports `debug_control_plane/hub/protocol.py` from this directory, while new tests import the top-level `protocol.py`; both code files must remain identical.

Limitations: This codec cannot enforce a connection's negotiated version or verify that instance/generation matches the actual socket; server/session state must do so. No real mixed-version hello or close, protocol error frame, actual app/client disconnect and incompatible-stop-retry, peer fixture, MCP tool change notification, page lifecycle, revision synchronization, native outbox or multi-session isolation was exercised. V1 oversized revision remains accepted to preserve current behavior; only registryRevision is newly bounded for v2 here. Cross-language safe generation/scopeRevision boundary must be settled against R008's delivered protocol rather than inferred. This is preliminary, not a released API or a substitute for independent review or R009 acceptance.

Hashes at validation: protocol.py b17adbad18dc8b562db89aeb3d70f30b82112fbbf64d06e7d5c25c7f9908224f; test_protocol_v2.py 57f04008a28ca6c47d6c3e6090b02532cf9cd5fbc87a9b5ce381382f495d0b01; recompute before review. The task plan must be revalidated against R008's eventual shipped source before adoption.
