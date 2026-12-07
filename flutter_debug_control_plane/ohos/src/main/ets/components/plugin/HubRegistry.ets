import { Wire } from './HubOwner'

export function objectValue(value: Object | null): boolean {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

export function required(value: Object | null): string {
  if (typeof value !== 'string' || !value.length) throw new Error('invalid_arguments')
  return value
}

// StandardMessageCodec decodes Dart maps (including nested maps) as ES Maps.
// Canonical JSON also freezes declarations and makes retries independent of key order.
function channelJson(value: Object | null): string {
  if (Array.isArray(value)) return '[' + value.map((v: Object | null) => channelJson(v)).join(',') + ']'
  if (value !== null && typeof value === 'object') {
    const members: string[] = []
    if (value instanceof Map) {
      value.forEach((v: Object | null, k: Object) => {
        if (typeof k !== 'string') throw new Error('invalid_arguments')
        members.push(JSON.stringify(k) + ':' + channelJson(v))
      })
    } else {
      Object.keys(value).forEach((k: string) => members.push(JSON.stringify(k) + ':' + channelJson((value as Wire)[k])))
    }
    return '{' + members.sort().join(',') + '}'
  }
  if (value !== null && typeof value !== 'string' && typeof value !== 'boolean' &&
    (typeof value !== 'number' || !Number.isFinite(value))) throw new Error('invalid_arguments')
  return JSON.stringify(value)
}

export function channelArguments(raw: Object | null): Wire {
  if (!objectValue(raw)) throw new Error('invalid_arguments')
  return JSON.parse(channelJson(raw)) as Wire
}

export class Registration {
  epoch: number
  id: string
  token: string
  declaration: Wire
  closeId: string = ''
  leases: Set<string> = new Set()
  waiters: Array<() => void> = []

  constructor(epoch: number, id: string, token: string, declaration: Wire) {
    this.epoch = epoch
    this.id = id
    this.token = token
    this.declaration = declaration
  }

  receipt(): Wire {
    const out: Record<string, Object | null> = { 'status': 'committed', 'eventToken': this.token,
      'scopeRevision': this.declaration['scopeRevision'], 'capId': this.declaration['id'], 'scope': this.declaration['scope'] }
    if (this.declaration['pageId']) out['pageId'] = this.declaration['pageId']
    return out
  }

  release(invocation: string): void {
    this.leases.delete(invocation)
    if (!this.leases.size) this.waiters.splice(0).forEach((wake: () => void) => wake())
  }
}

export class HubRegistry {
  revision: number = 0
  changed: () => void = () => {}
  private records: Map<string, Registration | null> = new Map()

  private key(epoch: number, id: string): string { return epoch.toString() + ':' + id }

  private hasCapacity(epoch: number): boolean {
    const prefix = epoch.toString() + ':'
    let count = 0
    for (const key of this.records.keys()) {
      if (key.startsWith(prefix)) count++
    }
    return count < 1024
  }

  active(): Registration[] {
    const entries: Registration[] = []
    this.records.forEach((entry: Registration | null) => {
      if (entry && !entry.closeId) entries.push(entry)
    })
    return entries
  }

  register(epoch: number, args: Wire): Wire {
    const id = required(args['registrationId'])
    const token = required(args['eventToken'])
    const cap = required(args['capId'])
    const scope = args['scope']
    if (!(scope === 'page' && typeof args['pageId'] === 'string' && args['pageId'] ||
      scope === 'app' && args['pageId'] === undefined) ||
      (args['pageName'] !== undefined && typeof args['pageName'] !== 'string')) throw new Error('invalid_arguments')
    const declaration: Record<string, Object | null> = { 'id': cap, 'scope': scope }
    for (const field of ['pageId', 'pageName']) {
      if (args[field] !== undefined) declaration[field] = args[field]
    }
    for (const field of ['resources', 'commands']) {
      const routes = args[field] as Wire[]
      if (!Array.isArray(routes)) throw new Error('invalid_arguments')
      for (const route of routes) {
        const path = route['path'] as string[]
        if (route['method'] !== (field === 'resources' ? 'GET' : 'POST') || !Array.isArray(path) || !path.length ||
          !path.every((s: string) => typeof s === 'string' && s.length > 0) ||
          (route['description'] !== undefined && typeof route['description'] !== 'string')) throw new Error('invalid_arguments')
      }
      declaration[field] = routes
    }
    const key = this.key(epoch, id)
    const old = this.records.get(key)
    if (old === null) throw new Error('registration_aborted')
    if (old) {
      if (old.closeId) throw new Error('registration_closed')
      declaration['scopeRevision'] = old.declaration['scopeRevision']
      if (token !== old.token || channelJson(declaration) !== channelJson(old.declaration)) throw new Error('registration_conflict')
      return old.receipt()
    }
    if (!this.hasCapacity(epoch)) throw new Error('registration_limit')
    for (const entry of this.records.values()) {
      if (!entry) continue
      if (entry.epoch === epoch && entry.token === token) throw new Error('event_token_reused')
      if (!entry.closeId && entry.declaration['id'] === cap && entry.declaration['pageId'] === args['pageId']) throw new Error('duplicate')
    }
    if (this.revision >= Number.MAX_SAFE_INTEGER) throw new Error('registry_revision_exhausted')
    declaration['scopeRevision'] = ++this.revision
    const entry = new Registration(epoch, id, token, declaration)
    this.records.set(key, entry)
    this.changed()
    return entry.receipt()
  }

  resolve(epoch: number, args: Wire): Wire {
    const key = this.key(epoch, required(args['registrationId']))
    const entry = this.records.get(key)
    if (entry?.closeId) throw new Error('registration_closed')
    if (entry) return entry.receipt()
    const abort = entry === null || this.hasCapacity(epoch)
    if (abort) this.records.set(key, null)
    const result: Record<string, Object | null> = { 'status': abort ? 'aborted' : 'indeterminate' }
    return result
  }

  matching(epoch: number, args: Wire): Registration {
    const entry = this.records.get(this.key(epoch, required(args['registrationId'])))
    if (!entry || entry.declaration['id'] !== args['capId'] || entry.declaration['scope'] !== args['scope'] ||
      entry.declaration['pageId'] !== args['pageId']) throw new Error('not_registered')
    return entry
  }

  begin(entry: Registration): Wire {
    if (!entry.closeId) {
      entry.closeId = this.key(entry.epoch, entry.id)
      // Keep only the identity tombstone for close/reconciliation retries.
      const previous = entry.declaration
      const identity: Record<string, Object | null> = { 'id': previous['id'], 'scope': previous['scope'],
        'scopeRevision': previous['scopeRevision'] }
      if (previous['pageId']) identity['pageId'] = previous['pageId']
      entry.declaration = identity
      if (this.revision < Number.MAX_SAFE_INTEGER) this.revision++
      this.changed()
    }
    const result: Record<string, Object | null> = { 'closeId': entry.closeId }
    return result
  }

  async awaitClose(epoch: number, args: Wire): Promise<null> {
    const close = required(args['closeId'])
    const entry = this.records.get(close)
    if (!entry || entry.epoch !== epoch || entry.closeId !== close) throw new Error('not_registered')
    if (entry.leases.has(args['invocationId'] as string)) throw new Error('scope_close_reentrant')
    if (entry.leases.size) await new Promise<void>((resolve) => { entry.waiters.push(resolve) })
    return null
  }

  leave(epoch: number): void {
    const prefix = epoch.toString() + ':'
    this.records.forEach((entry: Registration | null, key: string) => {
      if (key.startsWith(prefix)) {
        if (entry) this.begin(entry)
        this.records.delete(key)
      }
    })
  }
}
