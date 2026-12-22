import React, { useState, useEffect } from 'react';
import { Sparkles, CheckCircle2, ArrowRight, BookOpen, Cpu, Sliders, Plus, Minus, Trash2, Save, MapPin, Code2, Upload, FileText, Check, AlertCircle, ChevronDown, ChevronUp, Scissors, GitMerge, Wand2 } from 'lucide-react';
import { Episode, ScenePlanItem } from '../types';
import { api } from '../api/client';
import { MentionInput } from './MentionInput';

interface OrchestratorViewProps {
  episode: Episode;
  onOutlineApproved: (updatedEp: Episode, options?: { autoGenerateAll?: boolean }) => void;
  onRefresh: () => void;
  onOpenModuleManager?: () => void;
}

export const OrchestratorView: React.FC<OrchestratorViewProps> = ({
  episode,
  onOutlineApproved,
  onRefresh,
  onOpenModuleManager
}) => {
  const [premise, setPremise] = useState(episode.premise || '');
  const [targetScenes, setTargetScenes] = useState<number>(5);
  const [isGenerating, setIsGenerating] = useState(false);
  const [isApproving, setIsApproving] = useState(false);
  const [isSavingOutline, setIsSavingOutline] = useState(false);
  const [showJsonInjection, setShowJsonInjection] = useState(false);
  const [injectedJsonText, setInjectedJsonText] = useState('');
  const [jsonError, setJsonError] = useState<string | null>(null);
  const [jsonValidCount, setJsonValidCount] = useState<number | null>(null);
  const [isImportingDirect, setIsImportingDirect] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [smartPace, setSmartPace] = useState<boolean>(true);
  const [useAiPacingOnImport, setUseAiPacingOnImport] = useState<boolean>(false);

  const outline = episode.outline_data;
  const [beats, setBeats] = useState<string[]>(outline?.narrative_beats || []);
  const [scenePlans, setScenePlans] = useState<ScenePlanItem[]>(outline?.scene_plans || []);
  const [primarySetting, setPrimarySetting] = useState<string>(outline?.primary_setting || '');

  useEffect(() => {
    if (outline?.narrative_beats) {
      setBeats(outline.narrative_beats);
    }
    if (outline?.scene_plans) {
      setScenePlans(outline.scene_plans);
    } else if (outline?.narrative_beats) {
      setScenePlans([]);
    }
    if (outline?.primary_setting) {
      setPrimarySetting(outline.primary_setting);
    }
  }, [outline]);

  const handleJsonChange = (val: string) => {
    setInjectedJsonText(val);
    if (!val.trim()) {
      setJsonError(null);
      setJsonValidCount(null);
      return;
    }
    try {
      const parsed = JSON.parse(val);
      setJsonError(null);
      if (Array.isArray(parsed)) {
        setJsonValidCount(parsed.length);
        if (parsed.length > 0 && parsed.length <= 25) {
          setTargetScenes(parsed.length);
        }
      } else if (typeof parsed === 'object' && parsed !== null) {
        if (Array.isArray(parsed.scenes)) {
          setJsonValidCount(parsed.scenes.length);
          if (parsed.scenes.length > 0 && parsed.scenes.length <= 25) {
            setTargetScenes(parsed.scenes.length);
          }
        } else if (Array.isArray(parsed.dialogues)) {
          setJsonValidCount(parsed.dialogues.length);
        } else {
          setJsonValidCount(1);
        }
      }
    } catch (e: any) {
      setJsonError(e.message || 'Invalid JSON syntax');
      setJsonValidCount(null);
    }
  };

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (event) => {
      const text = event.target?.result as string;
      if (text) {
        handleJsonChange(text);
        setShowJsonInjection(true);
      }
    };
    reader.readAsText(file);
  };

  const handleLoadTemplate = (type: 'dialogue' | 'scenes' | 'outline') => {
    const c0 = episode.characters[0]?.name || 'Veena';
    const c1 = episode.characters[1]?.name || 'Pappu';
    if (type === 'dialogue') {
      const sample = [
        { speaker: c0, line: `Bhabhi ji, darwaza kholiye! Aaj doodh bahut gaadha hai.` },
        { speaker: c1, line: `[amused] Pappu, roz yahi bolte ho. Pehle check karne do.` },
        { speaker: c0, line: `[thought] Malai dekhkar nazar hatana mushkil ho jaaye.` }
      ];
      handleJsonChange(JSON.stringify(sample, null, 2));
    } else if (type === 'scenes') {
      const sample = [
        {
          heading: `Scene 1: Front Veranda - Morning`,
          dialogue: `S0: [urgent] Darwaza kholiye, delivery time ho gaya!\nS1: [calm] Aa rahi hoon Pappu.`
        },
        {
          heading: `Scene 2: Handing Over the Milk Bottle`,
          dialogue: `S0: Aaj cream ki thick layer dekhiye.\nS1: [thought] He is always teasing with a smile.`
        }
      ];
      handleJsonChange(JSON.stringify(sample, null, 2));
    } else if (type === 'outline') {
      const sample = {
        title: "The Morning Delivery",
        primary_setting: "Shaded front veranda of a quiet neighborhood home with potted plants, brass doorbell, and morning sunlight.",
        scenes: [
          { dialogue: `S0: [urgent] Bhabhi ji!\nS1: [calm] Haan Pappu.` },
          { dialogue: `S0: Aaj doodh bahut fresh hai.\nS1: [amused] Kal dekhte hain consistency kaisi hai.` }
        ]
      };
      handleJsonChange(JSON.stringify(sample, null, 2));
    }
  };

  const handleDirectImport = async () => {
    if (!injectedJsonText.trim()) return;
    try {
      setIsImportingDirect(true);
      const parsed = JSON.parse(injectedJsonText.trim());
      const updatedEp = await api.importScript(episode.id, parsed, smartPace, useAiPacingOnImport);
      onOutlineApproved(updatedEp);
    } catch (err: any) {
      console.error(err);
      setJsonError(err.response?.data?.detail || err.message || 'Direct import failed');
    } finally {
      setIsImportingDirect(false);
    }
  };

  const handleRunOrchestrator = async () => {
    try {
      setIsGenerating(true);
      setActionError(null);
      await api.updateEpisode(episode.id, { premise });
      let parsedInjected = null;
      if (injectedJsonText.trim() && !jsonError) {
        try {
          parsedInjected = JSON.parse(injectedJsonText.trim());
        } catch {
          // invalid handled
        }
      }
      await api.orchestrateStoryline(episode.id, targetScenes, parsedInjected, smartPace);
      onRefresh();
    } catch (err: any) {
      console.error(err);
      setActionError(err.response?.data?.detail || err.message || 'Orchestrator failed to generate outline');
    } finally {
      setIsGenerating(false);
    }
  };

  const _syncPlanArray = (nextBeats: string[], nextPlans: ScenePlanItem[]): ScenePlanItem[] => {
    return nextBeats.map((b, i) => {
      const existing = nextPlans[i];
      if (existing) {
        return { ...existing, scene_number: i + 1, beat: b };
      }
      return {
        scene_number: i + 1,
        beat: b,
        location_anchor: primarySetting ? primarySetting.slice(0, 60) : `Slide ${i + 1}`,
        pace_action: 'kept',
        source_scene_numbers: [i + 1],
        pace_reason: '',
      };
    });
  };

  const handleBeatChange = (index: number, val: string) => {
    const updated = [...beats];
    updated[index] = val;
    setBeats(updated);
    if (scenePlans.length > 0) {
      const nextPlans = _syncPlanArray(updated, scenePlans);
      nextPlans[index] = { ...nextPlans[index], beat: val };
      setScenePlans(nextPlans);
    }
  };

  const handleAddBeat = () => {
    const nextNum = beats.length + 1;
    const newBeat = `Scene ${nextNum}: Dramatic beat description`;
    const nextBeats = [...beats, newBeat];
    setBeats(nextBeats);
    if (scenePlans.length > 0) {
      setScenePlans([
        ..._syncPlanArray(beats, scenePlans),
        {
          scene_number: nextNum,
          beat: newBeat,
          pace_action: 'created',
          source_scene_numbers: [],
          pace_reason: 'Added manually during Checkpoint 1 review.',
        },
      ]);
    }
  };

  const handleRemoveBeat = (index: number) => {
    const updated = beats.filter((_, i) => i !== index);
    setBeats(updated);
    if (scenePlans.length > 0) {
      const filtered = scenePlans.filter((_, i) => i !== index);
      setScenePlans(_syncPlanArray(updated, filtered));
    }
  };

  const handleSplitBeat = (index: number) => {
    const origBeat = beats[index] || `Scene ${index + 1}`;
    const cleanOrig = origBeat.replace(/^Scene\s*\d+\s*[:\-–—]?\s*/i, '').trim();
    const partABeat = `Scene ${index + 1} (Part A): ${cleanOrig}`;
    const partBBeat = `Scene ${index + 2} (Part B): Visual cut / next action following ${cleanOrig.slice(0, 60)}`;
    const nextBeats = [
      ...beats.slice(0, index),
      partABeat,
      partBBeat,
      ...beats.slice(index + 1),
    ];

    const origPlan: ScenePlanItem = scenePlans[index] || {
      scene_number: index + 1,
      beat: origBeat,
      source_scene_numbers: [index + 1],
    };
    const origDialogueLines = (origPlan.dialogue_slice || '').split(/\r?\n/).filter((l) => l.trim());
    const mid = Math.ceil(origDialogueLines.length / 2);
    const dlgA = origDialogueLines.slice(0, mid).join('\n');
    const dlgB = origDialogueLines.slice(mid).join('\n');
    const srcNums = origPlan.source_scene_numbers?.length ? origPlan.source_scene_numbers : [index + 1];

    const planA: ScenePlanItem = {
      ...origPlan,
      beat: partABeat,
      pace_action: 'split',
      source_scene_numbers: srcNums,
      pace_reason: 'Manually split into two distinct visual shots in Checkpoint 1.',
      dialogue_slice: dlgA,
    };
    const planB: ScenePlanItem = {
      scene_number: index + 2,
      beat: partBBeat,
      location_anchor: origPlan.location_anchor ? `${origPlan.location_anchor} (Next Angle / Area)` : 'Next Visual Location',
      visual_shot: `New camera shot following ${cleanOrig.slice(0, 80)}`,
      pace_action: 'split',
      source_scene_numbers: srcNums,
      pace_reason: 'Manually split into two distinct visual shots in Checkpoint 1.',
      dialogue_slice: dlgB,
    };
    const basePlans = scenePlans.length > 0 ? scenePlans : _syncPlanArray(beats, []);
    const nextPlans = [
      ...basePlans.slice(0, index),
      planA,
      planB,
      ...basePlans.slice(index + 1),
    ];
    setBeats(nextBeats);
    setScenePlans(_syncPlanArray(nextBeats, nextPlans));
  };

  const handleMergeBeatWithNext = (index: number) => {
    if (index >= beats.length - 1) return;
    const beatA = beats[index] || '';
    const beatB = beats[index + 1] || '';
    const cleanA = beatA.replace(/^Scene\s*\d+\s*[:\-–—]?\s*/i, '').trim();
    const cleanB = beatB.replace(/^Scene\s*\d+\s*[:\-–—]?\s*/i, '').trim();
    const mergedBeat = `Scene ${index + 1}: ${cleanA}${cleanB ? ` + ${cleanB}` : ''}`;

    const nextBeats = [
      ...beats.slice(0, index),
      mergedBeat,
      ...beats.slice(index + 2),
    ];

    const basePlans = scenePlans.length > 0 ? scenePlans : _syncPlanArray(beats, []);
    const planA = basePlans[index] || { scene_number: index + 1, beat: beatA, source_scene_numbers: [index + 1] };
    const planB = basePlans[index + 1] || { scene_number: index + 2, beat: beatB, source_scene_numbers: [index + 2] };
    const combinedDlg = [planA.dialogue_slice, planB.dialogue_slice].filter(Boolean).join('\n');
    const combinedSources = Array.from(
      new Set([...(planA.source_scene_numbers || [index + 1]), ...(planB.source_scene_numbers || [index + 2])])
    );

    const aLinesCount = (planA.dialogue_slice || '').split(/\r?\n/).filter((l) => l.trim()).length;
    let mergedSfx = planA.sfx_prompt || planB.sfx_prompt || null;
    let mergedTiming = planA.sfx_timing || planB.sfx_timing || null;
    if (!planA.sfx_prompt && planB.sfx_prompt && aLinesCount > 0) {
      mergedTiming = {
        mode: 'between',
        after_turn_index: Math.max(0, aLinesCount - 1),
        gap_sec: 1.0,
        insert_pause: true,
        volume: 0.85,
      };
    }

    const mergedPlan: ScenePlanItem = {
      ...planA,
      beat: mergedBeat,
      pace_action: 'merged',
      source_scene_numbers: combinedSources,
      pace_reason: 'Merged two static consecutive shots sharing the same setting in Checkpoint 1.',
      dialogue_slice: combinedDlg,
      sfx_prompt: mergedSfx,
      sfx_timing: mergedTiming,
    };

    const nextPlans = [
      ...basePlans.slice(0, index),
      mergedPlan,
      ...basePlans.slice(index + 2),
    ];
    setBeats(nextBeats);
    setScenePlans(_syncPlanArray(nextBeats, nextPlans));
  };

  const buildSyncedOutlineData = () => {
    if (!outline) return undefined;
    const syncedPlans = scenePlans.length > 0 ? _syncPlanArray(beats, scenePlans) : undefined;
    const splitSources = new Set<number>();
    let mergedCount = 0;
    const notes: string[] = [];
    (syncedPlans || []).forEach((p) => {
      if (p.pace_action === 'split') {
        (p.source_scene_numbers || [p.scene_number]).forEach((n) => splitSources.add(n));
      } else if (p.pace_action === 'merged') {
        mergedCount += 1;
      }
      if (p.pace_reason && !notes.includes(p.pace_reason)) {
        notes.push(p.pace_reason);
      }
    });
    return {
      ...outline,
      narrative_beats: beats,
      primary_setting: primarySetting,
      ...(syncedPlans
        ? {
            scene_plans: syncedPlans,
            optimization_summary: {
              original_scene_count: outline.optimization_summary?.original_scene_count ?? beats.length,
              optimized_scene_count: beats.length,
              split_count: splitSources.size,
              merged_count: mergedCount,
              notes,
            },
          }
        : {}),
    };
  };

  const handleSaveOutline = async () => {
    if (!outline) return;
    try {
      setIsSavingOutline(true);
      await api.updateEpisode(episode.id, {
        outline_data: buildSyncedOutlineData()
      });
      onRefresh();
    } catch (err) {
      console.error(err);
    } finally {
      setIsSavingOutline(false);
    }
  };

  const handleApproveOutline = async (mode: 'first_only' | 'empty' = 'first_only') => {
    try {
      setIsApproving(true);
      setActionError(null);
      if (outline) {
        // Save current beats, visual shot plans & primary setting first
        await api.updateEpisode(episode.id, {
          outline_data: buildSyncedOutlineData()
        });
      }
      const updated = await api.approveOutline(episode.id, mode);
      onOutlineApproved(updated, { autoGenerateAll: mode === 'empty' });
    } catch (err: any) {
      console.error(err);
      setActionError(err.response?.data?.detail || err.message || 'Failed to approve outline and start screenplay');
    } finally {
      setIsApproving(false);
    }
  };

  return (
    <div className="space-y-6 max-w-4xl mx-auto">
      {/* Premise & Requirement Intake Box */}
      <div className="bg-[#121826] border border-slate-800 rounded-2xl p-5 space-y-4">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <Sparkles className="w-5 h-5 text-cyan-400" />
            <h3 className="font-bold text-white text-base">Orchestrator Requirement Intake</h3>
          </div>
          {onOpenModuleManager && (
            <button
              onClick={onOpenModuleManager}
              className="flex items-center gap-1.5 px-3 py-1 rounded-lg bg-slate-900 hover:bg-slate-850 border border-slate-800 text-slate-300 hover:text-white text-xs transition"
              title="Configure LLM Endpoint & API Keys"
            >
              <Cpu className="w-3.5 h-3.5 text-emerald-400" />
              <span>AI Model Settings</span>
            </button>
          )}
        </div>

        <div className="p-3 rounded-xl bg-slate-900/60 border border-slate-800/80 flex items-center justify-between text-xs text-slate-400">
          <div className="flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
            <span>
              The Orchestrator weaves your premise and featured cast members (<strong className="text-white">{episode.characters.map(c => `@${c.name}`).join(', ') || 'No characters cast yet'}</strong>) into production-ready narrative beats.
            </span>
          </div>
          {onOpenModuleManager && (
            <button
              onClick={onOpenModuleManager}
              className="text-cyan-400 hover:text-cyan-300 font-semibold text-[11px] underline underline-offset-2 shrink-0 ml-2"
            >
              Configure Ollama / Cloud LLM
            </button>
          )}
        </div>

        <MentionInput
          value={premise}
          onChange={setPremise}
          characters={episode.characters}
          placeholder="e.g. A gripping mystery where @CharacterName uncovers an anomalous signal..."
          rows={4}
        />

        {/* Optional Smart Script JSON Injection */}
        <div className="pt-2 border-t border-slate-800/80">
          <div className="flex items-center justify-between">
            <button
              type="button"
              onClick={() => setShowJsonInjection(!showJsonInjection)}
              className="flex items-center gap-2 text-xs font-semibold text-slate-300 hover:text-cyan-400 transition cursor-pointer py-1"
            >
              <Code2 className="w-4 h-4 text-cyan-400" />
              <span>Inject Custom Dialogue / Screenplay JSON (Optional)</span>
              {injectedJsonText.trim() && (
                <span className="text-[10px] px-2 py-0.5 rounded-full bg-cyan-500/15 text-cyan-300 border border-cyan-500/30">
                  {jsonValidCount !== null ? `${jsonValidCount} item(s)` : 'Active'}
                </span>
              )}
              {showJsonInjection ? <ChevronUp className="w-3.5 h-3.5 text-slate-400" /> : <ChevronDown className="w-3.5 h-3.5 text-slate-400" />}
            </button>

            {showJsonInjection && (
              <label className="flex items-center gap-1.5 text-[11px] px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 hover:text-white transition cursor-pointer" title="Upload JSON script file">
                <Upload className="w-3.5 h-3.5 text-cyan-400" />
                <span>Upload .json</span>
                <input
                  type="file"
                  accept=".json,application/json"
                  className="hidden"
                  onChange={handleFileUpload}
                />
              </label>
            )}
          </div>

          {showJsonInjection && (
            <div className="mt-3 p-4 rounded-xl bg-slate-950/80 border border-slate-800 space-y-3 animate-fade-in">
              <div className="text-xs text-slate-400 leading-relaxed">
                <p>
                  <strong className="text-cyan-300">Smart Ingestion:</strong> Your JSON does <span className="underline text-slate-200">not</span> need to have everything! Provide whatever you have (e.g. raw dialogues or rough scene ideas)—the Smart Orchestrator will preserve your words and automatically create all missing visual prompts, facial expressions, common background setting, and character slots.
                </p>
              </div>

              {/* Quick Template Presets */}
              <div className="flex items-center gap-2 flex-wrap text-[11px]">
                <span className="text-slate-400 font-medium">Quick Templates:</span>
                <button
                  type="button"
                  onClick={() => handleLoadTemplate('dialogue')}
                  className="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-cyan-300 border border-slate-700 transition cursor-pointer"
                >
                  Dialogue Only
                </button>
                <button
                  type="button"
                  onClick={() => handleLoadTemplate('scenes')}
                  className="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-cyan-300 border border-slate-700 transition cursor-pointer"
                >
                  Scene Drafts
                </button>
                <button
                  type="button"
                  onClick={() => handleLoadTemplate('outline')}
                  className="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-cyan-300 border border-slate-700 transition cursor-pointer"
                >
                  Story Beats & Setting
                </button>
                {injectedJsonText.trim() && (
                  <button
                    type="button"
                    onClick={() => { setInjectedJsonText(''); setJsonError(null); setJsonValidCount(null); }}
                    className="px-2 py-0.5 rounded bg-slate-900 hover:bg-slate-800 text-slate-400 hover:text-red-400 transition ml-auto cursor-pointer"
                  >
                    Clear
                  </button>
                )}
              </div>

              {/* JSON Textarea */}
              <textarea
                value={injectedJsonText}
                onChange={(e) => handleJsonChange(e.target.value)}
                placeholder={`[\n  { "speaker": "${episode.characters[0]?.name || 'Character1'}", "line": "Spoken dialogue line here..." },\n  { "speaker": "${episode.characters[1]?.name || 'Character2'}", "line": "Response line..." }\n]`}
                rows={7}
                className="w-full p-3 rounded-xl bg-slate-900 border border-slate-700/80 focus:border-cyan-400 focus:ring-1 focus:ring-cyan-400/30 text-slate-100 font-mono text-xs leading-relaxed focus:outline-none transition resize-y"
              />

              {/* Validation Feedback & Action Buttons */}
              <div className="flex items-center justify-between gap-3 flex-wrap pt-1">
                <div className="text-[11px]">
                  {jsonError ? (
                    <span className="flex items-center gap-1.5 text-red-400 font-medium">
                      <AlertCircle className="w-3.5 h-3.5 shrink-0" />
                      {jsonError}
                    </span>
                  ) : jsonValidCount !== null ? (
                    <span className="flex items-center gap-1.5 text-emerald-400 font-medium">
                      <Check className="w-3.5 h-3.5 shrink-0" />
                      Valid JSON ({jsonValidCount} scene(s) / dialogue items detected)
                    </span>
                  ) : (
                    <span className="text-slate-500">Paste or upload custom JSON script</span>
                  )}
                </div>

                {injectedJsonText.trim() && !jsonError && (
                  <div className="flex items-center gap-2.5 flex-wrap">
                    <label
                      className="flex items-center gap-1.5 text-[11px] text-slate-300 cursor-pointer px-2 py-1 rounded-lg bg-slate-900 border border-slate-800 hover:border-slate-700"
                      title="Optionally use LLM analysis on raw JSON during Direct Import for semantic shot splitting/merging"
                    >
                      <input
                        type="checkbox"
                        checked={useAiPacingOnImport}
                        onChange={(e) => setUseAiPacingOnImport(e.target.checked)}
                        className="accent-cyan-500 rounded"
                      />
                      <span>Use AI Pacing</span>
                    </label>
                    <button
                      type="button"
                      onClick={handleDirectImport}
                      disabled={isImportingDirect || isGenerating}
                      className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/30 text-emerald-300 text-xs font-semibold transition disabled:opacity-50 cursor-pointer"
                      title={
                        useAiPacingOnImport
                          ? 'Run AI visual shot split/merge and create scenes directly'
                          : 'Directly create scenes with deterministic visual split/merge (0 LLM tokens)'
                      }
                    >
                      <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
                      <span>
                        {isImportingDirect
                          ? 'Importing...'
                          : useAiPacingOnImport
                            ? 'Import w/ AI Split & Merge'
                            : 'Direct Import (Bypass AI)'}
                      </span>
                    </button>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>

        {/* Scene Count Controls, Smart Pacing Toggle & Run Button */}
        <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
          <div className="flex flex-wrap items-center gap-2.5">
            <span className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
              <Sliders className="w-3.5 h-3.5 text-cyan-400" />
              {smartPace ? 'Target Scenes (Guideline):' : 'Target Scenes (Strict):'}
            </span>
            <div className="flex items-center gap-1 bg-slate-900 border border-slate-800 rounded-lg p-1">
              {[3, 5, 7, 10].map((num) => (
                <button
                  key={num}
                  type="button"
                  onClick={() => setTargetScenes(num)}
                  className={`px-2.5 py-1 rounded text-xs font-bold transition ${
                    targetScenes === num
                      ? "bg-cyan-500 text-white shadow-sm"
                      : "text-slate-400 hover:text-white hover:bg-slate-800"
                  }`}
                >
                  {num}
                </button>
              ))}
              <div className="flex items-center gap-1 pl-1 ml-1 border-l border-slate-800">
                <button
                  type="button"
                  onClick={() => setTargetScenes(Math.max(1, targetScenes - 1))}
                  className="w-6 h-6 flex items-center justify-center rounded bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs transition"
                  title="Decrease scenes"
                >
                  <Minus className="w-3 h-3" />
                </button>
                <span className="w-6 text-center text-xs font-mono font-bold text-cyan-300">
                  {targetScenes}
                </span>
                <button
                  type="button"
                  onClick={() => setTargetScenes(Math.min(25, targetScenes + 1))}
                  className="w-6 h-6 flex items-center justify-center rounded bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs transition"
                  title="Increase scenes"
                >
                  <Plus className="w-3 h-3" />
                </button>
              </div>
            </div>

            <button
              type="button"
              onClick={() => setSmartPace(!smartPace)}
              className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border text-[11px] font-semibold transition cursor-pointer ${
                smartPace
                  ? 'bg-amber-500/15 border-amber-500/40 text-amber-300'
                  : 'bg-slate-900 border-slate-800 text-slate-400 hover:text-slate-200'
              }`}
              title="Automatically split multi-shot scenes (e.g., sofa talk -> doorbell/open door) and merge static consecutive scenes sharing the same background"
            >
              <Wand2 className="w-3.5 h-3.5" />
              <span>Smart Split &amp; Merge: {smartPace ? 'ON' : 'OFF'}</span>
            </button>
          </div>

          <button
            onClick={handleRunOrchestrator}
            disabled={isGenerating || (!premise.trim() && !injectedJsonText.trim()) || Boolean(jsonError)}
            className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 hover:from-cyan-400 hover:to-blue-500 text-white font-semibold text-xs shadow-lg shadow-cyan-500/20 transition disabled:opacity-50 cursor-pointer"
          >
            <Sparkles className={`w-4 h-4 ${isGenerating ? 'animate-spin' : ''}`} />
            <span>
              {isGenerating
                ? (injectedJsonText.trim() ? "Smart Orchestrating with Script..." : "Synthesizing Outline...")
                : (injectedJsonText.trim()
                    ? `Smart Orchestrate JSON (${smartPace ? '~' : ''}${targetScenes} Scenes)`
                    : `Run Orchestrator (${smartPace ? '~' : ''}${targetScenes} Scenes)`)}
            </span>
          </button>
        </div>
      </div>

      {actionError && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{actionError}</span>
        </div>
      )}

      {/* Generated Outline & Approval Checkpoint 1 */}
      {outline && (
        <div className="bg-[#121826] border border-slate-800 rounded-2xl p-6 space-y-5 animate-fade-in">
          <div className="flex items-center justify-between pb-3 border-b border-slate-800">
            <div className="flex items-center gap-2.5">
              <BookOpen className="w-5 h-5 text-cyan-400" />
              <h3 className="font-bold text-white text-base">Checkpoint 1: Story Treatment Review</h3>
            </div>
            <span className="text-xs font-semibold px-2.5 py-1 rounded bg-cyan-500/10 text-cyan-400 border border-cyan-500/20">
              Pending Approval
            </span>
          </div>

          <div className="space-y-4">
            <div>
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Episode Title</span>
              <h2 className="text-xl font-extrabold text-white mt-1">{outline.title || episode.title}</h2>
            </div>

            {outline.logline && (
              <div className="bg-slate-900/60 border border-slate-800/80 rounded-xl p-3.5">
                <span className="text-[10px] font-bold text-cyan-400 uppercase tracking-wider block mb-1">Logline</span>
                <p className="text-xs text-slate-200 leading-relaxed font-medium">{outline.logline}</p>
              </div>
            )}

            {/* Common Supporting Background Environment */}
            <div className="bg-slate-900/60 border border-amber-500/30 rounded-xl p-3.5 space-y-1.5">
              <span className="text-[10px] font-bold text-amber-400 uppercase tracking-wider flex items-center gap-1.5">
                <MapPin className="w-3.5 h-3.5 text-amber-400" />
                Common Supporting Background / Primary Setting (Consistent across all scenes)
              </span>
              <textarea
                value={primarySetting}
                onChange={(e) => setPrimarySetting(e.target.value)}
                placeholder="Describe the shared background environment (e.g. A bustling traditional open-air Indian vegetable market with wooden crates, colorful awnings, and cobblestone street)..."
                rows={2}
                className="w-full bg-slate-950/80 border border-slate-800 focus:border-amber-500/50 rounded-lg p-2.5 text-xs text-slate-200 focus:outline-hidden transition resize-y font-sans leading-relaxed"
              />
              <span className="text-[10px] text-slate-400 block">
                This environment will be enforced in every scene's image generation with deep depth of field to guarantee consistent, visible surroundings.
              </span>
            </div>

            {outline.synopsis && (
              <div>
                <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Synopsis</span>
                <p className="text-xs text-slate-300 leading-relaxed mt-1">{outline.synopsis}</p>
              </div>
            )}

            <div>
              <div className="flex items-center justify-between mb-2">
                <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider block">
                  Narrative Scene Beats ({beats.length})
                </span>
                <button
                  type="button"
                  onClick={handleAddBeat}
                  className="flex items-center gap-1 text-[11px] font-semibold text-cyan-400 hover:text-cyan-300 px-2 py-1 rounded bg-cyan-500/10 border border-cyan-500/20 transition"
                  title="Add a new scene beat"
                >
                  <Plus className="w-3.5 h-3.5" />
                  <span>Add Scene Beat</span>
                </button>
              </div>

              {outline.optimization_summary &&
                (outline.optimization_summary.split_count > 0 ||
                  outline.optimization_summary.merged_count > 0 ||
                  outline.optimization_summary.original_scene_count !== beats.length) && (
                <div className="mb-3 p-3 rounded-xl bg-amber-500/10 border border-amber-500/30 text-xs text-amber-200 space-y-1">
                  <div className="flex items-center gap-2 font-semibold">
                    <Wand2 className="w-3.5 h-3.5 text-amber-400 shrink-0" />
                    <span>
                      Visual Shot Pacing Applied: {outline.optimization_summary.original_scene_count} input → {beats.length} slides
                      {' '}({outline.optimization_summary.split_count} split, {outline.optimization_summary.merged_count} merged)
                    </span>
                  </div>
                  {outline.optimization_summary.notes?.length > 0 && (
                    <ul className="list-disc list-inside text-[11px] text-amber-200/80 pl-1 space-y-0.5">
                      {outline.optimization_summary.notes.slice(0, 5).map((note, nIdx) => (
                        <li key={nIdx}>{note}</li>
                      ))}
                    </ul>
                  )}
                </div>
              )}

              <div className="space-y-2.5">
                {beats.map((beat, idx) => {
                  const plan = scenePlans[idx];
                  const actionTag = plan?.pace_action;
                  return (
                    <div key={idx} className="bg-slate-900/60 p-2.5 rounded-xl border border-slate-800 text-xs text-slate-300 group hover:border-slate-700 transition space-y-1.5">
                      <div className="flex items-start gap-2.5">
                        <span className="w-6 h-6 rounded-full bg-cyan-500/20 text-cyan-400 flex items-center justify-center font-mono font-bold text-[11px] shrink-0 mt-1">
                          {idx + 1}
                        </span>
                        <div className="flex-1 space-y-1">
                          {(actionTag === 'split' || actionTag === 'merged' || plan?.location_anchor) && (
                            <div className="flex flex-wrap items-center gap-1.5 px-1">
                              {actionTag === 'split' && (
                                <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-500/30 uppercase">
                                  SPLIT SHOT
                                </span>
                              )}
                              {actionTag === 'merged' && (
                                <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-violet-500/20 text-violet-300 border border-violet-500/30 uppercase">
                                  MERGED STATIC
                                </span>
                              )}
                              {plan?.location_anchor && (
                                <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-cyan-300 border border-slate-700 flex items-center gap-1">
                                  <MapPin className="w-2.5 h-2.5" />
                                  {plan.location_anchor}
                                </span>
                              )}
                            </div>
                          )}
                          <textarea
                            value={beat}
                            onChange={(e) => handleBeatChange(idx, e.target.value)}
                            rows={2}
                            className="w-full bg-transparent text-xs text-slate-200 border border-transparent hover:border-slate-750 focus:border-cyan-500/50 focus:bg-slate-950/60 rounded-lg p-1.5 focus:outline-none transition resize-y font-normal leading-relaxed"
                            placeholder={`Scene ${idx + 1} description...`}
                          />
                          {plan?.pace_reason && (
                            <p className="text-[10px] text-slate-400 px-1.5 italic">
                              {plan.pace_reason}
                            </p>
                          )}
                        </div>
                        <div className="flex items-center gap-1 shrink-0 pt-0.5">
                          <button
                            type="button"
                            onClick={() => handleSplitBeat(idx)}
                            className="opacity-50 group-hover:opacity-100 p-1.5 rounded-lg hover:bg-amber-500/20 text-slate-400 hover:text-amber-300 transition"
                            title="Manually split this scene into 2 separate shots"
                          >
                            <Scissors className="w-3.5 h-3.5" />
                          </button>
                          {idx < beats.length - 1 && (
                            <button
                              type="button"
                              onClick={() => handleMergeBeatWithNext(idx)}
                              className="opacity-50 group-hover:opacity-100 p-1.5 rounded-lg hover:bg-violet-500/20 text-slate-400 hover:text-violet-300 transition"
                              title="Merge this scene with the next scene (same static background)"
                            >
                              <GitMerge className="w-3.5 h-3.5" />
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => handleRemoveBeat(idx)}
                            className="opacity-40 group-hover:opacity-100 p-1.5 rounded-lg hover:bg-rose-500/20 text-slate-400 hover:text-rose-400 transition"
                            title="Delete this scene beat"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                })}

                {beats.length === 0 && (
                  <div className="text-center py-6 border border-dashed border-slate-800 rounded-xl text-slate-500 text-xs">
                    No narrative beats present. Click "Add Scene Beat" above or re-run the Orchestrator.
                  </div>
                )}
              </div>
            </div>
          </div>

          {/* Action Approval */}
          <div className="pt-4 border-t border-slate-800 flex items-center justify-between">
            <div className="flex items-center gap-3">
              <button
                onClick={handleRunOrchestrator}
                disabled={isGenerating}
                className="text-xs font-medium text-slate-400 hover:text-white transition"
              >
                Re-generate with AI
              </button>
              <button
                onClick={handleSaveOutline}
                disabled={isSavingOutline}
                className="flex items-center gap-1.5 text-xs font-medium text-slate-400 hover:text-cyan-400 transition"
                title="Save manual changes to the outline"
              >
                <Save className="w-3.5 h-3.5" />
                <span>{isSavingOutline ? "Saving..." : "Save Edits"}</span>
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                onClick={() => handleApproveOutline('empty')}
                disabled={isApproving || beats.length === 0}
                className="flex items-center gap-2 px-4 py-2.5 rounded-xl bg-cyan-500/15 hover:bg-cyan-500/25 border border-cyan-500/30 text-cyan-300 font-semibold text-xs transition disabled:opacity-50"
                title="Generate all planned slides sequentially 1-by-1 in the Screenplay Studio"
              >
                <Sparkles className="w-4 h-4" />
                <span>{isApproving ? "Preparing..." : `Generate All 1-by-1 (${beats.length} Slides)`}</span>
              </button>

              <button
                type="button"
                onClick={() => handleApproveOutline('first_only')}
                disabled={isApproving || beats.length === 0}
                className="flex items-center gap-2 px-6 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-white font-bold text-xs shadow-lg shadow-emerald-500/20 transition disabled:opacity-50"
                title="Generate Slide 1 first so you can review and refine each slide before generating the next"
              >
                <CheckCircle2 className="w-4 h-4" />
                <span>{isApproving ? "Generating Slide 1..." : "Start Slide-by-Slide (Slide 1)"}</span>
                <ArrowRight className="w-4 h-4 ml-1" />
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
