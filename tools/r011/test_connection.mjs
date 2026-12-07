import assert from 'node:assert/strict'
import { test } from 'node:test'
import { pathToFileURL } from 'node:url'

const { HubConfig, HubOwner } = await import(pathToFileURL(process.env.R011_OWNER))
const id = '0123456789abcdef0123456789abcdef'
function hubConfig(url, device, name, app, appName) {
  return new HubConfig(url, device, name, app, appName, address => new URL(address).hostname)
}
const config = hubConfig('ws://localhost:9000/app', 'device', 'phone', 'app', 'demo')
const welcome = { type: 'welcome', hubProtocol: 2, generation: 1, instanceId: id }
const snapshot = { ...welcome, type: 'snapshot', requestId: 'one' }

function fixture() {
  const sockets = []
  const timers = []
  const states = []
  const runtime = {
    socket() {
      const s = {
        sent: [], closed: false,
        open(url, opened, message, lost) { Object.assign(this, { url, opened, message, lost }) },
        send(text) { this.sent.push(JSON.parse(text)) },
        close(reason) { this.closed = true; this.reason = reason },
        receive(data) { this.message(JSON.stringify(data)) }
      }
      sockets.push(s)
      return s
    },
    later(callback, delay) {
      timers.push({ callback, delay, canceled: false })
      return timers.length - 1
    },
    cancel(i) { timers[i].canceled = true }
  }
  const owner = new HubOwner(runtime, id)
  const a = owner.attach(s => states.push(s))
  return { runtime, owner, a, states, sockets, timers }
}

test('passive attach, explicit v2 hello, independent engine leases and empty snapshot', () => {
  const { owner, a, sockets, states, timers } = fixture()
  const b = owner.attach(() => {})
  assert.notEqual(a, b)
  assert.deepEqual(owner.state(a), { engineEpoch: a, phase: 'stopped', operationId: null })
  assert.equal(sockets.length, 0)
  assert.equal(owner.start(a, 'first', config).phase, 'connecting')
  assert.equal(owner.start(a, 'first', config).operationId, 'first')
  assert.throws(() => owner.start(a, 'extra', config), /hub_already_started/)
  const other = hubConfig('wss://[::1]/app', 'd', 'n', 'a', 'b')
  assert.throws(() => owner.start(b, 'other', other), /hub_config_conflict/)
  assert.equal(owner.state(b).phase, 'stopped')
  owner.start(b, 'second', config)
  assert.equal(sockets.length, 1)
  const [s] = sockets
  assert.equal(s.url, config.hubUrl)
  s.opened()
  assert.deepEqual(s.sent[0], { type: 'hello', hubProtocol: 2, instanceId: id,
    deviceId: 'device', deviceName: 'phone', appId: 'app', appName: 'demo' })
  s.receive(welcome)
  assert.equal(states.at(-1).phase, 'online')
  assert.equal(timers[0].canceled, true)
  timers[0].callback()
  assert.equal(owner.state(b).phase, 'online')
  owner.detach(a)
  assert.throws(() => owner.state(a), /stale_engine_epoch/)
  assert.equal(s.closed, false)
  assert.equal(owner.state(b).phase, 'online')
  s.receive(snapshot)
  assert.deepEqual(s.sent[1], { ...snapshot, type: 'snapshotResult', registryRevision: 0, capabilities: [] })
  owner.stop(b)
  assert.equal(s.closed, true)
  assert.equal(owner.state(b).phase, 'stopped')
  assert.throws(() => owner.start(b, 'second', config), /stale_operation/)
})

test('recover and fence delayed callbacks even when center reuses generation', () => {
  const { owner, a, sockets, timers } = fixture()
  owner.start(a, 'one', config)
  const old = sockets[0]
  old.opened()
  old.receive(welcome)
  old.lost('disconnected')
  assert.equal(owner.state(a).phase, 'retrying')
  const retry = timers.at(-1)
  retry.callback()
  const fresh = sockets[1]
  fresh.opened()
  fresh.receive(welcome)
  old.opened()
  old.receive(snapshot)
  old.lost('protocol_incompatible')
  retry.callback()
  assert.equal(old.sent.length, 1)
  assert.equal(fresh.sent.length, 1)
  assert.equal(sockets.length, 2)
  assert.equal(owner.state(a).phase, 'online')
  fresh.receive(snapshot)
  assert.equal(fresh.sent.length, 2)
  fresh.lost('socket_error')
  const pending = timers.at(-1)
  owner.detach(a)
  assert.equal(pending.canceled, true)
  pending.callback()
  assert.equal(sockets.length, 2)
})

