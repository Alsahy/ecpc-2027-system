# ECPC 2027 Android Widget

Native Android companion for the ECPC 2027 trainee dashboard.

## Identity
- Application ID / namespace: \`com.ecpc2027.widget\`
- Android source root: \`android/\`
- Widget UI: Jetpack Glance 1.2.0
- Minimum Android version: Android 8.0 (API 26)
- Data source: existing ECPC Device API; Notion remains the source of truth.

## Build environment
- JDK 17
- Android SDK Platform 36
- Android Build Tools 36.0.0
- Gradle 8.13
- Android Gradle Plugin 8.11.1
- Kotlin 2.2.21

The Gradle wrapper properties are included; wrapper JAR and launcher scripts are not committed. On Linux/macOS, run `bash ./build.sh` from this directory after installing Android SDK Platform 36 and Build Tools 36.0.0. The script downloads the pinned Gradle distribution into the user's Gradle cache. Run `bash ./build.sh :app:signingReport` to print the local debug signing fingerprints needed for Google Cloud's Android OAuth client. GitHub Actions uses the same Gradle version to build a debug APK.

## Google OAuth configuration
The app uses Google Credential Manager to request a Google ID token whose audience is the existing Web OAuth Client ID configured as \`GOOGLE_CLIENT_ID\` in Vercel.

For local builds, provide the same Web Client ID through a local Gradle property or environment variable named \`ECPC_GOOGLE_WEB_CLIENT_ID\`. Do not commit the value. The Android OAuth client (package name plus signing certificate SHA-1/SHA-256 fingerprints) must also be registered in Google Cloud before sign-in can succeed.

## Implemented
- Android application module, launcher activity, and native Glance home-screen widget.
- Google Credential Manager sign-in flow and backend device-token exchange.
- Device token encryption using an Android Keystore AES-GCM key, stored through Preferences DataStore.
- Device-token revocation on sign-out.
- Device API client for token issue, widget data, and token revocation.
- Encrypted local widget snapshot cache.
- WorkManager refresh every 30 minutes when network is available, plus manual refresh from the app and widget.
- GitHub Actions workflow for debug APK builds (`.github/workflows/android-build.yml`).

## Still pending
- CI debug APK build verified successfully in GitHub Actions (PR #1).
- Real device installation, Google OAuth sign-in, and widget refresh tests remain pending.
- Google Android OAuth client registration using the final signing certificate fingerprints.
- Release signing and internal APK distribution.
- Final UI polish and verification across different Android launchers and screen sizes.

No OAuth client IDs, signing keys, API secrets, or user tokens belong in this repository.

## Backend contract
- \`POST /api/auth/device\` exchanges a Google ID token for a device bearer token.
- \`GET /api/data/widget_device\` returns trainee widget data using \`Authorization: Bearer <device_token>\`.
- \`POST /api/auth/device_revoke\` revokes the current device token.

API base URL: \`https://ecpc-2027-system.vercel.app\`.
