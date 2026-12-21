fn main() {
    // The Windows icon is embedded by tauri-build, but it does not watch the
    // icon files itself; without this a replaced icon.ico would silently keep
    // the previously embedded exe/taskbar/tray icon.
    println!("cargo:rerun-if-changed=icons/icon.ico");
    println!("cargo:rerun-if-changed=icons/icon.png");
    tauri_build::build()
}
