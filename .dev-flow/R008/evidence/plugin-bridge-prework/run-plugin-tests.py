from pathlib import Path
import subprocess,os,sys
base=Path('/private/tmp/r008-gradle-home/caches/modules-2/files-2.1')
def jar(group,name,version):
    x=list((base/group/name/version).glob(f'*/{name}-{version}.jar'))
    if len(x)!=1: raise RuntimeError((group,name,version,x))
    return str(x[0])
compiler=[jar('org.jetbrains.kotlin','kotlin-compiler-embeddable','2.0.21'),jar('org.jetbrains.kotlin','kotlin-stdlib','2.0.21'),jar('org.jetbrains.kotlin','kotlin-script-runtime','2.0.21'),jar('org.jetbrains.kotlin','kotlin-reflect','1.6.10'),jar('org.jetbrains.kotlin','kotlin-daemon-embeddable','2.0.21'),jar('org.jetbrains.intellij.deps','trove4j','1.0.20200330'),jar('org.jetbrains.kotlinx','kotlinx-coroutines-core-jvm','1.6.4'),jar('org.jetbrains','annotations','13.0')]
libs=[jar('org.jetbrains.kotlin','kotlin-stdlib','2.0.21'),jar('org.jetbrains.kotlinx','kotlinx-coroutines-core-jvm','1.9.0'),jar('junit','junit','4.13.2'),jar('org.hamcrest','hamcrest-core','1.3'),jar('org.jetbrains','annotations','13.0'),jar('org.json','json','20240303'),jar('com.google.code.gson','gson','2.11.0'),jar('com.squareup.okhttp3','okhttp','4.12.0'),jar('com.squareup.okio','okio-jvm','3.6.0'),jar('org.nanohttpd','nanohttpd','2.3.1'),'/opt/homebrew/share/flutter/bin/cache/artifacts/engine/android-arm/flutter.jar','/Users/shzj/Library/Android/sdk/platforms/android-35/android.jar','/private/tmp/r008-lifecycle/kotlin/build/libs/debug-control-plane-kotlin-0.5.3.jar']
root=Path('/private/tmp/shared-owner-plugin-integration/flutter_debug_control_plane/android/src')
out=Path('/private/tmp/shared-owner-plugin-integration/classes');out.mkdir(exist_ok=True)
sources=[str(p) for p in (root/'main/kotlin').rglob('*.kt')]
sources += [str(root/'test/kotlin/com/pantas/debug/controlplane/flutter/BridgeTestDoubles.kt'),str(root/'test/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPluginTest.kt'),str(root/'test/kotlin/com/pantas/debug/controlplane/flutter/SharedPlaneRegressionTest.kt')]
r=subprocess.run(['java','-cp',os.pathsep.join(compiler),'org.jetbrains.kotlin.cli.jvm.K2JVMCompiler','-no-stdlib','-no-reflect','-classpath',os.pathsep.join(libs),'-d',str(out),*sources])
if r.returncode: sys.exit(r.returncode)
cp=os.pathsep.join([str(out),*libs])
if len(sys.argv) > 1:
    subprocess.run(['javac','-cp',cp,'-d',str(out),'/private/tmp/shared-owner-plugin-integration/SelectedJUnit.java'],check=True)
    r=subprocess.run(['java','-cp',cp,'SelectedJUnit','com.pantas.debug.controlplane.flutter.SharedPlaneRegressionTest',*sys.argv[1:]])
else:
    r=subprocess.run(['java','-cp',cp,'org.junit.runner.JUnitCore','com.pantas.debug.controlplane.flutter.DebugControlPlaneFlutterPluginTest'])
sys.exit(r.returncode)
