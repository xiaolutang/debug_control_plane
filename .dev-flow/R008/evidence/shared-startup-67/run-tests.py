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
root=Path('/private/tmp/shared-owner-startup')
out=Path('/private/tmp/shared-owner-startup/classes');out.mkdir(exist_ok=True)
sources=[str(root/'TestOwners.kt'),str(root/'SharedStartup.kt'),str(root/'SharedStartupTest.kt'),str(root/'SharedStartupTokenTest.kt'),str(root/'SharedStartupFatalTest.kt'),str(root/'SharedStartupHandlerTest.kt'),str(root/'OwnerIsolationAuditTest.kt'),str(root/'PlaneRegistrationTest.kt'),str(root/'HttpDuringHubStopAuditTest.kt'),str(root/'HubLegacyIsolationTest.kt'),str(root/'TerminatedEngineAuditTest.kt'),str(root/'TerminatedRecoveryTest.kt'),str(root/'CallerIsolationTest.kt'),str(root/'TerminatedActorAuditTest.kt'),str(root/'TerminatedActorRecoveryTest.kt'),str(root/'LostDetachTokenAuditTest.kt'),str(root/'DetachedRecoveryTest.kt'),str(root/'MandatoryHostTest.kt')]
cmd=['java','-cp',os.pathsep.join(compiler),'org.jetbrains.kotlin.cli.jvm.K2JVMCompiler','-no-stdlib','-no-reflect','-classpath',os.pathsep.join(libs),'-d',str(out),*sources]
r=subprocess.run(cmd)
if r.returncode: sys.exit(r.returncode)
r=subprocess.run(['java','-cp',os.pathsep.join([str(out),*libs]),'org.junit.runner.JUnitCore','com.pantas.debug.controlplane.flutter.SharedStartupTest','com.pantas.debug.controlplane.flutter.SharedStartupTokenTest','com.pantas.debug.controlplane.flutter.SharedStartupFatalTest','com.pantas.debug.controlplane.flutter.SharedStartupHandlerTest','com.pantas.debug.controlplane.flutter.OwnerIsolationAuditTest','com.pantas.debug.controlplane.flutter.PlaneRegistrationTest','com.pantas.debug.controlplane.flutter.HttpDuringHubStopAuditTest','com.pantas.debug.controlplane.flutter.HubLegacyIsolationTest','com.pantas.debug.controlplane.flutter.TerminatedEngineAuditTest','com.pantas.debug.controlplane.flutter.TerminatedRecoveryTest','com.pantas.debug.controlplane.flutter.CallerIsolationTest','com.pantas.debug.controlplane.flutter.TerminatedActorAuditTest','com.pantas.debug.controlplane.flutter.TerminatedActorRecoveryTest','com.pantas.debug.controlplane.flutter.LostDetachTokenAuditTest','com.pantas.debug.controlplane.flutter.DetachedRecoveryTest','com.pantas.debug.controlplane.flutter.MandatoryHostTest'])
sys.exit(r.returncode)
