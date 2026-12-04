import XCTest

final class HubRegistryTests: XCTestCase {
    func testNewRegistryStartsEmpty() {
        let snapshot = HubRegistry().snapshot()
        XCTAssertEqual(snapshot.revision, 0)
        XCTAssertTrue(snapshot.capabilities.isEmpty)
    }
}

private extension HubRegistry {
    @discardableResult
    func add(_ id: String, page: String? = nil, value: String = "") throws -> Selector {
        var declaration: Object = ["id": id, "description": value]
        if let page = page {
            declaration["scope"] = "page"
            declaration["pageId"] = page
        }
        return try register(declaration) { _, _, reply in reply(.success(value)) }
    }
}

extension HubRegistryTests {
    private func assertFailure<T>(_ expected: HubRegistry.Failure, _ operation: @autoclosure () throws -> T,
                                  file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertThrowsError(try operation(), file: file, line: line) {
            XCTAssertEqual($0 as? HubRegistry.Failure, expected, file: file, line: line)
        }
    }

    func testRegistrationSnapshotsAndReplacementSelector() throws {
        let r = HubRegistry()
        let path = NSMutableArray(array: ["old"])
        _ = try r.register(["id": "app", "resources": [["path": path]]]) { _, _, reply in reply(.success(0)) }
        let old = try r.add("editor", page: "one", value: "old")
        let other = try r.add("editor", page: "two", value: "other")
        let before = r.snapshot()
        path.add("mutation")
        let close = try r.closeBegin(old)
        XCTAssertTrue(try r.closeAwait(close, until: .now()))
        XCTAssertEqual(r.snapshot().revision, 4)
        XCTAssertEqual(r.snapshot().capabilities.count, 2)
        let replacement = try r.add("editor", page: "one", value: "new")
        XCTAssertEqual(before.revision, 3)
        XCTAssertEqual((before.capabilities[0]["resources"] as? [[String: [String]]])?.first?["path"], ["old"])
        XCTAssertEqual(before.capabilities[1]["description"] as? String, "old")
        XCTAssertEqual(r.snapshot().revision, 5)
        XCTAssertEqual(r.snapshot().capabilities.last?["description"] as? String, "new")
        assertFailure(.gone, try r.invoke(old, request: [:]) { _ in XCTFail() })
        for (selector, value) in [(replacement, "new"), (other, "other")] {
            var values = [String?]()
            try r.invoke(selector, request: [:]) { values.append((try? $0.get()) as? String) }
            XCTAssertEqual(values, [value])
        }
    }

    func testInstallBaselineAndPostInstallCommit() throws {
        let r = HubRegistry()
        let before = expectation(description: "before install")
        let after = expectation(description: "after install woke connection")
        let start = DispatchSemaphore(value: 0)
        let finished = expectation(description: "both commits")
        DispatchQueue.global().async {
            _ = try? r.add("before")
            before.fulfill()
            guard start.wait(timeout: .now() + 2) == .success else { return }
            _ = try? r.add("after")
            finished.fulfill()
        }
        wait(for: [before], timeout: 2)
        let install = try r.install(generation: 3, wake: { connection in
            XCTAssertEqual(connection.generation as? Int, 3)
            after.fulfill()
        }, close: {})
        XCTAssertEqual(install.baseline.revision, 1)
        XCTAssertEqual(install.baseline.capabilities.first?["id"] as? String, "before")
        XCTAssertNil(r.takeBatch(install.connection))
        start.signal()
        wait(for: [after, finished], timeout: 2)
        XCTAssertEqual(r.snapshot().revision, 2)
        XCTAssertEqual(r.takeBatch(install.connection)?.revision, 2)
        r.stop(install.connection)
    }

    func testConcurrentSnapshotCopiesMatchTheirRevision() {
        let r = HubRegistry()
        let count = 100
        let group = DispatchGroup()
        let start = DispatchSemaphore(value: 0)
        for writer in [false, true] {
            group.enter()
            DispatchQueue.global().async {
                defer { group.leave() }
                guard start.wait(timeout: .now() + 2) == .success else { return XCTFail("start") }
                for index in 1...count {
                    if writer { _ = try? r.add("cap-\(index)") }
                    let snapshot = r.snapshot()
                    XCTAssertEqual(snapshot.capabilities.compactMap { $0["id"] as? String },
                                   (0..<snapshot.revision).map { "cap-\($0 + 1)" })
                }
            }
        }
        start.signal()
        start.signal()
        XCTAssertEqual(group.wait(timeout: .now() + 5), .success)
        XCTAssertEqual(r.snapshot().revision, count)
    }

