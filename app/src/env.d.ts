// What the build supplies and the type check cannot see by itself.

// The module of the service worker's registration ('version.svelte.js').
/// <reference types="vite-plugin-pwa/client" />

// Set by 'define' in 'vite.config.js': the version the build was made from.
declare const __APP_VERSION__: string;
