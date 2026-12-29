/** The client loads first. Panels that use controls load the second script before mounting. */
interface Window {
  GlassPad: typeof glassPadClient & { controls?: typeof glassPadControls };
}

/** Relative ticks, fractional movement or an absolute bounded position. */
type WheelMotion = { count: number } | { delta: number } | { value: number };

/** A pointer hit is a direction, a button contact or a selector index. */
type ContactPosition = "up" | "down" | "left" | "right" | "center" | "push" | number;

/** A keyboard switch click has no direction. Only switches report a swipe flag. */
interface ControlHandlers {
  onPress?: (position: ContactPosition, event: PointerEvent) => void;
  onRelease?: (position: ContactPosition, event: PointerEvent, cancelled: boolean) => void;
  onSelect?: (position: ContactPosition | null, event: MouseEvent, swipe?: boolean) => void;
  onDelta?: (motion: WheelMotion) => void;
  isAtSoftLimit?: (direction: number) => boolean;
  onLocalValue?: (value: number) => void;
  onInteractStart?: () => void;
  onInteractStop?: () => void;
}

/** Narrow with "isMoving" in handle before calling wheel-specific methods. */
type MountedControl = ReturnType<typeof glassPadControls.mount>;
type MountedWheel = Extract<MountedControl, { isMoving(): boolean }>;
