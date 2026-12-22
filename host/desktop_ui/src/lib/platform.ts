/* Words that differ between Windows and macOS. The app window (or a browser) runs on the same computer as the host
   service, so the browser's own platform is the right one. Use these in every text the user reads. */
export const IS_MAC = /Mac/i.test(navigator.userAgent) && !/iPhone|iPad/i.test(navigator.userAgent);
/** "this PC" / "this Mac" */
export const PC = IS_MAC ? "Mac" : "PC";
/** The operating system's name */
export const OS = IS_MAC ? "macOS" : "Windows";
/** Where the app's icon sits while its window is closed */
export const TRAY = IS_MAC ? "menu bar" : "tray";
/** The file manager */
export const FILES = IS_MAC ? "Finder" : "File Explorer";
/** The key held for shortcuts */
export const MOD = IS_MAC ? "⌘" : "Ctrl";
/** Where the microphone's volume is set */
export const SOUND_SETTINGS = IS_MAC ? "System Settings › Sound" : "Windows Settings › Sound";
/** Where API keys and passwords are kept */
export const KEY_STORE = IS_MAC ? "the macOS Keychain" : "Windows Credential Manager";
