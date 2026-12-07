import { HubFrames, Wire } from './HubOwner'
import { HubRegistry, Registration, objectValue, required } from './HubRegistry'

type Deliver = (method: string, args: Wire, failed: () => void) => void

class Session {
  send: (frame: Wire) => void
  exhausted: () => void
  snapshot: boolean = false
  requests: Set<string> = new Set()
  subscriptions: Map<string, string[]> = new Map()
  constructor(send: (frame: Wire) => void, exhausted: () => void) {
    this.send = send
    this.exhausted = exhausted
  }
}

class Failure extends Error {
  status: number
  code: string
  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

class Pending {
  session: Session | null
  entry: Registration
  invocation: string
  state: boolean
  resolve: (value: Wire) => void
  reject: (reason: Failure) => void
  timer: number = 0
  constructor(session: Session, entry: Registration, invocation: string, state: boolean,
    resolve: (value: Wire) => void, reject: (reason: Failure) => void) {
    this.session = session
    this.entry = entry
    this.invocation = invocation
    this.state = state
    this.resolve = resolve
    this.reject = reject
  }
}

function strings(value: Object | null): boolean {
  return Array.isArray(value) && value.every((s: Object | null) => typeof s === 'string')
}

function route(entry: Registration, method: string, segments: string[]): Wire | null {
  const resource = method === 'GET'
  const routes = entry.declaration[resource ? 'resources' : 'commands'] as Wire[]
  for (let i = 0; i < routes.length; i++) {
    const pattern = routes[i]['path'] as string[]
    if (routes[i]['method'] !== method || pattern.length !== segments.length) continue
    const params = new Map<string, string>()
    const matches = pattern.every((part: string, index: number) => {
      if (/^\{[^{}]+\}$/.test(part) && segments[index].length) {
        params.set(part.slice(1, -1), segments[index])
        return true
      }
      return part === segments[index]
    })
    if (matches) {
      const result: Record<string, Object | null> = {
        'routeKind': resource ? 'resource' : 'command', 'routeIndex': i, 'pathParams': params }
      return result
    }
  }
  return null
}

export class HubDispatcher implements HubFrames {
  private registry: HubRegistry = new HubRegistry()
  private channels: Map<number, Deliver> = new Map()
  private pending: Map<number, Pending> = new Map()
  private stopping: Set<number> = new Set()
  private next: number = 0
  private eventSequence: number = 0
  private session: Session | null = null

  constructor() {
    this.registry.changed = () => {
      if (this.registry.revision >= Number.MAX_SAFE_INTEGER) {
        this.session?.exhausted()
      } else if (this.session?.snapshot) {
        const frame: Record<string, Object | null> = { 'type': 'capabilitiesChanged', 'registryRevision': this.registry.revision }
        this.session.send(frame)
      }
    }
  }

  attach(epoch: number, channel: Deliver): void { this.channels.set(epoch, channel) }
  connected(send: (frame: Wire) => void, exhausted: () => void): void {
    if (this.registry.revision >= Number.MAX_SAFE_INTEGER) exhausted()
    else this.session = new Session(send, exhausted)
  }

  disconnected(): void {
    this.session = null
    this.pending.forEach((p: Pending, number: number) => {
      if (p.state) this.fail(number)
      else {
        p.session = null // Only the execution lease survives transport retirement.
        p.reject(this.unknown())
      }
    })
  }

  stop(epoch: number): Wire | null {
    this.registry.active().filter((e: Registration) => e.epoch === epoch).forEach((e: Registration) => this.registry.begin(e))
    let pending = false
    this.pending.forEach((p: Pending, number: number) => {
      if (p.entry.epoch !== epoch) return
      if (p.state) this.fail(number)
      else {
        pending = true
        p.reject(this.unknown())
      }
    })
    if (!pending) {
      this.stopping.delete(epoch)
      return null
    }
    this.stopping.add(epoch)
    const report: Record<string, Object | null> = { 'pendingCleanup': true, 'outcomeUnknown': true }
    return report
  }

  detach(epoch: number): void {
    this.stop(epoch)
    this.pending.forEach((p: Pending, n: number) => { if (p.entry.epoch === epoch) this.fail(n) })
    this.registry.leave(epoch)
    this.channels.delete(epoch)
    this.stopping.delete(epoch)
  }

  ready(epoch: number): void {
    if (this.stopping.has(epoch)) throw new Error('hub_cleanup_pending')
  }

  private unknown(): Failure { return new Failure(500, 'result_unknown', 'Handler execution could not be confirmed.') }

