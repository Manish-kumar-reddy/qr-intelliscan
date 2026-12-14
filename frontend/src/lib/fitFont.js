/** Largest whole font size between lo and hi for which fits(px) is true; lo if none is. */
export function fitFont(fits, lo, hi) {
  if (!fits(lo)) return lo
  let a = lo
  let b = hi
  while (a < b) {
    const m = Math.ceil((a + b) / 2)
    if (fits(m)) a = m
    else b = m - 1
  }
  return a
}
