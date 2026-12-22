import React, { useState, useRef, useEffect, useMemo, useCallback } from 'react';
import { X, ArrowLeftRight, Check, RotateCcw, Move, Navigation, HelpCircle, MessageSquare, Cloud, Type, ChevronLeft, ChevronRight } from 'lucide-react';
import { Scene, Character } from '../types';
import { api } from '../api/client';
import { repairMissingTagBrackets } from '../utils/dialogueTags';

interface BubbleEditorModalProps {
  scene: Scene;
  characters: Character[];
  isOpen: boolean;
  initialTurnIndex?: number;
  onClose: () => void;
  onSave: (positions: Array<{
    bubble_idx?: number;
    slot: number;
    speaker_slot?: number;
    x_pct: number;
    y_pct: number;
    w_pct?: number;
    h_pct?: number;
    tail_dir?: string;
    bubble_type?: 'speech' | 'thought';
    font_size?: number;
  }>, previewTurnIndex?: number) => Promise<void>;
}

interface ParsedBubble {
  bubbleIndex: number;
  speakerSlot: number;
  text: string;
  charName: string;
  isThoughtDefault: boolean;
  colorBorder: string;
  colorStroke: string;
  colorBg: string;
  colorText: string;
}

interface BubblePosState {
  x_pct: number;
  y_pct: number;
  tail_dir: string;
  bubble_type: 'speech' | 'thought';
  font_size?: number;
}

export const FONT_SIZE_PRESETS = [
  { size: 44, label: 'Standard (44px)' },
  { size: 56, label: 'Large (56px) · Default' },
  { size: 66, label: 'Extra Large (66px)' },
  { size: 78, label: 'Jumbo (78px)' },
];

export const TAIL_DIRECTIONS = [
  { dir: 'bottom-left', label: '↙', name: 'Down-Left' },
  { dir: 'bottom-center', label: '↓', name: 'Down' },
  { dir: 'bottom-right', label: '↘', name: 'Down-Right' },
  { dir: 'top-left', label: '↖', name: 'Up-Left' },
  { dir: 'top-center', label: '↑', name: 'Up' },
  { dir: 'top-right', label: '↗', name: 'Up-Right' },
  { dir: 'left', label: '←', name: 'Left' },
  { dir: 'right', label: '→', name: 'Right' },
];

const cleanText = (raw: string) => {
  if (!raw) return '';
  let t = raw;
  // Strip all bracketed words (square, parentheses, curly, angle, fullwidth) repeatedly
  const bracketPattern = /\[[^\]]*\]|\([^\)]*\)|\{[^\}]*\}|<[^>]*>|（[^）]*）|【[^】]*】|［[^］]*］|〔[^〕]*〕|《[^》]*》/g;
  let prev = '';
  while (prev !== t) {
    prev = t;
    t = t.replace(bracketPattern, '');
  }
  return t
    .replace(/\s+/g, ' ')
    .replace(/^[:,\-\s]+/, '')
    .replace(/\s+([,.\?!;:])/g, '$1')
    .trim();
};

export interface CloudPuff {
  cx: number;
  cy: number;
  r: number;
}

/**
 * Generates the exact same perimeter puff circles used by backend BubbleRenderer.compute_cloud_puffs
 * so Edit Mode and Burned Preview thought clouds have 100% identical silhouettes with zero horns/spikes.
 */
export const computeCloudPuffs = (
  w: number,
  h: number,
  scale: number = 324 / 1080
): { rBase: number; puffs: CloudPuff[] } => {
  const bw = Math.max(18, w || 50);
  const bh = Math.max(12, h || 24);
  const rBase = Math.max(28 * scale, Math.min(46 * scale, Math.min(bw, bh) * 0.36));
  const puffs: CloudPuff[] = [];

  const nX = Math.max(4, Math.round((bw - rBase * 0.5) / (rBase * 1.55)));
  const spanX = Math.max(1, bw - rBase * 0.6);
  const startX = rBase * 0.30;
  for (let i = 0; i <= nX; i++) {
    const cx = startX + (spanX * i) / nX;
    const varTop = i % 2 === 1 ? 1.14 : 0.96;
    const varBot = i % 2 === 0 ? 1.14 : 0.96;
    puffs.push({ cx, cy: rBase * 0.14, r: rBase * varTop });
    puffs.push({ cx, cy: bh - rBase * 0.14, r: rBase * varBot });
  }

  const nY = Math.max(2, Math.round(bh / (rBase * 1.35)));
  const spanY = Math.max(1, bh - rBase * 0.7);
  const startY = rBase * 0.35;
  for (let j = 0; j <= nY; j++) {
    const cy = startY + (spanY * j) / nY;
    const varSide = j % 2 === 1 ? 1.06 : 0.94;
    puffs.push({ cx: rBase * 0.12, cy, r: rBase * varSide });
    puffs.push({ cx: bw - rBase * 0.12, cy, r: rBase * varSide });
  }

  return { rBase, puffs };
};

/**
 * Individual interactive canvas bubble item with dynamic auto-resize on font size change,
 * puffy comic cloud SVG for thoughts, and directional pointer arrow for speech.
 */
interface CanvasBubbleItemProps {
  bubble: ParsedBubble;
  pos: BubblePosState;
  isDragging: boolean;
  onPointerDown: (e: React.PointerEvent) => void;
  onToggleType: () => void;
  onCycleTail: () => void;
  onDimsChange?: (dims: { w: number; h: number }) => void;
  tailDirObj: typeof TAIL_DIRECTIONS[0];
  renderTail: (
    dir: string,
    borderClass: string,
    bubbleType: 'speech' | 'thought',
    dims: { w: number; h: number }
  ) => React.ReactNode;
}