  private release(number: number, p: Pending): void {
    this.pending.delete(number)
    clearTimeout(p.timer)
    p.entry.release(p.invocation)
    if (this.stopping.has(p.entry.epoch)) {
      for (const other of this.pending.values()) {
        if (other.entry.epoch === p.entry.epoch) return
      }
      this.stopping.delete(p.entry.epoch)
    }
  }

  private fail(number: number): void {
    const p = this.pending.get(number)
    if (!p) return
    this.release(number, p)
    p.reject(this.unknown())
  }

  async method(epoch: number, name: string, args: Wire): Promise<Object | null> {
    if (epoch !== args['engineEpoch'] || !this.channels.has(epoch)) throw new Error('stale_engine_epoch')
    switch (name) {
      case 'capability.register':
        this.ready(epoch)
        return this.registry.register(epoch, args)
      case 'capability.resolveOrAbort': return this.registry.resolve(epoch, args)
      case 'capability.closeBegin': {
        const entry = this.registry.matching(epoch, args)
        const result = this.registry.begin(entry)
        this.pending.forEach((p: Pending, n: number) => { if (p.state && p.entry === entry) this.fail(n) })
        return result
      }
      case 'capability.closeAwait': return this.registry.awaitClose(epoch, args)
      case 'capability.invoke.result':
      case 'capability.state.result':
        this.complete(epoch, args, name === 'capability.state.result')
        return null
      case 'events.emit': {
        const entry = this.registry.matching(epoch, args)
        if (entry.closeId || args['eventToken'] !== entry.token) throw new Error('stale_event_token')
        const event = args['event'] as Wire
        if (!objectValue(event) || typeof event['type'] !== 'string' || !objectValue(event['payload'])) throw new Error('invalid_arguments')
        const payload = event['payload'] as Wire
        payload['type'] = event['type']
        payload['sequence'] = ++this.eventSequence
        const session = this.session
        session?.subscriptions.forEach((types: string[], id: string) => {
          if (!types.length || types.includes(event['type'] as string)) {
            const frame: Record<string, Object | null> = { 'type': 'event', 'subscriptionId': id, 'payload': payload }
            session.send(frame)
          }
        })
        return null
      }
      default: throw new Error('invalid_arguments')
    }
  }

  private complete(epoch: number, args: Wire, state: boolean): void {
    const number = args['reqId'] as number
    const p = this.pending.get(number)
    if (!p || p.state !== state || p.entry.epoch !== epoch || p.entry.id !== args['registrationId'] ||
      (!state && p.invocation !== args['invocationId'])) throw new Error('stale_invocation')
    if (!p.session || p.session !== this.session) {
      this.fail(number)
      throw new Error('stale_invocation')
    }
    const value = args[state ? 'state' : 'result'] as Wire
    const error = args['error'] as Wire
    if (objectValue(value) && error === undefined) p.resolve(value)
    else if (!state && value === undefined && objectValue(error) && Number.isInteger(error['statusCode'] as number) &&
      (error['statusCode'] as number) >= 100 && (error['statusCode'] as number) <= 599 &&
      typeof error['code'] === 'string' && typeof error['message'] === 'string') {
      p.reject(new Failure(error['statusCode'] as number, error['code'] as string, error['message'] as string))
    } else throw new Error('invalid_arguments')
    this.release(number, p)
  }

  receive(frame: Wire): void {
    const session = this.session
    if (!session) throw new Error('invalid_frame')
    const type = frame['type']
    const length = Object.keys(frame).length
    if (type === 'subscribe' || type === 'unsubscribe') {
      const id = required(frame['subscriptionId'])
      if (type === 'subscribe') {
        if (length !== 6 || !strings(frame['eventTypes'])) throw new Error('invalid_frame')
        if (session.subscriptions.has(id)) return
        session.subscriptions.set(id, frame['eventTypes'] as string[])
        const out: Record<string, Object | null> = { 'type': 'subscribed', 'subscriptionId': id }
        session.send(out)
      } else {
        if (length !== 5) throw new Error('invalid_frame')
        if (!session.subscriptions.delete(id)) return
        const end: Record<string, Object | null> = { 'type': 'subscriptionEnd', 'subscriptionId': id, 'reason': 'cancelled' }
        session.send(end)
      }
      return
    }
    const id = required(frame['requestId'])
    if (type === 'snapshot' && length === 5) {
      const snapshot: Record<string, Object | null> = { 'type': 'snapshotResult', 'requestId': id, 'registryRevision': this.registry.revision,
        'capabilities': this.registry.active().map((entry: Registration) => entry.declaration) }
      session.send(snapshot)
      session.snapshot = true
      return
    }
    const headers = frame['headers'] as Wire
    if (type !== 'request' || length !== 9 || (frame['method'] !== 'GET' && frame['method'] !== 'POST') ||
      !strings(frame['segments']) || !objectValue(headers) || frame['body'] === undefined ||
      !Object.keys(headers).every((k: string) => typeof headers[k] === 'string')) throw new Error('invalid_frame')
    if (!session.requests.has(id)) this.request(session, id, frame)
  }

