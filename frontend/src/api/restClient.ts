import type { ApiOptions, ApiResult, Method, PathFor, Schemas } from './contract';
import type {
  AiGenerateRequest,
  AiSettingsRequest,
  AiStreamEvent,
  ApiErrorEnvelope,
  CreateBatchLayoutRequest,
  DocBlock,
  LayoutConfig,
  LayoutPreset,
  MachineProfile,
  UpdateSettings,
} from './types';

export class ApiError extends Error {
  status: number;
  code: string;
  details?: Record<string, unknown> | null;

  constructor(status: number, code: string, message: string, details?: Record<string, unknown> | null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

async function parseError(res: Response): Promise<ApiError> {
  try {
    const body = (await res.json()) as Partial<ApiErrorEnvelope> & { detail?: string };
    if (body.error) {
      return new ApiError(res.status, body.error.code, body.error.message, body.error.details);
    }
    if (typeof body.detail === 'string') {
      return new ApiError(res.status, `HTTP_${res.status}`, body.detail);
    }
  } catch {
    // ignore JSON parse failure
  }
  return new ApiError(res.status, `HTTP_${res.status}`, res.statusText || `HTTP ${res.status}`);
}

function buildUrl(
  template: string,
  path: Record<string, string | number> = {},
  query: Record<string, unknown> = {},
): string {
  const url = template.replace(/\{(\w+)\}/g, (_, name: string) => encodeURIComponent(path[name]));
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null) search.set(key, String(value));
  }
  return search.size > 0 ? `${url}?${search}` : url;
}

/** URL of a GET endpoint, for `<img src>` and download links. */
function urlOf<P extends PathFor<'get'>>(
  template: P,
  options: Pick<ApiOptions<'get', P>, 'path' | 'query'>,
): string {
  return buildUrl(template, options.path, options.query);
}

async function send<M extends Method, P extends PathFor<M>>(
  method: M,
  template: P,
  options: ApiOptions<M, P>,
  signal?: AbortSignal,
): Promise<Response> {
  const { path, query, body } = options as {
    path?: Record<string, string | number>;
    query?: Record<string, unknown>;
    body?: unknown;
  };
  const init: RequestInit = { method: method.toUpperCase(), signal };
  if (body instanceof FormData) {
    init.body = body;
  } else if (body !== undefined) {
    init.body = JSON.stringify(body);
    init.headers = { 'Content-Type': 'application/json' };
  }
  const res = await fetch(buildUrl(template, path, query), init);
  if (!res.ok) {
    throw await parseError(res);
  }
  return res;
}

/** Requests during which the machine moves, or is about to, while its reported state may still be idle. */
const MOVING_REQUESTS = new Set<string>([
  '/api/v1/machine/home',
  '/api/v1/machine/goto-zero',
  '/api/v1/machine/move-to',
  '/api/v1/machine/move-to-start',
  '/api/v1/machine/pen',
  '/api/v1/machine/zero', // the pen goes to its lifted height
  '/api/v1/machine/unlock',
  '/api/v1/machine/raw',
  '/api/v1/machine/frame',
  '/api/v1/machine/macros/{index}/run',
  '/api/v1/machine/calibration/size/draw',
  '/api/v1/machine/calibration/pen/draw',
  '/api/v1/machine/calibration/nib/scales',
  '/api/v1/machine/calibration/nib/cross',
  '/api/v1/machine/calibration/brush/draw',
  '/api/v1/machine/alignment/marks/{index}',
  '/api/v1/jobs',
  '/api/v1/jobs/{job_id}/recover',
  '/api/v1/jobs/{job_id}/pause',
  '/api/v1/jobs/{job_id}/resume',
  '/api/v1/jobs/{job_id}/pen-change',
  '/api/v1/jobs/{job_id}/paper-ready',
  '/api/v1/jobs/{job_id}/abort',
  '/api/v1/queue/{item_id}/start',
]);
/** The status messages that tell of a move started by a request arrive a little after its response. */
const MOVE_REPORT_DELAY_MS = 600;
let movingRequests = 0;

/** True while a request that moves the machine is under way. Esc must stop the machine then. */
export function isMoveRequested(): boolean {
  return movingRequests > 0;
}

/** Call an endpoint; path, parameters, body, and result are checked against the OpenAPI schema. */
async function call<M extends Method, P extends PathFor<M>>(
  method: M,
  template: P,
  options: ApiOptions<M, P>,
): Promise<ApiResult<M, P>> {
  if (method === 'get' || !MOVING_REQUESTS.has(template)) {
    return (await send(method, template, options)).json();
  }
  movingRequests += 1;
  try {
    return await (await send(method, template, options)).json();
  } finally {
    window.setTimeout(() => {
      movingRequests -= 1;
    }, MOVE_REPORT_DELAY_MS);
  }
}