test('peer version rejection and wrong wire version terminate retry', () => {
  for (const viaFrame of [true, false]) {
    const { owner, a, sockets, timers } = fixture()
    owner.start(a, 'one', config)
    const [s] = sockets
    s.opened()
    if (viaFrame) s.receive({ ...welcome, hubProtocol: 1 })
    else s.lost('protocol_incompatible')
    assert.equal(owner.state(a).phase, 'incompatible')
    assert.equal(owner.state(a).error, 'protocol_incompatible')
    assert.equal(timers.every(t => t.canceled), true)
    timers[0].callback()
    assert.equal(sockets.length, 1)
  }
})

test('bounded exponential backoff and handshake timeout', () => {
  const { runtime, owner, a, sockets, timers } = fixture()
  const create = runtime.socket
  runtime.socket = () => { throw Error('no network') }
  assert.equal(owner.start(a, 'one', config).error, 'connect_failed')
  runtime.socket = create
  for (const expected of [250, 500, 1000, 2000, 4000, 8000, 8000]) {
    assert.equal(timers.at(-1).delay, expected)
    timers.at(-1).callback()
    assert.equal(timers.at(-1).delay, 10000)
    timers.at(-1).callback()
    assert.equal(owner.state(a).error, 'handshake_timeout')
    assert.equal(sockets.at(-1).closed, true)
  }
})

test('reject malformed configuration, stale engine, invalid handshake and wrong instance', () => {
  const { owner, a, sockets, timers } = fixture()
  for (const url of ['http://host/app', 'ws:///app', 'ws://a@host/app', 'ws://host:0/app',
    'ws://host:65536/app', 'ws://host/app?query', 'ws://host/app#hash', 'ws://host/']) {
    assert.throws(() => hubConfig(url, 'd', 'n', 'a', 'b'), /invalid_arguments/)
  }
  assert.throws(() => hubConfig('ws://host/app', ' ', 'n', 'a', 'b'), /invalid_arguments/)
  assert.throws(() => owner.start(a, '', config), /invalid_arguments/)
  owner.start(a, 'one', config)
  for (const invalid of ['{', '{"type":"welcome"}', JSON.stringify({ ...welcome, instanceId: 'other' }),
    JSON.stringify({ ...welcome, extra: 'bad' }), JSON.stringify({ ...welcome, generation: 0 }), JSON.stringify(snapshot)]) {
    sockets.at(-1).opened()
    sockets.at(-1).message(invalid)
    assert.equal(owner.state(a).error, 'invalid_frame')
    assert.equal(sockets.at(-1).reason, 'invalid_frame')
    timers.at(-1).callback()
  }
  sockets.at(-1).opened()
  sockets.at(-1).receive(welcome)
  sockets.at(-1).receive({ ...snapshot, requestId: '' })
  assert.equal(owner.state(a).error, 'invalid_frame')
})

test('accept mapped IPv6 and reject malformed hosts before opening a socket', () => {
  for (const address of ['wss://[2001:db8::5]/app', 'ws://[::ffff:192.0.2.128]:8000/app']) {
    assert.equal(hubConfig(address, 'd', 'n', 'a', 'b').hubUrl, address)
  }
  for (const address of ['ws://[:::]/app', 'ws://[1:2:3]/app', 'ws://[::ffff:300.1.2.3]/app',
    'ws://999.99.99.99/app', 'ws://%00/app']) {
    assert.throws(() => hubConfig(address, 'd', 'n', 'a', 'b'), /invalid_arguments/)
  }
})

test('duplicate welcome and unknown online frame both close the original socket', () => {
  for (const type of ['welcome', 'not_a_frame']) {
    const { owner, sockets, a } = fixture()
    owner.start(a, 'one', config)
    const [s] = sockets
    s.opened()
    s.receive(welcome)
    s.receive({ ...welcome, type })
    assert.equal(s.reason, 'invalid_frame')
    assert.equal(owner.state(a).phase, 'retrying')
  }
})
