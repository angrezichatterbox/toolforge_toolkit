#!/usr/bin/env node
'use strict';

const path = require('node:path');
const { findPython, run } = require('../lib/python');
const { name, version } = require('../package.json');

function installer(env, directory) {
  return env.npm_command === 'exec' || /(^|[\\/])_npx[\\/]/i.test(directory) ? 'npx' : 'npm';
}

function quote(argument) {
  if (/^[\w./@:=+-]+$/.test(argument)) return argument;
  const escape = process.platform === 'win32' ? "''" : "'\\''";
  return "'" + argument.replaceAll("'", escape) + "'";
}

async function main(args, method) {
  if (Number(process.versions.node.split('.')[0]) < 22) {
    throw new Error('Node.js 22+ required. Get it at https://nodejs.org/');
  }
  const helper = path.join(__dirname, '../lib/prepare.py');
  const progress = process.stdin.isTTY && process.stdout.isTTY && process.stderr.isTTY &&
    !args.includes('--help') && !args.includes('--version');
  const setup = await run([...findPython(), '-I', helper, version], process.env, { setup: true, progress });
  if (setup.signal) return;
  if (setup.code !== 0 || !setup.output) {
    throw new Error(setup.output || 'Python setup failed. Check your Python installation.');
  }
  const env = {
    ...process.env,
    DEPLOYR_INSTALLER: method,
    DEPLOYR_NPM_VERSION: version,
    DEPLOYR_NODE_VERSION: process.versions.node,
    DEPLOYR_NODE: process.execPath,
    DEPLOYR_SEMVER_HELPER: path.join(__dirname, '../lib/compatible.js'),
  };
  const result = await run([JSON.parse(setup.output), '-I', '-m', 'deployr', ...args], env);
  if (!result.signal) process.exitCode = result.code;
}

if (require.main === module) {
  const args = process.argv.slice(2);
  const method = installer(process.env, __dirname);
  main(args, method).catch(error => {
    const command = method === 'npx' ? ['npx', name] : ['deployr'];
    console.error(error.message);
    console.error('Retry:', [...command, ...args].map(quote).join(' '));
    process.exitCode = 1;
  });
}

module.exports = { installer };
