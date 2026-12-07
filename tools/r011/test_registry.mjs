import assert from 'node:assert/strict'
import { test } from 'node:test'
import { pathToFileURL } from 'node:url'
const moduleURL = name => pathToFileURL(process.env.R011_CORE + '/' + name + '.mts')
const { HubDispatcher } = await import(moduleURL('HubDispatcher'))
const { channelArguments } = await import(moduleURL('HubRegistry'))
const { HubOwner, HubConfig } = await import(moduleURL('HubOwner'))
const tick = () => new Promise(resolve => setImmediate(resolve))
const envelope = { instanceId: 'test-instance', hubProtocol: 2, generation: 1 }

function fixture() {
  const core = new HubDispatcher()
  const sockets = [], deliveries = []
  const runtime = {
    later: () => 1, cancel() {},
    socket() {
      const socket = {
        sent: [], open(url, ready, message, lost) { Object.assign(this, { ready, message, lost }) },
        send(raw) { this.sent.push(JSON.parse(raw)) }, close() {},
        frame(type, fields) { this.message(JSON.stringify({ ...envelope, type, ...fields })) }
      }
      sockets.push(socket)
      return socket
    }
  }
  const owner = new HubOwner(runtime, envelope.instanceId, core)
  function attach() {
    const epoch = owner.attach(() => {})
    core.attach(epoch, (name, args, fail) => deliveries.push({ name, args, fail, epoch }))
    return epoch
  }
  const a = attach(), b = attach()
  const config = new HubConfig('ws://localhost/app', 'd', 'd', 'a', 'a', v => new URL(v).hostname)
  function connect(epoch, op) {
    owner.start(epoch, op, config)
    const socket = sockets.at(-1)
    socket.ready()
    socket.frame('welcome')
    return socket
  }
  const socket = connect(a, 'first')
  const method = (epoch, name, args) => core.method(epoch, name, channelArguments({ ...args, engineEpoch: epoch }))
  return { a, b, core, owner, socket, connect, method, deliveries }
}
function registration(id, page) {
  return { registrationId: id, eventToken: id, capId: 'echo', scope: page ? 'page' : 'app',
    ...(page && { pageId: page, pageName: 'Demo' }), resources: [{ method: 'GET', path: ['view'] }],
    commands: [{ method: 'POST', path: ['other'] }, { method: 'POST', path: ['echo', '{value}'] }] }
}
function headers(rev, page) {
  return { 'X-DCP-Capability-Id': 'echo', 'X-DCP-Capability-Scope': page ? 'page' : 'app',
    'X-DCP-Scope-Revision': String(rev), ...(page && { 'X-DCP-Page-Id': page }) }
}
function req(s, id, selector = {}, segments = ['echo', '77'], method = 'POST') {
  s.frame('request', { requestId: id, method, segments, headers: selector, body: { nested: [{ value: 7 }] } })
}
const responses = (s, id) => s.sent.filter(f => f.type === 'response' && f.requestId === id)
const last = (s, id) => responses(s, id).at(-1)
const invokeResult = (f, delivery, value) => f.method(delivery.epoch, 'capability.invoke.result', { ...delivery.args, result: value })

