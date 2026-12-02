import java.io.File

plugins {
    id("com.android.application")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

android {
    namespace = "com.debugplane.debug_control_plane_acceptance_example"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
        // The plugin module (flutter_debug_control_plane) enables core
        // library desugaring; consuming apps must enable it too.
        isCoreLibraryDesugaringEnabled = true
    }

    defaultConfig {
        // TODO: Specify your own unique Application ID (https://developer.android.com/studio/build/application-id.html).
        applicationId = "com.debugplane.debug_control_plane_acceptance_example"
        // You can update the following values to match your application needs.
        // For more information, see: https://flutter.dev/to/review-gradle-config.
        minSdk = flutter.minSdkVersion
        targetSdk = flutter.targetSdkVersion
        versionCode = flutter.versionCode
        versionName = flutter.versionName
        // R008-BF025: instrumentation runner for TwoEngineLifecycleTest
        // (double-engine shared-plane lifecycle). Plain defaultConfig
        // metadata for the androidTest source set — it does not affect the
        // flavor-less default build or the BF024 conditional flavors below.
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    // R008-BF025: androidx.test:core (pinned by the consistent-resolution
    // lock the flutter tool's debug-classpath integration_test artifact
    // imposes) predates the Android 12 exported requirement — its
    // InstrumentationActivityInvoker activities fail the androidTest manifest
    // merger on modern targetSdk. Generated overlay into the build dir (same
    // pattern as the BF024 flavor overlay below); no source-tree file added.
    val androidTestOverlayRoot = layout.buildDirectory
        .dir("generated/r008Bf025AndroidTestOverlay").get().asFile
    val androidTestOverlayManifest = File(androidTestOverlayRoot, "AndroidManifest.xml")
    androidTestOverlayManifest.parentFile?.mkdirs()
    androidTestOverlayManifest.writeText(
        """
        <manifest xmlns:android="http://schemas.android.com/apk/res/android"
            xmlns:tools="http://schemas.android.com/tools">
            <application>
                <activity
                    android:name="androidx.test.core.app.InstrumentationActivityInvoker${'$'}BootstrapActivity"
                    android:exported="true"
                    tools:node="merge" />
                <activity
                    android:name="androidx.test.core.app.InstrumentationActivityInvoker${'$'}EmptyFloatingActivity"
                    android:exported="true"
                    tools:node="merge" />
                <activity
                    android:name="androidx.test.core.app.InstrumentationActivityInvoker${'$'}EmptyActivity"
                    android:exported="true"
                    tools:node="merge" />
                <activity
                    android:name="androidx.test.core.app.InstrumentationActivityInvoker${'$'}AlertDialogActivity"
                    android:exported="true"
                    tools:node="merge" />
            </application>
        </manifest>
        """.trimIndent()
    )
    sourceSets.getByName("androidTest").manifest.srcFile(androidTestOverlayManifest)

    buildTypes {
        release {
            // TODO: Add your own signing config for the release build.
            // Signing with the debug keys for now, so `flutter run --release` works.
            signingConfig = signingConfigs.getByName("debug")
        }
    }

    // R008-BF024: two hosts with distinct applicationIds must be installable
    // side by side on one device (`flutter test --flavor hubalpha|hubbeta`).
    // The flavors are declared only when a flavor task is requested: the
    // Flutter tool looks for `app-<flavor>-debug.apk` on flavored runs and for
    // `app-debug.apk` otherwise, and AGP has no "default flavor" — declaring
    // the dimension unconditionally would break every flavor-less build of
    // the existing acceptance flows. Task-name branching is evaluated at
    // configuration time, so a plain `flutter test`/`flutter build` still
    // compiles the unsuffixed default applicationId variant.
    if (gradle.startParameter.taskNames.any {
            it.contains("hubalpha", ignoreCase = true) ||
                it.contains("hubbeta", ignoreCase = true)
        }) {
        flavorDimensions += "host"
        productFlavors {
            create("hubalpha") {
                dimension = "host"
                applicationIdSuffix = ".hubalpha"
                versionNameSuffix = "-hubalpha"
            }
            create("hubbeta") {
                dimension = "host"
                applicationIdSuffix = ".hubbeta"
                versionNameSuffix = "-hubbeta"
            }
        }
        // The hub connection is a native OkHttp WebSocket to the loopback
        // address mapped by `adb reverse` (ws://127.0.0.1:<port>/app). API
        // 28+ blocks cleartext unless the app opts in via a network security
        // config; the driver hosts are test fixtures, so the generated flavor
        // source-set overlay permits cleartext for 127.0.0.1/localhost only.
        // Generated into the build directory at configuration time so the
        // flavor-less default variant stays untouched.
        val generatedRoot = layout.buildDirectory
            .dir("generated/r008Bf024HostOverlay").get().asFile
        val xmlDir = File(generatedRoot, "res/xml").apply { mkdirs() }
        File(xmlDir, "loopback_cleartext.xml").writeText(
            """
            <?xml version="1.0" encoding="utf-8"?>
            <network-security-config>
                <domain-config cleartextTrafficPermitted="true">
                    <domain includeSubdomains="false">127.0.0.1</domain>
                    <domain includeSubdomains="false">localhost</domain>
                </domain-config>
            </network-security-config>
            """.trimIndent()
        )
        val overlayManifest = File(generatedRoot, "AndroidManifest.xml")
        overlayManifest.writeText(
            """
            <manifest xmlns:android="http://schemas.android.com/apk/res/android">
                <application
                    android:networkSecurityConfig="@xml/loopback_cleartext"/>
            </manifest>
            """.trimIndent()
        )
        listOf("hubalpha", "hubbeta").forEach { flavor ->
            sourceSets.maybeCreate(flavor).let { sourceSet ->
                sourceSet.res.srcDir(xmlDir.parentFile)
                sourceSet.manifest.srcFile(overlayManifest)
            }
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}

dependencies {
    coreLibraryDesugaring("com.android.tools:desugar_jdk_libs:2.1.5")
    // R008-BF025: AndroidX runner/junit for the androidTest source set
    // (TwoEngineLifecycleTest). androidTest-only — never on the app classpath
    // of any variant; the debug-source-set host (TwoEngineTestHost) is on the
    // androidTest classpath automatically via the debug build type.
    // Version alignment: the flutter tool injects the integration_test
    // artifact into the DEBUG runtime classpath (androidx.test:runner 1.3.0 /
    // junit 4.12), and AGP consistent resolution locks those into the
    // androidTest configurations — declaring newer versions fails resolution.
    androidTestImplementation("androidx.test:runner:1.3.0")
    androidTestImplementation("androidx.test.ext:junit:1.1.0")
    androidTestImplementation("junit:junit:4.12")
    // R008-BF025: the Kotlin core is an `implementation` dep of the plugin
    // (not transitively visible), but the debug-source-set host drives the
    // shared-plane owner APIs directly (PlaneCarrier/HubClient/ControlPlane).
    // Same coordinate the plugin declares — the example's composite build
    // (android/settings.gradle.kts includeBuild) substitutes it with the
    // sibling local kotlin project, so this resolves to local sources.
    debugImplementation("com.github.xiaolutang:debug_control_plane:0.5.3")
    debugImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-core:1.9.0")
    debugImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
}
