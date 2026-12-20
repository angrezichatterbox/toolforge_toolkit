'use strict';

// Registry data arrives as JSON, never as code or command-line arguments.
const fs = require('node:fs');
const semver = require('semver');

const { node, candidates } = JSON.parse(fs.readFileSync(0, 'utf8'));
const eligible = Object.keys(candidates).filter(version =>
  semver.valid(version) && semver.satisfies(node, candidates[version])
);
process.stdout.write(semver.rsort(eligible)[0] || '');
