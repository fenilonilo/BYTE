import org.jetbrains.kotlin.gradle.dsl.JvmTarget
import java.util.Properties

// Written by provision.sh (gitignored). Without it the app falls back to the sign-in screen.
val secrets = Properties().apply {
    rootProject.file("byte.secrets.properties").takeIf { it.exists() }?.inputStream()?.use { load(it) }
}
fun secret(key: String) = "\"" + secrets.getProperty(key, "") + "\""

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("org.jetbrains.kotlin.plugin.serialization")
}

// Push needs the Firebase app file (docs/jarvis/push.md, gitignored); without it the app runs without push.
if (file("google-services.json").exists()) {
    apply(plugin = "com.google.gms.google-services")
    // the debug build's ".debug" package is not registered in Firebase
    tasks.matching { it.name == "processDebugGoogleServices" }.configureEach { enabled = false }
}

android {
    namespace = "dev.bytehome.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "dev.bytehome.app"
        minSdk = 30
        targetSdk = 35
        versionCode = 4
        versionName = "1.3"
        buildConfigField("String", "SERVER", secret("server"))
        buildConfigField("String", "SEED_REFRESH", secret("seed_refresh"))
    }

    buildTypes {
        debug {
            // emulator build against the dev API on the host; never shipped
            applicationIdSuffix = ".debug"
            buildConfigField("String", "SERVER", "\"http://10.0.2.2:8000\"")
        }
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            // shortcut: sideloaded personal build signed with the debug key; add a real keystore before any store
            signingConfig = signingConfigs.getByName("debug")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
}

kotlin { compilerOptions { jvmTarget.set(JvmTarget.JVM_17) } }

dependencies {
    implementation(platform("androidx.compose:compose-bom:2025.04.01"))
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.activity:activity-compose:1.10.1")
    implementation("androidx.glance:glance-appwidget:1.1.1")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation(platform("com.google.firebase:firebase-bom:33.12.0"))
    implementation("com.google.firebase:firebase-messaging")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.8.1")
    testImplementation("junit:junit:4.13.2")
}
