// Document IR contract types.

import type { Schemas } from '../contract';

export type DocSource = Schemas['DocSource'];
export type DocPageInfo = Schemas['DocumentPageInfo'];
export type BlockType = DocBlock['type'];
export type DocInline = DocBlock['inlines'][number];

export type DocBlock = Schemas['DocBlock'];
export type TableCell = Schemas['TableCell'];
export type DocBlockPatch = Schemas['PatchDocumentBlockRequest'];

export interface DocumentEditPayload {
  doc_id: string;
  sha256: string;
  markdown: string;
  blocks?: DocBlock[];
  block?: DocBlock;
}

export type MathPreviewResponse = Schemas['MathPreviewResponse'];
export type DocumentDetail = Schemas['DocumentDetail'];
export type ImportPreviewPage = Schemas['ImportPreviewPage'];
export type ImportDetectedSection = Schemas['ImportDetectedSection'];
export type ImportPreviewManifest = Schemas['ImportPreviewManifest'];
export type CommitImportProjectSpec = Schemas['CommitImportProjectSpec'];
export type CommitImportRequest = Schemas['CommitImportRequest'];
export type CommitImportResponse = Schemas['CommitImportResponse'];
export type DocumentVersion = Schemas['DocumentVersion'];
export type DocumentVersionDiffPart = Schemas['DiffPart'];
export type DocumentRestoreResponse = Schemas['DocumentRestoreResponse'];
export type PhotoTextLine = Schemas['PhotoTextLine'];