/** The objects of a response with one JSON document per line, as they arrive. */
async function* jsonLines<T>(res: Response): AsyncGenerator<T[]> {
  if (!res.body) return;
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let rest = '';
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    const lines = (rest + decoder.decode(value, { stream: true })).split('\n');
    rest = lines.pop() ?? '';
    const items = lines.filter(Boolean).map((line) => JSON.parse(line) as T);
    if (items.length > 0) yield items;
  }
}

function fileForm(file: File): FormData {
  const fd = new FormData();
  fd.append('file', file);
  return fd;
}

export interface F32PathResponse {
  buffer: ArrayBuffer;
  widthMm: number;
  heightMm: number;
  bbox: [number, number, number, number];
  strokeCount: number;
  segCount: number;
  /** `pen:strokes` pairs in writing order; empty for layouts of older versions. */
  penRuns: Array<[pen: number, strokes: number]>;
}

function parseBboxHeader(raw: string | null): [number, number, number, number] {
  if (!raw) return [0, 0, 0, 0];
  const parts = raw.split(',').map((s) => Number(s.trim()));
  if (parts.length === 4 && parts.every((n) => Number.isFinite(n))) {
    return [parts[0], parts[1], parts[2], parts[3]];
  }
  return [0, 0, 0, 0];
}

