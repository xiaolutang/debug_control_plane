import { FlutterPlugin, FlutterPluginBinding, MethodCall, MethodCallHandler, MethodChannel, MethodResult } from '@ohos/flutter_ohos'
import { util } from '@kit.ArkTS'
import url from '@ohos.url'
import { HubConfig, HubOwner, Wire } from './HubOwner'
import { HubTransport } from './HubTransport'

import { HubDispatcher } from './HubDispatcher'
import { channelArguments } from './HubRegistry'

const dispatcher = new HubDispatcher()
const owner = new HubOwner(new HubTransport(), util.generateRandomUUID().replace(/-/g, ''), dispatcher)

export default class DebugControlPlaneFlutterPlugin implements FlutterPlugin, MethodCallHandler {
  private channel: MethodChannel | null = null
  private epoch: number = 0

  getUniqueClassName(): string { return 'DebugControlPlaneFlutterPlugin' }

  onAttachedToEngine(binding: FlutterPluginBinding): void {
    const channel = new MethodChannel(binding.getBinaryMessenger(), 'debug_control_plane/method')
    this.channel = channel
    this.epoch = owner.attach((state: Wire) => channel.invokeMethod('plane.hubStateChanged', state))
    dispatcher.attach(this.epoch, (method: string, args: Wire, failed: () => void) => {
      const reply: MethodResult = {
        success: () => {},
        error: () => failed(),
        notImplemented: () => failed()
      }
      channel.invokeMethod(method, args, reply)
    })
    channel.setMethodCallHandler(this)
  }

  onDetachedFromEngine(binding: FlutterPluginBinding): void {
    this.channel?.setMethodCallHandler(null)
    dispatcher.detach(this.epoch)
    owner.detach(this.epoch)
    this.channel = null
    this.epoch = 0
  }

  onMethodCall(call: MethodCall, result: MethodResult): void {
    try {
      if (call.method === 'engine.describe') {
        const description: Record<string, Object | null> = { 'engineEpoch': this.epoch }
        result.success(description)
        return
      }
      if (call.hasArgument('engineEpoch') && call.argument('engineEpoch') !== this.epoch) throw new Error('stale_engine_epoch')
      if (call.method === 'plane.startHub') {
        if (call.argument('engineEpoch') !== this.epoch) throw new Error('stale_engine_epoch')
        dispatcher.ready(this.epoch)
        const config = new HubConfig(call.argument('hubUrl'), call.argument('deviceId'),
          call.argument('deviceName'), call.argument('appId'), call.argument('appName'),
          (address: string) => url.URL.parseURL(address).hostname)
        result.success(owner.start(this.epoch, call.argument('operationId'), config))
      } else if (call.method === 'plane.stopHub' || call.method === 'plane.hubState') {
        const state = owner.state(this.epoch)
        if (call.hasArgument('operationId') && call.argument('operationId') !== state['operationId']) throw new Error('stale_operation')
        if (call.method === 'plane.stopHub') {
          const pending = dispatcher.stop(this.epoch)
          owner.stop(this.epoch)
          result.success(pending)
        } else {
          result.success(state)
        }
      } else if (['capability.register', 'capability.resolveOrAbort', 'capability.closeBegin', 'capability.closeAwait',
        'capability.invoke.result', 'capability.state.result', 'events.emit'].includes(call.method)) {
        dispatcher.method(this.epoch, call.method, channelArguments(call.args)).then((value: Object | null) => {
          result.success(value)
        }).catch((error: Error) => result.error(error.message, error.message, null))
      } else {
        result.notImplemented()
      }
    } catch (error) {
      const code = (error as Error).message
      result.error(code, code, null)
    }
  }
}
