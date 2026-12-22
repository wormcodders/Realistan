import React, { useState, useEffect, useRef } from 'react';
import { Clapperboard, CheckCircle2, ArrowRight, Volume2, VolumeX, Image as ImageIcon, MessageSquare, Tag, Users, Plus, Trash2, Edit3, Sparkles, Send, RefreshCw, Square, History, AlertCircle } from 'lucide-react';
import { Episode, Scene, Character } from '../types';
import { api } from '../api/client';
import { repairMissingTagBrackets } from '../utils/dialogueTags';

interface ScreenplayViewProps {
  episode: Episode;
  autoStartSequential?: boolean;
  onAutoStartConsumed?: () => void;
  onProceedToMedia: () => void;
  onRefresh: () => void;
}

// Official Fish Audio S3 Pro (OpenRouter) Emotion & Vocal Expression Tags (inside [...])
const EMOTION_TAGS = [
  "[excitement]", "[giggle]", "[tense]", "[whisper]", "[urgent]", "[nervous]", "[calm]",
  "[angry]", "[excited]", "[sad]", "[confident]", "[surprised]",
  "[scared]", "[worried]", "[sighs]", "[gasps]", "[pause]", "[chuckles]", "[laughs]"
];

interface ParsedLine {
  slot: number;
  speakerName: string;
  dialogueText: string;
  fullLine: string;
}

function parseDialogueLines(dialogueStr: string, characters: Character[]): ParsedLine[] {
  if (!dialogueStr) return [];
  const lines = dialogueStr.split('\n').map(l => l.trim()).filter(Boolean);

  return lines.map((line, idx) => {
    let slot = idx;
    // Safely heal missing opening '[' brackets and comma-separated [expr1, expr2] tags
    const safeLine = repairMissingTagBrackets(line);
    let content = safeLine;

    // Dedicated Opening / Storyteller Narrator line (slot -1, separate from S0..S3 cast)
    const narrMatch = safeLine.match(/^(?:NARRATOR|NARRATION|VOICEOVER)\s*[:\-]\s*(.*)$/i);
    if (narrMatch || /\[(?:narration|narrator|voiceover)\]/i.test(safeLine)) {
      slot = -1;
      content = narrMatch ? narrMatch[1].trim() : safeLine.replace(/^S\d+\s*[:\-]\s*/i, '').trim();
      return {
        slot,
        speakerName: 'Narrator',
        dialogueText: content,
        fullLine: line,
      };
    }

    // Check if line matches S{slot}: or S{slot} (Name): or S{slot} [Name]:
    const slotMatch = safeLine.match(/^S(\d+)(?:\s*[\(\[][^:\)\]]+[\)\]])?\s*[:\-]\s*(.*)$/);
    if (slotMatch) {
      slot = parseInt(slotMatch[1], 10);
      content = slotMatch[2].trim();
    } else {
      const altMatch = safeLine.match(/^S(\d+)\s+(.*)$/);
      if (altMatch) {
        slot = parseInt(altMatch[1], 10);
        content = altMatch[2].trim();
      }
    }

    // Strip leading character name or gender persona prefix, preserving inline [emotion]/[expression] tags in content
    const escapeRegExp = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    for (const c of characters) {
      const nameRegex = new RegExp(`^(?:@)?${escapeRegExp(c.name)}\\s*[:\\-]\\s*(.*)$`, 'i');
      const m1 = safeLine.match(nameRegex);
      const m2 = content.match(nameRegex);
      if (m1) {
        slot = c.speaker_slot;
        content = m1[1].trim();
        break;
      } else if (m2) {
        slot = c.speaker_slot;
        content = m2[1].trim();
        break;
      }
      if (c.gender && c.gender.trim()) {
        const gRegex = new RegExp(`^${escapeRegExp(c.gender.trim())}\\s*[:\\-]\\s*(.*)$`, 'i');
        const gm1 = safeLine.match(gRegex);
        const gm2 = content.match(gRegex);
        if (gm1) {
          slot = c.speaker_slot;
          content = gm1[1].trim();
          break;
        } else if (gm2) {
          content = gm2[1].trim();
          break;
        }
      }
    }

    const char = characters.find(c => c.speaker_slot === slot);
    const speakerName = char ? char.name : `Speaker S${slot}`;

    return {
      slot,
      speakerName,
      dialogueText: content,
      fullLine: line,
    };
  });
}

function rebuildDialogue(parsed: ParsedLine[]): string {
  return parsed.map(p => {
    const body = p.dialogueText.trim();
    if (p.slot === -1) {
      return body ? `NARRATOR: ${body}` : 'NARRATOR:';
    }
    return body ? `S${p.slot}: ${body}` : `S${p.slot}:`;
  }).join('\n');
}

