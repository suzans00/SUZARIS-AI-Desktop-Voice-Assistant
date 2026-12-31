import { expect, test } from 'vitest'
import { ago, bytes, shortcutFrom } from './format'

const press = (code: string, mods: object = {}) =>
  shortcutFrom({ code, ctrlKey: false, altKey: false, shiftKey: false, metaKey: false, ...mods })

test('sizes', () => {
  expect(bytes(0)).toBe('0 B')
  expect(bytes(1536)).toBe('1.5 KB')
  expect(bytes(16 * 1024 ** 3)).toBe('16 GB')
})

test('ages', () => {
  expect(ago(1000, 1010)).toBe('Just now')
  expect(ago(1000, 1000 + 7200)).toBe('2 h ago')
})

test('shortcuts need a real modifier', () => {
  expect(press('Space', { ctrlKey: true, shiftKey: true })).toBe('Control+Shift+Space')
  expect(press('KeyJ', { altKey: true })).toBe('Alt+J')
  expect(press('KeyJ', { shiftKey: true })).toBeNull()
  expect(press('ControlLeft', { ctrlKey: true })).toBeNull()
  expect(press('F9')).toBe('F9')
})
