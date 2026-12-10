// Decode every QR code in a photo on this device: native BarcodeDetector where available, otherwise the
// zxing-wasm worker. Returns distinct payloads (the caller lets the user choose when there are several).
export async function decodeImageFile(file, maxSide = 2048) {
  const bmp = await createImageBitmap(file)
  const k = Math.min(1, maxSide / Math.max(bmp.width, bmp.height))
  const c = document.createElement('canvas')
  c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k)
  const ctx = c.getContext('2d', { willReadFrequently: true })
  ctx.drawImage(bmp, 0, 0, c.width, c.height)
  let codes = []
  try {
    if ('BarcodeDetector' in window && localStorage.getItem('qris-qr-engine') !== 'jsqr' && (await window.BarcodeDetector.getSupportedFormats()).includes('qr_code')) {
      codes = (await new window.BarcodeDetector({ formats: ['qr_code'] }).detect(c)).map((b) => b.rawValue)
    }
  } catch { codes = [] }
  if (!codes.length) {
    const w = new Worker(new URL('./qrWorker.js', import.meta.url), { type: 'module' })
    try {
      const img = ctx.getImageData(0, 0, c.width, c.height)
      codes = await new Promise((res) => {
        w.onmessage = ({ data }) => res(data.codes.map((x) => x.data))
        w.postMessage({ id: 1, width: img.width, height: img.height, buffer: img.data.buffer }, [img.data.buffer])
      })
    } finally { w.terminate() }
  }
  return [...new Set(codes.filter(Boolean))]
}
