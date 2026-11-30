/**
 * A map label that shows [text] as text. Leaflet treats a string given to bindTooltip as HTML, and the names shown on
 * the map (waypoints, catalogue turn points) are typed by whoever made the route: as an element with textContent,
 * markup in a name is displayed, never run.
 */
export const textLabel = (text: string): HTMLElement => {
  const element = document.createElement('span');
  element.textContent = text;
  return element;
};
