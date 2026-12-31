/**
 * @param {(state: string) => void} request Show and send a button position.
 * @returns {PrimitiveHandlers} Momentary button callbacks, including cancelled lifts.
 */
export function buttonHandlers(request) {
  return {
    onPress: () => request("down"),
    onRelease: () => request("up"),
  };
}
