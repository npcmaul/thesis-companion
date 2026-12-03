import { createContext, useContext, useMemo, type ReactNode } from "react";
import {
  canAttemptMutation,
  evaluateFrontendPolicy,
  modeLabel,
  type FrontendPolicyOutcome,
} from "../lib/policy";
import type { CapabilityGroup, PermissionMode } from "../types/domain";

export interface PermissionContextValue {
  mode: PermissionMode;
  modeDisplay: string;
  isReadOnly: boolean;
  evaluate: (group: CapabilityGroup) => FrontendPolicyOutcome;
  canMutate: (group: CapabilityGroup) => boolean;
  onChangeMode: (nextMode: PermissionMode) => Promise<void> | void;
}

const PermissionContext = createContext<PermissionContextValue | null>(null);

export interface PermissionProviderProps {
  mode: PermissionMode;
  onChangeMode: (nextMode: PermissionMode) => Promise<void> | void;
  children: ReactNode;
}

export function PermissionProvider({
  mode,
  onChangeMode,
  children,
}: PermissionProviderProps) {
  const value = useMemo<PermissionContextValue>(
    () => ({
      mode,
      modeDisplay: modeLabel(mode),
      isReadOnly: mode === "read_only",
      evaluate: (group) => evaluateFrontendPolicy(mode, group),
      canMutate: (group) => canAttemptMutation(mode, group),
      onChangeMode,
    }),
    [mode, onChangeMode],
  );

  return (
    <PermissionContext.Provider value={value}>
      {children}
    </PermissionContext.Provider>
  );
}

export function usePermissions(): PermissionContextValue {
  const ctx = useContext(PermissionContext);
  if (!ctx) {
    throw new Error("usePermissions must be used inside <PermissionProvider>.");
  }
  return ctx;
}
