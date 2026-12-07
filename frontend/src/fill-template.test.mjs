import test from 'node:test';
import assert from 'node:assert/strict';
import { getBlanks } from './fill-template.mjs';

test('Python blank markers are ignored inside ordinary, escaped and triple quoted strings', () => {
  const template = 'print("___2___")\nprint("\\"___3___")\ns = ' + "'''___4___'''\n"
    + '# ___5___\nprint(___1___)';
  assert.deepEqual(getBlanks(template, 'python'), [1]);
});

test('C preserves actual numbered block comments while ignoring string and comment contents', () => {
  const template = 'puts("\\"/*[2]*/"); // ___3___\n/* example ___4___ */\nint x = /*[1]*/;';
  assert.deepEqual(getBlanks(template, 'c'), [1]);
});