const CanvasBubbleItem: React.FC<CanvasBubbleItemProps> = ({
  bubble,
  pos,
  isDragging,
  onPointerDown,
  onToggleType,
  onCycleTail,
  onDimsChange,
  tailDirObj,
  renderTail
}) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const [dims, setDims] = useState<{ w: number; h: number }>({ w: 180, h: 64 });
  const onDimsChangeRef = useRef(onDimsChange);

  useEffect(() => {
    onDimsChangeRef.current = onDimsChange;
  });

  useEffect(() => {
    if (!containerRef.current) return;
    const el = containerRef.current;
    const updateSize = () => {
      if (el && el.offsetWidth > 0 && el.offsetHeight > 0) {
        const nextDims = { w: el.offsetWidth, h: el.offsetHeight };
        setDims(prev => {
          if (prev.w !== nextDims.w || prev.h !== nextDims.h) {
            onDimsChangeRef.current?.(nextDims);
            return nextDims;
          }
          return prev;
        });
      }
    };
    updateSize();
    const ro = new ResizeObserver(updateSize);
    ro.observe(el);
    return () => ro.disconnect();
  }, [bubble.text, pos.font_size, pos.bubble_type]);

  const isThought = pos.bubble_type === 'thought';
  const canvasScale = 324 / 1080; // Exact 0.3x parity with backend 1080x1920
  const bFontSize = pos.font_size || 56;
  const fontSizePx = Math.max(7, Math.round(bFontSize * canvasScale * 10) / 10);
  const fontRatio = bFontSize / 56.0;

  // Match BubbleRenderer padding proportions 1:1 (scaled at 0.3x)
  const padX = Math.max(4, Math.round(28 * canvasScale * fontRatio));
  const padY = Math.max(3, Math.round(20 * canvasScale * fontRatio));

  const { puffs } = computeCloudPuffs(dims.w, dims.h, canvasScale);
  const cloudBorderW = isDragging ? 2 : 1.5;

  return (
    <div
      ref={containerRef}
      onPointerDown={onPointerDown}
      style={{
        left: `${pos.x_pct * 100}%`,
        top: `${pos.y_pct * 100}%`,
        paddingLeft: `${padX}px`,
        paddingRight: `${padX}px`,
        paddingTop: `${padY}px`,
        paddingBottom: `${padY}px`,
        maxWidth: `${Math.round(324 * 0.72)}px`,
      }}
      className={`absolute z-20 cursor-move w-fit select-none transition-transform ${
        isThought
          ? 'rounded-[14px]'
          : 'rounded-[7px] border-[1.5px] border-black bg-white shadow-[2px_2px_0px_rgba(0,0,0,0.35)]'
      } ${
        isDragging
          ? 'scale-105 z-30 ring-2 ring-cyan-400'
          : 'hover:ring-1 hover:ring-cyan-400/70'
      }`}
    >
      {/* Unified Print-Comic White Thought Cloud SVG (two-pass outline union matching Python 1:1) */}
      {isThought && (
        <svg
          className="absolute inset-0 w-full h-full pointer-events-none z-0 overflow-visible"
          style={{
            filter: isDragging
              ? 'drop-shadow(0 0 8px rgba(34, 211, 238, 0.5)) drop-shadow(2px 2px 0px rgba(0,0,0,0.38))'
              : 'drop-shadow(2px 2px 0px rgba(0,0,0,0.38))'
          }}
        >
          <g fill="#000000">
            <rect
              x={-cloudBorderW}
              y={-cloudBorderW}
              width={dims.w + cloudBorderW * 2}
              height={dims.h + cloudBorderW * 2}
              rx={7}
            />
            {puffs.map((p, idx) => (
              <circle key={`o-${idx}`} cx={p.cx} cy={p.cy} r={p.r + cloudBorderW} />
            ))}
          </g>
          <g fill="#ffffff">
            <rect x={0} y={0} width={dims.w} height={dims.h} rx={5} />
            {puffs.map((p, idx) => (
              <circle key={`f-${idx}`} cx={p.cx} cy={p.cy} r={p.r} />
            ))}
          </g>
        </svg>
      )}

      {/* Clean Dialogue Text (Nirmala UI Bold black lettering matching backend PIL & libass 1:1) */}
      <p
        style={{
          fontSize: `${fontSizePx}px`,
          lineHeight: '1.25',
          fontFamily: "'Nirmala UI', 'Segoe UI', sans-serif",
          fontWeight: 700,
        }}
        className="text-black select-none relative z-10"
      >
        {bubble.text || '(thinking...)'}
      </p>

      {/* Large Authentic Comic Tail: Speech Pointer Arrow vs Thought Trail */}
      {renderTail(pos.tail_dir, bubble.colorBorder, pos.bubble_type, dims)}

      {/* Quick Mode & Direction Badges (clears puffy top cloud lobes without covering text) */}
      <div className={`absolute ${isThought ? '-top-7' : '-top-5'} right-0 flex items-center gap-1 z-30`}>
        {/* 1-Click Speech vs Thought Toggle */}
        <button
          onClick={onToggleType}
          title={`Click to switch between Speech and Thought cloud (Current: ${isThought ? 'Thought' : 'Speech'})`}
          className={`type-toggle-btn text-[10px] px-1.5 py-0.5 rounded-md font-bold transition shadow-md flex items-center gap-0.5 border cursor-pointer ${
            isThought
              ? 'bg-purple-950/90 border-purple-400 text-purple-300 hover:bg-purple-900'
              : 'bg-cyan-950/90 border-cyan-400 text-cyan-300 hover:bg-cyan-900'
          }`}
        >
          {isThought ? (
            <>
              <Cloud className="w-3 h-3 text-purple-300" />
              <span>Thought</span>
            </>
          ) : (
            <>
              <MessageSquare className="w-3 h-3 text-cyan-300" />
              <span>Speech</span>
            </>
          )}
        </button>

        {/* Direction cycle button */}
        <button
          onClick={onCycleTail}
          title={`Current Arrow: ${tailDirObj.name} (Click to cycle)`}
          className="arrow-control-btn bg-slate-950 border border-slate-700 hover:border-cyan-400 text-cyan-300 text-[10px] px-1.5 py-0.5 rounded-md font-bold transition shadow-md flex items-center gap-0.5 cursor-pointer"
        >
          <span>{tailDirObj.label}</span>
        </button>

        <div className="bg-slate-950/90 border border-slate-700 text-[9px] px-1.5 py-0.5 rounded-md font-mono text-cyan-300 font-bold">
          {pos.font_size || 56}px
        </div>
      </div>
    </div>
  );
};