test('published app/page snapshot, reconcile, token and registration conflicts, declaration route index and channel maps', async () => {
  const f = fixture(), { a, b, method, socket: s, deliveries } = f
  const app = registration('app'), page = registration('page', 'P')
  assert.deepEqual(channelArguments(new Map([['a', [new Map([['b', null]])]]])), { a: [{ b: null }] })
  assert.throws(() => channelArguments(new Map([[2, 'bad']])), /invalid_arguments/)
  assert.throws(() => channelArguments(null), /invalid_arguments/)
  assert.throws(() => channelArguments({ bad: Infinity }), /invalid_arguments/)
  s.frame('snapshot', { requestId: 'before' })
  assert.equal(s.sent.at(-1).registryRevision, 0)
  const receipt = await method(b, 'capability.register', page)
  assert.equal(receipt.scopeRevision, 1)
  assert.deepEqual(await method(b, 'capability.resolveOrAbort', page), receipt)
  assert.deepEqual(await method(b, 'capability.register', page), receipt)
  await assert.rejects(method(b, 'capability.register', { ...page, eventToken: 'other' }), /registration_conflict/)
  await assert.rejects(method(a, 'capability.register', { ...page, registrationId: 'x' }), /duplicate/)
  await assert.rejects(method(b, 'capability.register', { ...app, eventToken: page.eventToken }), /event_token_reused/)
  const second = await method(a, 'capability.register', app)
  assert.equal(second.scopeRevision, 2)
  assert.deepEqual(s.sent.filter(f => f.type === 'capabilitiesChanged').map(f => f.registryRevision), [1, 2])
  assert.deepEqual(await method(a, 'capability.resolveOrAbort', { registrationId: 'abandoned' }), { status: 'aborted' })
  await assert.rejects(method(a, 'capability.register', registration('abandoned')), /registration_aborted/)
  s.frame('snapshot', { requestId: 'all' })
  assert.deepEqual(s.sent.at(-1).capabilities.map(c => [c.id,c.scope,c.scopeRevision]), [['echo','page',1],['echo','app',2]])
  req(s, 'echo', headers(1, 'P'))
  req(s, 'echo', headers(1, 'P'))
  assert.equal(deliveries.length, 1)
  const call = deliveries[0]
  assert.equal(call.epoch, b)
  assert.equal(call.name, 'capability.invoke')
  assert.equal(call.args.routeIndex, 1)
  assert.equal(call.args.pathParams.get('value'), '77')
  assert.deepEqual(call.args.body, { nested: [{ value: 7 }] })
  for (const [epoch, override] of [[a, {}], [b, { registrationId: 'app' }], [b, { invocationId: 'wrong' }]]) {
    await assert.rejects(method(epoch, 'capability.invoke.result', { ...call.args, ...override, result: {} }), /stale_invocation/)
  }
  await invokeResult(f, call, new Map([['echo', [new Map([['x', 7]])]]]))
  await tick()
  assert.deepEqual(last(s, 'echo').body, { echo: [{ x: 7 }] })
  assert.equal(responses(s, 'echo').length, 1)
  req(s, 'get', {}, ['view'], 'GET')
  const read = deliveries.at(-1)
  assert.equal(read.epoch, a)
  assert.equal(read.args.routeKind, 'resource')
  await method(a, 'capability.invoke.result', { ...read.args, error: { statusCode: 422, code: 'bad_input', message: 'bad' } })
  req(s, 'no', headers(1, 'P'), ['missing'])
  req(s, 'conflict', { 'X-DCP-Page-Id': 'P' })
  await tick()
  assert.equal(last(s, 'get').status, 422)
  assert.equal(last(s, 'no').status, 404)
  assert.equal(last(s, 'conflict').status, 400)
  assert.equal(deliveries.length, 2)
})

test('close hides admission immediately and waits for old lease, reentrant error, idempotent close and page reuse', async () => {
  const f = fixture(), { a, method, socket: s, deliveries } = f
  const page = registration('page', 'P')
  const {scopeRevision: rev} = await method(a, 'capability.register', page)
  req(s, 'hold', headers(rev, 'P'))
  const call = deliveries[0]
  const close = await method(a, 'capability.closeBegin', page)
  assert.deepEqual(await method(a, 'capability.closeBegin', page), close)
  await assert.rejects(method(a, 'capability.register', page), /registration_closed/)
  await assert.rejects(method(a, 'capability.resolveOrAbort', page), /registration_closed/)
  await assert.rejects(method(a, 'capability.closeAwait', {...close, invocationId: call.args.invocationId}), /scope_close_reentrant/)
  let drained = false
  const wait = method(a, 'capability.closeAwait', close).then(() => { drained = true })
  s.frame('snapshot', { requestId: 'hidden' })
  assert.deepEqual(s.sent.at(-1).capabilities, [])
  req(s, 'stale', headers(rev, 'P'))
  await tick()
  assert.equal(last(s, 'stale').status, 410)
  assert.equal(deliveries.length, 1)
  assert.equal(drained, false)
  await invokeResult(f, call, { done: true })
  await wait
  assert.equal(drained, true)
  assert.deepEqual(last(s, 'hold').body, { done: true })
  assert.equal(await method(a, 'capability.closeAwait', close), null)
  const {scopeRevision: next} = await method(a, 'capability.register', registration('new', 'P'))
  assert.equal(next, rev + 2)
  req(s, 'old', headers(rev, 'P'))
  await tick()
  assert.equal(last(s, 'old').body.code, 'page_capability_gone')
  assert.equal(deliveries.length, 1)
  req(s, 'new', headers(next, 'P'))
  const reopened = deliveries[1]
  assert.equal(reopened.args.registrationId, 'new')
  await invokeResult(f, reopened, {src: 'new'})
  await tick()
  assert.deepEqual(last(s, 'new').body, {src: 'new'})
})

