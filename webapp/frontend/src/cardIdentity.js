/* Which search results are the same card? Shared by Scan and Trade.
 * Plain functions with no imports, so `node --test` can run them. */

const clean = (s) => String(s ?? '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '')
  .toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim()

// "059", "59" and "59/131" are the same printed number. "TG11" stays as is.
export const normalizeNumber = (n) =>
  String(n ?? '').split('/')[0].trim().toLowerCase().replace(/^0+(?=.)/, '')

// Stable ID for a catalogue match. Print variants of one card share a tcg_id,
// so the variant is part of it. The format matches api.searchPokemonTCG, which
// lets results from the server and from that direct search de-duplicate.
// Non-English IDs carry the language: TCGdex reuses set IDs across languages.
export function catalogId(c, lang = 'EN') {
  if (!c?.tcg_id) return null
  const base = lang === 'EN' ? c.tcg_id : `${lang.toLowerCase()}:${c.tcg_id}`
  return c.variant ? `${base}::${c.variant}` : String(base)
}

// Same name + number + set + language. Null when the number or set is unknown,
// because a name alone can't say two results are the same card.
export function cardKey(c) {
  const number = normalizeNumber(c?.code)
  const set = clean(c?.set)
  if (!number || !set) return null
  return [c.lang || 'EN', clean(c.name), number, set].join('|')
}

export function nameNumberKey(c) {
  const number = normalizeNumber(c?.code)
  return number ? `${clean(c.name)}|${number}` : null
}

/* Append `hits` to `base`, skipping IDs already present. With `keyOf`, also
 * skip cards that `base` already has under another source's ID. Hits are only
 * compared with `base`, never each other, so one source's separate prints
 * (1st Edition / Unlimited) all survive. */
export function mergeCandidates(base, hits, keyOf = null) {
  const ids = new Set(base.map(c => c.id))
  const keys = new Set(keyOf ? base.map(keyOf).filter(Boolean) : [])
  const out = [...base]
  for (const h of hits || []) {
    if (ids.has(h.id) || (keyOf && keys.has(keyOf(h)))) continue
    out.push(h)
    ids.add(h.id)
  }
  return out
}

const isWishlist = (c) => (c.tags || []).some(t =>
  String(typeof t === 'object' ? t?.name ?? '' : t).toLowerCase() === 'wishlist')

// Collection rows have database IDs, so ownership is matched on the card itself.
export const ownedKeys = (collection) =>
  new Set((collection || []).filter(c => !isWishlist(c)).map(cardKey).filter(Boolean))