export const BubbleEditorModal: React.FC<BubbleEditorModalProps> = ({
  scene,
  characters,
  isOpen,
  initialTurnIndex = 0,
  onClose,
  onSave
}) => {
  const containerRef = useRef<HTMLDivElement>(null);
  // Key positions state by bubbleIndex, while keeping (x_pct, y_pct, tail_dir, font_size) synced per character speakerSlot
  const [positions, setPositions] = useState<{ [bubbleIndex: number]: BubblePosState }>({});
  const [bubbleDimsMap, setBubbleDimsMap] = useState<{ [bIdx: number]: { w: number; h: number } }>({});
  const [draggingIndex, setDraggingIndex] = useState<number | null>(null);
  const [dragOffset, setDragOffset] = useState<{ x: number; y: number }>({ x: 0, y: 0 });
  const [activeTurnIndex, setActiveTurnIndex] = useState<number>(initialTurnIndex);
  const [isSaving, setIsSaving] = useState(false);

  // Parse dialogue lines into individual bubbles (exclude NARRATOR voiceover lines which use bottom subtitles)
  const lines = scene.dialogue
    .split('\n')
    .map(l => l.trim())
    .filter(l => l && !/^(?:NARRATOR|NARRATION|VOICEOVER)\s*[:\-]/i.test(l) && !/\[(?:narration|narrator|voiceover)\]/i.test(l));
  const parsedBubbles: ParsedBubble[] = lines.map((l, idx) => {
    let speakerSlot = idx;
    // Safely heal missing opening '[' brackets and comma-separated [expr1, expr2] tags
    const safeLine = repairMissingTagBrackets(l);
    let rawContent = safeLine;

    const slotMatch = safeLine.match(/^S(\d+)(?:\s*[\(\[][^:\)\]]+[\)\]])?\s*[:\-]\s*(.*)$/);
    if (slotMatch) {
      speakerSlot = parseInt(slotMatch[1], 10);
      rawContent = slotMatch[2].trim();
    } else {
      const altMatch = safeLine.match(/^S(\d+)\s+(.*)$/);
      if (altMatch) {
        speakerSlot = parseInt(altMatch[1], 10);
        rawContent = altMatch[2].trim();
      }
    }

    // Check if character name is present at start of line or content
    for (const c of characters) {
      const nameRegex = new RegExp(`^(?:@)?${c.name}\\s*[:\\-]\\s*(.*)$`, 'i');
      const m1 = l.match(nameRegex);
      const m2 = rawContent.match(nameRegex);
      if (m1) {
        speakerSlot = c.speaker_slot;
        rawContent = m1[1].trim();
        break;
      } else if (m2) {
        speakerSlot = c.speaker_slot;
        rawContent = m2[1].trim();
        break;
      }
    }

    const char = characters.find(c => c.speaker_slot === speakerSlot);
    const charName = char ? char.name : `Speaker S${speakerSlot}`;

    // Auto-detect if dialogue line denotes thought or internal monologue
    const isThoughtDefault = /\[(thought|thinking|thinks|internal|inner voice|inner thought)\]|\((thought|thinking|thinks|internal|inner voice|inner thought)\)/i.test(l);

    const palettes = [
      { border: 'border-black', stroke: '#000000', bg: 'bg-white', text: 'text-cyan-300' },
      { border: 'border-black', stroke: '#000000', bg: 'bg-white', text: 'text-amber-300' },
      { border: 'border-black', stroke: '#000000', bg: 'bg-white', text: 'text-purple-300' },
      { border: 'border-black', stroke: '#000000', bg: 'bg-white', text: 'text-emerald-300' }
    ];
    const palette = palettes[speakerSlot % palettes.length];

    return {
      bubbleIndex: idx,
      speakerSlot,
      text: cleanText(rawContent) || (isThoughtDefault ? '(thinking...)' : ''),
      charName,
      isThoughtDefault,
      colorBorder: palette.border,
      colorStroke: palette.stroke,
      colorBg: palette.bg,
      colorText: palette.text
    };
  });

  // Initialize positions sharing one anchor location per character speakerSlot while keeping per-turn speech/thought types
  useEffect(() => {
    if (!isOpen) return;

    setActiveTurnIndex(Math.max(0, Math.min(Math.max(0, parsedBubbles.length - 1), initialTurnIndex)));

    const orderedSlots: number[] = [];
    parsedBubbles.forEach((b) => {
      if (!orderedSlots.includes(b.speakerSlot)) {
        orderedSlots.push(b.speakerSlot);
      }
    });

    const hasSaved = Boolean(scene.bubble_positions && scene.bubble_positions.length > 0);
    const slotAnchorMap: { [slot: number]: { x_pct: number; y_pct: number; tail_dir: string; font_size: number } } = {};

    orderedSlots.forEach((slotVal, rankIdx) => {
      let savedSlotEntry: any = null;
      if (hasSaved) {
        savedSlotEntry = scene.bubble_positions!.find(
          (p: any) => p.speaker_slot === slotVal || p.slot === slotVal
        );
      }

      if (savedSlotEntry && typeof savedSlotEntry.x_pct === 'number' && typeof savedSlotEntry.y_pct === 'number') {
        slotAnchorMap[slotVal] = {
          x_pct: savedSlotEntry.x_pct,
          y_pct: savedSlotEntry.y_pct,
          tail_dir: savedSlotEntry.tail_dir || (savedSlotEntry.x_pct > 0.4 ? 'bottom-right' : 'bottom-left'),
          font_size: savedSlotEntry.font_size || 56,
        };
      } else if (orderedSlots.length <= 1) {
        slotAnchorMap[slotVal] = { x_pct: 0.14, y_pct: 0.08, tail_dir: 'bottom-center', font_size: 56 };
      } else if (orderedSlots.length === 2) {
        if (rankIdx === 0) {
          slotAnchorMap[slotVal] = { x_pct: 0.42, y_pct: 0.07, tail_dir: 'bottom-right', font_size: 56 };
        } else {
          slotAnchorMap[slotVal] = { x_pct: 0.06, y_pct: 0.36, tail_dir: 'bottom-left', font_size: 56 };
        }
      } else {
        const isLeft = rankIdx % 2 === 1;
        const step = 0.50 / Math.max(1, orderedSlots.length);
        slotAnchorMap[slotVal] = {
          x_pct: isLeft ? 0.06 : 0.44,
          y_pct: 0.06 + rankIdx * step,
          tail_dir: isLeft ? 'bottom-left' : 'bottom-right',
          font_size: 56,
        };
      }
    });

    const initial: { [bubbleIndex: number]: BubblePosState } = {};
    parsedBubbles.forEach((b, idx) => {
      let savedTurn: any = null;
      if (hasSaved) {
        savedTurn = scene.bubble_positions!.find((p: any) => p.bubble_idx === b.bubbleIndex);
        if (!savedTurn && scene.bubble_positions!.length === parsedBubbles.length && scene.bubble_positions![idx]) {
          savedTurn = scene.bubble_positions![idx];
        }
      }
      const anchor = slotAnchorMap[b.speakerSlot] || {
        x_pct: 0.14,
        y_pct: 0.08,
        tail_dir: 'bottom-center',
        font_size: 56,
      };
      const bType: 'speech' | 'thought' =
        savedTurn && savedTurn.bubble_type
          ? savedTurn.bubble_type
          : b.isThoughtDefault
          ? 'thought'
          : 'speech';

      initial[b.bubbleIndex] = {
        x_pct: anchor.x_pct,
        y_pct: anchor.y_pct,
        tail_dir: anchor.tail_dir,
        bubble_type: bType,
        font_size: anchor.font_size,
      };
    });

    setPositions(initial);
  }, [isOpen, scene, initialTurnIndex]);

  if (!isOpen) return null;

  const safeActiveTurn = Math.max(0, Math.min(Math.max(0, parsedBubbles.length - 1), activeTurnIndex));
  const activeBubble = parsedBubbles[safeActiveTurn];
  const uniqueCharSlots = Array.from(new Set(parsedBubbles.map((b) => b.speakerSlot)));
  const charTimings = (scene.audio_turn_timings || []).filter((t) => t.bubble_type !== 'narration');

  // Drag Handlers: unconstrained across the entire 9:16 portrait canvas
  const handlePointerDown = (bubbleIndex: number, e: React.PointerEvent) => {
    // Only drag if not clicking direction cycle or type toggle buttons
    if (
      (e.target as HTMLElement).closest('.arrow-control-btn') ||
      (e.target as HTMLElement).closest('.type-toggle-btn')
    ) return;

    e.stopPropagation();
    (e.target as HTMLElement).setPointerCapture(e.pointerId);
    if (!containerRef.current) return;
    const rect = containerRef.current.getBoundingClientRect();
    const curPos = positions[bubbleIndex] || { x_pct: 0.1, y_pct: 0.1, tail_dir: 'bottom-left', bubble_type: 'speech', font_size: 56 };
    const curPxX = curPos.x_pct * rect.width;
    const curPxY = curPos.y_pct * rect.height;

    setDraggingIndex(bubbleIndex);
    setDragOffset({
      x: e.clientX - rect.left - curPxX,
      y: e.clientY - rect.top - curPxY
    });
  };

  const handlePointerMove = (e: React.PointerEvent) => {
    if (draggingIndex === null || !containerRef.current) return;
    const rect = containerRef.current.getBoundingClientRect();
    const targetX = e.clientX - rect.left - dragOffset.x;
    const targetY = e.clientY - rect.top - dragOffset.y;

    // Use actual measured bubble dimensions to strictly keep the bubble inside the canvas
    const bDims = bubbleDimsMap[draggingIndex] || { w: 160, h: 50 };
    const maxX = Math.max(0.01, (rect.width - bDims.w - 2) / rect.width);
    const maxY = Math.max(0.01, (rect.height - bDims.h - 2) / rect.height);

    const x_pct = Math.max(0.01, Math.min(maxX, targetX / rect.width));
    const y_pct = Math.max(0.01, Math.min(maxY, targetY / rect.height));
    const targetSpeakerSlot = parsedBubbles[draggingIndex]?.speakerSlot;

    // Share location across all sequential turns belonging to this character
    setPositions(prev => {
      const next = { ...prev };
      parsedBubbles.forEach((b) => {
        if (b.speakerSlot === targetSpeakerSlot || b.bubbleIndex === draggingIndex) {
          next[b.bubbleIndex] = {
            ...(prev[b.bubbleIndex] || { x_pct, y_pct, tail_dir: 'bottom-left', bubble_type: b.isThoughtDefault ? 'thought' : 'speech', font_size: 56 }),
            x_pct,
            y_pct,
          };
        }
      });
      return next;
    });
  };

  const handlePointerUp = (e: React.PointerEvent) => {
    if (draggingIndex !== null) {
      try {
        (e.target as HTMLElement).releasePointerCapture(e.pointerId);
      } catch (_) {}
      setDraggingIndex(null);
    }
  };

  const handleDimsChange = useCallback((bIdx: number, d: { w: number; h: number }) => {
    setBubbleDimsMap(prev => {
      const cur = prev[bIdx];
      if (cur && cur.w === d.w && cur.h === d.h) return prev;
      return { ...prev, [bIdx]: d };
    });
  }, []);

  const handleTailDirChange = (bIdx: number, newDir: string) => {
    const targetSlot = parsedBubbles[bIdx]?.speakerSlot;
    setPositions(prev => {
      const next = { ...prev };
      parsedBubbles.forEach((b) => {
        if (b.speakerSlot === targetSlot || b.bubbleIndex === bIdx) {
          next[b.bubbleIndex] = {
            ...(prev[b.bubbleIndex] || { x_pct: 0.1, y_pct: 0.1, tail_dir: 'bottom-left', bubble_type: b.isThoughtDefault ? 'thought' : 'speech', font_size: 56 }),
            tail_dir: newDir,
          };
        }
      });
      return next;
    });
  };

  const handleBubbleTypeToggle = (bIdx: number) => {
    const cur = positions[bIdx]?.bubble_type || 'speech';
    const nextType: 'speech' | 'thought' = cur === 'speech' ? 'thought' : 'speech';
    setPositions(prev => ({
      ...prev,
      [bIdx]: {
        ...(prev[bIdx] || { x_pct: 0.1, y_pct: 0.1, tail_dir: 'bottom-left', bubble_type: 'speech', font_size: 56 }),
        bubble_type: nextType
      }
    }));
  };

  const handleBubbleTypeSet = (bIdx: number, newType: 'speech' | 'thought') => {
    setPositions(prev => ({
      ...prev,
      [bIdx]: {
        ...(prev[bIdx] || { x_pct: 0.1, y_pct: 0.1, tail_dir: 'bottom-left', bubble_type: 'speech', font_size: 56 }),
        bubble_type: newType
      }
    }));
  };

  const handleCycleTailDir = (bIdx: number) => {
    const curDir = positions[bIdx]?.tail_dir || 'bottom-left';
    const idx = TAIL_DIRECTIONS.findIndex(d => d.dir === curDir);
    const nextIdx = (idx + 1) % TAIL_DIRECTIONS.length;
    handleTailDirChange(bIdx, TAIL_DIRECTIONS[nextIdx].dir);
  };

  const handleFontSizeChange = (bIdx: number, newSize: number) => {
    const clamped = Math.max(36, Math.min(84, newSize));
    const targetSlot = parsedBubbles[bIdx]?.speakerSlot;
    setPositions(prev => {
      const next = { ...prev };
      parsedBubbles.forEach((b) => {
        if (b.speakerSlot === targetSlot || b.bubbleIndex === bIdx) {
          next[b.bubbleIndex] = {
            ...(prev[b.bubbleIndex] || { x_pct: 0.1, y_pct: 0.1, tail_dir: 'bottom-left', bubble_type: b.isThoughtDefault ? 'thought' : 'speech', font_size: 56 }),
            font_size: clamped,
          };
        }
      });
      return next;
    });
  };

  const handleGlobalFontSize = (size: number) => {
    setPositions(prev => {
      const next: { [bIdx: number]: BubblePosState } = {};
      Object.entries(prev).forEach(([bIdxStr, pos]) => {
        next[parseInt(bIdxStr, 10)] = {
          ...pos,
          font_size: size
        };
      });
      return next;
    });
  };

  const handleSwap = () => {
    if (uniqueCharSlots.length < 2) return;
    const s0 = uniqueCharSlots[0];
    const s1 = uniqueCharSlots[1];
    const b0 = parsedBubbles.find((b) => b.speakerSlot === s0);
    const b1 = parsedBubbles.find((b) => b.speakerSlot === s1);
    if (!b0 || !b1) return;

    const pos0 = positions[b0.bubbleIndex] || { x_pct: 0.42, y_pct: 0.07, tail_dir: 'bottom-right', bubble_type: 'speech', font_size: 56 };
    const pos1 = positions[b1.bubbleIndex] || { x_pct: 0.06, y_pct: 0.36, tail_dir: 'bottom-left', bubble_type: 'speech', font_size: 56 };

    setPositions(prev => {
      const next = { ...prev };
      parsedBubbles.forEach((b) => {
        if (b.speakerSlot === s0) {
          next[b.bubbleIndex] = { ...prev[b.bubbleIndex], x_pct: pos1.x_pct, y_pct: pos1.y_pct, tail_dir: pos1.tail_dir };
        } else if (b.speakerSlot === s1) {
          next[b.bubbleIndex] = { ...prev[b.bubbleIndex], x_pct: pos0.x_pct, y_pct: pos0.y_pct, tail_dir: pos0.tail_dir };
        }
      });
      return next;
    });
  };

  const handleResetDefaults = () => {
    const slotAnchorMap: { [slot: number]: { x_pct: number; y_pct: number; tail_dir: string } } = {};
    uniqueCharSlots.forEach((slotVal, rankIdx) => {
      if (uniqueCharSlots.length <= 1) {
        slotAnchorMap[slotVal] = { x_pct: 0.14, y_pct: 0.08, tail_dir: 'bottom-center' };
      } else if (uniqueCharSlots.length === 2) {
        slotAnchorMap[slotVal] =
          rankIdx === 0
            ? { x_pct: 0.42, y_pct: 0.07, tail_dir: 'bottom-right' }
            : { x_pct: 0.06, y_pct: 0.36, tail_dir: 'bottom-left' };
      } else {
        const isLeft = rankIdx % 2 === 1;
        const step = 0.50 / Math.max(1, uniqueCharSlots.length);
        slotAnchorMap[slotVal] = {
          x_pct: isLeft ? 0.06 : 0.44,
          y_pct: 0.06 + rankIdx * step,
          tail_dir: isLeft ? 'bottom-left' : 'bottom-right',
        };
      }
    });

    const initial: { [bIdx: number]: BubblePosState } = {};
    parsedBubbles.forEach((b) => {
      const anchor = slotAnchorMap[b.speakerSlot] || { x_pct: 0.14, y_pct: 0.08, tail_dir: 'bottom-center' };
      const bType: 'speech' | 'thought' = positions[b.bubbleIndex]?.bubble_type || (b.isThoughtDefault ? 'thought' : 'speech');
      initial[b.bubbleIndex] = {
        x_pct: anchor.x_pct,
        y_pct: anchor.y_pct,
        tail_dir: anchor.tail_dir,
        bubble_type: bType,
        font_size: 56,
      };
    });
    setPositions(initial);
  };

  const handleSavePositions = async () => {
    try {
      setIsSaving(true);
      const posArray = parsedBubbles.map((b) => {
        const coords = positions[b.bubbleIndex] || {
          x_pct: 0.1,
          y_pct: 0.1,
          tail_dir: 'bottom-left',
          bubble_type: b.isThoughtDefault ? 'thought' : 'speech',
          font_size: 56
        };
        // Only attach measured DOM dimensions for turns rendered in the interactive canvas; other turns auto-size cleanly at the same anchor
        const measuredDims = bubbleDimsMap[b.bubbleIndex];
        return {
          bubble_idx: b.bubbleIndex,
          slot: b.speakerSlot,
          speaker_slot: b.speakerSlot,
          x_pct: coords.x_pct,
          y_pct: coords.y_pct,
          ...(measuredDims ? { w_pct: measuredDims.w / 324, h_pct: measuredDims.h / 576 } : {}),
          tail_dir: coords.tail_dir,
          bubble_type: coords.bubble_type,
          font_size: coords.font_size || 56
        };
      });
      await onSave(posArray, safeActiveTurn);
      onClose();
    } catch (err) {
      console.error('Failed to save positions:', err);
    } finally {
      setIsSaving(false);
    }
  };

  // Renders clear, bold comic speech tails (matching BubbleRenderer polygons 1:1) or thought trail circles
  const renderTail = (
    dir: string,
    _borderClass: string,
    bubbleType: 'speech' | 'thought',
    dims: { w: number; h: number }
  ) => {
    const scale = 324 / 1080;
    if (bubbleType === 'speech') {
      const wrapCls = 'absolute pointer-events-none z-20 overflow-visible';
      switch (dir) {
        case 'bottom-left':
          return (
            <svg width="24" height="24" viewBox="0 0 24 24" className={`${wrapCls} -bottom-[22px] left-3`}>
              <polygon points="4,0 20,0 1,23" fill="#ffffff" />
              <polyline points="5,2 1,23 19,2" fill="none" stroke="#000000" strokeWidth="1.5" strokeLinejoin="round" />
            </svg>
          );
        case 'bottom-right':
          return (
            <svg width="24" height="24" viewBox="0 0 24 24" className={`${wrapCls} -bottom-[22px] right-3`}>
              <polygon points="4,0 20,0 23,23" fill="#ffffff" />
              <polyline points="5,2 23,23 19,2" fill="none" stroke="#000000" strokeWidth="1.5" strokeLinejoin="round" />
            </svg>
          );
        case 'bottom-center':
          return (
            <svg width="24" height="24" viewBox="0 0 24 24" className={`${wrapCls} -bottom-[22px] left-1/2 -translate-x-1/2`}>
              <polygon points="4,0 20,0 9,23" fill="#ffffff" />
              <polyline points="5,2 9,23 19,2" fill="none" stroke="#000000" strokeWidth="1.5" strokeLinejoin="round" />
            </svg>
          );
        case 'top-left':
          return (
            <svg width="24" height="24" viewBox="0 0 24 24" className={`${wrapCls} -top-[22px] left-3`}>
              <polygon points="4,24 20,24 1,1" fill="#ffffff" />
              <polyline points="5,22 1,1 19,22" fill="none" stroke="#000000" strokeWidth="1.5" strokeLinejoin="round" />
            </svg>
          );
        case 'top-right':
          return (
            <svg width="24" height="24" viewBox="0 0 24 24" className={`${wrapCls} -top-[22px] right-3`}>
              <polygon points="4,24 20,24 23,1" fill="#ffffff" />
              <polyline points="5,22 23,1 19,22" fill="none" stroke="#000000" strokeWidth="1.5" strokeLinejoin="round" />
            </svg>
          );
        case 'top-center':
          return (
            <svg width="24" height="24" viewBox="0 0 24 24" className={`${wrapCls} -top-[22px] left-1/2 -translate-x-1/2`}>
              <polygon points="4,24 20,24 9,1" fill="#ffffff" />
              <polyline points="5,22 9,1 19,22" fill="none" stroke="#000000" strokeWidth="1.5" strokeLinejoin="round" />
            </svg>
          );
        case 'left':
          return (
            <svg width="24" height="24" viewBox="0 0 24 24" className={`${wrapCls} top-1/2 -translate-y-1/2 -left-[22px]`}>
              <polygon points="24,4 24,20 1,15" fill="#ffffff" />
              <polyline points="22,5 1,15 22,19" fill="none" stroke="#000000" strokeWidth="1.5" strokeLinejoin="round" />
            </svg>
          );
        case 'right':
          return (
            <svg width="24" height="24" viewBox="0 0 24 24" className={`${wrapCls} top-1/2 -translate-y-1/2 -right-[22px]`}>
              <polygon points="0,4 0,20 23,15" fill="#ffffff" />
              <polyline points="2,5 23,15 2,19" fill="none" stroke="#000000" strokeWidth="1.5" strokeLinejoin="round" />
            </svg>
          );
        default:
          return (
            <svg width="24" height="24" viewBox="0 0 24 24" className={`${wrapCls} -bottom-[22px] right-3`}>
              <polygon points="4,0 20,0 23,23" fill="#ffffff" />
              <polyline points="5,2 23,23 19,2" fill="none" stroke="#000000" strokeWidth="1.5" strokeLinejoin="round" />
            </svg>
          );
      }
    }

    // Thought Trail anchored cleanly outside the cloud puffs (matching BubbleRenderer.draw_thought_trail 1:1)
    const { rBase } = computeCloudPuffs(dims.w, dims.h, scale);
    const cm = rBase * 1.10;
    const anchorOff = Math.min(50 * scale, Math.max(24 * scale, (dims.w || 100) / 4));
    let tx = (dims.w || 100) / 2;
    let ty = (dims.h || 50) + cm;

    switch (dir) {
      case 'bottom-left':
        tx = anchorOff; ty = dims.h + cm; break;
      case 'bottom-right':
        tx = dims.w - anchorOff; ty = dims.h + cm; break;
      case 'bottom-center':
        tx = dims.w / 2; ty = dims.h + cm; break;
      case 'top-left':
        tx = anchorOff; ty = -cm; break;
      case 'top-right':
        tx = dims.w - anchorOff; ty = -cm; break;
      case 'top-center':
        tx = dims.w / 2; ty = -cm; break;
      case 'left':
        tx = -cm; ty = dims.h / 2; break;
      case 'right':
        tx = dims.w + cm; ty = dims.h / 2; break;
      default:
        tx = dims.w - anchorOff; ty = dims.h + cm; break;
    }

    const specs = [
      { r: 17 * scale, dist: 24 * scale },
      { r: 12 * scale, dist: 60 * scale },
      { r: 7 * scale, dist: 90 * scale },
    ];

    const circles = specs.map(({ r, dist }) => {
      let cx = tx;
      let cy = ty;
      if (dir === 'bottom-right') { cx = tx + dist * 0.45; cy = ty + dist; }
      else if (dir === 'bottom-left') { cx = tx - dist * 0.45; cy = ty + dist; }
      else if (dir === 'bottom-center') { cx = tx + dist * 0.12; cy = ty + dist; }
      else if (dir === 'top-right') { cx = tx + dist * 0.45; cy = ty - dist; }
      else if (dir === 'top-left') { cx = tx - dist * 0.45; cy = ty - dist; }
      else if (dir === 'top-center') { cx = tx + dist * 0.12; cy = ty - dist; }
      else if (dir === 'left') { cx = tx - dist; cy = ty + dist * 0.2; }
      else if (dir === 'right') { cx = tx + dist; cy = ty + dist * 0.2; }
      else { cx = tx + dist * 0.45; cy = ty + dist; }
      return { cx, cy, r };
    });

    return (
      <svg
        className="absolute inset-0 w-full h-full pointer-events-none z-20 overflow-visible"
        style={{ filter: 'drop-shadow(1px 2px 0px rgba(0,0,0,0.35))' }}
      >
        {circles.map((c, idx) => (
          <circle
            key={idx}
            cx={c.cx}
            cy={c.cy}
            r={c.r}
            fill="#ffffff"
            stroke="#000000"
            strokeWidth="1.5"
          />
        ))}
      </svg>
    );
  };

  const rawImageUrl = useMemo(() => {
    if (scene.raw_image_url) return api.getMediaUrl(scene.raw_image_url);
    if (!scene.image_url) return '';
    const cleanUrl = scene.image_url.replace(/_bubbles.*(\.\w+)$/, '$1');
    return `${api.getMediaUrl(cleanUrl)}`;
  }, [scene.image_url, scene.raw_image_url, scene.id]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/85 backdrop-blur-md animate-fade-in">
      <div className="bg-[#121826] border border-slate-800 rounded-3xl max-w-4xl w-full max-h-[94vh] flex flex-col overflow-hidden shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-800/80 bg-slate-900/40">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-cyan-500/10 border border-cyan-500/20 flex items-center justify-center text-cyan-400">
              <Move className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-sm font-bold text-white flex items-center gap-2">
                Speech & Thought Bubble Customizer
                <span className="text-[10px] px-2 py-0.5 rounded-full bg-cyan-500/10 text-cyan-400 border border-cyan-500/20 font-medium">
                  Scene {scene.scene_number}
                </span>
              </h3>
              <p className="text-xs text-slate-400">
                Sequential 1-by-1 preview: drag any turn to set that character&apos;s shared bubble spot across all their lines.
              </p>
            </div>
          </div>

          <button
            onClick={onClose}
            className="p-2 rounded-xl text-slate-400 hover:text-white hover:bg-slate-800/60 transition cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Modal Body */}
        <div className="flex-1 overflow-y-auto p-6 grid grid-cols-1 md:grid-cols-12 gap-6 items-center justify-center">
          {/* Interactive Canvas (9:16 Portrait) + Sequential Turn Stepper */}
          <div className="md:col-span-7 flex flex-col items-center gap-3">
            {parsedBubbles.length > 0 && (
              <div className="w-[324px] flex items-center justify-between bg-slate-900/90 border border-slate-800 rounded-xl px-3 py-1.5 text-xs">
                <button
                  type="button"
                  onClick={() => setActiveTurnIndex((v) => Math.max(0, v - 1))}
                  disabled={safeActiveTurn <= 0}
                  className="p-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-35 cursor-pointer"
                  title="Previous turn"
                >
                  <ChevronLeft className="w-4 h-4" />
                </button>
                <div className="text-center">
                  <div className="font-bold text-white flex items-center justify-center gap-1.5">
                    <span>Turn {safeActiveTurn + 1} / {parsedBubbles.length}</span>
                    {activeBubble && (
                      <span className={`text-[10px] font-mono ${activeBubble.colorText}`}>
                        · {activeBubble.charName}
                      </span>
                    )}
                  </div>
                  {activeBubble && (
                    <div className="text-[10px] text-slate-400">
                      Shared spot for {activeBubble.charName}
                      {charTimings[safeActiveTurn]
                        ? ` · ${charTimings[safeActiveTurn].start_sec.toFixed(1)}s–${charTimings[safeActiveTurn].end_sec.toFixed(1)}s`
                        : ''}
                    </div>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => setActiveTurnIndex((v) => Math.min(parsedBubbles.length - 1, v + 1))}
                  disabled={safeActiveTurn >= parsedBubbles.length - 1}
                  className="p-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-35 cursor-pointer"
                  title="Next turn"
                >
                  <ChevronRight className="w-4 h-4" />
                </button>
              </div>
            )}

            <div
              ref={containerRef}
              onPointerMove={handlePointerMove}
              onPointerUp={handlePointerUp}
              className="relative w-[324px] h-[576px] rounded-2xl overflow-hidden bg-slate-950 border-2 border-slate-700 shadow-2xl select-none touch-none"
            >
              {rawImageUrl && (
                <img
                  src={rawImageUrl}
                  alt="Scene preview"
                  className="w-full h-full object-cover pointer-events-none"
                />
              )}

              {/* Active Sequential Turn Bubble (1 bubble on canvas at a time) */}
              {activeBubble && (() => {
                const b = activeBubble;
                const pos = positions[b.bubbleIndex] || {
                  x_pct: 0.14,
                  y_pct: 0.08,
                  tail_dir: 'bottom-center',
                  bubble_type: b.isThoughtDefault ? 'thought' : 'speech',
                  font_size: 56
                };
                const isDragging = draggingIndex === b.bubbleIndex;
                const tailDirObj = TAIL_DIRECTIONS.find(d => d.dir === pos.tail_dir) || TAIL_DIRECTIONS[0];

                return (
                  <CanvasBubbleItem
                    key={b.bubbleIndex}
                    bubble={b}
                    pos={pos}
                    isDragging={isDragging}
                    onPointerDown={(e) => handlePointerDown(b.bubbleIndex, e)}
                    onToggleType={() => handleBubbleTypeToggle(b.bubbleIndex)}
                    onCycleTail={() => handleCycleTailDir(b.bubbleIndex)}
                    onDimsChange={(d) => handleDimsChange(b.bubbleIndex, d)}
                    tailDirObj={tailDirObj}
                    renderTail={renderTail}
                  />
                );
              })()}
            </div>
          </div>

          {/* Controls & Arrow Customizers */}
          <div className="md:col-span-5 space-y-4">
            <div className="bg-slate-900/60 border border-slate-800 rounded-2xl p-4 space-y-3">
              <span className="text-xs font-bold text-slate-200 block uppercase tracking-wider">
                Quick Placement Actions
              </span>

              {uniqueCharSlots.length >= 2 && (() => {
                const n0 = characters.find(c => c.speaker_slot === uniqueCharSlots[0])?.name || `S${uniqueCharSlots[0]}`;
                const n1 = characters.find(c => c.speaker_slot === uniqueCharSlots[1])?.name || `S${uniqueCharSlots[1]}`;
                return (
                  <button
                    onClick={handleSwap}
                    className="w-full flex items-center justify-center gap-2 py-2.5 px-4 rounded-xl bg-cyan-500/15 hover:bg-cyan-500/25 border border-cyan-500/40 text-cyan-300 font-semibold text-xs transition shadow-sm cursor-pointer"
                  >
                    <ArrowLeftRight className="w-4 h-4 text-cyan-400" />
                    <span>Swap Character Spots ({n0} ⇄ {n1})</span>
                  </button>
                );
              })()}

              <button
                onClick={handleResetDefaults}
                className="w-full flex items-center justify-center gap-2 py-2 px-4 rounded-xl bg-slate-800 hover:bg-slate-750 text-slate-300 text-xs font-semibold transition cursor-pointer"
              >
                <RotateCcw className="w-4 h-4 text-slate-400" />
                <span>Reset to Recommended Positions</span>
              </button>
            </div>

            {/* Dialogue Font Size Controller */}
            <div className="bg-slate-900/60 border border-slate-800 rounded-2xl p-4 space-y-2.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-slate-200 flex items-center gap-1.5 uppercase tracking-wider">
                  <Type className="w-3.5 h-3.5 text-cyan-400" />
                  Apply Font Size to All
                </span>
                <span className="text-xs text-cyan-300 font-mono font-bold bg-cyan-950/80 px-2 py-0.5 rounded border border-cyan-500/30">
                  {positions[0]?.font_size || 56}px
                </span>
              </div>
              <p className="text-[11px] text-slate-400">
                Bubbles auto-resize immediately to tightly wrap your chosen font size.
              </p>

              <div className="grid grid-cols-2 gap-1.5 pt-1">
                {FONT_SIZE_PRESETS.map((p) => {
                  const active = (positions[0]?.font_size || 56) === p.size;
                  return (
                    <button
                      key={p.size}
                      type="button"
                      onClick={() => handleGlobalFontSize(p.size)}
                      className={`px-2.5 py-1.5 rounded-xl text-xs font-semibold transition border flex items-center justify-between cursor-pointer ${
                        active
                          ? 'bg-cyan-500/20 text-cyan-300 border-cyan-500/50 shadow-xs'
                          : 'bg-slate-800/80 text-slate-300 hover:text-white hover:bg-slate-700 border-slate-700/80'
                      }`}
                    >
                      <span>{p.label.split(' ')[0]}</span>
                      <span className="text-[10px] font-mono opacity-80">{p.size}px</span>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Per-Bubble Customizers (Independent per bubble line) */}
            <div className="space-y-3 max-h-[380px] overflow-y-auto pr-1">
              <span className="text-xs font-bold text-slate-300 flex items-center gap-1.5">
                <Navigation className="w-3.5 h-3.5 text-cyan-400" />
                Sequential Turns ({parsedBubbles.length}) — Click to Preview
              </span>

              {parsedBubbles.map((b) => {
                const curPos = positions[b.bubbleIndex] || {
                  x_pct: 0.14,
                  y_pct: 0.08,
                  tail_dir: 'bottom-center',
                  bubble_type: b.isThoughtDefault ? 'thought' : 'speech',
                  font_size: 56
                };
                const curDir = curPos.tail_dir;
                const isThought = curPos.bubble_type === 'thought';
                const isTurnActive = b.bubbleIndex === safeActiveTurn;

                return (
                  <div
                    key={b.bubbleIndex}
                    onClick={() => setActiveTurnIndex(b.bubbleIndex)}
                    className={`p-3.5 rounded-xl border space-y-2.5 cursor-pointer transition ${
                      isTurnActive
                        ? 'bg-slate-900 border-cyan-500/60 ring-1 ring-cyan-500/25'
                        : 'bg-slate-900/60 border-slate-800 hover:border-slate-700'
                    }`}
                  >
                    <div className="flex items-center justify-between text-xs">
                      <span className={`font-bold ${b.colorText}`}>
                        Turn #{b.bubbleIndex + 1} · {b.charName} (S{b.speakerSlot})
                      </span>
                      <span className="text-[10px] text-slate-400 font-mono">
                        {TAIL_DIRECTIONS.find(d => d.dir === curDir)?.name}
                      </span>
                    </div>

                    <p className="text-[11px] text-slate-300 italic line-clamp-1">
                      "{b.text}"
                    </p>

                    {/* Mode Selector: Speech vs Thought */}
                    <div className="grid grid-cols-2 gap-1.5 p-1 bg-slate-950/80 rounded-xl border border-slate-800">
                      <button
                        type="button"
                        onClick={() => handleBubbleTypeSet(b.bubbleIndex, 'speech')}
                        className={`flex items-center justify-center gap-1.5 py-1.5 px-2 rounded-lg text-xs font-medium transition cursor-pointer ${
                          !isThought
                            ? 'bg-cyan-500/20 text-cyan-300 border border-cyan-500/40 shadow-sm'
                            : 'text-slate-400 hover:text-slate-200'
                        }`}
                      >
                        <MessageSquare className="w-3.5 h-3.5 text-cyan-400" />
                        <span>💬 Speech</span>
                      </button>

                      <button
                        type="button"
                        onClick={() => handleBubbleTypeSet(b.bubbleIndex, 'thought')}
                        className={`flex items-center justify-center gap-1.5 py-1.5 px-2 rounded-lg text-xs font-medium transition cursor-pointer ${
                          isThought
                            ? 'bg-purple-500/25 text-purple-300 border border-purple-500/40 shadow-sm'
                            : 'text-slate-400 hover:text-slate-200'
                        }`}
                      >
                        <Cloud className="w-3.5 h-3.5 text-purple-300" />
                        <span>💭 Thought Cloud</span>
                      </button>
                    </div>

                    {/* Direction Buttons Grid */}
                    <div className="flex items-center gap-1 pt-1 flex-wrap">
                      {TAIL_DIRECTIONS.map((opt) => (
                        <button
                          key={opt.dir}
                          onClick={() => handleTailDirChange(b.bubbleIndex, opt.dir)}
                          title={`Point ${isThought ? 'thought trail' : 'arrow'} ${opt.name} towards ${b.charName}`}
                          className={`w-7 h-7 rounded-lg flex items-center justify-center text-xs font-bold transition cursor-pointer ${
                            curDir === opt.dir
                              ? isThought
                                ? 'bg-purple-400 text-black font-extrabold shadow-md shadow-purple-400/25 scale-105'
                                : 'bg-cyan-400 text-black font-extrabold shadow-md shadow-cyan-400/25 scale-105'
                              : 'bg-slate-800 border border-slate-700/80 text-slate-300 hover:bg-slate-700 hover:text-white'
                          }`}
                        >
                          {opt.label}
                        </button>
                      ))}
                    </div>

                    {/* Per-Bubble Font Size Stepper */}
                    <div className="flex items-center justify-between pt-2 border-t border-slate-800/80">
                      <span className="text-[11px] text-slate-400 flex items-center gap-1 font-medium">
                        <Type className="w-3 h-3 text-cyan-400" />
                        Bubble Font Size:
                      </span>
                      <div className="flex items-center gap-1 bg-slate-950 p-0.5 rounded-lg border border-slate-800">
                        <button
                          type="button"
                          onClick={() => handleFontSizeChange(b.bubbleIndex, (curPos.font_size || 56) - 4)}
                          disabled={(curPos.font_size || 56) <= 36}
                          className="w-6 h-6 rounded flex items-center justify-center text-xs font-bold text-slate-300 hover:bg-slate-800 hover:text-white disabled:opacity-30 cursor-pointer"
                        >
                          -
                        </button>
                        <span className="text-xs font-mono font-bold text-cyan-300 px-2 min-w-[42px] text-center">
                          {curPos.font_size || 56}px
                        </span>
                        <button
                          type="button"
                          onClick={() => handleFontSizeChange(b.bubbleIndex, (curPos.font_size || 56) + 4)}
                          disabled={(curPos.font_size || 56) >= 84}
                          className="w-6 h-6 rounded flex items-center justify-center text-xs font-bold text-slate-300 hover:bg-slate-800 hover:text-white disabled:opacity-30 cursor-pointer"
                        >
                          +
                        </button>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>

            <div className="p-3 rounded-xl bg-slate-900/40 border border-slate-800/80 text-[11px] text-slate-400 flex items-start gap-2 leading-relaxed">
              <HelpCircle className="w-4 h-4 text-cyan-400 shrink-0 mt-0.5" />
              <span>
                <strong>💬 Speech</strong> displays a rounded box with a directional pointer arrow. <strong>💭 Thought Cloud</strong> renders a multi-lobed puffy scalloped comic cloud with trailing circles. Drag any bubble anywhere on the canvas.
              </span>
            </div>
          </div>
        </div>

        {/* Modal Footer */}
        <div className="flex items-center justify-end gap-3 px-6 py-4 border-t border-slate-800 bg-slate-900/40">
          <button
            onClick={onClose}
            className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-300 hover:text-white hover:bg-slate-800 transition cursor-pointer"
          >
            Cancel
          </button>

          <button
            onClick={handleSavePositions}
            disabled={isSaving}
            className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-black font-bold text-xs shadow-lg shadow-cyan-500/20 transition disabled:opacity-50 cursor-pointer"
          >
            <Check className="w-4 h-4" />
            <span>{isSaving ? 'Burning Bubbles...' : 'Apply & Burn Positions'}</span>
          </button>
        </div>
      </div>
    </div>
  );
};