test('connection replacement at identical generation fences replies and subscriptions, cleanup can retry', async () => {
  const f = fixture(), { core, owner, a, b, method, socket: old, deliveries } = f
  const app = registration('one')
  await method(b, 'capability.register', app)
  old.frame('subscribe', {subscriptionId: 'old-only', eventTypes: []})
  req(old, 'reuse')
  const first = deliveries[0]
  owner.stop(a)
  const s = f.connect(b, 'second')
  const event = {...app, event: {type: 'echo', payload: {value: 'ok'}}}
  await method(b, 'events.emit', event)
  assert.equal(old.sent.filter(f => f.type === 'event').length, 0)
  assert.equal(s.sent.filter(f => f.type === 'event').length, 0)
  s.frame('subscribe', {subscriptionId: 'fresh', eventTypes: ['echo']})
  await method(b, 'events.emit', event)
  assert.deepEqual(s.sent.filter(f => f.type === 'event').map(f => f.subscriptionId), ['fresh'])
  req(s, 'reuse')
  const second = deliveries[1]
  await assert.rejects(invokeResult(f, first, {gone: true}), /stale_invocation/)
  await tick()
  assert.equal(responses(s, 'reuse').length, 0)
  assert.equal(responses(old, 'reuse').length, 0)
  assert.equal(deliveries.length, 2)
  await invokeResult(f, second, {current: true})
  req(s, 'stop')
  const hold = deliveries[2]
  assert.deepEqual(core.stop(b), {pendingCleanup: true, outcomeUnknown: true})
  await assert.rejects(method(b, 'capability.register', registration('blocked')), /hub_cleanup_pending/)
  await invokeResult(f, hold, {finished: true})
  assert.equal(core.stop(b), null)
  core.detach(b)
  await assert.rejects(method(b, 'capability.register', app), /stale_engine_epoch/)
  await tick()
  assert.equal(last(s, 'reuse').body.current, true)
  assert.equal(last(s, 'stop').body.code, 'result_unknown')
})

test('aggregate state and filtered subscriptions use current registrations, teardown rejects late state and token', async () => {
  const f = fixture(), { core, a, b, method, socket: s, deliveries } = f
  const app = registration('one'), page = registration('two','P')
  await method(a, 'capability.register', app)
  await method(b, 'capability.register', page)
  req(s, 'state', {}, ['state'], 'GET')
  const [first, second] = deliveries
  assert.equal(first.name, 'capability.state.pull')
  assert.equal(second.epoch, b)
  await assert.rejects(method(a, 'capability.state.result', {...second.args, state: {}}), /stale_invocation/)
  await method(b, 'capability.state.result', {...second.args, state: {shared: 'later'}})
  await method(a, 'capability.state.result', {...first.args, state: {a: 1, shared: 'earlier'}})
  await tick()
  assert.deepEqual(last(s, 'state').body, {a: 1, shared: 'later'})
  s.frame('subscribe', {subscriptionId: 'chosen', eventTypes: ['done']})
  s.frame('subscribe', {subscriptionId: 'all', eventTypes: []})
  s.frame('subscribe', {subscriptionId: 'all', eventTypes: []})
  const emit = (type, values) => method(b, 'events.emit', {...page, event: {type, payload: {data: [1]}}, ...values})
  await emit('other')
  await emit('done')
  assert.deepEqual(s.sent.filter(f => f.type === 'event').map(e => [e.subscriptionId, e.payload.type]), [['all','other'],['chosen','done'],['all','done']])
  assert.deepEqual(s.sent.at(-1).payload.data, [1])
  s.frame('unsubscribe', {subscriptionId: 'all'})
  assert.equal(s.sent.at(-1).type, 'subscriptionEnd')
  req(s, 'late', {}, ['state'], 'GET')
  const late = deliveries.at(-1)
  await method(b, 'capability.closeBegin', page)
  await assert.rejects(method(b, 'capability.state.result', {...late.args, state: {bad: 1}}), /stale_invocation/)
  await assert.rejects(emit('done'), /stale_event_token/)
  core.detach(a)
  await tick()
  assert.equal(last(s, 'late').status, 500)
  assert.equal(s.sent.filter(f => f.type === 'event').length, 3)
})