  private async request(session: Session, id: string, frame: Wire): Promise<void> {
    const response: Record<string, Object | null> = { 'type': 'response', 'requestId': id, 'status': 200 }
    session.requests.add(id)
    try {
      if (session.requests.size > 64) throw new Failure(503, 'busy', 'Too many in-flight requests.')
      response['body'] = await this.dispatch(session, frame)
    } catch (err) {
      const error = err as Failure
      const body: Record<string, Object | null> = { 'ok': false, 'code': error.code || 'internal_error', 'message': error.message }
      response['status'] = error.status || 500
      response['body'] = body
    }
    session.requests.delete(id)
    if (session === this.session) session.send(response)
  }

  private async dispatch(session: Session, frame: Wire): Promise<Wire> {
    const segments = frame['segments'] as string[]
    const method = frame['method'] as string
    if (method === 'POST' && !objectValue(frame['body'])) throw new Failure(400, 'invalid_request', 'Expected a JSON object.')
    const headers = frame['headers'] as Wire
    const selectors = new Map<string, string>()
    const names = ['x-dcp-capability-id', 'x-dcp-capability-scope', 'x-dcp-page-id', 'x-dcp-scope-revision']
    const conflict = new Failure(400, 'selector_conflict', 'Conflicting capability selector.')
    for (const key of Object.keys(headers)) {
      const lower = key.toLowerCase()
      if (!names.includes(lower)) continue
      if (selectors.has(lower)) throw conflict
      selectors.set(lower, headers[key] as string)
    }
    const cap = selectors.get(names[0])
    const scope = selectors.get(names[1])
    const page = selectors.get(names[2])
    const rev = selectors.get(names[3])
    if (selectors.size && (!cap || !(scope === 'app' && page === undefined || scope === 'page' && page && rev !== undefined))) throw conflict
    const entries = this.registry.active()
    if (selectors.size === 0 && method === 'GET' && segments.length === 1 && segments[0] === 'state') {
      const parts = await Promise.all(entries.map((entry: Registration) => {
        const args: Record<string, Object | null> = {}
        return this.invoke(session, entry, args, true)
      }))
      const state: Record<string, Object | null> = {}
      for (const part of parts) {
        for (const key of Object.keys(part)) state[key] = part[key]
      }
      return state
    }
    const scoped = entries.filter((entry: Registration) => {
      const dec = entry.declaration
      return dec['scope'] === (scope || 'app') && dec['pageId'] === page && (!cap || cap === dec['id']) &&
        (rev === undefined || rev === String(dec['scopeRevision']))
    })
    if (!scoped.length && rev !== undefined) {
      throw new Failure(page ? 410 : 409, page ? 'page_capability_gone' : 'capability_scope_expired', 'Refresh /hello before invoking tools.')
    }
    for (const entry of scoped) {
      const args = route(entry, method, segments)
      if (args) {
        const empty: Record<string, Object | null> = {}
        args['body'] = method === 'GET' ? empty : frame['body']
        return this.invoke(session, entry, args, false)
      }
    }
    throw new Failure(404, 'not_found', 'Endpoint was not found.')
  }

  private invoke(session: Session, entry: Registration, args: Wire, state: boolean): Promise<Wire> {
    const channel = this.channels.get(entry.epoch)
    if (!channel) throw this.unknown()
    const number = ++this.next
    const invocation = 'invoke-' + number.toString()
    args['reqId'] = number
    args['registrationId'] = entry.id
    args['engineEpoch'] = entry.epoch
    args['capId'] = entry.declaration['id']
    args['scope'] = entry.declaration['scope']
    if (entry.declaration['pageId']) args['pageId'] = entry.declaration['pageId']
    if (!state) args['invocationId'] = invocation
    entry.leases.add(invocation)
    return new Promise<Wire>((resolve, reject) => {
      const p = new Pending(session, entry, invocation, state, resolve, reject)
      this.pending.set(number, p)
      p.timer = setTimeout(() => {
        if (state) this.fail(number)
        else p.reject(this.unknown()) // A timed-out handler still owns its execution lease.
      }, 30000)
      try {
        channel(state ? 'capability.state.pull' : 'capability.invoke', args, () => this.fail(number))
      } catch (_) { this.fail(number) }
    })
  }
}
