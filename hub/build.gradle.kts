import java.security.KeyStore
import java.security.MessageDigest
import java.util.Properties

// The APK for the TV must be signed by the release key of signing/release-cert.sha256 (see docs/SIGNING.md):
// Android refuses an update signed by another key. The debug key is for explicit test builds and CI only.
val signing = File(System.getenv("S4F_SIGNING") ?: "${System.getProperty("user.home")}/.config/streaming4free/signing/signing.properties")
val signingProps = Properties().apply { if (signing.isFile) signing.inputStream().use { load(it) } }
val testBuild = System.getenv("S4F_TEST_BUILD") == "1" || System.getenv("CI") == "true"
// The local lab (docs/LAB.md): private lists and settings, read from a folder outside the repository by the lab flavor only.
val labDir = File(System.getenv("IPTV4FREE_LAB") ?: "${System.getProperty("user.home")}/.local/state/iptv4free/lab")

plugins {
    id("com.android.application") version "9.5.1" // Kotlin support is built in since AGP 9
}

android {
    namespace = "com.local.streaming4free"
    compileSdk = 36
    defaultConfig {
        applicationId = "com.local.streaming4free"
        minSdk = 23
        targetSdk = 34 // same as WATCHED and CINEFUSE TV
        versionCode = 8
        versionName = "4.0" // 2.0: hub + Kodi interface; 2.1: playback reliability; 3.0: public/lab, languages, statuses; 3.1: sources engine, guide, diagnostics; 3.2: proven sources, live catalog, official lives; 4.0: channels first, instant zapping, own guide
    }
    // public: what anyone builds from a clean clone, nothing private inside. lab: the same app plus the private lists of
    // the lab folder, French by default. Same package and release key: either one updates the app on the TV, data kept.
    flavorDimensions += "dist"
    productFlavors {
        create("public") { dimension = "dist" }
        create("lab") { dimension = "dist"; versionNameSuffix = "-lab" }
    }
    sourceSets.getByName("lab") { assets.srcDirs(labDir.resolve("assets")) }
    // WATCHED and CINEFUSE TV run inside the app, from the same sources as their standalone builds
    sourceSets.getByName("main") { java.srcDirs("../src", "../cinefuse/src") }
    if (signing.isFile) signingConfigs.create("stable") {
        storeFile = file(signingProps.getProperty("storeFile"))
        storePassword = signingProps.getProperty("storePassword")
        keyAlias = signingProps.getProperty("keyAlias")
        keyPassword = signingProps.getProperty("keyPassword")
    }
    buildTypes {
        // The probe (src/debug): an app of its own, without a tile, so its measures never touch the favourites and history
        // of the app installed on the same TV (tools/media3_check.py)
        debug { applicationIdSuffix = ".probe" }
        release {
            // S4F_RECOVERY=1: the same app, readable by its owner over ADB (run-as): tools/tv.sh backup, restore and downgrade
            isDebuggable = System.getenv("S4F_RECOVERY") == "1"
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"))
            // checkReleaseKey stops the build before packaging when this is the debug key outside a test build
            signingConfig = signingConfigs.findByName("stable") ?: signingConfigs.getByName("debug")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    lint {
        abortOnError = false
    }
}

dependencies {
    val media3 = "1.11.1"
    implementation("androidx.recyclerview:recyclerview:1.3.2")
    implementation("androidx.media3:media3-exoplayer:$media3")
    implementation("androidx.media3:media3-exoplayer-hls:$media3")
    implementation("androidx.media3:media3-exoplayer-dash:$media3")
    implementation("androidx.media3:media3-ui:$media3")
    implementation("io.coil-kt:coil:2.7.0")
    testImplementation("junit:junit:4.13.2")
    testImplementation("net.sf.kxml:kxml2:2.3.0") // the XML parser Android ships, for the guide tests
    testImplementation("org.json:json:20240303") // Android's own org.json is a stub in JVM tests
}

val checkReleaseKey by tasks.registering {
    val props = signingProps
    val path = signing.path
    val test = testBuild
    val expected = rootDir.resolve("../signing/release-cert.sha256").readText().trim()
    doLast {
        if (props.isEmpty) {
            if (!test) throw GradleException("No release key ($path). See docs/SIGNING.md; for a test build only: S4F_TEST_BUILD=1.")
            logger.warn("Test build: signed with the debug key. It cannot update the apps installed on the TV.")
            return@doLast
        }
        val ks = KeyStore.getInstance(File(props.getProperty("storeFile")), props.getProperty("storePassword").toCharArray())
        val cert = ks.getCertificate(props.getProperty("keyAlias")) ?: throw GradleException("Alias ${props.getProperty("keyAlias")} not in the keystore.")
        val got = MessageDigest.getInstance("SHA-256").digest(cert.encoded).joinToString("") { "%02x".format(it) }
        if (got != expected) throw GradleException("Release key certificate $got, expected $expected (signing/release-cert.sha256).")
    }
}
// The IPTV4FREE lists (France, Portugal, Monde: the Kodi interface's 8 041 channels) are built on the Mac by
// tcl_tv/iptv and hold relays the public catalog excludes: ./import_tv_lists.sh copies them into the lab folder.
val checkTvLists by tasks.registering {
    val dir = labDir.resolve("assets/tv")
    val test = testBuild
    doLast {
        val missing = listOf("france", "portugal", "monde").filter { !dir.resolve("$it.m3u").isFile }
        if (missing.isEmpty()) return@doLast
        if (!test) throw GradleException("IPTV4FREE lists missing in $dir: $missing. Run ./import_tv_lists.sh; for a test build only: S4F_TEST_BUILD=1.")
        logger.warn("Test build without the IPTV4FREE lists $missing: catalog channels only.")
    }
}
// Nothing private may reach a public APK: no list in the repository's source sets, and no lab folder inside the repository.
val checkPublicAssets by tasks.registering {
    val src = file("src")
    val repo = rootDir.resolve("..").canonicalPath + File.separator
    val lab = labDir.canonicalPath
    doLast {
        if (lab.startsWith(repo)) throw GradleException("The lab folder $lab is inside the repository: keep it outside (docs/LAB.md).")
        val leaks = src.walkTopDown().filter { f -> f.isFile && !f.path.contains("/src/lab/") &&
            (f.extension.lowercase() in setOf("m3u", "m3u8") || f.path.contains("/assets/tv/")) }.toList()
        if (leaks.isNotEmpty()) throw GradleException("Private lists in the public sources (move them to the lab folder): $leaks")
    }
}
tasks.matching { it.name.startsWith("package") && it.name.endsWith("Release") }.configureEach { dependsOn(checkReleaseKey) }
tasks.matching { it.name.startsWith("packageLab") }.configureEach { dependsOn(checkTvLists) }
tasks.matching { it.name.startsWith("packagePublic") || it.name.startsWith("preBuild") }.configureEach { dependsOn(checkPublicAssets) }
