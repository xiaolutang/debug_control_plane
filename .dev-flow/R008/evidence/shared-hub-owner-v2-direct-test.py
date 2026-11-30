from pathlib import Path
import subprocess, os, sys
base=Path('/private/tmp/r008-gradle-home/caches/modules-2/files-2.1')
def jar(group, name, version):
    found=list((base/group/name/version).glob(f'*/{name}-{version}.jar'))
    if len(found)!=1: raise RuntimeError(f'missing or ambiguous {group}:{name}:{version}: {found}')
    return str(found[0])
compiler=[jar('org.jetbrains.kotlin','kotlin-compiler-embeddable','2.0.21'),jar('org.jetbrains.kotlin','kotlin-stdlib','2.0.21'),jar('org.jetbrains.kotlin','kotlin-script-runtime','2.0.21'),jar('org.jetbrains.kotlin','kotlin-reflect','1.6.10'),jar('org.jetbrains.kotlin','kotlin-daemon-embeddable','2.0.21'),jar('org.jetbrains.intellij.deps','trove4j','1.0.20200330'),jar('org.jetbrains.kotlinx','kotlinx-coroutines-core-jvm','1.6.4')]
libs=[jar('org.jetbrains.kotlin','kotlin-stdlib','2.0.21'),jar('org.jetbrains.kotlinx','kotlinx-coroutines-core-jvm','1.6.4'),jar('junit','junit','4.13.2'),jar('org.hamcrest','hamcrest-core','1.3'),jar('org.jetbrains','annotations','13.0')]
compiler.append(jar('org.jetbrains','annotations','13.0'))
root=Path('/private/tmp/r008-lifecycle/flutter_debug_control_plane/android/src')
out=Path('/private/tmp/r008-lifecycle/direct-test-classes');out.mkdir(exist_ok=True)
sources=[str(root/'main/kotlin/com/pantas/debug/controlplane/flutter/SharedHubOwnerV2.kt'),str(root/'test/kotlin/com/pantas/debug/controlplane/flutter/SharedHubOwnerV2Test.kt')]
cmd=['java','-cp',os.pathsep.join(compiler),'org.jetbrains.kotlin.cli.jvm.K2JVMCompiler','-no-stdlib','-no-reflect','-classpath',os.pathsep.join(libs),'-d',str(out),*sources]
r=subprocess.run(cmd)
if r.returncode: sys.exit(r.returncode)
r=subprocess.run(['java','-cp',os.pathsep.join([str(out),*libs]),'org.junit.runner.JUnitCore','com.pantas.debug.controlplane.flutter.SharedHubOwnerV2Test'])
sys.exit(r.returncode)
