# R009 instance synchronization experiment — not integrated

This isolated model explores the per-instance revision and generation commit barrier in R009 BF007. Run `python3 -m unittest -q test_sync` in this directory. Eleven deterministic asyncio tests pass on Python 3.9; there are no device, network, external dependency, or elevated permission requirements.

It models a single `CapabilitySync` per instance and generation: event watermark is independent from the committed snapshot revision, valid events invalidate the prior view, and snapshot refresh is single-flight. An older snapshot is discarded and refetched until it meets both the observed and committed revision. Fetch failure makes the instance unavailable without an infinite retry; a new event (including a duplicate when invalid) or an explicit query initiates another attempt. Reconnection increments an internal epoch and invalidates old results. The callback is deliberately a synchronous test hook, not an MCP notification implementation.

No product file or formal task state has been changed. It has not been independently reviewed or integrated into the R008 registry, transport, protocol, MCP sessions, notification queue or binding epoch. It does not enforce protocol validation, bounded event scheduling, true time limits or cancellation safety of remote resources. The return view is not defensively copied. Tests use deterministic fakes for the network and do not establish real cross-language, multi-session, device or complete R009 behavior. Re-evaluate against the final R008 implementation and reviewed design before integrating.

SHA-256: sync.py 742c65fd8193f3aaef2e85046dfef2c9e7dd3deb539e0fae13946d712c3443d9; test_sync.py 0f1e94c0a30468cfad15cf563db03624ca8b0aa214b6bbb1bc76d0e16ea87617.
