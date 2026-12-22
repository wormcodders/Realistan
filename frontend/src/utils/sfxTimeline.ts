import { Character, Scene, SfxPlacementMode, SfxTimingConfig } from '../types';

export interface ParsedSceneTurn {
  turn_index: number;
  slot: number;
  speakerName: string;
  bubble_type: 'speech' | 'thought' | 'narration';
  cleanText: string;
  start_sec: number;
  end_sec: number;
}

export interface TimelineBlock {
  kind: 'turn' | 'sfx' | 'gap';
  label: string;
  startSec: number;
  endSec: number;
  turnIndex?: number;
  slot?: number;
}

export function cleanDialogueDisplayText(raw: string): string {
  return (raw || '')
    .replace(/\[[^\]]*\]/g, ' ')
    .replace(/<\/?[^>]+>/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

export function getNormalizedSfxTiming(config?: SfxTimingConfig | null): Required<SfxTimingConfig> {
  const mode: SfxPlacementMode = config?.mode || 'before';
  const defaultGap = mode === 'between' ? 1.0 : 1.5;
  return {
    mode,
    after_turn_index: Math.max(0, Number(config?.after_turn_index ?? 0)),
    offset_sec: Math.max(0, Number(config?.offset_sec ?? 0)),
    insert_pause: config?.insert_pause !== undefined ? Boolean(config.insert_pause) : mode !== 'at_time',
    gap_sec: config?.gap_sec !== undefined ? Math.max(0, Number(config.gap_sec)) : defaultGap,
    volume: config?.volume !== undefined ? Math.max(0.05, Math.min(2.0, Number(config.volume))) : 0.85,
  };
}

export function resolveSceneTurns(scene: Scene, characters: Character[]): ParsedSceneTurn[] {
  const charBySlot = new Map<number, Character>();
  for (const ch of characters || []) {
    charBySlot.set(ch.speaker_slot, ch);
  }

  const labelForSlot = (slot: number, bubbleType: string): string => {
    if (bubbleType === 'narration' || slot === -1) return 'Narrator';
    return charBySlot.get(slot)?.name || `Speaker S${slot}`;
  };

  if (scene.audio_turn_timings && scene.audio_turn_timings.length > 0) {
    return [...scene.audio_turn_timings]
      .sort((a, b) => a.start_sec - b.start_sec)
      .map((t, idx) => ({
        turn_index: idx,
        slot: t.slot,
        speakerName: labelForSlot(t.slot, t.bubble_type),
        bubble_type: t.bubble_type,
        cleanText: cleanDialogueDisplayText(t.text),
        start_sec: t.start_sec,
        end_sec: t.end_sec,
      }));
  }

  const lines = (scene.dialogue || '')
    .split('\n')
    .map(l => l.trim())
    .filter(Boolean);
  if (lines.length === 0) return [];

  const totalDur = Math.max(2.0, Number(scene.audio_duration || lines.length * 2.5));
  const interGap = lines.length > 1 ? 0.25 : 0.0;
  const usable = Math.max(0.25 * lines.length, totalDur - interGap * Math.max(0, lines.length - 1));
  const parsed = lines.map((line, idx) => {
    const narrM = line.match(/^(?:NARRATOR|NARRATION|VOICEOVER)\s*[:\-]\s*(.*)$/i);
    if (narrM) {
      return {
        idx,
        slot: -1,
        bubble_type: 'narration' as const,
        cleanText: cleanDialogueDisplayText(narrM[1]),
      };
    }
    const slotM = line.match(/^S(\d+)\s*:\s*(.*)$/i);
    const slot = slotM ? parseInt(slotM[1], 10) : 0;
    const rawBody = slotM ? slotM[2] : line;
    const bubble_type = /\[thought\]/i.test(line) ? ('thought' as const) : ('speech' as const);
    return {
      idx,
      slot,
      bubble_type,
      cleanText: cleanDialogueDisplayText(rawBody),
    };
  });

  const weights = parsed.map(p => Math.max(3, p.cleanText.length));
  const sumW = weights.reduce((acc, w) => acc + w, 0) || 1;
  let cursor = 0;
  return parsed.map((p, i) => {
    const dur = usable * (weights[i] / sumW);
    const start_sec = Number(cursor.toFixed(2));
    const end_sec = Number((cursor + dur).toFixed(2));
    cursor += dur + interGap;
    return {
      turn_index: i,
      slot: p.slot,
      speakerName: labelForSlot(p.slot, p.bubble_type),
      bubble_type: p.bubble_type,
      cleanText: p.cleanText,
      start_sec,
      end_sec,
    };
  });
}

export function computeSfxTimelinePreview(
  scene: Scene,
  characters: Character[],
  overrideTiming?: SfxTimingConfig | null
): { blocks: TimelineBlock[]; totalSec: number; sfxStartSec: number; sfxEndSec: number; vocalDur: number } {
  const turns = resolveSceneTurns(scene, characters);
  const vocalDur = Math.max(
    Number(scene.audio_duration || 0),
    turns.length > 0 ? turns[turns.length - 1].end_sec : 0
  );
  const hasSfx = Boolean(scene.sfx_prompt && scene.sfx_prompt.trim());
  const sfxDur = hasSfx ? Math.max(0.5, Number(scene.sfx_duration || 3.0)) : 0;
  const cfg = getNormalizedSfxTiming(overrideTiming !== undefined ? overrideTiming : scene.sfx_timing);

  if (!hasSfx) {
    return {
      blocks: turns.map(t => ({
        kind: 'turn',
        label: `T${t.turn_index + 1} ${t.speakerName}`,
        startSec: t.start_sec,
        endSec: t.end_sec,
        turnIndex: t.turn_index,
        slot: t.slot,
      })),
      totalSec: Math.max(1, vocalDur),
      sfxStartSec: 0,
      sfxEndSec: 0,
      vocalDur,
    };
  }

  if (turns.length === 0) {
    return {
      blocks: [{ kind: 'sfx', label: 'SFX', startSec: 0, endSec: sfxDur }],
      totalSec: Math.max(vocalDur, sfxDur, 1),
      sfxStartSec: 0,
      sfxEndSec: sfxDur,
      vocalDur,
    };
  }

  const gap = cfg.gap_sec;
  const blocks: TimelineBlock[] = [];

  if (cfg.mode === 'before') {
    const offset = sfxDur + gap;
    blocks.push({ kind: 'sfx', label: 'SFX', startSec: 0, endSec: sfxDur });
    if (gap > 0) blocks.push({ kind: 'gap', label: `Gap ${gap.toFixed(1)}s`, startSec: sfxDur, endSec: offset });
    for (const t of turns) {
      blocks.push({
        kind: 'turn',
        label: `T${t.turn_index + 1} ${t.speakerName}`,
        startSec: t.start_sec + offset,
        endSec: t.end_sec + offset,
        turnIndex: t.turn_index,
        slot: t.slot,
      });
    }
    return {
      blocks,
      totalSec: Math.max(1, offset + vocalDur),
      sfxStartSec: 0,
      sfxEndSec: sfxDur,
      vocalDur,
    };
  }

  if (cfg.mode === 'after') {
    for (const t of turns) {
      blocks.push({
        kind: 'turn',
        label: `T${t.turn_index + 1} ${t.speakerName}`,
        startSec: t.start_sec,
        endSec: t.end_sec,
        turnIndex: t.turn_index,
        slot: t.slot,
      });
    }
    const sfxS = vocalDur + gap;
    if (gap > 0) blocks.push({ kind: 'gap', label: `Gap ${gap.toFixed(1)}s`, startSec: vocalDur, endSec: sfxS });
    blocks.push({ kind: 'sfx', label: 'SFX', startSec: sfxS, endSec: sfxS + sfxDur });
    return {
      blocks,
      totalSec: Math.max(1, sfxS + sfxDur),
      sfxStartSec: sfxS,
      sfxEndSec: sfxS + sfxDur,
      vocalDur,
    };
  }

  if (cfg.mode === 'between' && turns.length >= 2) {
    const cutIdx = Math.max(0, Math.min(turns.length - 2, cfg.after_turn_index));
    const cutPoint = (turns[cutIdx].end_sec + turns[cutIdx + 1].start_sec) / 2;
    if (cfg.insert_pause) {
      const sfxS = cutPoint + gap;
      const sfxE = sfxS + sfxDur;
      const postStart = sfxE + gap;
      const postShift = postStart - cutPoint;
      for (const t of turns) {
        if (t.turn_index <= cutIdx) {
          blocks.push({
            kind: 'turn',
            label: `T${t.turn_index + 1} ${t.speakerName}`,
            startSec: t.start_sec,
            endSec: t.end_sec,
            turnIndex: t.turn_index,
            slot: t.slot,
          });
        }
      }
      if (gap > 0) blocks.push({ kind: 'gap', label: `Gap ${gap.toFixed(1)}s`, startSec: cutPoint, endSec: sfxS });
      blocks.push({ kind: 'sfx', label: 'SFX', startSec: sfxS, endSec: sfxE });
      if (gap > 0) blocks.push({ kind: 'gap', label: `Gap ${gap.toFixed(1)}s`, startSec: sfxE, endSec: postStart });
      for (const t of turns) {
        if (t.turn_index > cutIdx) {
          blocks.push({
            kind: 'turn',
            label: `T${t.turn_index + 1} ${t.speakerName}`,
            startSec: t.start_sec + postShift,
            endSec: t.end_sec + postShift,
            turnIndex: t.turn_index,
            slot: t.slot,
          });
        }
      }
      return {
        blocks,
        totalSec: Math.max(1, vocalDur + postShift, sfxE),
        sfxStartSec: sfxS,
        sfxEndSec: sfxE,
        vocalDur,
      };
    }

    for (const t of turns) {
      blocks.push({
        kind: 'turn',
        label: `T${t.turn_index + 1} ${t.speakerName}`,
        startSec: t.start_sec,
        endSec: t.end_sec,
        turnIndex: t.turn_index,
        slot: t.slot,
      });
    }
    return {
      blocks,
      totalSec: Math.max(1, vocalDur, cutPoint + sfxDur),
      sfxStartSec: cutPoint,
      sfxEndSec: cutPoint + sfxDur,
      vocalDur,
    };
  }

  // Custom timestamp or single-turn fallback
  const cutPoint = cfg.mode === 'at_time' ? Math.max(0, cfg.offset_sec) : vocalDur;
  if (cfg.mode === 'at_time' && cfg.insert_pause) {
    if (cutPoint <= 0.04) {
      const offset = sfxDur + gap;
      blocks.push({ kind: 'sfx', label: 'SFX', startSec: 0, endSec: sfxDur });
      if (gap > 0) blocks.push({ kind: 'gap', label: `Gap ${gap.toFixed(1)}s`, startSec: sfxDur, endSec: offset });
      for (const t of turns) {
        blocks.push({
          kind: 'turn',
          label: `T${t.turn_index + 1} ${t.speakerName}`,
          startSec: t.start_sec + offset,
          endSec: t.end_sec + offset,
          turnIndex: t.turn_index,
          slot: t.slot,
        });
      }
      return {
        blocks,
        totalSec: Math.max(1, offset + vocalDur),
        sfxStartSec: 0,
        sfxEndSec: sfxDur,
        vocalDur,
      };
    }
    if (cutPoint >= vocalDur - 0.04) {
      for (const t of turns) {
        blocks.push({
          kind: 'turn',
          label: `T${t.turn_index + 1} ${t.speakerName}`,
          startSec: t.start_sec,
          endSec: t.end_sec,
          turnIndex: t.turn_index,
          slot: t.slot,
        });
      }
      const sfxS = vocalDur + gap;
      if (gap > 0) blocks.push({ kind: 'gap', label: `Gap ${gap.toFixed(1)}s`, startSec: vocalDur, endSec: sfxS });
      blocks.push({ kind: 'sfx', label: 'SFX', startSec: sfxS, endSec: sfxS + sfxDur });
      return {
        blocks,
        totalSec: Math.max(1, sfxS + sfxDur),
        sfxStartSec: sfxS,
        sfxEndSec: sfxS + sfxDur,
        vocalDur,
      };
    }

    const sfxS = cutPoint + gap;
    const sfxE = sfxS + sfxDur;
    const postShift = 2 * gap + sfxDur;
    for (const t of turns) {
      if (t.start_sec >= cutPoint - 0.03) {
        blocks.push({
          kind: 'turn',
          label: `T${t.turn_index + 1} ${t.speakerName}`,
          startSec: t.start_sec + postShift,
          endSec: t.end_sec + postShift,
          turnIndex: t.turn_index,
          slot: t.slot,
        });
      } else {
        blocks.push({
          kind: 'turn',
          label: `T${t.turn_index + 1} ${t.speakerName}`,
          startSec: t.start_sec,
          endSec: t.end_sec > cutPoint + 0.03 ? t.end_sec + postShift : t.end_sec,
          turnIndex: t.turn_index,
          slot: t.slot,
        });
      }
    }
    return {
      blocks,
      totalSec: Math.max(1, vocalDur + postShift, sfxE),
      sfxStartSec: sfxS,
      sfxEndSec: sfxE,
      vocalDur,
    };
  }

  for (const t of turns) {
    blocks.push({
      kind: 'turn',
      label: `T${t.turn_index + 1} ${t.speakerName}`,
      startSec: t.start_sec,
      endSec: t.end_sec,
      turnIndex: t.turn_index,
      slot: t.slot,
    });
  }
  return {
    blocks,
    totalSec: Math.max(1, vocalDur, cutPoint + sfxDur),
    sfxStartSec: cutPoint,
    sfxEndSec: cutPoint + sfxDur,
    vocalDur,
  };
}

export function formatSfxPlacementBadge(scene: Scene, characters: Character[]): string {
  if (!scene.sfx_prompt && !scene.sfx_audio_url) {
    return 'No SFX';
  }
  const cfg = getNormalizedSfxTiming(scene.sfx_timing);
  const turns = resolveSceneTurns(scene, characters);
  if (cfg.mode === 'between') {
    if (turns.length >= 2) {
      const idx = Math.max(0, Math.min(turns.length - 2, cfg.after_turn_index));
      const speaker = turns[idx]?.speakerName || `Turn ${idx + 1}`;
      return cfg.insert_pause
        ? `After T${idx + 1} (${speaker}) · ${cfg.gap_sec.toFixed(1)}s gap`
        : `Over T${idx + 1}/T${idx + 2} split`;
    }
    return `After Dialogue · ${cfg.gap_sec.toFixed(1)}s gap`;
  }
  if (cfg.mode === 'at_time') {
    return cfg.insert_pause
      ? `Inserted at ${cfg.offset_sec.toFixed(1)}s · ${cfg.gap_sec.toFixed(1)}s gap`
      : `Overlap at ${cfg.offset_sec.toFixed(1)}s`;
  }
  if (cfg.mode === 'after') {
    return `After Dialogue · ${cfg.gap_sec.toFixed(1)}s gap`;
  }
  return `Before Dialogue · ${cfg.gap_sec.toFixed(1)}s gap`;
}
