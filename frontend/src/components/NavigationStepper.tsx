import React from 'react';
import { Users, FileText, Clapperboard, Sparkles, Film, CheckCircle2 } from 'lucide-react';

interface NavigationStepperProps {
  currentStep: number;
  onSelectStep: (step: number) => void;
  maxUnlockedStep: number;
}

export const NavigationStepper: React.FC<NavigationStepperProps> = ({
  currentStep,
  onSelectStep,
  maxUnlockedStep
}) => {
  const steps = [
    { id: 0, label: "Cast & Setup", icon: Users },
    { id: 1, label: "Story Outline", icon: FileText },
    { id: 2, label: "Scene Screenplay", icon: Clapperboard },
    { id: 3, label: "Media Studio", icon: Sparkles },
    { id: 4, label: "Scene Clips", icon: Film },
    { id: 5, label: "Master Episode", icon: CheckCircle2 },
  ];

  return (
    <div className="w-full bg-[#121826]/70 border-b border-slate-800/80 px-4 py-2.5 overflow-x-auto">
      <div className="max-w-6xl mx-auto flex items-center justify-between min-w-[700px]">
        {steps.map((s, index) => {
          const Icon = s.icon;
          const isActive = currentStep === s.id;
          const isCompleted = maxUnlockedStep > s.id;
          const isClickable = s.id <= maxUnlockedStep;

          return (
            <React.Fragment key={s.id}>
              <button
                onClick={() => isClickable && onSelectStep(s.id)}
                disabled={!isClickable}
                className={`flex items-center gap-2.5 px-3 py-1.5 rounded-xl transition text-xs font-semibold ${
                  isActive
                    ? 'bg-cyan-500/15 text-cyan-400 border border-cyan-500/30 shadow-lg shadow-cyan-500/10'
                    : isCompleted
                    ? 'text-emerald-400 hover:bg-slate-800/50'
                    : isClickable
                    ? 'text-slate-300 hover:bg-slate-800/50'
                    : 'text-slate-600 cursor-not-allowed'
                }`}
              >
                <div
                  className={`w-6 h-6 rounded-lg flex items-center justify-center ${
                    isActive
                      ? 'bg-cyan-500 text-white'
                      : isCompleted
                      ? 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30'
                      : 'bg-slate-800 text-slate-500'
                  }`}
                >
                  <Icon className="w-3.5 h-3.5" />
                </div>
                <span>{s.label}</span>
              </button>

              {index < steps.length - 1 && (
                <div className={`h-[1px] flex-1 mx-2 ${index < maxUnlockedStep ? 'bg-cyan-500/40' : 'bg-slate-800'}`} />
              )}
            </React.Fragment>
          );
        })}
      </div>
    </div>
  );
};
