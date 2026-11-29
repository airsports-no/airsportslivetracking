import type { Mode, SelectionType } from '../../types';

// What a click on a point of the map does to the editor's state. The order matters: the state setters of one event are
// applied in the order they are called, and selecting a point can start a guide step that sets the mode itself (a click on
// a waypoint chosen to be an unknown-leg point starts the extension waypoints: mode add_point). The mode a click on a point
// returns to (select) is therefore set first, so that the one the selection starts is not overridden by it.
export interface PointSelectionSetters {
  setMode: (mode: Mode) => void;
  setSelectedId: (id: string | null) => void;
  setSelectionType: (type: SelectionType | null) => void;
}

export function selectPointByClick(
  setters: PointSelectionSetters,
  id: string,
  selectionType: SelectionType,
  // The click chooses a point for a guide step that keeps the mode it is in (choosing the unknown-leg point to give extensions)
  keepMode = false,
): void {
  if (!keepMode) setters.setMode('view');
  setters.setSelectedId(id);
  setters.setSelectionType(selectionType);
}
