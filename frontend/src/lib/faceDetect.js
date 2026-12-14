// Counts faces on this phone with MediaPipe's small "BlazeFace short range" model. Program and model are files of our
// own website; no picture leaves the device for this and nothing is recognised, measured or stored: only a number.
//
// The package version is fixed (0.10.21) because releases from 1.0 on send usage statistics to Google every minute.
import wasmJs from '../../node_modules/@mediapipe/tasks-vision/wasm/vision_wasm_internal.js?url'
import wasmBin from '../../node_modules/@mediapipe/tasks-vision/wasm/vision_wasm_internal.wasm?url'
import { distinct, parts } from './faceRules'
import model from '../assets/vision/blaze_face_short_range.tflite?url'

const MIN_PART = 0.06                              // a "face" narrower than this part of the picture is background

export async function createFaceCounter({ confidence = 0.6 } = {}) {
  const { FaceDetector } = await import('@mediapipe/tasks-vision')
  const detector = await FaceDetector.createFromOptions({ wasmLoaderPath: wasmJs, wasmBinaryPath: wasmBin }, {
    baseOptions: { modelAssetPath: model, delegate: 'CPU' }, runningMode: 'IMAGE', minDetectionConfidence: confidence, minSuppressionThreshold: 0.3,
  })
  const canvas = document.createElement('canvas')
  const ctx = canvas.getContext('2d', { willReadFrequently: true })
  const part = document.createElement('canvas')
  part.width = part.height = 256
  const partCtx = part.getContext('2d')
  const boxes = (picture) => detector.detect(picture).detections.map((d) => d.boundingBox)
  return {
    /**
     * { faces, light, contrast } of the current video picture. The model is made for a face close to the camera and
     * misses a person standing behind, so overlapping square parts of the picture are looked at as well.
     */
    look(video) {
      const W = video.videoWidth
      const H = video.videoHeight
      const k = 320 / Math.max(W, H)
      canvas.width = Math.round(W * k)
      canvas.height = Math.round(H * k)
      ctx.drawImage(video, 0, 0, canvas.width, canvas.height)
      const found = boxes(canvas).map((b) => ({ x: b.originX / k, y: b.originY / k, w: b.width / k, h: b.height / k }))
      for (const [x, y, size] of parts(W, H)) {
        partCtx.drawImage(video, x, y, size, size, 0, 0, part.width, part.height)
        const z = size / part.width
        found.push(...boxes(part).map((b) => ({ x: x + b.originX * z, y: y + b.originY * z, w: b.width * z, h: b.height * z })))
      }
      return { faces: distinct(found.filter((b) => b.w >= W * MIN_PART)), ...brightness(ctx, canvas) }
    },
    close() { try { detector.close() } catch { /* already closed */ } },
  }
}

/** Mean brightness and contrast, from every 16th pixel. */
export function brightness(ctx, { width, height }) {
  const { data } = ctx.getImageData(0, 0, width, height)
  let n = 0; let sum = 0; let sq = 0
  for (let i = 0; i < data.length; i += 64) { const y = data[i] * 0.3 + data[i + 1] * 0.59 + data[i + 2] * 0.11; n += 1; sum += y; sq += y * y }
  const mean = sum / (n || 1)
  return { light: mean, contrast: Math.sqrt(Math.max(0, sq / (n || 1) - mean * mean)) }
}

/** Without the detector (blocked or too old browser) a dark or covered camera can still be noticed. */
export function createLightMeter() {
  const canvas = document.createElement('canvas')
  canvas.width = 64; canvas.height = 48
  const ctx = canvas.getContext('2d', { willReadFrequently: true })
  return { look(video) { ctx.drawImage(video, 0, 0, 64, 48); return { faces: null, ...brightness(ctx, canvas) } }, close() {} }
}
