import {
  FlutterAbility, FlutterEngine, FlutterEngineGroup, MethodCall, MethodCallHandler, MethodChannel, MethodResult
} from '@ohos/flutter_ohos';
import { Options } from '@ohos/flutter_ohos/src/main/ets/embedding/engine/FlutterEngineGroup';
import { DartEntrypoint } from '@ohos/flutter_ohos/src/main/ets/embedding/engine/dart/DartExecutor';
import { GeneratedPluginRegistrant } from '../plugins/GeneratedPluginRegistrant';

export default class EntryAbility extends FlutterAbility implements MethodCallHandler {
  private group: FlutterEngineGroup = new FlutterEngineGroup();
  private workers: Map<string, FlutterEngine> = new Map();

  configureFlutterEngine(engine: FlutterEngine): void {
    super.configureFlutterEngine(engine);
    GeneratedPluginRegistrant.registerWith(engine);
    const channel = new MethodChannel(engine.getDartExecutor().getBinaryMessenger(), 'r011/temp-host');
    channel.setMethodCallHandler(this);
  }

  onMethodCall(call: MethodCall, result: MethodResult): void {
    const label = call.method.slice(-1);
    if (call.method === 'createA' || call.method === 'createB') {
      const entry = DartEntrypoint.createDefault();
      entry.dartEntrypointFunctionName = 'engine' + label;
      const options = new Options(this.context).setDartEntrypoint(entry);
      const engine = this.group.createAndRunEngineByOptions(options);
      this.workers.set(label, engine);
      GeneratedPluginRegistrant.registerWith(engine);
      result.success(null);
    } else if (call.method === 'dropA' || call.method === 'dropB') {
      const engine = this.workers.get(label);
      if (!engine) {
        result.error('missing', 'Missing worker ' + label, null);
        return;
      }
      engine.destroy();
      this.workers.delete(label);
      result.success(null);
    } else {
      result.notImplemented();
    }
  }
}