test('revision exhaustion closes the actual connection and still permits local cleanup', async () => {
  const {core, a, method, owner, socket} = fixture()
  // Move the counter to the last commit without simulating quadrillions of declarations.
  core.registry.revision = Number.MAX_SAFE_INTEGER - 1
  const app = registration('last')
  const receipt = await method(a, 'capability.register', app)
  assert.equal(receipt.scopeRevision, Number.MAX_SAFE_INTEGER)
  assert.equal(owner.state(a).phase, 'incompatible')
  assert.equal(owner.state(a).error, 'registry_revision_exhausted')
  req(socket, 'late')
  assert.equal(responses(socket, 'late').length, 0)
  await assert.rejects(method(a, 'capability.register', registration('x','P')), /registry_revision_exhausted/)
  const close = await method(a, 'capability.closeBegin', app)
  assert.equal(await method(a, 'capability.closeAwait', close), null)
})

test('a selector on GET /state invokes only the declared resource and fences expired and malformed selectors', async () => {
  const f = fixture()
  const {a, b, method, socket, deliveries} = f
  const app = registration('app'), page = registration('page', 'P')
  page.resources.push({method: 'GET', path: ['state']})
  const appReceipt = await method(a, 'capability.register', app)
  const receipt = await method(b, 'capability.register', page)
  const selected = headers(receipt.scopeRevision, 'P')
  req(socket, 'target', selected, ['state'], 'GET')
  assert.equal(deliveries.length, 1)
  const call = deliveries[0]
  assert.equal(call.name, 'capability.invoke')
  assert.equal(call.epoch, b)
  assert.equal(call.args.registrationId, 'page')
  assert.equal(call.args.routeKind, 'resource')
  assert.equal(call.args.routeIndex, 1)
  await invokeResult(f, call, {source: 'declared resource'})
  await tick()
  assert.deepEqual(last(socket, 'target').body, {source: 'declared resource'})
  await method(b, 'capability.closeBegin', page)
  req(socket, 'gone', selected, ['state'], 'GET')
  req(socket, 'malformed', {'X-DCP-Page-Id': 'P'}, ['state'], 'GET')
  req(socket, 'missing', headers(appReceipt.scopeRevision), ['state'], 'GET')
  await tick()
  assert.equal(last(socket, 'gone').status, 410)
  assert.equal(last(socket, 'gone').body.code, 'page_capability_gone')
  assert.equal(last(socket, 'malformed').status, 400)
  assert.equal(last(socket, 'missing').status, 404)
  assert.equal(deliveries.length, 1)
  req(socket, 'aggregate', {}, ['state'], 'GET')
  assert.equal(deliveries.length, 2)
  assert.equal(deliveries[1].name, 'capability.state.pull')
  await method(a, 'capability.state.result', {...deliveries[1].args, state: {source: 'aggregate'}})
  await tick()
  assert.deepEqual(last(socket, 'aggregate').body, {source: 'aggregate'})
})
