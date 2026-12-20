'use strict';

const { spawn, spawnSync } = require('node:child_process');
const { constants } = require('node:os');

function findPython(platform = process.platform, probe = spawnSync) {
  const candidates = platform === 'win32'
    ? [['py', '-3'], ['python'], ['python3']]
    : [['python3'], ['python']];
  for (const [command, ...args] of candidates) {
    const check = 'import sys; sys.exit(sys.version_info < (3, 10))';
    const result = probe(command, [...args, '-I', '-c', check], {
      stdio: 'ignore', timeout: 10000,
    });
    if (result.status === 0) return [command, ...args];
  }
  throw new Error('Python 3.10+ required. Get it at https://www.python.org/downloads/');
}

// Keep setup's JSON on stdout separate from interactive status messages.
function run([command, ...args], env, { setup = false, progress = false } = {}) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, {
      env, stdio: setup ? ['ignore', 'pipe', progress ? 'inherit' : 'ignore'] : 'inherit',
    });
    let output = '';
    if (setup) child.stdout.setEncoding('utf8').on('data', chunk => { output += chunk; });
    const handlers = new Map();
    for (const signal of ['SIGINT', 'SIGTERM', 'SIGHUP']) {
      const forward = () => child.kill(signal);
      handlers.set(signal, forward);
      process.on(signal, forward);
    }
    child.on('error', () => reject(new Error('Cannot start Python. Check your Python installation.')));
    child.on('close', (code, signal) => {
      for (const [name, handler] of handlers) process.off(name, handler);
      if (signal) {
        if (process.platform !== 'win32') process.kill(process.pid, signal);
        process.exitCode = 128 + constants.signals[signal];
      }
      resolve({ code, signal, output: output.trim() });
    });
  });
}

module.exports = { findPython, run };
