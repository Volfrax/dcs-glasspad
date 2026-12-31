/**
 * @param {(state: string) => void} request Show and send a rocker position.
 * @returns {PrimitiveHandlers} Spring return with a release between directions.
 */
export function rockerHandlers(request) {
  return {
    onPress(value) {
      if (typeof value === "string") request(value);
    },
    onSelect(value) {
      if (typeof value !== "string") return;
      request("center");
      request(value);
    },
    onRelease: () => request("center"),
  };
}
