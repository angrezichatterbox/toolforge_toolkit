'use strict';

const assert = require('node:assert/strict');
const { execFileSync, spawn, spawnSync } = require('node:child_process');
const { createHash } = require('node:crypto');
const { once } = require('node:events');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');
const { installer } = require('../bin/deployr');
const { findPython } = require('../lib/python');
const { version } = require('../package.json');

test('probe real versions in platform order, including Windows py -3', () => {
  const attempts = [];
  function probe(command, args) {
    attempts.push([command, ...args.slice(0, -2)]);
    return { status: command === 'python' ? 0 : 1 };
  }
  assert.deepEqual(findPython('win32', probe), ['python']);
  assert.deepEqual(attempts, [['py', '-3', '-I'], ['python', '-I']]);
  attempts.length = 0;
  assert.deepEqual(findPython('darwin', probe), ['python']);
  assert.deepEqual(attempts, [['python3', '-I'], ['python', '-I']]);
  assert.throws(() => findPython('linux', () => ({ status: null })), /Python 3.10\+ required/);
});

test('identify temporary sessions on Windows, POSIX and npm exec', () => {
  assert.equal(installer({}, 'C:\\Cache\\_npx\\abc'), 'npx');
  assert.equal(installer({}, '/tmp/_npx/abc'), 'npx');
  assert.equal(installer({ npm_command: 'exec' }, '/app'), 'npx');
  assert.equal(installer({}, '/global'), 'npm');
});

test('missing interpreter includes download and original npx command', {
  skip: process.platform === 'win32',
}, () => {
  const bin = path.join(__dirname, '../bin/deployr.js');
  const result = spawnSync(process.execPath, [bin, 'cli'], {
    env: { PATH: '/nonexistent', npm_command: 'exec' }, encoding: 'utf8',
  });
  assert.equal(result.status, 1);
  assert.match(result.stderr, /python.org\/downloads\/\nRetry: npx @deployr-team\/deployr cli/);
});

function fixture(t) {
  const cwd = fs.mkdtempSync(path.join(os.tmpdir(), 'deployr npm '));
  t.after(() => fs.rmSync(cwd, { recursive: true, force: true }));
  const vendor = path.join(cwd, 'vendor');
  fs.mkdirSync(vendor);
  for (const item of ['lib', 'bin', 'package.json']) {
    fs.cpSync(path.join(__dirname, '..', item), path.join(cwd, item), { recursive: true });
  }
  fs.writeFileSync(path.join(cwd, 'deployr.py'), 'raise RuntimeError("wrong import")');
  const [python, ...args] = findPython();
  execFileSync(python, [...args, '-I', path.join(__dirname, 'fixture.py'), vendor, version]);
  const env = {
    ...process.env, HOME: cwd, USERPROFILE: cwd, LOCALAPPDATA: cwd, XDG_CACHE_HOME: cwd,
    PYTHONPATH: cwd, PIP_NO_INDEX: '1', PIP_TARGET: path.join(cwd, 'wrong'), npm_command: '',
  };
  return { cwd, env, vendor, bin: path.join(cwd, 'bin/deployr.js') };
}

test('reject an altered wheel before setup and preserve retry command', t => {
  const { cwd, env, vendor, bin } = fixture(t);
  fs.appendFileSync(path.join(vendor, `deployr-${version}-py3-none-any.whl`), 'altered');
  const result = spawnSync(process.execPath, [bin, 'cli'], { cwd, env, encoding: 'utf8' });
  assert.equal(result.status, 1);
  assert.match(result.stderr, /checksum mismatch.*\nRetry: deployr cli/);
});

test('interactive doctor reports setup before its first result and skips it on reuse', {
  skip: process.platform !== 'linux',
}, t => {
  const { cwd, env } = fixture(t);
  function doctor() {
    // Give the real npm entry point a terminal, just like a manual launch.
    const result = spawnSync('script', ['-qec', 'node bin/deployr.js doctor', '/dev/null'], {
      cwd, env, input: 'hello\n', encoding: 'utf8', timeout: 45000,
    });
    assert.equal(result.status, 23, result.error?.message || result.stdout);
    return result.stdout;
  }
  const initial = doctor();
  assert.match(initial, /Creating Deployr.*\s+Installing Python dependencies.*\s+Verifying Deployr/);
  assert.ok(initial.indexOf('Verifying Deployr') < initial.indexOf('[["doctor"]'));
  assert.doesNotMatch(doctor(), /Creating Deployr|Installing Python dependencies|Verifying Deployr/);
});

async function launch({ cwd, env, bin }, args, method) {
  const child = spawn(process.execPath, [bin, ...args], {
    cwd, env: { ...env, npm_command: method === 'npx' ? 'exec' : '' },
  });
  let stdout = '', stderr = '';
  child.stdout.on('data', data => { stdout += data; });
  child.stderr.on('data', data => { stderr += data; });
  child.stdin.end('hello\n');
  const [status] = await once(child, 'close');
  assert.equal(status, 23, stderr);
  assert.equal(stderr, '');
  const [received, input, prefix, source, release, node] = JSON.parse(stdout);
  assert.deepEqual([received, input, source, release, node], [args, 'hello', method, version, process.versions.node]);
  return prefix;
}

test('concurrent first launch, offline reuse, interruption and failed upgrade', { timeout: 90000 }, async t => {
  const project = fixture(t);
  const { cwd, env, bin, vendor } = project;
  const [prefix, other] = await Promise.all([
    launch(project, ['cli', 'a b', '$(false)', ''], 'npm'),
    launch(project, ['doctor'], 'npx'),
  ]);
  assert.equal(prefix, other);
  assert.ok(prefix.startsWith(cwd + path.sep));
  assert.ok(!fs.existsSync(path.join(cwd, 'wrong')));
  const cache = path.dirname(prefix);
  if (process.platform !== 'win32') {
    assert.equal(fs.statSync(cache).mode & 0o777, 0o700);
    const child = spawn(process.execPath, [bin, 'wait'], { cwd, env });
    const closed = once(child, 'close');
    await once(child.stdout, 'data');
    child.kill('SIGTERM');
    assert.deepEqual(await closed, [42, null]);
  }
  const manifest = path.join(vendor, 'checksums.json');
  const saved = fs.readFileSync(manifest);
  const name = `deployr-${version}-py3-none-any.whl`;
  const wheel = path.join(vendor, name);
  const original = fs.readFileSync(wheel);
  fs.writeFileSync(wheel, 'invalid wheel');
  const checksum = createHash('sha256').update('invalid wheel').digest('hex');
  fs.writeFileSync(manifest, JSON.stringify({ [name]: checksum }));
  const failed = spawnSync(process.execPath, [bin], { cwd, env, encoding: 'utf8' });
  assert.equal(failed.status, 1);
  assert.match(failed.stderr, /Cannot install Deployr dependencies/);
  fs.writeFileSync(wheel, original);
  fs.writeFileSync(manifest, saved);
  assert.equal(await launch(project, [], 'npm'), prefix);
  fs.writeFileSync(path.join(cache, 'ready'), 'env-incomplete');
  assert.notEqual(await launch(project, [], 'npm'), prefix);
  assert.ok(fs.existsSync(prefix));
});
