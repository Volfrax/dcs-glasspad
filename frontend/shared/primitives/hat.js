/**
 * @param {number} u Horizontal fraction of the hat surface.
 * @param {number} v Vertical fraction of the hat surface.
 * @returns {SwitchPosition} Center or the dominant direction.
 */
export function hatHit(u, v) {
  if (Math.hypot(u - .5, v - .5) < .2) return "center";
  if (Math.abs(u - .5) > Math.abs(v - .5)) return u < .5 ? "left" : "right";
  return v < .5 ? "up" : "down";
}
