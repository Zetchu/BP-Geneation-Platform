// Polyfill for Node.js process object in browser environment
// Required by @ag-ui/client and other Node.js-oriented libraries

if (typeof globalThis.process === 'undefined') {
  globalThis.process = {
    env: {
      NODE_ENV: import.meta.env.MODE || 'development',
    },
    version: '',
    versions: {},
    platform: 'browser',
    nextTick: (fn: () => void) => setTimeout(fn, 0),
  } as unknown as NodeJS.Process;
}

export {};
