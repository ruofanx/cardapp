import test from 'node:test'
import assert from 'node:assert/strict'
import { cardKey, catalogId, mergeCandidates, nameNumberKey, normalizeNumber, ownedKeys } from './cardIdentity.js'

const pika = (over = {}) => ({ id: 'a', name: 'Pikachu', code: '173', set: '151', lang: 'EN', ...over })

test('printed number formats agree', () => {
  assert.equal(normalizeNumber('059/131'), '59')
  assert.equal(normalizeNumber('TG11'), 'tg11')
  assert.equal(normalizeNumber('0'), '0')
  assert.equal(normalizeNumber(null), '')
})

test('catalogue IDs are stable, per print and per language', () => {
  assert.equal(catalogId({ tcg_id: 'sv3pt5-173' }), 'sv3pt5-173')
  assert.equal(catalogId({ tcg_id: 'base1-4', variant: 'Unlimited Holo' }), 'base1-4::Unlimited Holo')
  assert.notEqual(catalogId({ tcg_id: 'neo1-9' }, 'EN'), catalogId({ tcg_id: 'neo1-9' }, 'JP'))
  assert.equal(catalogId({}), null)
})

test('same ID is merged once', () => {
  assert.equal(mergeCandidates([pika()], [pika(), pika({ id: 'b' })]).length, 2)
})

test('same card from another source is dropped', () => {
  assert.equal(mergeCandidates([pika()], [pika({ id: 'tcgdex-en-x', code: '173/165' })], cardKey).length, 1)
})

test('different set, language or unknown number is kept', () => {
  const hits = [pika({ id: 'b', set: 'Base' }), pika({ id: 'c', lang: 'JP' }), pika({ id: 'd', code: '' })]
  assert.equal(mergeCandidates([pika()], hits, cardKey).length, 4)
})

test('separate prints from one source all survive', () => {
  assert.equal(mergeCandidates([], [pika({ id: 'x-1st' }), pika({ id: 'x-unl' })], cardKey).length, 2)
})

test('name + number key ignores the set', () => {
  assert.equal(nameNumberKey(pika()), nameNumberKey(pika({ set: 'Pokemon 151' })))
})

test('Japanese names survive cleaning', () => {
  assert.notEqual(cardKey(pika({ name: 'リザードン' })), cardKey(pika({ name: 'ルギア' })))
})

test('ownership ignores wishlist rows and database IDs', () => {
  const owned = ownedKeys([pika({ id: '42', code: '173/165' }), pika({ code: '1', tags: ['wishlist'] })])
  assert.ok(owned.has(cardKey(pika({ id: 'sv3pt5-173' }))))
  assert.ok(!owned.has(cardKey(pika({ code: '1' }))))
})