    func testIdleWriterWakesAndContinuesAfterActualCompletion() throws {
        let r = HubRegistry()
        let writer = DispatchQueue(label: "registry.test.socket")
        let idle = expectation(description: "writer consumed baseline")
        let first = expectation(description: "first write submitted")
        let second = expectation(description: "highest revision written and confirmed")
        let allowCompletion = DispatchSemaphore(value: 0)
        let wake: (HubRegistry.Connection) -> Void = { connection in
            writer.async {
                guard let batch = r.takeBatch(connection) else { return }
                print("wake/write generation=\(connection.generation) revision=\(batch.revision)")
                switch batch.revision {
                case 1:
                    first.fulfill()
                    guard allowCompletion.wait(timeout: .now() + 3) == .success else { return XCTFail("write stalled") }
                case 3:
                    XCTAssertEqual(r.confirmed(connection), 1)
                default: return XCTFail("unexpected revision \(batch.revision)")
                }
                r.complete(batch, error: nil)
                XCTAssertEqual(r.confirmed(connection), batch.revision)
                print("confirmed generation=\(connection.generation) revision=\(batch.revision)")
                if batch.revision == 3 { second.fulfill() }
            }
        }
        let install = try r.install(generation: 8, wake: wake, close: {})
        writer.async {
            XCTAssertEqual(install.baseline.revision, 0)
            XCTAssertNil(r.takeBatch(install.connection))
            idle.fulfill()
        }
        wait(for: [idle], timeout: 2)
        try r.add("one")
        wait(for: [first], timeout: 2)
        try r.add("two")
        try r.add("three")
        XCTAssertEqual(r.snapshot().revision, 3)
        XCTAssertEqual(r.confirmed(install.connection), 0)
        allowCompletion.signal()
        wait(for: [second], timeout: 2)
        r.stop(install.connection)
    }

    func testCommitRacingSuccessfulWriteConfirmation() throws {
        let r = HubRegistry()
        let install = try r.install(generation: 9, wake: { _ in }, close: {})
        try r.add("first")
        let first = try XCTUnwrap(r.takeBatch(install.connection))
        let start = DispatchSemaphore(value: 0)
        let finish = expectation(description: "concurrent commit")
        DispatchQueue.global().async {
            guard start.wait(timeout: .now() + 2) == .success else { return }
            _ = try? r.add("second")
            finish.fulfill()
        }
        start.signal()
        r.complete(first, error: nil)
        wait(for: [finish], timeout: 2)
        XCTAssertEqual(r.confirmed(install.connection), 1)
        let second = try XCTUnwrap(r.takeBatch(install.connection))
        XCTAssertEqual(second.connection.generation as? Int, 9)
        XCTAssertEqual(second.revision, 2)
        r.complete(second, error: nil)
        XCTAssertEqual(r.confirmed(install.connection), 2)
        print("write/confirm generation=9 revisions=[1,2]")
        r.stop(install.connection)
    }

    func testFailureClosesSocketAndReconnectRestoresFullBaseline() throws {
        let r = HubRegistry()
        var closes = 0
        let old = try r.install(generation: 4, wake: { _ in }, close: {
            XCTAssertEqual(r.snapshot().revision, 2)
            closes += 1
        })
        try r.add("one")
        let failing = try XCTUnwrap(r.takeBatch(old.connection))
        try r.add("two")
        XCTAssertEqual(r.confirmed(old.connection), 0)
        r.complete(failing, error: HubRegistry.Failure.gone)
        XCTAssertEqual(closes, 1)
        XCTAssertNil(r.confirmed(old.connection))
        var signals = 0
        let new = try r.install(generation: 5, wake: { _ in signals += 1 }, close: {})
        XCTAssertEqual(new.baseline.revision, 2)
        XCTAssertEqual(new.baseline.capabilities.count, 2)
        try r.add("three")
        XCTAssertEqual(signals, 1)
        XCTAssertEqual(r.snapshot().revision, 3)
        let next = try XCTUnwrap(r.takeBatch(new.connection))
        r.complete(failing, error: nil)
        r.complete(failing, error: HubRegistry.Failure.gone)
        r.stop(old.connection)
        XCTAssertNil(r.takeBatch(old.connection))
        XCTAssertEqual(closes, 1)
        XCTAssertEqual(r.confirmed(new.connection), 0)
        r.complete(next, error: nil)
        XCTAssertEqual(r.confirmed(new.connection), 3)
        r.stop(new.connection)
    }

