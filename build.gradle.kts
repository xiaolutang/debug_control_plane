plugins {
    kotlin("jvm") version "2.0.21"
    application
    jacoco
}

repositories {
    mavenCentral()
}

dependencies {
    implementation("org.nanohttpd:nanohttpd:2.3.1")
    implementation("org.json:json:20240303")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("com.google.code.gson:gson:2.11.0") { exclude(group = "com.google.errorprone", module = "error_prone_annotations") }
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-core:1.9.0")
    testImplementation("junit:junit:4.13.2")
    testImplementation("com.squareup.okhttp3:mockwebserver:4.12.0")
    testImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-test:1.9.0")
}

kotlin {
    jvmToolchain(17)
    sourceSets.main {
        kotlin.srcDirs("flutter_debug_control_plane/android/src/main/kotlin", "tools/plugin_jvm/src/main/kotlin")
        kotlin.exclude("com/pantas/debug/controlplane/flutter/**")
    }
    sourceSets.test { kotlin.srcDir("tools/plugin_jvm/src/test/kotlin") }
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
    val pythonProject = projectDir.resolve("python").normalize()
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
    inputs.dir("fixtures").withPathSensitivity(PathSensitivity.RELATIVE)
    inputs.property("hubTestPython", pythonCommand)
    inputs.files(fileTree(pythonProject) {
        include("debug_control_plane/**/*.py", "tests/hub_dart_peer.py", "pyproject.toml")
    }).withPathSensitivity(PathSensitivity.RELATIVE)
    useJUnit()
    testLogging {
        events("passed", "skipped", "failed", "standardOut", "standardError")
        showStandardStreams = true
    }
}

tasks.jacocoTestReport {
    dependsOn(tasks.test)
    reports {
        xml.required.set(true)
        html.required.set(true)
    }
}
