/**
 * Ambient TypeScript declarations for Panel Studio's pluggable pack system
 * and isolated stage bridge. Intentionally has no top-level import/export so
 * types are shared across panel_studio/*.js and panel_studio/workbenches/*.js
 * under jsconfig.json checkJs mode.
 */

/** Primitive tab identifiers supported by the Panel Studio workbench. */
type StudioPrimitiveKind = "button" | "rocker" | "switch" | "selector" | "lamp" | "screen" | "fixed_display";

/** Optional stage backdrop configuration supplied by a pack or specimen. */
interface StudioBackdropSpec {
  color?: string;
  texture?: boolean;
}

/** One preview specimen entry inside a Studio Pack's ``pack.json``. */
interface StudioSpecimenSpec {
  id: string;
  type: StudioPrimitiveKind;
  role?: "hero" | "context";
  title: string;
  tabLabel?: string;
  hint?: string;
  template: string;
  downOverrideTemplate?: string;
  aspect?: string;
  sizing?: "box" | "fill";
  defaultSize?: number;
  stylesheets?: string[];
  backdrop?: StudioBackdropSpec;
  modes?: string[];
}

/** Full declarative manifest stored in ``pack.json``. */
interface StudioPackManifest {
  name: string;
  kind?: "example" | "aircraft";
  description?: string;
  stylesheets?: string[];
  templates: string;
  backdrop?: StudioBackdropSpec;
  specimens: StudioSpecimenSpec[];
}

/** Summary entry returned by ``GET /api/packs``. */
interface StudioPackSummary {
  id: string;
  name: string;
  kind: "example" | "aircraft";
  baseUrl: string;
  manifestUrl: string;
  error?: string;
}

/** Loaded pack manifest together with parsed ``<template>`` HTML strings. */
interface LoadedStudioPack {
  summary: StudioPackSummary;
  manifest: StudioPackManifest;
  templates: Map<string, string>;
  cacheKey: number;
}

/** Single key/value readout cell in the bottom telemetry strip. */
interface TelemetryField {
  key: string;
  value: string;
  wide?: boolean;
}

/** Options controlling how ``stage.renderFragment()`` mounts content. */
interface StageRenderOptions {
  mode: "hero" | "context" | "empty";
  sizing?: "box" | "fill";
  widthPx?: number;
  heightPx?: number;
  emptyMessage?: string;
}

/** Non-wheel primitive handle returned by ``stage.mountContact()``. */
type StudioContactHandle = Exclude<MountedPrimitive, MountedWheel>;

/** Same-origin bridge exposed by ``stage.html`` on ``iframe.contentWindow.studioStage``. */
interface StageBridge {
  /** Set ``<base href>`` and replace pack stylesheets, waiting for load/error. */
  setPackEnvironment(baseUrl: string, stylesheets: string[]): Promise<void>;
  /** Apply backdrop solid color and optional weathered texture overlay. */
  setBackdrop(color: string, texture: boolean): void;
  /** Render a template HTML string (or empty message) inside the stage root. */
  renderFragment(html: string, options: StageRenderOptions): HTMLElement;
  /** Resize the current ``.stage-hero-box`` wrapper in explicit CSS pixels. */
  setBoxSize(widthPx: number, heightPx: number): void;
  /** Parse an HTML string inside the iframe document realm and return a fragment. */
  parseFragment(html: string): DocumentFragment;
  /** Mount a primitive using the iframe's own ``primitives.js`` module instance. */
  mount(el: HTMLElement, handlers?: PrimitiveHandlers): MountedPrimitive;
  /** Mount a non-wheel contact control and verify its handle type. */
  mountContact(el: HTMLElement, handlers?: PrimitiveHandlers): StudioContactHandle;
  /** Create a sync binding using the iframe's own ``primitives.js`` module instance. */
  sync<T>(options: PrimitiveSyncOptions<T>): PrimitiveSync<T>;
  /** Query a single element inside ``root`` (or stage document) in the iframe realm. */
  query(selector: string, root?: ParentNode): Element | null;
  /** Query all matching elements inside ``root`` (or stage document) in the iframe realm. */
  queryAll(selector: string, root?: ParentNode): Element[];
  /** Cross-realm check for iframe ``HTMLElement`` instances. */
  isEl(node: unknown): node is HTMLElement;
  /** Cross-realm check for iframe ``HTMLCanvasElement`` instances. */
  isCanvas(node: unknown): node is HTMLCanvasElement;
  /** Cross-realm check for iframe ``HTMLImageElement`` instances. */
  isImg(node: unknown): node is HTMLImageElement;
  /** Read computed styles from the iframe window. */
  getComputedStyle(el: Element): CSSStyleDeclaration;
  /** Create an object URL in the iframe realm (for local screenshot previews). */
  createObjectURL(file: Blob): string;
  /** Revoke an object URL previously created in the iframe realm. */
  revokeObjectURL(url: string): void;
}

/** Shared context passed to a primitive workbench controller on activation. */
interface StudioContext {
  stage: StageBridge;
  pack: LoadedStudioPack;
  panelEl: HTMLElement;
  setTelemetry(fields: TelemetryField[]): void;
  getBackdrop(): { color: string; texture: boolean };
}

/** Lifecycle contract implemented by every module under ``panel_studio/workbenches/``. */
interface WorkbenchController {
  /** Mount and wire the given hero specimens (and optional context specimen). */
  activate(
    specimens: StudioSpecimenSpec[],
    contextSpec: StudioSpecimenSpec | null,
    ctx: StudioContext
  ): void;
  /** Toggle between hero inspection mode and 1:1 context plate mode. */
  setViewMode(context: boolean): void;
  /** Serialize the currently tuned CSS custom properties for copy-paste. */
  getCssTokens(): string;
  /** Remove listeners, timers, sync bindings, and temporary object URLs. */
  destroy(): void;
}

interface Window {
  studioStage?: StageBridge;
}
