import React, { useState } from 'react';
import { 
  Boxes, Plus, Check, Trash2, ExternalLink, Zap, 
  Cpu, Image as ImageIcon, Volume2, Music, Sparkles, AlertCircle, Settings
} from 'lucide-react';
import { ProviderModule } from '../types';
import { api } from '../api/client';

interface ModuleManagerModalProps {
  isOpen: boolean;
  onClose: () => void;
  modules: ProviderModule[];
  onRefresh: () => void;
}

export const ModuleManagerModal: React.FC<ModuleManagerModalProps> = ({
  isOpen,
  onClose,
  modules,
  onRefresh
}) => {
  const [selectedCategory, setSelectedCategory] = useState<'all' | 'image' | 'tts' | 'sfx' | 'llm'>('all');
  const [showAddForm, setShowAddForm] = useState(false);
  const [editingModuleId, setEditingModuleId] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  // Form fields
  const [name, setName] = useState('');
  const [category, setCategory] = useState<'image' | 'tts' | 'sfx' | 'llm'>('image');
  const [providerType, setProviderType] = useState<'gradio_space' | 'openai_compatible' | 'openrouter_tts' | 'mock'>('gradio_space');
  const [endpoint, setEndpoint] = useState('');
  const [modelName, setModelName] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [description, setDescription] = useState('');
  const [isActive, setIsActive] = useState(true);
  // Category-specific DB model parameters
  const [temperature, setTemperature] = useState('0.7');
  const [timeoutSeconds, setTimeoutSeconds] = useState('180');
  const [maxTokens, setMaxTokens] = useState('');
  const [imgSteps, setImgSteps] = useState('6');
  const [imgEnhance, setImgEnhance] = useState('Off');
  const [imgWidth, setImgWidth] = useState('1152');
  const [imgHeight, setImgHeight] = useState('2048');
  const [ttsFormat, setTtsFormat] = useState('mp3');
  const [ttsProviderOnly, setTtsProviderOnly] = useState('fish-audio');
  const [sfxSteps, setSfxSteps] = useState('8');
  const [sfxCfgScale, setSfxCfgScale] = useState('1.0');
  const [sfxSampler, setSfxSampler] = useState('pingpong');
  const [sfxDefaultDuration, setSfxDefaultDuration] = useState('3.0');

  if (!isOpen) return null;

  const filteredModules = selectedCategory === 'all'
    ? modules
    : modules.filter(m => m.category === selectedCategory);

  const applyParamDefaults = (cat: string, params?: Record<string, any> | null) => {
    const p = params || {};
    if (cat === 'llm') {
      setTemperature(p.temperature !== undefined ? String(p.temperature) : '0.7');
      setTimeoutSeconds(p.timeout_seconds !== undefined ? String(p.timeout_seconds) : '180');
      setMaxTokens(p.max_tokens ? String(p.max_tokens) : '');
    } else if (cat === 'image') {
      setImgSteps(p.steps !== undefined ? String(p.steps) : '6');
      setImgEnhance(p.enhance || 'Off');
      setImgWidth(p.custom_width !== undefined ? String(p.custom_width) : '1152');
      setImgHeight(p.custom_height !== undefined ? String(p.custom_height) : '2048');
    } else if (cat === 'tts') {
      setTtsFormat(p.response_format || 'mp3');
      setTtsProviderOnly(p.provider_only || 'fish-audio');
    } else if (cat === 'sfx') {
      setSfxSteps(p.steps !== undefined ? String(p.steps) : '8');
      setSfxCfgScale(p.cfg_scale !== undefined ? String(p.cfg_scale) : '1.0');
      setSfxSampler(p.sampler_type || 'pingpong');
      setSfxDefaultDuration(p.default_duration !== undefined ? String(p.default_duration) : '3.0');
    }
  };

  const buildParametersPayload = (cat: string): Record<string, any> => {
    if (cat === 'llm') {
      const out: Record<string, any> = {
        temperature: parseFloat(temperature) || 0.7,
        timeout_seconds: Math.max(10, parseFloat(timeoutSeconds) || 180),
      };
      const mt = parseInt(maxTokens, 10);
      if (!isNaN(mt) && mt > 0) out.max_tokens = mt;
      return out;
    }
    if (cat === 'image') {
      return {
        steps: Math.max(1, parseInt(imgSteps, 10) || 6),
        enhance: imgEnhance || 'Off',
        custom_width: Math.max(256, parseInt(imgWidth, 10) || 1152),
        custom_height: Math.max(256, parseInt(imgHeight, 10) || 2048),
      };
    }
    if (cat === 'tts') {
      return {
        response_format: ttsFormat.trim() || 'mp3',
        provider_only: ttsProviderOnly.trim() || 'fish-audio',
      };
    }
    if (cat === 'sfx') {
      return {
        steps: parseFloat(sfxSteps) || 8.0,
        cfg_scale: parseFloat(sfxCfgScale) || 1.0,
        sampler_type: sfxSampler.trim() || 'pingpong',
        default_duration: parseFloat(sfxDefaultDuration) || 3.0,
      };
    }
    return {};
  };

  const handleStartEdit = (mod: ProviderModule) => {
    setEditingModuleId(mod.id);
    setName(mod.name);
    setCategory(mod.category);
    setProviderType(mod.provider_type);
    setEndpoint(mod.endpoint || '');
    setModelName(mod.model_name || '');
    setApiKey(mod.api_key || '');
    setDescription(mod.description || '');
    setIsActive(mod.is_active);
    applyParamDefaults(mod.category, mod.parameters);
    setShowAddForm(true);
  };

  const handleStartCreate = () => {
    const nextCat = selectedCategory === 'all' ? 'image' : selectedCategory;
    setEditingModuleId(null);
    setName('');
    setCategory(nextCat);
    setProviderType(nextCat === 'llm' ? 'openai_compatible' : nextCat === 'tts' ? 'openrouter_tts' : 'gradio_space');
    setEndpoint('');
    setModelName('');
    setApiKey('');
    setDescription('');
    setIsActive(true);
    applyParamDefaults(nextCat, null);
    setShowAddForm(true);
  };

  const handleActivate = async (id: string) => {
    setActionError(null);
    try {
      await api.activateModule(id);
      onRefresh();
    } catch (err: any) {
      setActionError(err.response?.data?.detail || "Failed to activate module");
    }
  };

  const handleDelete = async (id: string, moduleName: string) => {
    if (!window.confirm(`Delete module "${moduleName}"?`)) return;
    setActionError(null);
    try {
      await api.deleteModule(id);
      onRefresh();
    } catch (err: any) {
      setActionError(err.response?.data?.detail || "Failed to delete module");
    }
  };

  const handleSaveModule = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;

    setIsSubmitting(true);
    setActionError(null);
    try {
      const parameters = buildParametersPayload(category);
      if (editingModuleId) {
        await api.updateModule(editingModuleId, {
          name: name.trim(),
          endpoint: endpoint.trim() || undefined,
          model_name: modelName.trim() || undefined,
          api_key: apiKey.trim(),
          parameters,
          description: description.trim() || undefined,
          is_active: isActive
        });
      } else {
        await api.createModule({
          name: name.trim(),
          category,
          provider_type: providerType,
          endpoint: endpoint.trim() || undefined,
          model_name: modelName.trim() || undefined,
          api_key: apiKey.trim() || undefined,
          parameters,
          description: description.trim() || undefined,
          is_active: isActive
        });
      }

      setEditingModuleId(null);
      setName('');
      setEndpoint('');
      setModelName('');
      setApiKey('');
      setDescription('');
      setShowAddForm(false);
      onRefresh();
    } catch (err: any) {
      setActionError(err.response?.data?.detail || "Failed to save module");
    } finally {
      setIsSubmitting(false);
    }
  };

  const getCategoryIcon = (cat: string) => {
    switch (cat) {
      case 'image':
        return <ImageIcon className="w-4 h-4 text-purple-400" />;
      case 'tts':
        return <Volume2 className="w-4 h-4 text-cyan-400" />;
      case 'sfx':
        return <Music className="w-4 h-4 text-amber-400" />;
      case 'llm':
        return <Cpu className="w-4 h-4 text-emerald-400" />;
      default:
        return <Boxes className="w-4 h-4 text-slate-400" />;
    }
  };

  const getCategoryBadge = (cat: string) => {
    switch (cat) {
      case 'image':
        return <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-purple-500/10 text-purple-400 border border-purple-500/20">IMAGE GENERATION</span>;
      case 'tts':
        return <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-cyan-500/10 text-cyan-400 border border-cyan-500/20">VOCAL DIALOGUE (TTS)</span>;
      case 'sfx':
        return <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-amber-500/10 text-amber-400 border border-amber-500/20">SOUND EFFECTS (SFX)</span>;
      case 'llm':
        return <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">ORCHESTRATOR / LLM</span>;
      default:
        return null;
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-sm animate-in fade-in duration-200">
      <div className="bg-[#121826] border border-slate-800 rounded-2xl w-full max-w-4xl max-h-[90vh] flex flex-col shadow-2xl overflow-hidden">
        {/* Header */}
        <div className="px-6 py-4 border-b border-slate-800 flex items-center justify-between bg-slate-900/50">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-tr from-cyan-500 to-blue-600 flex items-center justify-center shadow-lg shadow-cyan-500/20">
              <Boxes className="w-5 h-5 text-white" />
            </div>
            <div>
              <h3 className="font-bold text-white text-base flex items-center gap-2">
                Modular AI Engine & Provider Registry
              </h3>
              <p className="text-xs text-slate-400">
                Configure, add custom Gradio spaces, switch active AI models, or use local mock engines.
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="text-slate-400 hover:text-white p-1 rounded-lg hover:bg-slate-800 transition text-sm"
          >
            ✕
          </button>
        </div>

        {/* Action Error Banner */}
        {actionError && (
          <div className="mx-6 mt-4 p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{actionError}</span>
          </div>
        )}

        {/* Sub-header / Filter & Add Button */}
        <div className="px-6 py-3 border-b border-slate-800/80 flex flex-wrap items-center justify-between gap-3 bg-slate-950/40">
          {/* Category Tabs */}
          <div className="flex items-center gap-1.5 overflow-x-auto py-1">
            <button
              onClick={() => setSelectedCategory('all')}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition ${
                selectedCategory === 'all'
                  ? 'bg-slate-800 text-white border border-slate-700 shadow-sm'
                  : 'text-slate-400 hover:text-slate-200 hover:bg-slate-800/50'
              }`}
            >
              All Modules ({modules.length})
            </button>
            <button
              onClick={() => setSelectedCategory('image')}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition ${
                selectedCategory === 'image'
                  ? 'bg-purple-500/20 text-purple-300 border border-purple-500/40'
                  : 'text-slate-400 hover:text-slate-200 hover:bg-slate-800/50'
              }`}
            >
              <ImageIcon className="w-3.5 h-3.5" />
              <span>Image</span>
            </button>
            <button
              onClick={() => setSelectedCategory('tts')}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition ${
                selectedCategory === 'tts'
                  ? 'bg-cyan-500/20 text-cyan-300 border border-cyan-500/40'
                  : 'text-slate-400 hover:text-slate-200 hover:bg-slate-800/50'
              }`}
            >
              <Volume2 className="w-3.5 h-3.5" />
              <span>Vocals (TTS)</span>
            </button>
            <button
              onClick={() => setSelectedCategory('sfx')}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition ${
                selectedCategory === 'sfx'
                  ? 'bg-amber-500/20 text-amber-300 border border-amber-500/40'
                  : 'text-slate-400 hover:text-slate-200 hover:bg-slate-800/50'
              }`}
            >
              <Music className="w-3.5 h-3.5" />
              <span>SFX</span>
            </button>
            <button
              onClick={() => setSelectedCategory('llm')}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition ${
                selectedCategory === 'llm'
                  ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40'
                  : 'text-slate-400 hover:text-slate-200 hover:bg-slate-800/50'
              }`}
            >
              <Cpu className="w-3.5 h-3.5" />
              <span>LLM</span>
            </button>
          </div>

          {/* Add Module Button */}
          <button
            onClick={showAddForm ? () => setShowAddForm(false) : handleStartCreate}
            className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-white font-bold text-xs shadow-md shadow-cyan-500/20 transition shrink-0"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>{showAddForm ? 'Close Form' : 'Add Module'}</span>
          </button>
        </div>

        {/* Content Body */}
        <div className="flex-1 overflow-y-auto p-6 space-y-6">
          {/* Add / Edit Module Drawer / Form */}
          {showAddForm && (
            <form onSubmit={handleSaveModule} className="p-5 rounded-2xl bg-slate-900 border border-cyan-500/30 space-y-4 shadow-xl animate-in slide-in-from-top-2 duration-150">
              <div className="flex items-center justify-between border-b border-slate-800 pb-3">
                <div className="flex items-center gap-2">
                  <Sparkles className="w-4 h-4 text-cyan-400" />
                  <h4 className="text-sm font-bold text-white">
                    {editingModuleId ? "Configure AI Provider Module" : "Register New AI Provider Module"}
                  </h4>
                </div>
                <span className="text-[10px] text-slate-400">
                  {editingModuleId ? "Update endpoint, model, or API key credentials" : "Custom Hugging Face Space, OpenAI / Ollama endpoint, etc."}
                </span>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <label className="text-xs font-semibold text-slate-300 block mb-1">
                    Module Display Name *
                  </label>
                  <input
                    type="text"
                    required
                    value={name}
                    onChange={e => setName(e.target.value)}
                    placeholder="e.g. Local Ollama Llama-3 or Flux Dev"
                    className="w-full px-3 py-1.5 rounded-xl bg-slate-950 border border-slate-800 text-xs text-white focus:outline-none focus:border-cyan-500"
                  />
                </div>

                <div>
                  <label className="text-xs font-semibold text-slate-300 block mb-1">
                    Category *
                  </label>
                  <select
                    value={category}
                    onChange={e => setCategory(e.target.value as any)}
                    className="w-full px-3 py-1.5 rounded-xl bg-slate-950 border border-slate-800 text-xs text-white focus:outline-none focus:border-cyan-500"
                  >
                    <option value="image">Image Generation</option>
                    <option value="tts">Vocal Dialogues (TTS)</option>
                    <option value="sfx">Sound Effects (SFX)</option>
                    <option value="llm">Story Orchestrator / LLM</option>
                  </select>
                </div>

                <div>
                  <label className="text-xs font-semibold text-slate-300 block mb-1">
                    Driver / Provider Type *
                  </label>
                  <select
                    value={providerType}
                    onChange={e => setProviderType(e.target.value as any)}
                    className="w-full px-3 py-1.5 rounded-xl bg-slate-950 border border-slate-800 text-xs text-white focus:outline-none focus:border-cyan-500"
                  >
                    <option value="gradio_space">Hugging Face Gradio Space</option>
                    <option value="openrouter_tts">OpenRouter Audio Speech API (TTS)</option>
                    <option value="openai_compatible">OpenAI-Compatible REST API</option>
                  </select>
                </div>

                <div>
                  <label className="text-xs font-semibold text-slate-300 block mb-1">
                    Space Name or Endpoint URL
                  </label>
                  <input
                    type="text"
                    value={endpoint}
                    onChange={e => setEndpoint(e.target.value)}
                    placeholder={
                      providerType === 'gradio_space'
                        ? 'e.g. Viggle/Qwen-Image-2.1-viggle-turbo'
                        : providerType === 'openrouter_tts'
                        ? 'https://openrouter.ai/api/v1/audio/speech'
                        : 'e.g. http://localhost:11434/v1'
                    }
                    className="w-full px-3 py-1.5 rounded-xl bg-slate-950 border border-slate-800 text-xs text-white focus:outline-none focus:border-cyan-500"
                  />
                </div>

                <div>
                  <label className="text-xs font-semibold text-slate-300 block mb-1">
                    Model Name / API Identifier <span className="text-slate-500 font-normal">(Optional)</span>
                  </label>
                  <input
                    type="text"
                    value={modelName}
                    onChange={e => setModelName(e.target.value)}
                    placeholder={
                      providerType === 'openrouter_tts'
                        ? 'e.g. fish-audio/s3-pro:free'
                        : 'e.g. llama3.3:latest or gpt-4o-mini'
                    }
                    className="w-full px-3 py-1.5 rounded-xl bg-slate-950 border border-slate-800 text-xs text-white focus:outline-none focus:border-cyan-500"
                  />
                </div>

                <div>
                  <label className="text-xs font-semibold text-slate-300 block mb-1">
                    API Key / Bearer Token <span className="text-slate-500 font-normal">(Saved in Local SQLite / Supabase DB)</span>
                  </label>
                  <input
                    type="password"
                    value={apiKey}
                    onChange={e => setApiKey(e.target.value)}
                    placeholder="Paste OpenAI, OpenRouter, or custom key (not needed for HF Spaces using Token Pool)"
                    className="w-full px-3 py-1.5 rounded-xl bg-slate-950 border border-slate-800 text-xs text-white focus:outline-none focus:border-cyan-500"
                  />
                </div>
              </div>

              {/* DB-Stored Model Parameters */}
              <div className="p-3.5 rounded-xl bg-slate-950/60 border border-slate-800 space-y-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-bold text-cyan-300 uppercase tracking-wider">
                    Model Parameters (Saved in Database)
                  </span>
                  <span className="text-[10px] text-slate-500">Stored in Local SQLite / Supabase</span>
                </div>

                {category === 'llm' && (
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                    <div>
                      <label className="text-[11px] text-slate-400 block mb-1">Temperature</label>
                      <input
                        type="number"
                        step="0.1"
                        min="0"
                        max="2"
                        value={temperature}
                        onChange={e => setTemperature(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-xs text-white focus:outline-none focus:border-cyan-500"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] text-slate-400 block mb-1">Timeout (seconds)</label>
                      <input
                        type="number"
                        min="10"
                        max="600"
                        value={timeoutSeconds}
                        onChange={e => setTimeoutSeconds(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-xs text-white focus:outline-none focus:border-cyan-500"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] text-slate-400 block mb-1">Max Tokens (Optional)</label>
                      <input
                        type="number"
                        min="128"
                        placeholder="Auto"
                        value={maxTokens}
                        onChange={e => setMaxTokens(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-xs text-white focus:outline-none focus:border-cyan-500"
                      />
                    </div>
                  </div>
                )}

                {category === 'image' && (
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                    <div>
                      <label className="text-[11px] text-slate-400 block mb-1">Steps</label>
                      <input
                        type="number"
                        min="1"
                        max="50"
                        value={imgSteps}
                        onChange={e => setImgSteps(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-xs text-white focus:outline-none focus:border-cyan-500"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] text-slate-400 block mb-1">Enhance Prompt</label>
                      <select
                        value={imgEnhance}
                        onChange={e => setImgEnhance(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-xs text-white focus:outline-none focus:border-cyan-500"
                      >
                        <option value="Off">Off</option>
                        <option value="On">On</option>
                      </select>
                    </div>
                    <div>
                      <label className="text-[11px] text-slate-400 block mb-1">Width (px)</label>
                      <input
                        type="number"
                        step="64"
                        value={imgWidth}
                        onChange={e => setImgWidth(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-xs text-white focus:outline-none focus:border-cyan-500"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] text-slate-400 block mb-1">Height (px)</label>
                      <input
                        type="number"
                        step="64"
                        value={imgHeight}
                        onChange={e => setImgHeight(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-xs text-white focus:outline-none focus:border-cyan-500"
                      />
                    </div>
                  </div>
                )}

                {category === 'tts' && (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label className="text-[11px] text-slate-400 block mb-1">Response Format</label>
                      <input
                        type="text"
                        value={ttsFormat}
                        onChange={e => setTtsFormat(e.target.value)}
                        placeholder="mp3"
                        className="w-full px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-xs text-white focus:outline-none focus:border-cyan-500"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] text-slate-400 block mb-1">Provider Route</label>
                      <input
                        type="text"
                        value={ttsProviderOnly}
                        onChange={e => setTtsProviderOnly(e.target.value)}
                        placeholder="fish-audio"
                        className="w-full px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-xs text-white focus:outline-none focus:border-cyan-500"
                      />
                    </div>
                  </div>
                )}

                {category === 'sfx' && (
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                    <div>
                      <label className="text-[11px] text-slate-400 block mb-1">Steps</label>
                      <input
                        type="number"
                        step="1"
                        value={sfxSteps}
                        onChange={e => setSfxSteps(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-xs text-white focus:outline-none focus:border-cyan-500"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] text-slate-400 block mb-1">CFG Scale</label>
                      <input
                        type="number"
                        step="0.5"
                        value={sfxCfgScale}
                        onChange={e => setSfxCfgScale(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-xs text-white focus:outline-none focus:border-cyan-500"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] text-slate-400 block mb-1">Sampler</label>
                      <input
                        type="text"
                        value={sfxSampler}
                        onChange={e => setSfxSampler(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-xs text-white focus:outline-none focus:border-cyan-500"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] text-slate-400 block mb-1">Default Dur (s)</label>
                      <input
                        type="number"
                        step="0.5"
                        value={sfxDefaultDuration}
                        onChange={e => setSfxDefaultDuration(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-xs text-white focus:outline-none focus:border-cyan-500"
                      />
                    </div>
                  </div>
                )}
              </div>

              <div>
                <label className="text-xs font-semibold text-slate-300 block mb-1">
                  Description / Documentation Note
                </label>
                <input
                  type="text"
                  value={description}
                  onChange={e => setDescription(e.target.value)}
                  placeholder="Notes about quality, speeds, or model capabilities..."
                  className="w-full px-3 py-1.5 rounded-xl bg-slate-950 border border-slate-800 text-xs text-white focus:outline-none focus:border-cyan-500"
                />
              </div>

              <div className="flex items-center justify-between pt-2">
                <label className="flex items-center gap-2 cursor-pointer text-xs text-slate-300">
                  <input
                    type="checkbox"
                    checked={isActive}
                    onChange={e => setIsActive(e.target.checked)}
                    className="rounded border-slate-700 bg-slate-950 text-cyan-500 focus:ring-0"
                  />
                  <span>Activate immediately as current {category.toUpperCase()} provider</span>
                </label>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setShowAddForm(false)}
                    className="px-3 py-1.5 rounded-xl text-xs text-slate-400 hover:text-white"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={isSubmitting}
                    className="px-4 py-1.5 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-white font-bold text-xs shadow-md shadow-cyan-500/20 transition disabled:opacity-50"
                  >
                    {isSubmitting ? "Saving..." : (editingModuleId ? "Save Changes" : "Add Module")}
                  </button>
                </div>
              </div>
            </form>
          )}

          {/* Module Cards Grid */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {filteredModules.map(mod => (
              <div
                key={mod.id}
                className={`p-4 rounded-2xl border transition flex flex-col justify-between space-y-3 ${
                  mod.is_active
                    ? 'bg-[#151c2e] border-cyan-500/60 shadow-lg shadow-cyan-500/10 ring-1 ring-cyan-500/30'
                    : 'bg-[#101522] border-slate-800/80 hover:border-slate-700'
                }`}
              >
                <div>
                  {/* Top row */}
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <div className="p-2 rounded-xl bg-slate-900 border border-slate-800">
                        {getCategoryIcon(mod.category)}
                      </div>
                      <div>
                        <h4 className="font-bold text-white text-sm flex items-center gap-2">
                          {mod.name}
                          {mod.is_builtin && (
                            <span className="text-[9px] px-1.5 py-0.2 rounded bg-slate-800 text-slate-400 font-normal">
                              Built-in
                            </span>
                          )}
                        </h4>
                        <div className="mt-0.5">
                          {getCategoryBadge(mod.category)}
                        </div>
                      </div>
                    </div>

                    {/* Active pill */}
                    {mod.is_active ? (
                      <span className="flex items-center gap-1 px-2.5 py-1 rounded-full bg-emerald-500/15 border border-emerald-500/30 text-emerald-400 text-[11px] font-bold shrink-0 shadow-sm shadow-emerald-500/20">
                        <Check className="w-3 h-3" />
                        <span>ACTIVE</span>
                      </span>
                    ) : (
                      <button
                        onClick={() => handleActivate(mod.id)}
                        className="flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-cyan-500/20 hover:text-cyan-300 hover:border-cyan-500/40 border border-slate-700 text-slate-300 text-[11px] font-semibold transition shrink-0"
                      >
                        <Zap className="w-3 h-3" />
                        <span>Activate</span>
                      </button>
                    )}
                  </div>

                  {/* Description */}
                  <p className="text-xs text-slate-400 mt-2.5 line-clamp-2">
                    {mod.description || "No description provided."}
                  </p>

                  {/* Technical Details */}
                  <div className="mt-3 pt-2.5 border-t border-slate-800/60 space-y-1 text-[11px] text-slate-400 font-mono">
                    <div className="flex items-center justify-between">
                      <span className="text-slate-500">Driver:</span>
                      <span className="text-slate-300 font-sans font-medium">{mod.provider_type}</span>
                    </div>
                    {mod.endpoint && (
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-slate-500 shrink-0">Endpoint:</span>
                        <span className="text-slate-300 truncate max-w-[200px]" title={mod.endpoint}>
                          {mod.endpoint}
                        </span>
                      </div>
                    )}
                    {mod.model_name && (
                      <div className="flex items-center justify-between">
                        <span className="text-slate-500">Model:</span>
                        <span className="text-slate-300">{mod.model_name}</span>
                      </div>
                    )}
                  </div>
                </div>

                {/* Bottom row actions */}
                <div className="pt-2 flex items-center justify-between">
                  <span className="text-[10px] text-slate-500">
                    ID: {mod.id.substring(0, 8)}...
                  </span>

                  <div className="flex items-center gap-1.5">
                    <button
                      onClick={() => handleStartEdit(mod)}
                      className="p-1.5 rounded-lg text-slate-400 hover:text-cyan-400 hover:bg-cyan-500/10 transition flex items-center gap-1 text-[11px]"
                      title="Configure endpoint, model, or API key"
                    >
                      <Settings className="w-3.5 h-3.5" />
                      <span>Configure</span>
                    </button>

                    {!mod.is_builtin && (
                      <button
                        onClick={() => handleDelete(mod.id, mod.name)}
                        className="p-1.5 rounded-lg text-slate-500 hover:text-rose-400 hover:bg-rose-500/10 transition flex items-center gap-1 text-[11px]"
                        title="Delete custom module"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                        <span>Delete</span>
                      </button>
                    )}
                  </div>
                </div>
              </div>
            ))}

            {filteredModules.length === 0 && (
              <div className="col-span-full py-12 text-center text-slate-500 text-xs bg-slate-900/30 border border-dashed border-slate-800 rounded-2xl">
                No modules found for this category. Click "Add Module" to register one.
              </div>
            )}
          </div>
        </div>

        {/* Footer */}
        <div className="px-6 py-3 border-t border-slate-800 flex items-center justify-between bg-slate-900/50 text-xs text-slate-400">
          <div className="flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-emerald-400" />
            <span>Modules dynamically govern image, voice, sound effects, and screenplay generation.</span>
          </div>
          <button
            onClick={onClose}
            className="px-4 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-white font-semibold text-xs transition"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
};
