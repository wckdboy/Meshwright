/* The window's words on a Mac and on Linux: the same rules engine/i18n.py follows
   (tests/test_i18n_systems.py), for the moment before the engine has answered. */
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const i18n = require('../ui/js/i18n.js');

const root = path.join(__dirname, '..');
const read = name => JSON.parse(fs.readFileSync(path.join(root, 'ui', 'locales', name), 'utf8'));
const rules = read('systems.json');

test('keys are written the way a Mac writes them', () => {
    const mac = text => i18n.keys(text, 'darwin');
    assert.equal(mac('Ctrl+O'), '⌘O');
    assert.equal(mac('Ctrl+Y / Ctrl+Shift+Z'), '⌘Y / ⇧⌘Z');
    assert.equal(mac('Ctrl+Tab / Ctrl+Shift+Tab'), '⌃Tab / ⌃⇧Tab');
    assert.equal(mac('Ctrl+1 – 8, Ctrl+9'), '⌘1 – 8, ⌘9');
    assert.equal(mac('Ctrl+`'), '⌃`');
    assert.equal(i18n.keys('Ctrl+O', 'linux'), 'Ctrl+O');
    assert.equal(i18n.keys('Ctrl+O', 'win32'), 'Ctrl+O');
});

test('the page and the engine say the same on every system', t => {
    const python = [path.join(root, '.venv', 'bin', 'python'), 'python3', 'python'].find(p => {
        try { execFileSync(p, ['--version'], { stdio: 'ignore' }); return true; } catch { return false; }
    });
    if (!python) return t.skip('no Python here');
    for (const language of ['en', 'ru']) {
        for (const system of ['win32', 'darwin', 'linux']) {
            const script = 'import json,sys; from engine import i18n; sys.stdout.buffer.write(json.dumps(i18n.catalogue(sys.argv[1])).encode())';
            const engine = JSON.parse(execFileSync(python, ['-c', script, language],
                { cwd: root, env: { ...process.env, MESHWRIGHT_WORDS: system }, maxBuffer: 1 << 26 }));
            assert.deepEqual(i18n.forSystem(read(`${language}.json`), rules[language], system), engine);
        }
    }
});

test('the system is read from the browser', () => {
    assert.equal(i18n.systemOf('MacIntel'), 'darwin');
    assert.equal(i18n.systemOf('Linux x86_64'), 'linux');
    assert.equal(i18n.systemOf('Win32'), 'win32');
    assert.equal(i18n.systemOf(undefined), 'win32');
});