export const ScreenplayView: React.FC<ScreenplayViewProps> = ({
  episode,
  autoStartSequential = false,
  onAutoStartConsumed,
  onProceedToMedia,
  onRefresh
}) => {
  const [scenes, setScenes] = useState<Scene[]>(episode.scenes || []);
  const [savingSceneId, setSavingSceneId] = useState<string | null>(null);
  const [viewModes, setViewModes] = useState<{ [sceneId: string]: 'bubbles' | 'raw' }>({});

  // Slide-by-slide & per-slide AI modification state
  const [modifyInputs, setModifyInputs] = useState<{ [sceneId: string]: string }>({});
  const [modifyingSceneId, setModifyingSceneId] = useState<string | null>(null);
  const [modifyErrors, setModifyErrors] = useState<{ [sceneId: string]: string }>({});
  const [expandedHistory, setExpandedHistory] = useState<{ [sceneId: string]: boolean }>({});

  const [nextSlideInstruction, setNextSlideInstruction] = useState('');
  const [isGeneratingNext, setIsGeneratingNext] = useState(false);
  const [isCreatingManual, setIsCreatingManual] = useState(false);
  const [autoProgress, setAutoProgress] = useState<{ current: number; total: number } | null>(null);
  const [dockError, setDockError] = useState<string | null>(null);

  const stopAutoRef = useRef(false);
  const isAutoRunningRef = useRef(false);
  const lineRefs = useRef<{ [key: string]: HTMLTextAreaElement | null }>({});
  const rawRefs = useRef<{ [key: string]: HTMLTextAreaElement | null }>({});

  const characters = episode.characters || [];
  const plannedBeats = episode.outline_data?.narrative_beats || [];

  useEffect(() => {
    if (!isAutoRunningRef.current) {
      setScenes(episode.scenes || []);
    }
  }, [episode.scenes]);

  const handleAutoGenerateRemaining = async (startingScenes?: Scene[]) => {
    const baseScenes = startingScenes ?? scenes;
    const totalTarget = Math.max(plannedBeats.length, baseScenes.length + 1);
    if (baseScenes.length >= totalTarget && plannedBeats.length > 0) return;

    stopAutoRef.current = false;
    isAutoRunningRef.current = true;
    setDockError(null);

    try {
      let currentCount = baseScenes.length;
      while (currentCount < totalTarget && !stopAutoRef.current) {
        setAutoProgress({ current: currentCount + 1, total: totalTarget });
        const created = await api.generateNextScene(episode.id);
        setScenes(prev => [...prev, created]);
        currentCount += 1;
        if (currentCount < totalTarget && !stopAutoRef.current) {
          await new Promise(resolve => setTimeout(resolve, 1200));
        }
      }
      onRefresh();
    } catch (err: any) {
      console.error(err);
      setDockError(err.response?.data?.detail || err.message || 'Failed during sequential slide generation');
    } finally {
      isAutoRunningRef.current = false;
      setAutoProgress(null);
    }
  };

  useEffect(() => {
    if (autoStartSequential && !isAutoRunningRef.current) {
      onAutoStartConsumed?.();
      handleAutoGenerateRemaining(episode.scenes || []);
    }
  }, [autoStartSequential]);

  const handleGenerateNextSlide = async () => {
    try {
      setIsGeneratingNext(true);
      setDockError(null);
      const created = await api.generateNextScene(episode.id, {
        instruction: nextSlideInstruction.trim() || undefined
      });
      setScenes(prev => [...prev, created]);
      setNextSlideInstruction('');
      onRefresh();
    } catch (err: any) {
      console.error(err);
      setDockError(err.response?.data?.detail || err.message || 'Failed to generate next slide');
    } finally {
      setIsGeneratingNext(false);
    }
  };

  const handleCreateManualSlide = async () => {
    try {
      setIsCreatingManual(true);
      setDockError(null);
      const nextNum = scenes.length + 1;
      const defaultSlot = characters[0]?.speaker_slot ?? 0;
      const created = await api.createManualScene(episode.id, {
        scene_heading: `Scene ${nextNum}: Custom Slide`,
        dialogue: `S${defaultSlot}: [calm] Enter dialogue here...`
      });
      setScenes(prev => [...prev, created]);
      onRefresh();
    } catch (err: any) {
      console.error(err);
      setDockError(err.response?.data?.detail || err.message || 'Failed to create manual slide');
    } finally {
      setIsCreatingManual(false);
    }
  };

  const handleModifySlide = async (scene: Scene, overrideInstruction?: string) => {
    const instruction = (overrideInstruction ?? modifyInputs[scene.id] ?? '').trim();
    if (!instruction) return;

    const downstreamCount = scenes.filter(s => s.scene_number > scene.scene_number).length;
    if (downstreamCount > 0) {
      const confirmed = window.confirm(
        `Modifying Slide ${scene.scene_number} will nullify and remove the ${downstreamCount} downstream slide(s) (${scene.scene_number + 1}..${scenes.length}) so the rest of the story can be regenerated cleanly from your updated Slide ${scene.scene_number}.\n\nContinue?`
      );
      if (!confirmed) return;
    }

    try {
      setModifyingSceneId(scene.id);
      setModifyErrors(prev => ({ ...prev, [scene.id]: '' }));
      const res = await api.modifySceneWithAI(scene.id, instruction, true);
      setScenes(res.scenes);
      setModifyInputs(prev => ({ ...prev, [scene.id]: '' }));
      onRefresh();
    } catch (err: any) {
      console.error(err);
      setModifyErrors(prev => ({
        ...prev,
        [scene.id]: err.response?.data?.detail || err.message || 'AI modification failed'
      }));
    } finally {
      setModifyingSceneId(null);
    }
  };

  const handleDeleteSlide = async (scene: Scene) => {
    if (!window.confirm(`Delete Slide ${scene.scene_number} ("${scene.scene_heading || 'Untitled'}")?`)) {
      return;
    }
    try {
      await api.deleteScene(scene.id);
      setScenes(prev =>
        prev
          .filter(s => s.id !== scene.id)
          .map((s, index) => ({ ...s, scene_number: index + 1 }))
      );
      onRefresh();
    } catch (err) {
      console.error(err);
    }
  };

  const handleUpdateField = async (sceneId: string, field: keyof Scene, value: any) => {
    setScenes(prev => prev.map(s => s.id === sceneId ? { ...s, [field]: value } : s));
    try {
      setSavingSceneId(sceneId);
      await api.updateScene(sceneId, { [field]: value });
    } catch (err) {
      console.error(err);
    } finally {
      setSavingSceneId(null);
    }
  };

  const handleSpeechTextChange = (scene: Scene, lineIdx: number, newText: string) => {
    const parsed = parseDialogueLines(scene.dialogue, characters);
    if (parsed[lineIdx]) {
      parsed[lineIdx].dialogueText = newText;
      const updatedDialogue = rebuildDialogue(parsed);
      handleUpdateField(scene.id, 'dialogue', updatedDialogue);
    }
  };

  const handleSpeakerSlotChange = (scene: Scene, lineIdx: number, newSlot: number) => {
    const parsed = parseDialogueLines(scene.dialogue, characters);
    if (parsed[lineIdx]) {
      parsed[lineIdx].slot = newSlot;
      if (newSlot === -1) {
        parsed[lineIdx].speakerName = 'Narrator';
      } else {
        const char = characters.find(c => c.speaker_slot === newSlot);
        if (char) {
          parsed[lineIdx].speakerName = char.name;
        }
      }
      const updatedDialogue = rebuildDialogue(parsed);
      handleUpdateField(scene.id, 'dialogue', updatedDialogue);
    }
  };

  const handleToggleThoughtOnLine = (scene: Scene, lineIdx: number) => {
    const parsed = parseDialogueLines(scene.dialogue, characters);
    if (!parsed[lineIdx]) return;
    const current = parsed[lineIdx].dialogueText;
    const hasThought = /\[(?:thought|thinking)\]/i.test(current);
    parsed[lineIdx].dialogueText = hasThought
      ? current.replace(/\[(?:thought|thinking)\]\s*/gi, '').trimStart()
      : `[thought] ${current}`.trim();
    handleUpdateField(scene.id, 'dialogue', rebuildDialogue(parsed));
  };

  const handleInsertTagInLine = (scene: Scene, lineIdx: number, tag: string) => {
    if (!tag) return;
    const parsed = parseDialogueLines(scene.dialogue, characters);
    if (!parsed[lineIdx]) return;
    const text = parsed[lineIdx].dialogueText;
    const textarea = lineRefs.current[`${scene.id}:${lineIdx}`];
    if (textarea && typeof textarea.selectionStart === 'number') {
      const start = textarea.selectionStart;
      const end = textarea.selectionEnd ?? start;
      const before = text.slice(0, start);
      const after = text.slice(end);
      const needLeadingSpace = before.length > 0 && !/\s$/.test(before);
      const needTrailingSpace = after.length > 0 && !/^\s/.test(after);
      const inserted = `${needLeadingSpace ? ' ' : ''}${tag}${needTrailingSpace ? ' ' : ''}`;
      parsed[lineIdx].dialogueText = `${before}${inserted}${after}`;
      const nextCaret = before.length + inserted.length;
      setTimeout(() => {
        textarea.focus();
        textarea.setSelectionRange(nextCaret, nextCaret);
      }, 0);
    } else {
      parsed[lineIdx].dialogueText = text ? `${text} ${tag}` : tag;
    }
    handleUpdateField(scene.id, 'dialogue', rebuildDialogue(parsed));
  };

  const handleInsertTagInRawScript = (scene: Scene, tag: string) => {
    const text = scene.dialogue || '';
    const textarea = rawRefs.current[scene.id];
    if (textarea && typeof textarea.selectionStart === 'number') {
      const start = textarea.selectionStart;
      const end = textarea.selectionEnd ?? start;
      const before = text.slice(0, start);
      const after = text.slice(end);
      const needLeadingSpace = before.length > 0 && !/\s$/.test(before);
      const needTrailingSpace = after.length > 0 && !/^\s/.test(after);
      const inserted = `${needLeadingSpace ? ' ' : ''}${tag}${needTrailingSpace ? ' ' : ''}`;
      handleUpdateField(scene.id, 'dialogue', `${before}${inserted}${after}`);
      const nextCaret = before.length + inserted.length;
      setTimeout(() => {
        textarea.focus();
        textarea.setSelectionRange(nextCaret, nextCaret);
      }, 0);
    } else {
      const updated = text ? `${text} ${tag}` : tag;
      handleUpdateField(scene.id, 'dialogue', updated);
    }
  };

  const handleAddDialogueLine = (scene: Scene) => {
    const parsed = parseDialogueLines(scene.dialogue, characters);
    const candidateSlots = characters.length > 0 ? characters.map(c => c.speaker_slot) : [0, 1];
    // Alternate across cast slots sequentially; zero limit on turns per scene
    const lastNonNarr = [...parsed].reverse().find(p => p.slot !== -1);
    let chosenSlot = candidateSlots[0] ?? 0;
    if (lastNonNarr && candidateSlots.length > 1) {
      const curIdx = candidateSlots.indexOf(lastNonNarr.slot);
      chosenSlot = candidateSlots[(curIdx + 1) % candidateSlots.length];
    }

    const charObj = characters.find(c => c.speaker_slot === chosenSlot);
    const nextName = charObj ? charObj.name : `Speaker S${chosenSlot}`;
    const dialogueText = '[warmly] New sequential dialogue line...';

    const newLine: ParsedLine = {
      slot: chosenSlot,
      speakerName: nextName,
      dialogueText,
      fullLine: `S${chosenSlot}: ${dialogueText}`
    };

    const updatedDialogue = rebuildDialogue([...parsed, newLine]);
    handleUpdateField(scene.id, 'dialogue', updatedDialogue);
  };

  const handleRemoveDialogueLine = (scene: Scene, lineIdx: number) => {
    const parsed = parseDialogueLines(scene.dialogue, characters);
    const filtered = parsed.filter((_, i) => i !== lineIdx);
    const updatedDialogue = rebuildDialogue(filtered);
    handleUpdateField(scene.id, 'dialogue', updatedDialogue);
  };

  const handleApproveAllScreenplay = async () => {
    await api.updateEpisode(episode.id, { current_step: 'MEDIA_REVIEW' });
    onProceedToMedia();
  };

  return (
    <div className="space-y-6 max-w-5xl mx-auto">
      {/* Header Banner */}
      <div className="bg-[#121826] border border-slate-800 rounded-2xl p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <Clapperboard className="w-5 h-5 text-cyan-400" />
            <h2 className="text-base font-bold text-white">Checkpoint 2: Scene Screenplay & Dialogue Review</h2>
          </div>
          <p className="text-xs text-slate-400 mt-1">
            <strong>1 Scene = 1 Moment (1 Image)</strong> capturing all featured characters. Dialogue tags steer vocal emotions &amp; expressions for OpenRouter Fish Audio S3 Pro TTS.
          </p>
        </div>

        <button
          onClick={handleApproveAllScreenplay}
          disabled={scenes.length === 0 || Boolean(autoProgress)}
          className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-white font-bold text-xs shadow-lg shadow-emerald-500/20 transition self-start sm:self-auto shrink-0 disabled:opacity-50"
        >
          <CheckCircle2 className="w-4 h-4" />
          <span>Approve Screenplay & Start Media</span>
          <ArrowRight className="w-4 h-4 ml-1" />
        </button>
      </div>

      {/* Scenes List */}
      <div className="space-y-6">
        {scenes.map((scene, idx) => {
          const parsedLines = parseDialogueLines(scene.dialogue, characters);
          const isRawMode = viewModes[scene.id] === 'raw';
          const planMeta = episode.outline_data?.scene_plans?.[idx];

          return (
            <div
              key={scene.id}
              className="bg-[#121826] border border-slate-800 rounded-2xl p-5 space-y-5 hover:border-slate-700/80 transition"
            >
              {/* Scene Header */}
              <div className="flex items-center justify-between pb-3 border-b border-slate-800/80">
                <div className="flex items-center gap-2.5 flex-1">
                  <span className="w-7 h-7 rounded-xl bg-cyan-500/10 border border-cyan-500/20 text-cyan-400 font-bold text-xs flex items-center justify-center font-mono shrink-0">
                    {idx + 1}
                  </span>
                  <input
                    type="text"
                    value={scene.scene_heading || ""}
                    onChange={e => handleUpdateField(scene.id, 'scene_heading', e.target.value)}
                    placeholder="Scene Heading (e.g. Scene 1: Int. Dim Server Vault - Night)"
                    className="bg-transparent text-sm font-bold text-white focus:outline-none focus:border-b border-cyan-500 px-1 w-full max-w-lg"
                  />
                </div>

                <div className="flex items-center gap-2 flex-wrap justify-end">
                  {planMeta && (planMeta.pace_action === 'split' || planMeta.pace_action === 'merged') && (
                    <span
                      className={`text-[10px] font-bold px-2 py-0.5 rounded uppercase tracking-wider border ${
                        planMeta.pace_action === 'split'
                          ? 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                          : 'bg-violet-500/15 text-violet-300 border-violet-500/30'
                      }`}
                      title={planMeta.pace_reason || undefined}
                    >
                      {planMeta.pace_action === 'split' ? 'Split Shot' : 'Merged Static'}
                      {planMeta.location_anchor ? ` · ${planMeta.location_anchor}` : ''}
                    </span>
                  )}
                  <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-cyan-500/10 text-cyan-300 border border-cyan-500/20 uppercase tracking-wider flex items-center gap-1">
                    <Users className="w-3 h-3" />
                    <span>{scene.speaker || "All Featured Characters"}</span>
                  </span>
                  {savingSceneId === scene.id && (
                    <span className="text-[10px] text-cyan-400 animate-pulse font-medium">Saving...</span>
                  )}
                  <button
                    type="button"
                    onClick={() => handleDeleteSlide(scene)}
                    disabled={Boolean(autoProgress) || modifyingSceneId === scene.id}
                    className="p-1.5 rounded-lg text-slate-500 hover:text-rose-400 hover:bg-rose-500/10 transition disabled:opacity-40"
                    title="Delete this slide"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>

              {/* Character Dialogues (Cloud Speech Bubbles) */}
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <label className="text-[11px] font-bold text-slate-300 flex items-center gap-1.5 uppercase tracking-wider">
                    <MessageSquare className="w-3.5 h-3.5 text-cyan-400" />
                    <span>Sequential Dialogue Turns on this Image ({parsedLines.length} {parsedLines.length === 1 ? 'turn' : 'turns'})</span>
                  </label>

                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setViewModes(prev => ({ ...prev, [scene.id]: isRawMode ? 'bubbles' : 'raw' }))}
                      className="text-[11px] text-slate-400 hover:text-cyan-400 font-medium transition"
                    >
                      {isRawMode ? "Switch to Cloud Bubbles" : "Edit Raw Script (S3 Pro)"}
                    </button>
                    <button
                      type="button"
                      onClick={() => handleAddDialogueLine(scene)}
                      className="flex items-center gap-1 text-[11px] font-semibold text-cyan-400 hover:text-cyan-300 px-2 py-0.5 rounded bg-cyan-500/10 border border-cyan-500/20 transition"
                      title="Add another character's response dialogue"
                    >
                      <Plus className="w-3 h-3" />
                      <span>Add Line</span>
                    </button>
                  </div>
                </div>

                {isRawMode ? (
                  /* Raw Script View */
                  <div className="space-y-2">
                    <div className="flex items-center gap-1 overflow-x-auto py-1">
                      <span className="text-[10px] text-slate-500 mr-1 flex items-center gap-0.5">
                        <Tag className="w-3 h-3" /> Insert Emotion:
                      </span>
                      {EMOTION_TAGS.map((tag, tIdx) => (
                        <button
                          key={tIdx}
                          type="button"
                          onClick={() => handleInsertTagInRawScript(scene, tag)}
                          className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 hover:text-cyan-300 font-mono transition shrink-0"
                        >
                          {tag}
                        </button>
                      ))}
                    </div>
                    <textarea
                      ref={el => { rawRefs.current[scene.id] = el; }}
                      value={scene.dialogue}
                      onChange={e => handleUpdateField(scene.id, 'dialogue', e.target.value)}
                      rows={3}
                      placeholder="S0: Wait a second... [hesitant] did you hear that [whisper] near the door? [sighs]"
                      className="w-full rounded-xl bg-slate-900/60 border border-slate-800 p-3 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-cyan-500 font-mono transition resize-y"
                    />
                  </div>
                ) : (
                  /* Cloud Speech Bubbles View */
                  <div className="space-y-3">
                    {parsedLines.map((line, lIdx) => {
                      const isThoughtLine = /\[(?:thought|thinking)\]/i.test(line.dialogueText);
                      const tagOptions = line.slot === -1
                        ? ["[storytelling]", "[calm]", "[dramatic]", "[warmly]", "[pause]", "[sighs]"]
                        : EMOTION_TAGS;

                      return (
                        <div
                          key={lIdx}
                          className="bg-slate-900/80 border border-slate-800 rounded-xl p-3 space-y-2 relative group hover:border-slate-750 transition"
                        >
                          {/* Bubble Header: Speaker badge & compact controls (inline [...] tags live inside dialogue below) */}
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex items-center gap-2">
                              {/* Permanent Character-Slot Dropdown Selector */}
                              <select
                                value={line.slot}
                                onChange={e => handleSpeakerSlotChange(scene, lIdx, parseInt(e.target.value, 10))}
                                title="Assign speaker or opening narrator voiceover"
                                className={`px-2 py-0.5 rounded-md font-bold text-xs border font-mono focus:outline-none transition cursor-pointer ${
                                  line.slot === -1
                                    ? 'bg-amber-950/90 text-amber-300 border-amber-500/40 hover:border-amber-400'
                                    : 'bg-cyan-950/90 text-cyan-300 border-cyan-500/40 hover:border-cyan-400'
                                }`}
                              >
                                <option value={-1} className="bg-slate-900 text-amber-300">
                                  NARRATOR ({episode.narrator_voice || 'Man Voice'} · Subtitle Voiceover)
                                </option>
                                {characters.map(c => (
                                  <option key={c.id} value={c.speaker_slot} className="bg-slate-900 text-slate-100">
                                    S{c.speaker_slot}: {c.name}{c.gender ? ` (${c.gender})` : ''}
                                  </option>
                                ))}
                                {characters.length === 0 && line.slot !== -1 && (
                                  <option value={line.slot} className="bg-slate-900 text-slate-100">
                                    S{line.slot}: {line.speakerName}
                                  </option>
                                )}
                              </select>
                            </div>

                            <div className="flex items-center gap-1.5 opacity-80 group-hover:opacity-100 transition">
                              {line.slot !== -1 && (
                                <button
                                  type="button"
                                  onClick={() => handleToggleThoughtOnLine(scene, lIdx)}
                                  className={`text-[10px] font-semibold px-2 py-0.5 rounded border transition ${
                                    isThoughtLine
                                      ? "bg-purple-600/80 text-white border-purple-400/50"
                                      : "bg-slate-800 text-slate-300 border-slate-700 hover:text-white"
                                  }`}
                                  title="Toggle [thought] inline inside dialogue for a cloud bubble"
                                >
                                  {isThoughtLine ? "Thought Cloud" : "Speech Bubble"}
                                </button>
                              )}

                              <select
                                value=""
                                onChange={e => {
                                  if (e.target.value) {
                                    handleInsertTagInLine(scene, lIdx, e.target.value);
                                    e.target.value = "";
                                  }
                                }}
                                title="Insert inline [emotion] or [expression] at cursor inside dialogue"
                                className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-800 border border-slate-700 text-slate-300 hover:text-cyan-300 focus:outline-none cursor-pointer"
                              >
                                <option value="">+ Insert [tag]</option>
                                {tagOptions.map((em, eIdx) => (
                                  <option key={eIdx} value={em} className="bg-slate-900 text-slate-200">
                                    {em}
                                  </option>
                                ))}
                              </select>

                              <button
                                type="button"
                                onClick={() => handleRemoveDialogueLine(scene, lIdx)}
                                className="p-1 rounded hover:bg-rose-500/20 text-slate-500 hover:text-rose-400 transition ml-0.5"
                                title="Remove line (or clear all lines for a silent visual scene)"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          </div>

                          {/* Dialogue Content WITH inline [emotion] & [expression] tags */}
                          <div className="relative pl-3 border-l-2 border-cyan-500/40">
                            <textarea
                              ref={el => { lineRefs.current[`${scene.id}:${lIdx}`] = el; }}
                              value={line.dialogueText}
                              onChange={e => handleSpeechTextChange(scene, lIdx, e.target.value)}
                              rows={2}
                              placeholder="e.g. Hi Sister.. [excitement] long time.. [giggle] I missed you [warmly] every day!"
                              className="w-full bg-slate-950/40 border border-slate-800/80 rounded-lg p-2 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-cyan-500 transition resize-y font-sans"
                            />
                          </div>
                        </div>
                      );
                    })}

                    {parsedLines.length === 0 && (
                      <div className="text-center py-4 border border-dashed border-amber-500/30 bg-amber-950/10 rounded-xl text-amber-300/90 text-xs">
                        Silent / Visual Scene (no speech bubbles). Click "+ Add Line" above if dialogue is needed.
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Visual Image Prompt & SFX Row */}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4 pt-2 border-t border-slate-800/60">
                {/* Photorealistic Image Prompt */}
                <div className="md:col-span-2 space-y-1.5">
                  <div className="flex items-center justify-between">
                    <label className="text-[11px] font-bold text-slate-300 flex items-center gap-1.5 uppercase tracking-wider">
                      <ImageIcon className="w-3.5 h-3.5 text-cyan-400" />
                      <span>9:16 Scene Composition (Features All Characters Together)</span>
                    </label>
                  </div>
                  <textarea
                    value={scene.image_prompt}
                    onChange={e => handleUpdateField(scene.id, 'image_prompt', e.target.value)}
                    rows={3}
                    placeholder="Cinematic 35mm film photograph depicting all featured characters..."
                    className="w-full rounded-xl bg-slate-900/60 border border-slate-800 p-2.5 text-xs text-slate-200 placeholder:text-slate-500 focus:outline-none focus:border-cyan-500 transition resize-none"
                  />
                </div>

                {/* Sound Effect (SFX) Prompt & Duration - Clean / Natural Only */}
                <div className="space-y-1.5">
                  <label className="text-[11px] font-bold text-slate-300 flex items-center justify-between uppercase tracking-wider">
                    <span className="flex items-center gap-1.5">
                      <Volume2 className="w-3.5 h-3.5 text-amber-400" />
                      <span>Story Sound Effect (SFX)</span>
                    </span>
                    {scene.sfx_prompt ? (
                      <button
                        type="button"
                        onClick={() => {
                          handleUpdateField(scene.id, 'sfx_prompt', null);
                          handleUpdateField(scene.id, 'sfx_duration', 0.0);
                        }}
                        className="text-[10px] text-slate-400 hover:text-rose-400 transition"
                      >
                        Remove SFX
                      </button>
                    ) : null}
                  </label>

                  {scene.sfx_prompt ? (
                    <div>
                      <input
                        type="text"
                        value={scene.sfx_prompt}
                        onChange={e => handleUpdateField(scene.id, 'sfx_prompt', e.target.value)}
                        placeholder="e.g. sharp echoing gunshot"
                        className="w-full rounded-xl bg-slate-900/60 border border-slate-800 p-2 text-xs text-slate-200 placeholder:text-slate-500 focus:outline-none focus:border-amber-500 mb-2"
                      />
                      <div className="flex items-center justify-between text-xs text-slate-400">
                        <span>Duration: {scene.sfx_duration || 3.0}s</span>
                        <input
                          type="range"
                          min="1.0"
                          max="6.0"
                          step="0.5"
                          value={scene.sfx_duration || 3.0}
                          onChange={e => handleUpdateField(scene.id, 'sfx_duration', parseFloat(e.target.value))}
                          className="w-24 accent-amber-400 cursor-pointer"
                        />
                      </div>
                    </div>
                  ) : (
                    <div className="p-3 rounded-xl bg-slate-900/40 border border-slate-800/80 flex items-center justify-between text-xs text-slate-400">
                      <div className="flex items-center gap-1.5 text-slate-500">
                        <VolumeX className="w-3.5 h-3.5" />
                        <span className="text-[11px]">No SFX (Clean dialogue)</span>
                      </div>
                      <button
                        type="button"
                        onClick={() => {
                          handleUpdateField(scene.id, 'sfx_prompt', "sharp door latch click");
                          handleUpdateField(scene.id, 'sfx_duration', 3.0);
                        }}
                        className="text-[10px] font-semibold text-amber-400 hover:text-amber-300 px-2 py-0.5 rounded bg-amber-500/10 border border-amber-500/20 transition"
                      >
                        + Add SFX
                      </button>
                    </div>
                  )}
                  <p className="text-[10px] text-slate-500 mt-1">
                    Only generated if the storyline naturally requires an audible event (gunshot, door slam, crash).
                  </p>
                </div>
              </div>

              {/* Per-Slide AI Message & Modification Bar */}
              <div className="pt-3 border-t border-slate-800/80 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Sparkles className="w-3.5 h-3.5 text-cyan-400" />
                    <span className="text-[11px] font-bold text-slate-300 uppercase tracking-wider">
                      Ask AI to Modify Slide {idx + 1}
                    </span>
                    {idx < scenes.length - 1 && (
                      <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/10 text-amber-300 border border-amber-500/20">
                        Clears Slides {idx + 2}–{scenes.length}
                      </span>
                    )}
                  </div>

                  <div className="flex items-center gap-1.5 flex-wrap">
                    {["Sharper dialogue", "Add [excitement] & [giggle]", "Switch focus to S1", "More vivid image prompt"].map((preset, pIdx) => (
                      <button
                        key={pIdx}
                        type="button"
                        disabled={modifyingSceneId === scene.id || Boolean(autoProgress)}
                        onClick={() => setModifyInputs(prev => ({ ...prev, [scene.id]: preset }))}
                        className="text-[10px] px-2 py-0.5 rounded bg-slate-900 hover:bg-slate-800 border border-slate-800 text-slate-400 hover:text-cyan-300 transition disabled:opacity-40"
                      >
                        {preset}
                      </button>
                    ))}
                    {scene.ai_history && scene.ai_history.length > 0 && (
                      <button
                        type="button"
                        onClick={() => setExpandedHistory(prev => ({ ...prev, [scene.id]: !prev[scene.id] }))}
                        className="flex items-center gap-1 text-[10px] px-2 py-0.5 rounded bg-cyan-500/10 text-cyan-300 border border-cyan-500/20 hover:bg-cyan-500/20 transition"
                      >
                        <History className="w-3 h-3" />
                        <span>History ({scene.ai_history.length})</span>
                      </button>
                    )}
                  </div>
                </div>

                {expandedHistory[scene.id] && scene.ai_history && scene.ai_history.length > 0 && (
                  <div className="bg-slate-950/70 border border-slate-800 rounded-xl p-2.5 space-y-1.5 max-h-32 overflow-y-auto">
                    {scene.ai_history.map((h, hIdx) => (
                      <div key={hIdx} className="text-[11px] flex items-start gap-2 text-slate-300">
                        <span className="text-[10px] font-mono px-1.5 py-0.2 rounded bg-slate-800 text-cyan-400 shrink-0">
                          #{hIdx + 1}
                        </span>
                        <span className="flex-1">{h.instruction}</span>
                      </div>
                    ))}
                  </div>
                )}

                {modifyErrors[scene.id] && (
                  <div className="p-2 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-300 text-[11px] flex items-center gap-1.5">
                    <AlertCircle className="w-3.5 h-3.5 shrink-0" />
                    <span>{modifyErrors[scene.id]}</span>
                  </div>
                )}

                <form
                  onSubmit={e => {
                    e.preventDefault();
                    handleModifySlide(scene);
                  }}
                  className="flex items-center gap-2"
                >
                  <input
                    type="text"
                    value={modifyInputs[scene.id] || ''}
                    onChange={e => setModifyInputs(prev => ({ ...prev, [scene.id]: e.target.value }))}
                    disabled={modifyingSceneId === scene.id || Boolean(autoProgress)}
                    placeholder={`Message AI to modify Slide ${idx + 1} (e.g. "Make her teasing with [giggle]" or "Change tone to tense")...`}
                    className="flex-1 rounded-xl bg-slate-950/70 border border-slate-800 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-cyan-500 transition disabled:opacity-50"
                  />
                  <button
                    type="submit"
                    disabled={modifyingSceneId === scene.id || !(modifyInputs[scene.id] || '').trim() || Boolean(autoProgress)}
                    className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-cyan-500/20 hover:bg-cyan-500/30 border border-cyan-500/40 text-cyan-300 font-semibold text-xs transition disabled:opacity-40 shrink-0"
                  >
                    {modifyingSceneId === scene.id ? (
                      <>
                        <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                        <span>Updating...</span>
                      </>
                    ) : (
                      <>
                        <Send className="w-3.5 h-3.5" />
                        <span>Modify</span>
                      </>
                    )}
                  </button>
                </form>
              </div>
            </div>
          );
        })}

        {scenes.length === 0 && !autoProgress && (
          <div className="text-center py-10 bg-[#121826] border border-dashed border-slate-800 rounded-2xl space-y-2">
            <Clapperboard className="w-8 h-8 text-slate-600 mx-auto" />
            <p className="text-sm font-semibold text-slate-300">No slides generated yet</p>
            <p className="text-xs text-slate-500">
              Use the Slide-by-Slide Studio below to generate Slide 1 with AI or add a manual slide.
            </p>
          </div>
        )}
      </div>

      {/* Slide-by-Slide Generation & Manual Slide Dock */}
      <div className="bg-[#121826] border border-slate-800 rounded-2xl p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-xs font-bold text-white uppercase tracking-wider flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-cyan-400" />
              <span>Slide-by-Slide Story Generator</span>
              <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-slate-800 text-cyan-300 border border-slate-700">
                {scenes.length}{plannedBeats.length > 0 ? ` / ${plannedBeats.length} Planned Beats` : ' Slides'}
              </span>
            </h3>
            {plannedBeats[scenes.length] && (
              <p className="text-[11px] text-slate-400 mt-1">
                <span className="text-cyan-400 font-semibold">Next Beat (Slide {scenes.length + 1}):</span> {plannedBeats[scenes.length]}
              </p>
            )}
          </div>

          {autoProgress && (
            <div className="flex items-center gap-2">
              <span className="text-xs font-semibold text-cyan-300 flex items-center gap-1.5">
                <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                Generating Slide {autoProgress.current} of {autoProgress.total}...
              </span>
              <button
                type="button"
                onClick={() => { stopAutoRef.current = true; }}
                className="flex items-center gap-1 px-2.5 py-1 rounded-lg bg-rose-500/20 hover:bg-rose-500/30 border border-rose-500/40 text-rose-300 text-xs font-semibold transition"
              >
                <Square className="w-3 h-3" />
                <span>Stop</span>
              </button>
            </div>
          )}
        </div>

        {dockError && (
          <div className="p-2.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{dockError}</span>
          </div>
        )}

        <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2.5">
          <input
            type="text"
            value={nextSlideInstruction}
            onChange={e => setNextSlideInstruction(e.target.value)}
            disabled={isGeneratingNext || Boolean(autoProgress)}
            placeholder={`Optional direction for Slide ${scenes.length + 1} (e.g. "S0 laughs playfully and teases S1")...`}
            className="flex-1 rounded-xl bg-slate-950/70 border border-slate-800 px-3.5 py-2 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-cyan-500 transition disabled:opacity-50"
          />

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={handleGenerateNextSlide}
              disabled={isGeneratingNext || Boolean(autoProgress)}
              className="flex items-center gap-1.5 px-4 py-2 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-white font-bold text-xs shadow-lg shadow-cyan-500/20 transition disabled:opacity-50"
            >
              <Sparkles className={`w-3.5 h-3.5 ${isGeneratingNext ? 'animate-spin' : ''}`} />
              <span>{isGeneratingNext ? `Generating Slide ${scenes.length + 1}...` : `Generate Slide ${scenes.length + 1}`}</span>
            </button>

            {plannedBeats.length > scenes.length && !autoProgress && (
              <button
                type="button"
                onClick={() => handleAutoGenerateRemaining()}
                disabled={isGeneratingNext}
                className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-cyan-500/15 hover:bg-cyan-500/25 border border-cyan-500/30 text-cyan-300 font-semibold text-xs transition disabled:opacity-50"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                <span>Auto-Generate Remaining ({plannedBeats.length - scenes.length})</span>
              </button>
            )}

            <button
              type="button"
              onClick={handleCreateManualSlide}
              disabled={isCreatingManual || Boolean(autoProgress)}
              className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 font-semibold text-xs transition disabled:opacity-50"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>{isCreatingManual ? "Adding..." : "Add Manual Slide"}</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
