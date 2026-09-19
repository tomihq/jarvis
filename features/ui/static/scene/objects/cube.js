import { SceneObject } from "../scene_object.js";

/**
 * Test / infrastructure stand-in for a hand-interactive DOM rect.
 * Not exposed to Jarvis tools — product widgets register their own types.
 */
export class CubeObject extends SceneObject {
  /**
   * @param {object} descriptor
   * @param {string} descriptor.id
   * @param {{ x: number, y: number }} [descriptor.position]
   * @param {boolean} [descriptor.interactive]
   * @param {object} [descriptor.metadata]
   * @param {(tag: string) => object} [descriptor.createElement]
   */
  constructor(descriptor) {
    const metadata = {
      label: "cube",
      ...(descriptor.metadata || {}),
    };
    super({
      ...descriptor,
      type: "cube",
      width: descriptor.width ?? 96,
      height: descriptor.height ?? 96,
      metadata,
    });
  }

  render() {
    super.render();
    if (!this.element || !this.element.style) return;
    this.element.style.background = this.element.style.background || "#3d8bfd";
    this.element.style.border = this.element.style.border || "1px solid #9ec1ff";
  }
}