    private enum Late { case wake, success, failure, stop }

    private func checkSameGeneration(_ late: Late) throws {
        let r = HubRegistry()
        var delayedWake: (() -> Void)?
        var aWrites = 0, aCloses = 0, bCloses = 0
        var bWrites = [HubRegistry.Batch]()
        let a = try r.install(generation: 1, wake: { token in
            delayedWake = {
                if r.takeBatch(token) != nil { aWrites += 1 }
            }
        }, close: { aCloses += 1 })
        try r.add("a")
        let batchA = try XCTUnwrap(r.takeBatch(a.connection))
        aWrites += 1
        let b = try r.install(generation: 1, wake: { token in
            if let batch = r.takeBatch(token) { bWrites.append(batch) }
        }, close: { bCloses += 1 })
        XCTAssertEqual(aCloses, 1)
        XCTAssertNotEqual(a.connection, b.connection)
        try r.add("b")
        let batchB = try XCTUnwrap(bWrites.first)
        XCTAssertEqual(batchB.revision, 2)
        switch late {
        case .wake: try XCTUnwrap(delayedWake)()
        case .success: r.complete(batchA, error: nil)
        case .failure: r.complete(batchA, error: HubRegistry.Failure.gone)
        case .stop: r.stop(a.connection)
        }
        XCTAssertEqual(aWrites, 1)
        XCTAssertEqual(bWrites.count, 1)
        XCTAssertEqual(r.confirmed(b.connection), 0)
        XCTAssertEqual(bCloses, 0)
        r.complete(batchB, error: nil)
        XCTAssertEqual(r.confirmed(b.connection), 2)
        XCTAssertEqual(bWrites.count, 1)
        r.stop(b.connection)
        XCTAssertEqual(bCloses, 1)
    }

    func testSameGenerationLateWake() throws { try checkSameGeneration(.wake) }
    func testSameGenerationLateSuccess() throws { try checkSameGeneration(.success) }
    func testSameGenerationLateFailure() throws { try checkSameGeneration(.failure) }
    func testSameGenerationLateStop() throws { try checkSameGeneration(.stop) }

    func testCloseWaitsForExactLeaseAndRejectsReentrantWait() throws {
        let r = HubRegistry()
        var invocations = [UUID](), pending = [HubRegistry.Reply]()
        var replies = 0
        let old = try r.register(["id": "editor", "scope": "page", "pageId": "one"]) { id, _, reply in
            invocations.append(id)
            pending.append(reply)
        }
        for _ in 0..<2 { try r.invoke(old, request: [:]) { _ in replies += 1 } }
        let close = try r.closeBegin(old)
        XCTAssertTrue(r.snapshot().capabilities.isEmpty)
        assertFailure(.gone, try r.invoke(old, request: [:]) { _ in XCTFail() })
        assertFailure(.reentrant, try r.closeAwait(close, invocation: invocations[0], until: .now()))
        XCTAssertFalse(try r.closeAwait(close, invocation: UUID(), until: .now()))
        let replacement = try r.add("editor", page: "one", value: "new")
        let waiting = expectation(description: "waiter started")
        let drained = expectation(description: "waiter drained")
        DispatchQueue.global().async {
            waiting.fulfill()
            XCTAssertEqual(try? r.closeAwait(close, until: .now() + 3), true)
            drained.fulfill()
        }
        wait(for: [waiting], timeout: 1)
        pending[0](.success("old"))
        pending[0](.failure(HubRegistry.Failure.gone))
        XCTAssertFalse(try r.closeAwait(close, until: .now()))
        XCTAssertEqual(replies, 1)
        pending[1](.failure(HubRegistry.Failure.gone))
        wait(for: [drained], timeout: 2)
        XCTAssertEqual(replies, 2)
        var values = [String?]()
        try r.invoke(replacement, request: [:]) { values.append((try? $0.get()) as? String) }
        XCTAssertEqual(values, ["new"])
        XCTAssertEqual(r.snapshot().revision, 3)
    }

    func testThrowingHandlerReleasesLease() throws {
        let r = HubRegistry()
        let selector = try r.register(["id": "exception"]) { _, _, _ in throw HubRegistry.Failure.invalid }
        var observed: HubRegistry.Failure?
        try r.invoke(selector, request: [:]) { if case let .failure(error) = $0 { observed = error as? HubRegistry.Failure } }
        XCTAssertEqual(observed, .invalid)
        XCTAssertTrue(try r.closeAwait(r.closeBegin(selector), until: .now()))
    }

