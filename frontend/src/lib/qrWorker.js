// Multi-QR detection worker: the cross-browser engine used where the native BarcodeDetector is missing (Safari,
// Firefox, some desktop browsers).
//
// Primary: zxing-wasm (MIT) - the ZXing C++ library compiled to WebAssembly. Its reader finds MANY QR codes in one
// frame (maxNumberOfSymbols) and returns each code's four real corner points. The .wasm file is bundled with the app
// and served from our own site (no CDN, no network calls with camera data).
// Last resort (WebAssembly unavailable): jsQR, which decodes one code per pass; we mask each found code and repeat.
// Frames stay inside this worker; nothing is uploaded anywhere.
import { prepareZXingModule, readBarcodes } from 'zxing-wasm/reader'
import wasmUrl from 'zxing-wasm/reader/zxing_reader.wasm?url'
import jsQR from 'jsqr'

prepareZXingModule({ overrides: { locateFile: (path, prefix) => (path.endsWith('.wasm') ? wasmUrl : prefix + path) } })

const OPTS = { formats: ['QRCode'], tryHarder: true, tryRotate: true, tryInvert: true, tryDownscale: true, maxNumberOfSymbols: 24 }
let zxingOk = true

async function zxing(img) {
  const out = await readBarcodes(img, OPTS)
  return out.filter((r) => r.isValid && r.text).map((r) => {
    const p = r.position
    return { data: r.text, corners: [p.topLeft, p.topRight, p.bottomRight, p.bottomLeft].map((c) => ({ x: c.x, y: c.y })) }
  })
}

function jsqrMulti(img) {
  const { width: W, height: H } = img
  const px = new Uint8ClampedArray(img.data)
  const found = []
  for (let i = 0; i < 10; i++) {
    const r = jsQR(px, W, H, { inversionAttempts: 'attemptBoth' })
    if (!r || !r.data) break
    const L = r.location
    const c = [L.topLeftCorner, L.topRightCorner, L.bottomRightCorner, L.bottomLeftCorner]
    found.push({ data: r.data, corners: c.map((p) => ({ x: p.x, y: p.y })) })
    const xs = c.map((p) => p.x); const ys = c.map((p) => p.y)
    const m = (Math.max(...xs) - Math.min(...xs)) * 0.12
    const ax = Math.max(0, Math.floor(Math.min(...xs) - m)); const bx = Math.min(W, Math.ceil(Math.max(...xs) + m))
    for (let y = Math.max(0, Math.floor(Math.min(...ys) - m)); y < Math.min(H, Math.ceil(Math.max(...ys) + m)); y++) px.fill(255, (y * W + ax) * 4, (y * W + bx) * 4)
  }
  return found
}

self.onmessage = async ({ data: msg }) => {
  const { id, width, height, buffer } = msg
  const img = new ImageData(new Uint8ClampedArray(buffer), width, height)
  const t0 = performance.now()
  let codes = []
  if (zxingOk) {
    try { codes = await zxing(img) } catch { zxingOk = false }
  }
  if (!zxingOk) codes = jsqrMulti(img)
  self.postMessage({ id, codes, engine: zxingOk ? 'zxing' : 'jsqr', ms: Math.round(performance.now() - t0) })
}
