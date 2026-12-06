# ECPC Desktop Widget

The native desktop client is a Tauri 2 application. It currently targets trainee accounts; coach support is a separate phase.

## Linux Mint 21.3 / Ubuntu 22.04

Install the native build dependencies:

```bash
sudo apt update
sudo apt install -y \
  libwebkit2gtk-4.1-dev \
  build-essential curl wget file \
  libxdo-dev libssl-dev \
  libayatana-appindicator3-dev librsvg2-dev \
  libdbus-1-dev pkg-config gnome-keyring
```

Install Rust using the official rustup installer if it is not already installed:

```bash
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
source "$HOME/.cargo/env"
rustc --version
cargo --version
```

Build and run the widget from the repository root:

```bash
cargo run --manifest-path desktop-widget/Cargo.toml
```

For an optimized executable:

```bash
cargo build --manifest-path desktop-widget/Cargo.toml --release
./desktop-widget/target/release/ecpc-desktop-widget
```

The Linux build stores the device token using the Secret Service keyring backend. A working desktop keyring session (for example, GNOME Keyring) must be unlocked for secure sign-in persistence.

### Run a prebuilt Linux artifact

The GitHub Actions Linux artifact is built on Ubuntu 22.04 to match the Linux Mint 21.3 / Ubuntu 22.04 base. To run that binary, install the runtime libraries and a Secret Service provider:

```bash
sudo apt update
sudo apt install -y libwebkit2gtk-4.1-0 gnome-keyring
chmod +x ./ecpc-desktop-widget
./ecpc-desktop-widget
```

The artifact itself does not include WebKitGTK or the desktop keyring service; those remain system dependencies.

## Windows

The Windows build uses Windows Credential Manager. GitHub Actions builds the Windows executable and uploads it as a workflow artifact.

## Authentication and deployment

The desktop client uses the existing ECPC web session to create a short-lived, one-time pairing code. The native app exchanges it for a device token and stores that token in the operating system's credential store.

The pairing API changes in this pull request must be deployed to the ECPC production API before sign-in can work against the production domain. Building the desktop executable does not deploy or change the website.

## Current scope

- Trainee widget only.
- Manual refresh; no background polling.
- Read-only Notion-backed data.
- Task links open in the system browser.
- Theme and accent color preferences are local to the desktop app.
- No signed installer yet; CI artifacts are development builds.
