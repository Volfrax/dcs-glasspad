/**
 * Bind one visual property. Only request() can send a command.
 * @template T
 * @param {PrimitiveSyncOptions<T>} options Initial fallback, policy and aircraft callbacks.
 * @returns {PrimitiveSync<T>} Input, telemetry and lifecycle methods.
 */
export function sync(options) {
  const {mode, initial, render, send} = options;
  const timeoutMs = (mode === "optimistic" ? options.timeoutMs : undefined) ?? 200;
  const equals = mode === "optimistic" ? options.equals ?? Object.is : Object.is;
  if (!Number.isFinite(timeoutMs) || timeoutMs < 0 || timeoutMs > 2147483647) {
    throw new RangeError("Invalid correction delay");
  }
  let reported = initial;
  let target = initial;
  let pending = false;
  let overlap = false;
  let connected = true;
  let disposed = false;
  /** @type {number | undefined} */
  let timer;

  /** Drop local ownership and any scheduled correction. */
  function clear() {
    clearTimeout(timer);
    timer = undefined;
    pending = overlap = false;
  }

  /** Restore the latest sample, including when feedback stops entirely. */
  function cancel() {
    if (disposed) return;
    clear();
    render(reported);
  }

  /** Recheck only while a sample is waiting behind wheel motion or settling. */
  function reconcile() {
    timer = undefined;
    if (mode === "while-active" && options.isActive()) {
      timer = window.setTimeout(reconcile, 32);
    } else {
      cancel();
    }
  }

  /** @param {T} value User intent, already resolved by the panel. */
  function request(value) {
    if (disposed || !connected) return;
    if (mode === "optimistic") {
      // A reversal may match an old frame before either request reaches the game.
      overlap ||= pending;
      pending = true;
      target = value;
      clearTimeout(timer);
      timer = window.setTimeout(cancel, timeoutMs);
    }
    if (mode !== "authoritative") render(value);
    send?.(value);
  }

  /** @param {T} value Latest valid sample from the current session. */
  function receive(value) {
    if (disposed || !connected || mode === "local") return;
    reported = value;
    if (pending && (overlap || !equals(target, value))) return;
    if (mode === "while-active" && timer !== undefined) return;
    reconcile();
  }

  /** @param {boolean} online Whether the panel has a live simulator session. */
  function setConnected(online) {
    if (disposed || connected === online) return;
    connected = online;
    if (!online) {
      clear();
      reported = initial;
      render(initial);
    }
  }

  /** Permanently silence this binding, including callbacks retained by the panel. */
  function dispose() {
    disposed = true;
    clear();
  }

  render(initial);
  return {request, receive, cancel, setConnected, dispose};
}
