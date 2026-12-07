import { webSocket } from '@kit.NetworkKit'
import { HubRuntime, HubSocket } from './HubOwner'

class NativeSocket implements HubSocket {
  private ws: webSocket.WebSocket = webSocket.createWebSocket()
  private failed: (reason: string) => void = () => {}

  open(url: string, opened: () => void, message: (text: string) => void, closed: (reason: string) => void): void {
    this.failed = closed
    this.ws.on('open', (err) => {
      if (err) closed('connect_failed')
      else opened()
    })
    this.ws.on('message', (err, data) => {
      if (err || typeof data !== 'string') closed('invalid_frame')
      else message(data)
    })
    this.ws.on('close', (err, data) => {
      closed(data && data.code === 1008 && data.reason === 'protocol_incompatible' ? 'protocol_incompatible' : 'disconnected')
    })
    this.ws.on('error', () => closed('socket_error'))
    this.ws.connect(url).then((ok: boolean) => {
      if (!ok) closed('connect_failed')
    }).catch(() => closed('connect_failed'))
  }

  send(text: string): void {
    this.ws.send(text).then((ok: boolean) => {
      if (!ok) this.failed('send_failed')
    }).catch(() => this.failed('send_failed'))
  }

  close(reason?: string): void {
    const protocolError = reason === 'protocol_incompatible' || reason === 'invalid_frame'
    const options: webSocket.WebSocketCloseOptions = { code: protocolError ? 1008 : 1000, reason: reason }
    this.ws.close(options).catch(() => {})
  }
}

export class HubTransport implements HubRuntime {
  socket(): HubSocket { return new NativeSocket() }
  later(callback: () => void, delay: number): number { return setTimeout(callback, delay) }
  cancel(timer: number): void { clearTimeout(timer) }
}
