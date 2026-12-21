import { reactive, shallowRef } from 'vue'

export const models = reactive({
  recognition: {
    model: '', kind: 'images', images: [], video: '', camera: 0, desktop: null, stream: '',
    options: { mode: 'auto', confidence: 0.25, iou: 0.45, image_size: 640, max_detections: 300, device: 'auto', workers: 4 },
    results: [], selected: '', search: '', filter: 'all', raw: '', frame: null, metadata: null,
  },
  evaluation: {
    model: '', comparison: '', source: '', standalone: false,
    options: { confidence: 0.25, match_iou: 0.5, image_size: 640, class_matching: 'name', missing_as_negative: false },
    result: null, run: 0, selected: '', preview: '', search: '', filter: 'all', report: '',
  },
  training: {
    model: '', data: '', output: '',
    options: { device: 'auto', epochs: 100, imgsz: 640, batch: 16, optimizer: 'auto', lr0: 0.01, lrf: 0.01,
      momentum: 0.937, weight_decay: 0.0005, patience: 100, workers: 0, seed: 0, hsv_h: 0.015, hsv_s: 0.7,
      hsv_v: 0.4, degrees: 0, translate: 0.1, scale: 0.5, fliplr: 0.5, flipud: 0, mosaic: 1, mixup: 0, plots: true },
    logs: [], result: null, history: [], outputPath: '',
  },
  ai: {
    model: '', scope: 'unlabeled', options: { confidence: 0.25, iou: 0.45, image_size: 640 },
    result: null, selected: '', search: '', filter: 'found', mapping: {}, ignored: {}, append: false,
    review: null, destination: '',
  },
})

export const modelTask = shallowRef(null)
export const modelFeedback = reactive({})
