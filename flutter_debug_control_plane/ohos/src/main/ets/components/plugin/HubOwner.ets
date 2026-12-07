// Main-thread owner shared by all plugin instances in this process.
export type Wire = Record<string, Object | null>

export interface HubSocket {
  open(url: string, opened: () => void, message: (text: string) => void, closed: (reason: string) => void): void
  send(text: string): void
  close(reason?: string): void
}

export interface HubFrames {
  connected(send: (frame: Wire) => void, exhausted: () => void): void
  disconnected(): void
  receive(frame: Wire): void
}

export interface HubRuntime {
  socket(): HubSocket
  later(callback: () => void, delay: number): number
  cancel(timer: number): void
}

export class HubConfig {
  hubUrl: string
  deviceId: string
  deviceName: string
  appId: string
  appName: string

  constructor(hubUrl: string, deviceId: string, deviceName: string, appId: string, appName: string,
    parseHostname: (address: string) => string) {
    // Reject paths, credentials and delimiters that URL parsers may silently normalize.
    const endpoint = /^wss?:\/\/(\[[^\]\s]+\]|[^:/?#@\s\\]+)(?::([0-9]+))?\/app$/.exec(hubUrl)
    if (!endpoint || (endpoint[2] && (Number(endpoint[2]) < 1 || Number(endpoint[2]) > 65535)) ||
      [deviceId, deviceName, appId, appName].some((v: string) => typeof v !== 'string' || !v.trim())) {
      throw new Error('invalid_arguments')
    }
    try {
      if (!parseHostname(hubUrl)) throw new Error('empty host')
    } catch (_) {
      throw new Error('invalid_arguments')
    }
    this.hubUrl = hubUrl
    this.deviceId = deviceId
    this.deviceName = deviceName
    this.appId = appId
    this.appName = appName
  }
}

class Engine {
  operation: string | null = null
  used: Set<string> = new Set()
  changed: (state: Wire) => void

  constructor(changed: (state: Wire) => void) {
    this.changed = changed
  }
}

export class HubOwner {
  private frames: HubFrames | null
  private runtime: HubRuntime
  private instanceId: string
  private engines: Map<number, Engine> = new Map()
  private nextEpoch: number = 0
  private sequence: number = 0
  private current: HubSocket | null = null
  private config: HubConfig | null = null
  private phase: string = 'stopped'
  private error: string | null = null
  private generation: number | null = null
  private timer: number | null = null
  private delay: number = 250

  constructor(runtime: HubRuntime, instanceId: string, frames: HubFrames | null = null) {
    this.frames = frames
    this.runtime = runtime
    this.instanceId = instanceId
  }

  attach(changed: (state: Wire) => void): number {
    const epoch = ++this.nextEpoch
    this.engines.set(epoch, new Engine(changed))
    return epoch
  }

  private engine(epoch: number): Engine {
    const engine = this.engines.get(epoch)
    if (!engine) throw new Error('stale_engine_epoch')
    return engine
  }

  state(epoch: number): Wire {
    const operation = this.engine(epoch).operation
    const out: Record<string, Object | null> = { 'engineEpoch': epoch, 'operationId': operation, 'phase': operation ? this.phase : 'stopped' }
    if (operation && this.generation !== null) out['generation'] = this.generation
    if (operation && this.error !== null) out['error'] = this.error
    return out
  }

  private publish(phase: string, error: string | null = null): void {
    this.phase = phase
    this.error = error
    this.engines.forEach((engine: Engine, epoch: number) => {
      if (engine.operation) engine.changed(this.state(epoch))
    })
  }

  start(epoch: number, operation: string, config: HubConfig): Wire {
    const engine = this.engine(epoch)
    if (typeof operation !== 'string' || !operation.trim()) throw new Error('invalid_arguments')
    if (this.config && JSON.stringify(this.config) !== JSON.stringify(config)) throw new Error('hub_config_conflict')
    if (engine.operation === operation) return this.state(epoch)
    if (engine.used.has(operation)) throw new Error('stale_operation')
    if (engine.operation) throw new Error('hub_already_started')
    engine.used.add(operation)
    engine.operation = operation
    if (!this.config) {
      this.config = config
      this.connect(config)
    }
    return this.state(epoch)
  }