export const restClient = {
  // System & Tasks
  health() {
    return call('get', '/api/v1/health', {});
  },

  usage() {
    return call('get', '/api/v1/usage', {});
  },

  getUpdates() {
    return call('get', '/api/v1/updates', {});
  },

  getChangelog(since?: string) {
    return call('get', '/api/v1/updates/changelog', { query: { since } });
  },

  putUpdateSettings(settings: UpdateSettings) {
    return call('put', '/api/v1/updates/settings', { body: settings });
  },

  checkUpdates() {
    return call('post', '/api/v1/updates/check', {});
  },

  downloadUpdate() {
    return call('post', '/api/v1/updates/download', {});
  },

  installUpdate() {
    return call('post', '/api/v1/updates/install', {});
  },

  // Old layouts
  getLayoutStorage() {
    return call('get', '/api/v1/storage/layouts', {});
  },

  putStorageSettings(autoCleanLayouts: boolean) {
    return call('put', '/api/v1/storage/settings', { body: { auto_clean_layouts: autoCleanLayouts } });
  },

  cleanLayouts() {
    return call('post', '/api/v1/storage/layouts/clean', {});
  },

  // AI writing
  getAiSettings() {
    return call('get', '/api/v1/ai/settings', {});
  },

  putAiSettings(settings: AiSettingsRequest) {
    return call('put', '/api/v1/ai/settings', { body: settings });
  },

  deleteAiKey() {
    return call('delete', '/api/v1/ai/key', {});
  },

  putAiConsent(accepted: boolean, requestUrl: string) {
    return call('put', '/api/v1/ai/consent', { body: { accepted, request_url: requestUrl } });
  },

  /** Aborting `signal` also ends the request to the provider. */
  async *generateText(request: AiGenerateRequest, signal: AbortSignal) {
    yield* jsonLines<AiStreamEvent>(await send('post', '/api/v1/ai/generate', { body: request }, signal));
  },

  getTask(taskId: string) {
    return call('get', '/api/v1/tasks/{task_id}', { path: { task_id: taskId } });
  },

  /** Gives up a layout nobody waits for any more; other tasks refuse. */
  cancelTask(taskId: string) {
    return call('delete', '/api/v1/tasks/{task_id}', { path: { task_id: taskId } });
  },

  // Writers
  listWriters() {
    return call('get', '/api/v1/writers', {});
  },

  getActiveWriter() {
    return call('get', '/api/v1/writers/active', {});
  },

  setActiveWriter(writerId: string) {
    return call('post', '/api/v1/writers/active', { body: { writer_id: writerId } });
  },

  uploadWriter(file: File) {
    return call('post', '/api/v1/writers', { body: fileForm(file) });
  },

  deleteWriter(writerId: string) {
    return call('delete', '/api/v1/writers/{writer_id}', { path: { writer_id: writerId } });
  },

  getWriterGlyph(writerId: string, char: string, allVariants = true) {
    return call('get', '/api/v1/writers/{writer_id}/glyphs/{char}', {
      path: { writer_id: writerId, char },
      query: { all_variants: allVariants ? 1 : undefined },
    });
  },

  listGlyphs(
    writerId: string,
    query: { show: 'all' | 'auto' | 'edited'; search: string; offset: number; limit: number },
  ) {
    return call('get', '/api/v1/writers/{writer_id}/glyphs', { path: { writer_id: writerId }, query });
  },

  getGlyphTemplate(char: string) {
    return call('get', '/api/v1/glyph-template', { query: { char } });
  },

  saveGlyphVariant(writerId: string, variantId: number, payload: Schemas['SaveVariantRequest']) {
    return call('put', '/api/v1/writers/{writer_id}/variants/{variant_id}', {
      path: { writer_id: writerId, variant_id: variantId },
      body: payload,
    });
  },

  restoreGlyphVariant(writerId: string, variantId: number, baseRevision: string) {
    return call('post', '/api/v1/writers/{writer_id}/variants/{variant_id}/restore', {
      path: { writer_id: writerId, variant_id: variantId },
      body: { base_revision: baseRevision },
    });
  },

  makeEditableCopy(writerId: string) {
    return call('post', '/api/v1/writers/{writer_id}/editable-copy', { path: { writer_id: writerId } });
  },

  getWriterCoverage(writerId: string, docId?: string) {
    return call('get', '/api/v1/writers/{writer_id}/coverage', {
      path: { writer_id: writerId },
      query: { doc_id: docId || undefined },
    });
  },

  // Documents
  async listDocuments() {
    return (await call('get', '/api/v1/documents', {})).documents;
  },

  uploadDocument(file: File, modeHint?: 'reflow' | 'overlay') {
    const body = fileForm(file);
    if (modeHint) body.append('mode_hint', modeHint);
    return call('post', '/api/v1/documents', { body });
  },

  previewDocument(file: File) {
    return call('post', '/api/v1/documents/preview', { body: fileForm(file) });
  },

  getPreviewThumbUrl(previewId: string, pageIndex: number, dpi: 96 | 150 | 200 = 96): string {
    return urlOf('/api/v1/documents/preview/{preview_id}/pages/{page_index}/thumb', {
      path: { preview_id: previewId, page_index: pageIndex },
      query: { dpi },
    });
  },

  commitDocumentPreview(previewId: string, payload: Schemas['CommitImportRequest']) {
    return call('post', '/api/v1/documents/preview/{preview_id}/commit', {
      path: { preview_id: previewId },
      body: payload,
    });
  },

  cancelDocumentPreview(previewId: string) {
    return call('delete', '/api/v1/documents/preview/{preview_id}', {
      path: { preview_id: previewId },
    });
  },

  renameDocument(docId: string, filename: string) {
    return call('patch', '/api/v1/documents/{doc_id}', { path: { doc_id: docId }, body: { filename } });
  },

  deleteDocument(docId: string) {
    return call('delete', '/api/v1/documents/{doc_id}', { path: { doc_id: docId } });
  },

  createTextDocument(title: string, text: string, titleAsHeading = true) {
    return call('post', '/api/v1/documents/text', {
      body: { title, text, title_as_heading: titleAsHeading },
    });
  },

  getPhotoTextStatus() {
    return call('get', '/api/v1/photo-text', {});
  },

  recognizePhotoText(file: File) {
    return call('post', '/api/v1/photo-text', { body: fileForm(file) });
  },

  listDocumentVersions(docId: string) {
    return call('get', '/api/v1/documents/{doc_id}/versions', { path: { doc_id: docId } });
  },

  getDocumentVersion(docId: string, versionId: string) {
    return call('get', '/api/v1/documents/{doc_id}/versions/{version_id}', {
      path: { doc_id: docId, version_id: versionId },
    });
  },

  restoreDocumentVersion(docId: string, versionId: string) {
    return call('post', '/api/v1/documents/{doc_id}/versions/{version_id}/restore', {
      path: { doc_id: docId, version_id: versionId },
    });
  },

  undoDocument(docId: string) {
    return call('post', '/api/v1/documents/{doc_id}/undo', { path: { doc_id: docId } });
  },

  redoDocument(docId: string) {
    return call('post', '/api/v1/documents/{doc_id}/redo', { path: { doc_id: docId } });
  },

  getDocument(docId: string) {
    return call('get', '/api/v1/documents/{doc_id}', { path: { doc_id: docId } });
  },

  getDocumentBlocks(docId: string, pageIndex?: number) {
    return call('get', '/api/v1/documents/{doc_id}/blocks', {
      path: { doc_id: docId },
      query: { page_index: pageIndex },
    });
  },

  getDocumentMarkdown(docId: string) {
    return call('get', '/api/v1/documents/{doc_id}/markdown', { path: { doc_id: docId } });
  },

  getDocumentMarkdownDownloadUrl(docId: string): string {
    return urlOf('/api/v1/documents/{doc_id}/markdown', {
      path: { doc_id: docId },
      query: { download: true },
    });
  },

  updateDocumentMarkdown(docId: string, markdown: string) {
    return call('put', '/api/v1/documents/{doc_id}/markdown', {
      path: { doc_id: docId },
      body: { markdown },
    });
  },

  replaceDocumentBlocks(docId: string, blocks: DocBlock[]) {
    return call('put', '/api/v1/documents/{doc_id}/blocks', {
      path: { doc_id: docId },
      body: { blocks },
    });
  },

  patchDocumentBlock(docId: string, blockId: string, patch: Schemas['PatchDocumentBlockRequest']) {
    return call('patch', '/api/v1/documents/{doc_id}/blocks/{block_id}', {
      path: { doc_id: docId, block_id: blockId },
      body: patch,
    });
  },

  getDocumentPinyin(docId: string) {
    return call('get', '/api/v1/documents/{doc_id}/pinyin', { path: { doc_id: docId } });
  },

  setDocumentPinyin(docId: string, body: Schemas['SetPinyinRequest']) {
    return call('patch', '/api/v1/documents/{doc_id}/pinyin', { path: { doc_id: docId }, body });
  },

  applyGlobalImageStyle(
    docId: string,
    imageRenderMode: Schemas['ApplyImageStyleRequest']['image_render_mode'],
  ) {
    return call('post', '/api/v1/documents/{doc_id}/blocks/apply-image-style', {
      path: { doc_id: docId },
      body: { image_render_mode: imageRenderMode },
    });
  },

  recognizeFormulaBlock(docId: string, blockId: string) {
    return call('post', '/api/v1/documents/{doc_id}/blocks/{block_id}/recognize-formula', {
      path: { doc_id: docId, block_id: blockId },
    });
  },

  uploadDocumentAsset(docId: string, file: File) {
    return call('post', '/api/v1/documents/{doc_id}/assets', {
      path: { doc_id: docId },
      body: fileForm(file),
    });
  },

  getDocumentAssetUrl(docId: string, assetName: string): string {
    return urlOf('/api/v1/documents/{doc_id}/assets/{asset_name}', {
      path: { doc_id: docId, asset_name: assetName },
    });
  },

  getPageImageUrl(docId: string, pageIndex: number): string {
    return urlOf('/api/v1/documents/{doc_id}/pages/{page_index}/image', {
      path: { doc_id: docId, page_index: pageIndex },
    });
  },

  // Backgrounds
  listBackgrounds() {
    return call('get', '/api/v1/backgrounds', {});
  },

  uploadBackground({
    file,
    ...fields
  }: { file: File } & Partial<Omit<Schemas['Body_upload_background_api_v1_backgrounds_post'], 'file'>>) {
    const body = fileForm(file);
    for (const [name, value] of Object.entries(fields)) {
      if (value !== undefined) body.append(name, String(value));
    }
    return call('post', '/api/v1/backgrounds', { body });
  },

  getBackgroundImageUrl(backgroundId: string): string {
    return urlOf('/api/v1/backgrounds/{background_id}/image', {
      path: { background_id: backgroundId },
    });
  },

  findFormFields(body: Schemas['FormFieldsRequest']) {
    return call('post', '/api/v1/form-fields', { body });
  },

  deleteBackground(backgroundId: string) {
    return call('delete', '/api/v1/backgrounds/{background_id}', {
      path: { background_id: backgroundId },
    });
  },

  // Layouts & Presets
  listLayoutPresets() {
    return call('get', '/api/v1/layout/presets', {});
  },

  saveLayoutPreset(preset: LayoutPreset) {
    return call('put', '/api/v1/layout/presets/{preset_id}', {
      path: { preset_id: preset.preset_id },
      body: preset,
    });
  },

  deleteLayoutPreset(presetId: string) {
    return call('delete', '/api/v1/layout/presets/{preset_id}', { path: { preset_id: presetId } });
  },

  getLayoutDefaults(docId?: string) {
    return call('get', '/api/v1/layout/defaults', { query: { doc_id: docId || undefined } });
  },

  createLayout(docId: string | null, writerId: string | null, config: LayoutConfig) {
    return call('post', '/api/v1/layouts', {
      body: { doc_id: docId, writer_id: writerId, config },
    });
  },

  readRoster(file: File, sheet?: string) {
    const body = fileForm(file);
    if (sheet) body.append('sheet', sheet);
    return call('post', '/api/v1/roster', { body });
  },

  createBatchLayout(body: CreateBatchLayoutRequest) {
    return call('post', '/api/v1/layouts/batch', { body });
  },

  getLayout(layoutId: string) {
    return call('get', '/api/v1/layouts/{layout_id}', { path: { layout_id: layoutId } });
  },

  getHandoff() {
    return call('get', '/api/v1/handoff', {});
  },

  dismissHandoff(handoffId: string) {
    return call('delete', '/api/v1/handoff/{handoff_id}', { path: { handoff_id: handoffId } });
  },

  getPhoneStatus() {
    return call('get', '/api/v1/phone', {});
  },

  openPhoneAccess() {
    return call('post', '/api/v1/phone/open', {});
  },

  closePhoneAccess() {
    return call('post', '/api/v1/phone/close', {});
  },

  createPhonePairing() {
    return call('post', '/api/v1/phone/pairing', {});
  },

  removePhone(deviceId: string) {
    return call('delete', '/api/v1/phone/devices/{device_id}', { path: { device_id: deviceId } });
  },

  previewMath(req: Schemas['MathPreviewRequest']) {
    return call('post', '/api/v1/math/preview', { body: req });
  },

  async getPagePathsF32(layoutId: string, pageIndex: number): Promise<F32PathResponse> {
    const res = await send('get', '/api/v1/layouts/{layout_id}/pages/{page_index}/paths', {
      path: { layout_id: layoutId, page_index: pageIndex },
      query: { format: 'f32' },
    });
    const buffer = await res.arrayBuffer();
    return {
      buffer,
      widthMm: Number(res.headers.get('X-Page-Width-Mm') ?? 210),
      heightMm: Number(res.headers.get('X-Page-Height-Mm') ?? 297),
      bbox: parseBboxHeader(res.headers.get('X-Bbox')),
      strokeCount: Number(res.headers.get('X-Stroke-Count') ?? 0),
      segCount: Number(res.headers.get('X-Seg-Count') ?? 0),
      penRuns: (res.headers.get('X-Pen-Runs') ?? '')
        .split(',')
        .filter(Boolean)
        .map((run) => run.split(':').map(Number) as [number, number]),
    };
  },

  getPagePathsJson(layoutId: string, pageIndex: number) {
    return call('get', '/api/v1/layouts/{layout_id}/pages/{page_index}/paths', {
      path: { layout_id: layoutId, page_index: pageIndex },
      query: { format: 'json' },
    });
  },

  async getPageGcode(layoutId: string, pageIndex: number): Promise<string> {
    const res = await send('get', '/api/v1/layouts/{layout_id}/pages/{page_index}/gcode', {
      path: { layout_id: layoutId, page_index: pageIndex },
    });
    return res.text();
  },

  /** PDF or SVG of the layout, named by the server; without `page_index` the PDF has all pages. */
  async exportLayout(
    layoutId: string,
    query: { format: 'pdf' | 'svg'; page_index?: number; ink: string; underlay: boolean },
  ): Promise<{ blob: Blob; filename: string }> {
    const res = await send('get', '/api/v1/layouts/{layout_id}/export', {
      path: { layout_id: layoutId },
      query,
    });
    const encoded = /filename\*=UTF-8''([^;]+)/i.exec(res.headers.get('Content-Disposition') ?? '')?.[1];
    return {
      blob: await res.blob(),
      filename: encoded ? decodeURIComponent(encoded) : `${layoutId}.${query.format}`,
    };
  },

  getPageGcodeUrl(layoutId: string, pageIndex: number): string {
    return urlOf('/api/v1/layouts/{layout_id}/pages/{page_index}/gcode', {
      path: { layout_id: layoutId, page_index: pageIndex },
    });
  },

  // Machine / GRBL
  listPorts() {
    return call('get', '/api/v1/machine/ports', {});
  },

  listProfiles() {
    return call('get', '/api/v1/machine/profiles', {});
  },

  updateProfile(profileId: string, profile: MachineProfile) {
    return call('put', '/api/v1/machine/profiles/{profile_id}', {
      path: { profile_id: profileId },
      body: profile,
    });
  },

  getGrblSettings() {
    return call('get', '/api/v1/machine/grbl-settings', {});
  },

  /** Write firmware `$N=value` parameters; returns the re-read `$$` table. */
  writeGrblSettings(settings: Record<string, number>) {
    return call('put', '/api/v1/machine/grbl-settings', { body: { settings } });
  },

  getCalibration(paper: { width: number; height: number }, levelStep?: number) {
    return call('get', '/api/v1/machine/calibration', {
      query: {
        paper_width_mm: paper.width,
        paper_height_mm: paper.height,
        level_step: levelStep,
      },
    });
  },

  drawSizeLines(body: Schemas['DrawSizeLinesRequest']) {
    return call('post', '/api/v1/machine/calibration/size/draw', { body });
  },

  previewSteps(body: Schemas['SizeMeasurementRequest']) {
    return call('post', '/api/v1/machine/calibration/size/preview', { body });
  },

  applySteps(body: Schemas['SizeMeasurementRequest']) {
    return call('post', '/api/v1/machine/calibration/size/apply', { body });
  },

  restoreSteps() {
    return call('post', '/api/v1/machine/calibration/size/restore', {});
  },

  drawPenTrial(levelStep?: number) {
    return call('post', '/api/v1/machine/calibration/pen/draw', {
      body: { level_step: levelStep ?? null },
    });
  },

  applyPenTrial(levelIndex: number, feedIndex: number) {
    return call('post', '/api/v1/machine/calibration/pen/apply', {
      body: { level_index: levelIndex, feed_index: feedIndex },
    });
  },

  drawNibScales(penIds: string[]) {
    return call('post', '/api/v1/machine/calibration/nib/scales', { body: { pen_ids: penIds } });
  },

  /** `check` draws with the stored offset compensated, into the second row. */
  drawNibCross(penId: string, check: boolean) {
    return call('post', '/api/v1/machine/calibration/nib/cross', { body: { pen_id: penId, check } });
  },

  saveNibOffsets(body: Schemas['SaveNibOffsetsRequest']) {
    return call('put', '/api/v1/machine/calibration/nib/offsets', { body });
  },

  drawBrushTrial(brush: Schemas['BrushConfig-Input']) {
    return call('post', '/api/v1/machine/calibration/brush/draw', { body: { brush } });
  },

  applyBrushTrial(levelIndex: number) {
    return call('post', '/api/v1/machine/calibration/brush/apply', {
      body: { level_index: levelIndex },
    });
  },

  getAlignment() {
    return call('get', '/api/v1/machine/alignment', {});
  },

  recordAlignmentMark(index: number, body: Schemas['AlignmentMarkRequest']) {
    return call('put', '/api/v1/machine/alignment/marks/{index}', { path: { index }, body });
  },

  confirmAlignment() {
    return call('post', '/api/v1/machine/alignment/confirm', {});
  },

  clearAlignment() {
    return call('delete', '/api/v1/machine/alignment', {});
  },

  runMachineMacro(index: number) {
    return call('post', '/api/v1/machine/macros/{index}/run', { path: { index } });
  },

  // Settings backup
  exportBackup(payload: Schemas['BackupExportRequest']) {
    return call('post', '/api/v1/settings/backup/export', { body: payload });
  },

  previewBackup(payload: Schemas['BackupPreviewRequest']) {
    return call('post', '/api/v1/settings/backup/preview', { body: payload });
  },

  importBackup(payload: Schemas['BackupImportRequest']) {
    return call('post', '/api/v1/settings/backup/import', { body: payload });
  },

  connectMachine(payload: Schemas['MachineConnectRequest']) {
    return call('post', '/api/v1/machine/connect', { body: payload });
  },

  disconnectMachine() {
    return call('post', '/api/v1/machine/disconnect', {});
  },

  jogMachine(dx: number, dy: number, feed: number, dz = 0) {
    return call('post', '/api/v1/machine/jog', { body: { dx, dy, dz, feed } });
  },

  cancelJog() {
    return call('post', '/api/v1/machine/jog/cancel', {});
  },

  zeroMachine(axes: Array<'X' | 'Y' | 'Z'> = ['X', 'Y']) {
    return call('post', '/api/v1/machine/zero', { body: { axes } });
  },

  gotoZeroMachine() {
    return call('post', '/api/v1/machine/goto-zero', {});
  },

  moveToMachine(
    x: number,
    y: number,
    feed?: number,
    penUp = true,
    space: 'machine' | 'page' = 'machine',
  ) {
    return call('post', '/api/v1/machine/move-to', {
      body: { x, y, feed: feed ?? null, pen_up: penUp, space },
    });
  },

  moveToStartMachine(layoutId: string, pageIndex: number, strokeIndex?: number) {
    return call('post', '/api/v1/machine/move-to-start', {
      body: { layout_id: layoutId, page_index: pageIndex, stroke_index: strokeIndex ?? null },
    });
  },

  homeMachine() {
    return call('post', '/api/v1/machine/home', {});
  },

  sendRawCommand(command: string) {
    return call('post', '/api/v1/machine/raw', { body: { command } });
  },

  setPen(
    state: 'up' | 'down',
    overrides?: { overrideCmd?: string; overrideZMm?: number; overrideZFeed?: number },
  ) {
    return call('post', '/api/v1/machine/pen', {
      body: {
        state,
        override_cmd: overrides?.overrideCmd ?? null,
        override_z_mm: overrides?.overrideZMm ?? null,
        override_z_feed: overrides?.overrideZFeed ?? null,
      },
    });
  },

  frameCheck(layoutId: string, pageIndex: number, selection: number[] | null = null) {
    return call('post', '/api/v1/machine/frame', {
      body: { layout_id: layoutId, page_index: pageIndex, selection },
    });
  },

  unlockMachine() {
    return call('post', '/api/v1/machine/unlock', {});
  },

  estopMachine() {
    return call('post', '/api/v1/machine/estop', {});
  },

  // Jobs
  createJob(payload: Schemas['CreateJobRequest']) {
    return call('post', '/api/v1/jobs', { body: payload });
  },

  getCurrentJob() {
    return call('get', '/api/v1/jobs/current', {});
  },

  recoverJob(jobId: string, pageIndex: number, strokeIndex: number) {
    return call('post', '/api/v1/jobs/{job_id}/recover', {
      path: { job_id: jobId },
      body: { page_index: pageIndex, stroke_index: strokeIndex },
    });
  },

  listJobs(limit: number, offset = 0) {
    return call('get', '/api/v1/jobs', { query: { limit, offset } });
  },

  getJobRewrite(jobId: string) {
    return call('get', '/api/v1/jobs/{job_id}/rewrite', { path: { job_id: jobId } });
  },

  getQueue() {
    return call('get', '/api/v1/queue', {});
  },

  addToQueue(payload: Schemas['AddQueueItemRequest']) {
    return call('post', '/api/v1/queue', { body: payload });
  },

  reorderQueue(itemIds: string[]) {
    return call('put', '/api/v1/queue/order', { body: { item_ids: itemIds } });
  },

  clearWrittenFromQueue() {
    return call('delete', '/api/v1/queue/done', {});
  },

  removeFromQueue(itemId: string) {
    return call('delete', '/api/v1/queue/{item_id}', { path: { item_id: itemId } });
  },

  writeQueueItemAgain(itemId: string) {
    return call('post', '/api/v1/queue/{item_id}/again', { path: { item_id: itemId } });
  },

  startQueueItem(itemId: string) {
    return call('post', '/api/v1/queue/{item_id}/start', { path: { item_id: itemId } });
  },

  getJob(jobId: string) {
    return call('get', '/api/v1/jobs/{job_id}', { path: { job_id: jobId } });
  },

  pauseJob(jobId: string) {
    return call('post', '/api/v1/jobs/{job_id}/pause', { path: { job_id: jobId } });
  },

  resumeJob(jobId: string) {
    return call('post', '/api/v1/jobs/{job_id}/resume', { path: { job_id: jobId } });
  },

  penChangeJob(jobId: string) {
    return call('post', '/api/v1/jobs/{job_id}/pen-change', { path: { job_id: jobId } });
  },

  paperReadyJob(jobId: string, pageIndex: number) {
    return call('post', '/api/v1/jobs/{job_id}/paper-ready', {
      path: { job_id: jobId },
      body: { page_index: pageIndex },
    });
  },

  abortJob(jobId: string) {
    return call('post', '/api/v1/jobs/{job_id}/abort', { path: { job_id: jobId } });
  },

  // Font Builder (Local GPU/CPU & Google Colab Cloud)
  getFontBuilderCapabilities() {
    return call('get', '/api/v1/font-builder/capabilities', {});
  },

  downloadStrokeData() {
    return call('post', '/api/v1/font-builder/stroke-data', {});
  },

  generateCollectionSheet(payload: Schemas['GenerateSheetsRequest']) {
    return call('post', '/api/v1/font-builder/sheets', { body: payload });
  },

  startLocalFontBuild(formData: FormData) {
    return call('post', '/api/v1/font-builder/build', { body: formData });
  },

  // Adding missing characters to a font
  getSupplements() {
    return call('get', '/api/v1/font-supplements', {});
  },

  getMissingInLayout(writerId: string, layoutId: string) {
    return call('get', '/api/v1/font-supplements/missing', {
      query: { writer_id: writerId, layout_id: layoutId },
    });
  },

  createSupplementSheet(payload: Schemas['CreateSupplementSheetRequest']) {
    return call('post', '/api/v1/font-supplements/sheets', { body: payload });
  },

  identifySupplementScanPages(sheetId: string, files: File[]) {
    const fd = new FormData();
    for (const f of files) fd.append('files', f);
    return call('post', '/api/v1/font-supplements/sheets/{sheet_id}/scan-pages', {
      path: { sheet_id: sheetId },
      body: fd,
    });
  },

  mergeSupplementScans(sheetId: string, files: File[], pages: number[], ocrCheck: boolean) {
    const fd = new FormData();
    for (const f of files) fd.append('files', f);
    fd.append('pages', pages.join(','));
    fd.append('ocr_check', ocrCheck ? 'auto' : 'off');
    return call('post', '/api/v1/font-supplements/sheets/{sheet_id}/scans', {
      path: { sheet_id: sheetId },
      body: fd,
    });
  },

  restoreBeforeSupplement(mergeId: string, discardEdits = false) {
    return call('post', '/api/v1/font-supplements/merges/{merge_id}/restore', {
      path: { merge_id: mergeId },
      query: { discard_edits: discardEdits },
    });
  },

  getAutofillOptions(writerId: string) {
    return call('get', '/api/v1/font-autofill/options', { query: { writer_id: writerId } });
  },

  createAutofillPreview(payload: Schemas['AutofillRequest']) {
    return call('post', '/api/v1/font-autofill/previews', { body: payload });
  },

  getAutofillPreview(previewId: string, offset: number, limit: number) {
    return call('get', '/api/v1/font-autofill/previews/{preview_id}', {
      path: { preview_id: previewId },
      query: { offset, limit },
    });
  },

  commitAutofillPreview(previewId: string, excluded: string) {
    return call('post', '/api/v1/font-autofill/previews/{preview_id}/commit', {
      path: { preview_id: previewId },
      body: { excluded },
    });
  },

  // Writing characters on a tablet
  listHandwriting() {
    return call('get', '/api/v1/handwriting', {});
  },

  startHandwriting(payload: Schemas['CreateHandwritingRequest']) {
    return call('post', '/api/v1/handwriting', { body: payload });
  },

  getHandwriting(sessionId: string) {
    return call('get', '/api/v1/handwriting/{session_id}', { path: { session_id: sessionId } });
  },

  deleteHandwriting(sessionId: string) {
    return call('delete', '/api/v1/handwriting/{session_id}', { path: { session_id: sessionId } });
  },

  addHandwritingChars(sessionId: string, chars: string) {
    return call('post', '/api/v1/handwriting/{session_id}/chars', {
      path: { session_id: sessionId },
      body: { chars },
    });
  },

  getHandwritingSamples(sessionId: string, char: string) {
    return call('get', '/api/v1/handwriting/{session_id}/samples', {
      path: { session_id: sessionId },
      query: { char },
    });
  },

  saveHandwritingSamples(sessionId: string, char: string, samples: number[][][]) {
    return call('put', '/api/v1/handwriting/{session_id}/samples', {
      path: { session_id: sessionId },
      body: { char, samples },
    });
  },

  finishHandwriting(sessionId: string) {
    return call('post', '/api/v1/handwriting/{session_id}/finish', { path: { session_id: sessionId } });
  },

  // Signatures and drawings
  listDrawings() {
    return call('get', '/api/v1/drawings', {});
  },

  createDrawing(payload: Schemas['CreateDrawingRequest']) {
    return call('post', '/api/v1/drawings', { body: payload });
  },

  importSvgDrawing(file: File) {
    const fd = new FormData();
    fd.append('file', file);
    return call('post', '/api/v1/drawings/svg', { body: fd });
  },

  renameDrawing(drawingId: string, name: string) {
    return call('patch', '/api/v1/drawings/{drawing_id}', {
      path: { drawing_id: drawingId },
      body: { name },
    });
  },

  deleteDrawing(drawingId: string) {
    return call('delete', '/api/v1/drawings/{drawing_id}', { path: { drawing_id: drawingId } });
  },

  // Copybooks
  previewCopybook(payload: Schemas['CopybookPreviewRequest']) {
    return call('post', '/api/v1/copybooks/preview', { body: payload });
  },

  async downloadCopybook(payload: Schemas['CopybookRequest']): Promise<Blob> {
    const res = await send('post', '/api/v1/copybooks/pdf', { body: payload });
    return res.blob();
  },

  createCopybookLayout(payload: Schemas['CopybookLayoutRequest']) {
    return call('post', '/api/v1/copybooks/layout', { body: payload });
  },

  async downloadColabBundle(formData: FormData): Promise<Blob> {
    const res = await send('post', '/api/v1/font-builder/colab-bundle', { body: formData });
    return res.blob();
  },
};