    func testSafeIntegerExhaustionStillAllowsLocalClose() throws {
        let r = HubRegistry(initialRevision: HubRegistry.maxRevision - 2)
        let old = try r.add("old", page: "one")
        var closes = 0
        _ = try r.install(generation: 1, wake: { _ in XCTFail() }, close: {
            XCTAssertEqual(r.snapshot().revision, HubRegistry.maxRevision)
            closes += 1
        })
        let last = try r.add("last")
        XCTAssertEqual(last.scopeRevision, HubRegistry.maxRevision)
        XCTAssertEqual(closes, 1)
        for _ in 0..<2 {
            assertFailure(.exhausted, try r.add("overflow"))
            assertFailure(.exhausted, try r.invoke(old, request: [:]) { _ in XCTFail() })
        }
        assertFailure(.exhausted, try r.install(generation: 2, wake: { _ in XCTFail() }, close: { closes += 1 }))
        XCTAssertEqual(closes, 2)
        for selector in [old, last] {
            XCTAssertTrue(try r.closeAwait(r.closeBegin(selector), until: .now()))
        }
        XCTAssertEqual(r.snapshot().revision, HubRegistry.maxRevision)
        XCTAssertTrue(r.snapshot().capabilities.isEmpty)
        XCTAssertEqual(HubRegistry().snapshot().revision, 0)
    }
}

private final class WakeOwner {
    let onDeinit: () -> Void
    init(_ onDeinit: @escaping () -> Void) { self.onDeinit = onDeinit }
    deinit { onDeinit() }
    func wake(_ connection: HubRegistry.Connection) {}
}

extension HubRegistryTests {
    func testOldWakeCannotClaimNewSocketsPendingRevision() throws {
        let r = HubRegistry()
        var delayedWake: (() -> HubRegistry.Batch?)?
        let old = try r.install(generation: 1, wake: { connection in
            delayedWake = { r.takeBatch(connection) }
        }, close: {})
        try r.add("old")
        var nextWake: (() -> HubRegistry.Batch?)?
        let new = try r.install(generation: 1, wake: { connection in
            nextWake = { r.takeBatch(connection) }
        }, close: {})
        try r.add("new")
        XCTAssertNotEqual(old.connection, new.connection)
        XCTAssertNil(try XCTUnwrap(delayedWake)())
        let batch = try XCTUnwrap(try XCTUnwrap(nextWake)())
        XCTAssertEqual(batch.connection, new.connection)
        XCTAssertEqual(batch.revision, 2)
        XCTAssertEqual(r.confirmed(new.connection), 0)
        r.complete(batch, error: nil)
        XCTAssertEqual(r.confirmed(new.connection), 2)
        r.stop(new.connection)
    }

    private enum Retirement { case stop, replace, writeFailure, exhaust }

    private func checkWakeOwnerDeinit(_ retirement: Retirement) throws {
        let r = HubRegistry(initialRevision: retirement == .exhaust ? HubRegistry.maxRevision - 1 : 0)
        let released = expectation(description: "wake owner's deinit can read the registry")
        let finished = expectation(description: "retirement returned")
        let install = try r.install(generation: 1, wake: WakeOwner {
            _ = r.snapshot()
            released.fulfill()
        }.wake, close: {})
        DispatchQueue.global().async {
            do {
                switch retirement {
                case .stop: r.stop(install.connection)
                case .replace: _ = try r.install(generation: 2, wake: { _ in }, close: {})
                case .writeFailure:
                    try r.add("write")
                    let batch = try XCTUnwrap(r.takeBatch(install.connection))
                    r.complete(batch, error: HubRegistry.Failure.gone)
                case .exhaust: try r.add("last")
                }
            } catch { XCTFail("retirement failed: \(error)") }
            finished.fulfill()
        }
        wait(for: [released, finished], timeout: 2)
    }

    func testStopReleasesWakeOwnerOutsideLock() throws { try checkWakeOwnerDeinit(.stop) }
    func testReplacementReleasesWakeOwnerOutsideLock() throws { try checkWakeOwnerDeinit(.replace) }
    func testWriteFailureReleasesWakeOwnerOutsideLock() throws { try checkWakeOwnerDeinit(.writeFailure) }
    func testExhaustionReleasesWakeOwnerOutsideLock() throws { try checkWakeOwnerDeinit(.exhaust) }
}
