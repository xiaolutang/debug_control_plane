group = "com.pantas.debug.controlplane.flutter"
version = "0.5.4-rc.1"

plugins {
    id("com.android.library")
    id("org.jetbrains.kotlin.android")
}

allprojects {
    repositories {
        google()
        mavenCentral()
    }
}

// Standalone builds can use an already installed Flutter embedding without
// copying SDK artifacts into the project; host builds retain their default.
val flutterDebugJar = providers.gradleProperty("flutterDebugJar").orNull
    ?.let { file(it) } ?: projectDir.resolve("libs/flutter-debug.jar")
val flutterProfileJar = projectDir.resolve("libs/flutter-profile.jar")
val flutterReleaseJar = projectDir.resolve("libs/flutter-release.jar")

android {
    namespace = "com.pantas.debug.controlplane.flutter"
    compileSdk = 35

    defaultConfig {
        minSdk = 21
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    sourceSets["main"].java.srcDirs("src/main/kotlin")
    sourceSets["test"].java.srcDirs("src/test/kotlin")

    testOptions {
        unitTests.isReturnDefaultValues = true
    }
}

// AGP 9 host apps compile this script with KGP 2.1+, where the old
// android.kotlinOptions DSL is a script-compilation ERROR — set the JVM
// target via the Kotlin extension instead (works on KGP 2.0+).
kotlin {
    compilerOptions {
        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)
    }
}

dependencies {
    // io.flutter is allowed (the plugin itself needs it).
    // Newer Flutter SDKs (3.44+) dropped the per-abi embedding AARs from the
    // artifact cache and ship a unified `flutter.jar` per build mode instead —
    // fetched into libs/ by ./tool/fetch_flutter_artifacts.sh (jar fallback).
    if (flutterDebugJar.exists()) {
        compileOnly(files(flutterDebugJar))
    }

    implementation("org.nanohttpd:nanohttpd:2.3.1")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("com.google.code.gson:gson:2.11.0") {
        exclude(group = "com.google.errorprone", module = "error_prone_annotations")
    }
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-core:1.9.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")

    testImplementation("junit:junit:4.13.2")
    testImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-test:1.9.0")
    // org.json: bundled on Android; explicit for pure JVM tests (the Kotlin
    // core parses POST bodies with it, so RouteContext.body can carry
    // JSONObject/JSONArray — R026 e2e defect #2).
    testImplementation("org.json:json:20240303")
    testImplementation(files(flutterDebugJar))
}