  stop(epoch: number): void {
    this.engine(epoch).operation = null
    for (const engine of this.engines.values()) {
      if (engine.operation) return
    }
    this.clearConnection()
    this.config = null
    this.delay = 250
    this.publish('stopped')
  }

  detach(epoch: number): void {
    this.stop(epoch)
    this.engines.delete(epoch)
  }

  private cancelTimer(): void {
    if (this.timer !== null) this.runtime.cancel(this.timer)
    this.timer = null
  }

  private clearConnection(reason?: string): void {
    this.sequence++
    this.cancelTimer()
    const socket = this.current
    this.current = null
    this.generation = null
    if (socket) {
      this.frames?.disconnected()
      socket.close(reason)
    }
  }

  private lost(reason: string): void {
    this.clearConnection(reason)
    if (reason === 'protocol_incompatible' || reason === 'registry_revision_exhausted') {
      this.publish('incompatible', reason)
      return
    }
    const config = this.config
    if (!config) return
    this.publish('retrying', reason)
    const sequence = this.sequence
    this.timer = this.runtime.later(() => {
      if (sequence === this.sequence) this.connect(config)
    }, this.delay)
    this.delay = Math.min(8000, this.delay * 2)
  }

  private connect(config: HubConfig): void {
    this.cancelTimer()
    const sequence = ++this.sequence
    this.publish('connecting')
    try {
      const socket = this.runtime.socket()
      this.current = socket
      const current = (): boolean => sequence === this.sequence && this.current === socket
      const lost = (reason: string): void => {
        if (current()) this.lost(reason)
      }
      this.timer = this.runtime.later(() => {
        if (this.generation === null) lost('handshake_timeout')
      }, 10000)
      socket.open(config.hubUrl, () => {
        if (!current()) return
        this.publish('awaiting_welcome')
        const hello: Record<string, Object | null> = { 'type': 'hello', 'hubProtocol': 2, 'instanceId': this.instanceId,
          'deviceId': config.deviceId, 'deviceName': config.deviceName, 'appId': config.appId, 'appName': config.appName }
        socket.send(JSON.stringify(hello))
      }, (text: string) => {
        if (!current()) return
        try {
          this.frame(socket, JSON.parse(text) as Wire)
        } catch (_) {
          lost('invalid_frame')
        }
      }, lost)
    } catch (_) {
      this.lost('connect_failed')
    }
  }

  private frame(socket: HubSocket, frame: Wire): void {
    if (!Number.isInteger(frame['hubProtocol'] as number)) throw new Error('invalid_frame')
    if (frame['hubProtocol'] !== 2) {
      this.lost('protocol_incompatible')
      return
    }
    const generation = frame['generation']
    if (frame['instanceId'] !== this.instanceId || typeof generation !== 'number' ||
      !Number.isSafeInteger(generation) || generation < 1) throw new Error('invalid_frame')
    if (this.phase === 'awaiting_welcome' && frame['type'] === 'welcome') {
      if (Object.keys(frame).length !== 4) throw new Error('invalid_frame')
      this.cancelTimer()
      this.generation = generation
      this.delay = 250
      this.frames?.connected((out: Wire) => {
        if (this.current !== socket) return
        out['instanceId'] = this.instanceId
        out['generation'] = generation
        out['hubProtocol'] = 2
        socket.send(JSON.stringify(out))
      }, () => { if (this.current === socket) this.lost('registry_revision_exhausted') })
      if (this.current === socket) this.publish('online')
      return
    }
    if (this.phase !== 'online' || generation !== this.generation) throw new Error('invalid_frame')
    if (this.frames) {
      this.frames.receive(frame)
      return
    }
    if (frame['type'] === 'snapshot') {
      if (Object.keys(frame).length !== 5 || typeof frame['requestId'] !== 'string' || !frame['requestId']) {
        throw new Error('invalid_frame')
      }
      const capabilities: Wire[] = []
      const response: Record<string, Object | null> = { 'type': 'snapshotResult', 'hubProtocol': 2, 'instanceId': this.instanceId,
        'generation': generation, 'requestId': frame['requestId'], 'registryRevision': 0, 'capabilities': capabilities }
      socket.send(JSON.stringify(response))
      return
    }
    // The registry dispatcher handles these center-to-app frames after the handshake.
    const type = frame['type']
    if (type !== 'request' && type !== 'subscribe' && type !== 'unsubscribe') throw new Error('invalid_frame')
  }
}
