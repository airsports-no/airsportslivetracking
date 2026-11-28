import React from 'react';
import {
  PlusCircle,
  Navigation,
  Anchor,
  Activity,
  Camera,
  EyeOff,
  Hexagon,
  MoveHorizontal,
  Wand2,
  Undo2,
  Redo2,
  MoreHorizontal,
} from 'lucide-react';
import { Mode, LatLng } from '../../../types';
import { undoShortcutLabels } from '../routeEditorKeys';

interface ToolbarProps {
  mode: Mode;
  setMode: (mode: Mode) => void;
  setTempGatePoint: (point: LatLng | null) => void;
  setTempPolygonPoints: (points: LatLng[]) => void;
  // Back to select mode: stops the tool and a guide step, clears a half-drawn gate or zone (the same as Esc).
  onSelect: () => void;
  openWizard: () => void;
  openGateWidths: () => void;
  canUndo: boolean;
  canRedo: boolean;
  onUndo: () => void;
  onRedo: () => void;
}

const Toolbar: React.FC<ToolbarProps> = ({ mode, setMode, setTempGatePoint, setTempPolygonPoints, onSelect, openWizard, openGateWidths, canUndo, canRedo, onUndo, onRedo }) => {
  const shortcuts = undoShortcutLabels();
  // The menu is CSS focus driven: dropping focus closes it after an item is chosen.
  const choose = (action: () => void) => {
    (document.activeElement as HTMLElement | null)?.blur?.();
    action();
  };

  return (
    <>
      <div className="absolute top-4 left-1/2 transform -translate-x-1/2 w-max max-w-[calc(100%-2rem)] bg-base-100/90 backdrop-blur-md shadow-lg rounded-3xl z-[1000] flex flex-wrap items-center justify-center p-1.5 gap-0.5 2xl:gap-1 border border-base-300">
        <button
          onClick={onSelect}
          className={`btn btn-sm rounded-full gap-2 border-none ${mode === 'view' ? 'btn-info' : 'btn-ghost'}`}
          title="Select mode: click a point to select it, drag it to move it (Esc)"
        >
          <Navigation size={18} />
          <span>Select</span>
        </button>

        <div className="w-px h-5 bg-gray-300 mx-1 self-center"></div>

        <button
          onClick={openWizard}
          className="btn btn-sm rounded-full gap-2 border-none btn-primary"
        >
          <Wand2 size={18} />
          <span>Task Wizard</span>
        </button>

        <button
          onClick={() => { setMode('add_point'); setTempGatePoint(null); setTempPolygonPoints([]); }}
          aria-label="Backbone"
          title="Backbone"
          className={`btn btn-sm rounded-full gap-2 border-none ${mode === 'add_point' ? 'btn-success' : 'btn-ghost'}`}
        >
          <PlusCircle size={18} />
          <span className="hidden 2xl:inline">Backbone</span>
        </button>

        <button
          onClick={() => { setMode('add_catalogue_turnpoint'); setTempGatePoint(null); setTempPolygonPoints([]); }}
          aria-label="Catalogue"
          title="Catalogue"
          className={`btn btn-sm rounded-full gap-2 border-none ${mode === 'add_catalogue_turnpoint' ? 'btn-secondary' : 'btn-ghost'}`}
        >
          <PlusCircle size={18} />
          <span className="hidden 2xl:inline">Catalogue</span>
        </button>

        <button
          onClick={() => { setMode('add_hidden_gate'); setTempGatePoint(null); setTempPolygonPoints([]); }}
          aria-label="Hidden gate"
          className={`btn btn-sm rounded-full gap-2 border-none ${mode === 'add_hidden_gate' ? 'btn-info' : 'btn-ghost'}`}
          title="Hidden gate: click a leg of the route to place one"
        >
          <EyeOff size={18} />
          <span className="hidden 2xl:inline">Hidden gate</span>
        </button>

        <button
          onClick={() => { setMode('add_observation'); setTempGatePoint(null); setTempPolygonPoints([]); }}
          aria-label="Photo"
          title="Photo"
          className={`btn btn-sm rounded-full gap-2 border-none ${mode === 'add_observation' ? 'btn-warning' : 'btn-ghost'}`}
        >
          <Camera size={18} />
          <span className="hidden 2xl:inline">Photo</span>
        </button>

        <button
          onClick={() => { setMode('add_polygon'); setTempGatePoint(null); setTempPolygonPoints([]); }}
          aria-label="Zone"
          title="Zone"
          className={`btn btn-sm rounded-full gap-2 border-none ${mode === 'add_polygon' ? 'btn-secondary' : 'btn-ghost'}`}
        >
          <Hexagon size={18} />
          <span className="hidden 2xl:inline">Zone</span>
        </button>

        <button
          onClick={() => { setMode('add_landing'); setTempGatePoint(null); setTempPolygonPoints([]); }}
          aria-label="Landing"
          title="Landing"
          className={`btn btn-sm rounded-full gap-2 border-none ${mode.includes('landing') ? 'btn-primary' : 'btn-ghost'}`}
        >
          <Anchor size={18} />
          <span className="hidden 2xl:inline">Landing</span>
        </button>

        <button
          onClick={() => { setMode('add_takeoff'); setTempGatePoint(null); setTempPolygonPoints([]); }}
          aria-label="Take-off"
          title="Take-off"
          className={`btn btn-sm rounded-full gap-2 border-none ${mode.includes('takeoff') ? 'btn-warning' : 'btn-ghost'}`}
        >
          <Activity size={18} />
          <span className="hidden 2xl:inline">Take-off</span>
        </button>

        <div className="w-px h-5 bg-gray-300 mx-1 self-center"></div>

        <button
          onClick={onUndo}
          disabled={!canUndo}
          className="btn btn-sm btn-circle border-none btn-ghost"
          title={`Undo (${shortcuts.undo})`}
          aria-label="Undo"
        >
          <Undo2 size={18} />
        </button>

        <button
          onClick={onRedo}
          disabled={!canRedo}
          className="btn btn-sm btn-circle border-none btn-ghost"
          title={`Redo (${shortcuts.redo})`}
          aria-label="Redo"
        >
          <Redo2 size={18} />
        </button>

        <div className="w-px h-5 bg-gray-300 mx-1 self-center"></div>

        <div className="dropdown dropdown-bottom dropdown-end">
          <button
            type="button"
            tabIndex={0}
            className="btn btn-sm rounded-full gap-2 border-none btn-ghost"
            aria-label="More actions"
            aria-haspopup="menu"
            title="More actions: Gate widths"
          >
            <MoreHorizontal size={18} />
            <span>More</span>
          </button>
          <ul tabIndex={0} role="menu" aria-label="More actions" className="dropdown-content menu menu-sm z-[1100] mt-2 w-56 p-2 shadow-xl bg-base-100 rounded-box border border-base-300">
            <li role="none">
              <button type="button" role="menuitem" onClick={() => choose(openGateWidths)} title="Set the width of several gates at once">
                <MoveHorizontal size={16} />
                Gate widths
              </button>
            </li>
          </ul>
        </div>
      </div>
    </>
  );
};

export default Toolbar;
