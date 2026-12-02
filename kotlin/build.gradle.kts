plugins {
    kotlin("jvm") version "2.0.21"
    application
    // R025-BF004-1 (spike-b §1.4 hard constraint): maven-publish MUST be
    // explicitly enabled with a publication declared below — otherwise the
    // publishToMavenLocal task does not exist and the online JitPack build
    // fails ("Projects using Gradle need to have either the maven or
    // maven-publish plugin enabled").
    `maven-publish`
    `java-library`
    // R009-BF014: JaCoCo — Gradle core plugin (ships with the distribution,
    // zero network fetch) consumed by ci/r009-coverage.sh. The wiring below is
    // additive only: jacocoTestReport is NOT attached to build/check, the
    // existing test task keeps its exact semantics, and publishing (JitPack)
    // is untouched.
    jacoco
}

// JitPack multi-module GAV (spike-b §2.4):
//   com.github.xiaolutang.debug_control_plane:kotlin:<tag>
// Local dev path consumers (plugin includeBuild, pantas_launcher composite
// build) keep substituting via the com.pantas.debug.controlplane:core
// coordinate declared in their settings.gradle.kts — see
// publishing.publications below which keeps artifactId = "kotlin".
group = "com.github.xiaolutang.debug_control_plane"
version = "0.5.3"

repositories {
    mavenCentral()
}

dependencies {
    // NanoHTTPD: lightweight embeddable HTTP server, no business deps.
    api("org.nanohttpd:nanohttpd:2.3.1")
    // org.json: JSON encoding (bundled on Android; explicit for pure JVM tests).
    implementation("org.json:json:20240303")
    // WebSocket transport for apps connecting to the local development hub.
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("com.google.code.gson:gson:2.11.0") { exclude(group = "com.google.errorprone", module = "error_prone_annotations") }
    // Coroutines: for cooperative broadcast / SSE lifecycle.
    api("org.jetbrains.kotlinx:kotlinx-coroutines-core:1.9.0")
    testImplementation("junit:junit:4.13.2")
    testImplementation("com.squareup.okhttp3:mockwebserver:4.12.0")
    testImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-test:1.9.0")
}

kotlin {
    jvmToolchain(17)
}

application {
    mainClass.set("com.pantas.debug.controlplane.MainKt")
}

val hubTestRuntime = sourceSets.test.get().runtimeClasspath

tasks.register<JavaExec>("runHubTestDriver") {
    group = "verification"
    description = "Run the local Hub test fixture using JSON lines on standard I/O"
    dependsOn(tasks.testClasses)
    classpath = hubTestRuntime
    mainClass.set("com.pantas.debug.controlplane.HubTestDriver")
    standardInput = System.`in`
}

tasks.test {
    systemProperty("hubTestClasspath", hubTestRuntime.asPath)
    addTestListener(object : TestListener {
        override fun beforeSuite(suite: TestDescriptor) = Unit
        override fun beforeTest(test: TestDescriptor) = Unit
        override fun afterTest(test: TestDescriptor, result: TestResult) = Unit
        override fun afterSuite(suite: TestDescriptor, result: TestResult) {
            if (suite.parent == null) {
                logger.lifecycle("${result.successfulTestCount} passed, ${result.failedTestCount} failed, ${result.skippedTestCount} skipped")
            }
        }
    })
    val pythonProject = projectDir.resolve("../python").normalize()
    val localPython = pythonProject.resolve(".venv/bin/python")
    val python = providers.environmentVariable("HUB_TEST_PYTHON").orNull
        ?: providers.gradleProperty("hubTestPython").orNull
        ?: providers.environmentVariable("PYTHON_BIN").orNull
        ?: localPython.takeIf { it.canExecute() }?.path
        ?: "python3"
    val interpreter = if ('/' in python) {
        pythonProject.parentFile.resolve(python).normalize()
    } else {
        providers.environmentVariable("PATH").get().split(File.pathSeparator)
            .map { File(it, python) }.firstOrNull { it.isFile && it.canExecute() }
    }
    val pythonCommand = interpreter?.absolutePath ?: python
    environment("HUB_TEST_PYTHON", pythonCommand)
    inputs.property("hubTestPython", pythonCommand)
    inputs.files(fileTree(pythonProject) {
        include("debug_control_plane/**/*.py", "tests/hub_dart_peer.py", "pyproject.toml")
    }).withPathSensitivity(PathSensitivity.RELATIVE)
    useJUnit()
    // Show test output for evidence capture.
    testLogging {
        events("passed", "skipped", "failed", "standardOut", "standardError")
        showStandardStreams = true
    }
}

// R009-BF014: coverage report for ci/r009-coverage.sh. Depends on the existing
// test task with ZERO edits to its semantics above (systemProperty /
// addTestListener / HUB_TEST_PYTHON resolution / useJUnit / testLogging stay
// as-is); NOT attached to build or check — ./gradlew build and the CI entries
// keep their exact behavior, XML+HTML are produced only on explicit
// jacocoTestReport invocation. The agent data file (build/jacoco/test.exec) is
// observational only: it never enters the published artifacts.
tasks.jacocoTestReport {
    dependsOn(tasks.test)
    reports {
        xml.required.set(true)
        html.required.set(true)
    }
}

// R025-BF004-1: explicit publication (spike-b §4.4) — JitPack copies these
// artifacts (jar + pom + .module) into its local Maven repository.
// artifactId defaults to the project name ("kotlin" — matches the
// settings.gradle.kts include leaf AND the directory name).
publishing {
    publications {
        create<MavenPublication>("maven") {
            from(components["java"])
        }
    }
}
